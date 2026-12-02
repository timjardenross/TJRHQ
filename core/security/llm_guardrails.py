"""
core/security/llm_guardrails.py — LLM application security baseline for
every real external-cloud-API dispatch point in this repo (USS-TJR-MSN-0366
Stream 5, "Stage 2A: New Open-Source Tool Adoption").

Covers two OWASP Top 10 for LLM Applications categories, both against the
SAME dispatch points (core/model-router/app.py's _gemini_generate, and the
mistralai cloud client modules — see docs/decisions/ADR-llm-application-
security-baseline.md for the full mapping and the one real gap, the `:cloud`
Ollama-routed models, that this layer does NOT and cannot cover):

    LLM02 Sensitive Information Disclosure  -> Presidio (redact_pii)
    LLM01 Prompt Injection                  -> NeMo Guardrails input rail
    (output-side leakage, defense in depth) -> NeMo Guardrails output rail

Deliberately stdlib-only, like core/model-router/app.py itself ("No external
dependencies — stdlib only." per that file's docstring). The actual PII
detection and Colang rail evaluation happen in
core/security/_llmsec_worker.py, invoked via subprocess under a dedicated
venv (platform-runtime/.venv-llmsec — see requirements-llmsec.txt for why
it's isolated rather than added to platform-runtime/.venv or, worse, this
router's own zero-dependency runtime). This module is safe to import from
any caller, including ones that must stay dependency-free, and degrades to
a documented, fail-CLOSED error (never a silent skip) if the venv/worker
isn't present — see `GuardrailsUnavailableError`.

Typical call site (see core/model-router/app.py's _gemini_generate wrapper,
and the mistralai client modules, for the real integrations):

    from core.security.llm_guardrails import secure_outbound_prompt, BlockedByGuardrailsError

    try:
        safe_prompt, findings = secure_outbound_prompt(prompt)
    except BlockedByGuardrailsError as exc:
        return {"success": False, "error": str(exc)}
    raw = _gemini_generate(model, safe_prompt, ...)
    ...
    checked_response = check_output_safety(raw_text)  # raises if blocked
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import select
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger("model-router.llm_guardrails")

_REPO_ROOT = Path(__file__).resolve().parents[2]
_VENV_PYTHON = _REPO_ROOT / "platform-runtime" / ".venv-llmsec" / "bin" / "python3"
_WORKER = Path(__file__).parent / "_llmsec_worker.py"

# Set truthy to make a missing/broken llmsec venv a silent no-op instead of
# a hard failure. Deliberately OFF by default: per the mission brief, this
# layer exists specifically to stop sensitive data leaving the VM, so an
# unavailable guard should block the cloud call, not wave it through
# unredacted. Only ever meant for a documented, deliberate rollback.
_FAIL_OPEN = os.environ.get("LLM_GUARDRAILS_FAIL_OPEN", "").strip().lower() in ("1", "true", "yes")
# The only types any caller may ask to leave in place (Production Operations review, 26 Nov 2026).
_PRESERVABLE = frozenset({"ORGANIZATION", "NRP", "LOCATION", "DATE_TIME"})

# 45s was too short: this VM runs gemma3:4b CPU-only (no GPU, confirmed via
# `ollama ps` size_vram=0), and a single check_input/check_output call
# measured 73-172s cold on 2026-09-22 (high variance under load) — every
# real call was timing out, silently killing external-fit enrichment in
# hq-evolution AND raising GuardrailsUnavailableError on every live
# gemini-provider dispatch in core/model-router/app.py
# (secure_outbound_prompt gates ALL of them). 240s keeps margin over the
# worst observed latency while staying under the 300s per-route timeout
# core/model-router/app.py sets for hq-evolution-external-fit, so this
# isn't the bottleneck that eats that budget.
_WORKER_TIMEOUT_S = float(os.environ.get("LLM_GUARDRAILS_TIMEOUT_S", "240"))


# Persistent workers (flag LLM_GUARDRAILS_PERSISTENT, default OFF): each request is the same check run by a worker that stays up between
# requests, so its models and rail configuration are loaded once. Up to LLM_GUARDRAILS_WORKERS run side by side; an idle one exits after
# LLM_GUARDRAILS_IDLE_S. A worker that fails, times out or answers badly is killed and the error is raised exactly as the one-shot path raises it.
_PERSISTENT_FLAG = "LLM_GUARDRAILS_PERSISTENT"
_POOL_SIZE = max(1, int(os.environ.get("LLM_GUARDRAILS_WORKERS", "4")))
_IDLE_S = float(os.environ.get("LLM_GUARDRAILS_IDLE_S", "300"))


class GuardrailsUnavailableError(RuntimeError):
    """The llmsec venv/worker couldn't be run at all (missing venv, worker
    crashed, timed out). Distinct from a normal "blocked" result."""


class BlockedByGuardrailsError(RuntimeError):
    """A cloud dispatch was blocked by the input or output rail."""


@dataclass
class PIIFinding:
    entity_type: str
    start: int
    end: int
    score: float
    text: str


@dataclass
class RedactionResult:
    redacted_text: str
    findings: list[PIIFinding] = field(default_factory=list)

    @property
    def had_findings(self) -> bool:
        return bool(self.findings)


def _venv_ready() -> bool:
    return _VENV_PYTHON.exists() and _WORKER.exists()


# The NeMo rails (check_input / check_output) call the local Ollama through the worker subprocess, bypassing
# core/llm/provider_chain.call_ollama, so those generations were invisible in the call log (they caused the
# daily ~03:02 CPU burst). Log each one in the router's call_log shape with source "direct".
_LLM_RAILS = {"check_input": ("guardrail-check-input", "prompt"), "check_output": ("guardrail-check-output", "response_text")}
_RAIL_CONFIG = Path(__file__).resolve().parent / "guardrails" / "config" / "config.yml"


def _rail_model() -> str:
    try:
        m = re.search(r"^\s*model:\s*(\S+)", _RAIL_CONFIG.read_text(), re.MULTILINE)
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def _log_rail_call(command: str, payload: dict[str, Any], started: float, error: str | None) -> None:
    """Best-effort: lengths only, never text. Must never affect the rail result."""
    spec = _LLM_RAILS.get(command)
    if spec is None:
        return
    try:
        from core.llm.call_log import log_direct_call

        task_type, field_name = spec
        log_direct_call(
            model=_rail_model(),
            duration_ms=int((time.monotonic() - started) * 1000),
            success=error is None,
            prompt_len=len(str(payload.get(field_name, ""))),
            error=error,
            task_type=task_type,
        )
    except Exception as exc:  # noqa: BLE001 - observability only
        log.debug("guardrail call log failed: %s", exc)


def _invoke_worker(command: str, payload: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    try:
        result = _invoke_worker_inner(command, payload)
    except Exception as exc:
        _log_rail_call(command, payload, started, type(exc).__name__)
        raise
    _log_rail_call(command, payload, started, None)
    return result


class _WorkerGone(GuardrailsUnavailableError):
    """A worker that was already dead when a request was handed to it. The request never ran, so it is safe to give it to a fresh worker."""


class _ServedWorker:
    """One long-lived worker process speaking one JSON line per request and per reply."""

    def __init__(self) -> None:
        self.proc = subprocess.Popen([str(_VENV_PYTHON), str(_WORKER), "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=False)
        self.buffer = b""
        self.idle_since = time.monotonic()

    def ask(self, command: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if self.proc.poll() is not None:
            raise _WorkerGone(f"llmsec worker exited before command={command}")
        assert self.proc.stdin is not None and self.proc.stdout is not None
        try:
            self.proc.stdin.write((json.dumps({"command": command, "payload": payload}) + "\n").encode())
            self.proc.stdin.flush()
        except OSError as exc:                           # the worker died between the check and the write: nothing was run
            raise _WorkerGone(f"llmsec worker closed its input on command={command}") from exc
        deadline = time.monotonic() + timeout
        fd = self.proc.stdout.fileno()
        while b"\n" not in self.buffer:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                raise GuardrailsUnavailableError(f"llmsec worker timed out on command={command}")
            chunk = os.read(fd, 65536)
            if not chunk:
                raise GuardrailsUnavailableError(f"llmsec worker closed its output on command={command}")
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b"\n")
        try:
            result = json.loads(line)
        except json.JSONDecodeError as exc:
            raise GuardrailsUnavailableError(f"llmsec worker returned non-JSON output on command={command}: {line[:500]!r}") from exc
        if "error" in result:
            raise GuardrailsUnavailableError(f"llmsec worker error on command={command}: {result['error']}")
        return result

    def stop(self) -> None:
        try:
            self.proc.kill()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001 - already gone
            log.debug("llmsec worker stop: already gone")


_idle: queue.LifoQueue[_ServedWorker] = queue.LifoQueue()
_pool_lock = threading.Lock()
_started = 0
_reaper_on = False


def _reap() -> None:
    global _started
    while True:
        time.sleep(max(5.0, _IDLE_S / 4))
        keep = []
        while True:
            try:
                worker = _idle.get_nowait()
            except queue.Empty:
                break
            if time.monotonic() - worker.idle_since > _IDLE_S:
                worker.stop()
                with _pool_lock:
                    _started -= 1
            else:
                keep.append(worker)
        for worker in keep:
            _idle.put(worker)


def _acquire() -> _ServedWorker:
    """An idle worker, a new one while the pool has room, else wait. A waiting request re-checks the pool every half second (a failed or
    reaped worker frees a place) and gives up with the same error a timeout gives."""
    global _started, _reaper_on
    deadline = time.monotonic() + _WORKER_TIMEOUT_S
    while True:
        try:
            return _idle.get_nowait()
        except queue.Empty:
            pass
        with _pool_lock:
            if not _reaper_on:
                _reaper_on = True
                threading.Thread(target=_reap, name="llmsec-reaper", daemon=True).start()
            if _started < _POOL_SIZE:
                _started += 1
                try:
                    return _ServedWorker()
                except Exception:
                    _started -= 1
                    raise
        try:
            return _idle.get(timeout=0.5)
        except queue.Empty:
            if time.monotonic() > deadline:
                raise GuardrailsUnavailableError("llmsec worker pool: no worker became available in time") from None


def _release(worker: _ServedWorker, failed: bool) -> None:
    global _started
    if failed:
        worker.stop()
        with _pool_lock:
            _started -= 1
        return
    worker.idle_since = time.monotonic()
    _idle.put(worker)


def _invoke_persistent(command: str, payload: dict[str, Any]) -> dict[str, Any]:
    for attempt in (1, 2):
        worker = _acquire()
        failed = True
        try:
            result = worker.ask(command, payload, _WORKER_TIMEOUT_S)
            failed = False
            return result
        except _WorkerGone:
            if attempt == 2:
                raise
        finally:
            _release(worker, failed)
    raise GuardrailsUnavailableError("llmsec worker unavailable")      # unreachable: the loop returns or raises


def _invoke_worker_inner(command: str, payload: dict[str, Any]) -> dict[str, Any]:
    if os.environ.get(_PERSISTENT_FLAG, "").strip().lower() in ("1", "true", "yes", "on") and _venv_ready():
        return _invoke_persistent(command, payload)
    if not _venv_ready():
        raise GuardrailsUnavailableError(
            f"llmsec venv not found at {_VENV_PYTHON} — run: python3 -m venv "
            f"platform-runtime/.venv-llmsec && platform-runtime/.venv-llmsec/bin/pip "
            f"install -r core/security/requirements-llmsec.txt (see that file for the "
            f"spacy model step too)."
        )
    try:
        proc = subprocess.run(
            [str(_VENV_PYTHON), str(_WORKER), command],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=_WORKER_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise GuardrailsUnavailableError(f"llmsec worker timed out on command={command}") from exc

    if not proc.stdout.strip():
        raise GuardrailsUnavailableError(
            f"llmsec worker produced no output on command={command}; stderr={proc.stderr[-2000:]}"
        )
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise GuardrailsUnavailableError(
            f"llmsec worker returned non-JSON output on command={command}: {proc.stdout[:500]!r}"
        ) from exc

    if "error" in result:
        raise GuardrailsUnavailableError(f"llmsec worker error on command={command}: {result['error']}")
    return result


def redact_pii(text: str, *, preserve_entities: frozenset[str] | None = None) -> RedactionResult:
    """Run `text` through Presidio (built-in recognizers + the TJR-specific
    mission-codename/officer-clearance recognizers in
    core/security/guardrails/recognizers.py) and return the redacted text
    plus what was found. Raises GuardrailsUnavailableError (never silently
    returns the original text) if the isolated venv can't be reached and
    LLM_GUARDRAILS_FAIL_OPEN isn't set.
    """
    payload: dict[str, Any] = {"text": text}
    if preserve_entities:
        if not preserve_entities <= _PRESERVABLE:
            raise ValueError(f"entity types may not be preserved: {sorted(preserve_entities - _PRESERVABLE)}")
        payload["preserve"] = sorted(preserve_entities)
    try:
        result = _invoke_worker("redact", payload)
    except GuardrailsUnavailableError:
        if _FAIL_OPEN and not preserve_entities:
            log.error("llm_guardrails: redact_pii unavailable, FAIL_OPEN set — sending prompt UNREDACTED")
            return RedactionResult(redacted_text=text, findings=[])
        raise
    findings = [PIIFinding(**f) for f in result.get("findings", [])]
    return RedactionResult(redacted_text=result["redacted_text"], findings=findings)


def check_input_rail(prompt: str, *, fake_responses: list[str] | None = None, ollama_base_url: str | None = None) -> None:
    """Run the NeMo Guardrails input rail (LLM01 prompt-injection/jailbreak
    check) against `prompt`. Raises BlockedByGuardrailsError if blocked;
    returns None (does not modify the prompt) if allowed.

    `fake_responses` is TEST-ONLY (see _llmsec_worker.py's docstring) —
    production callers must never pass it.
    """
    payload: dict[str, Any] = {"prompt": prompt, "ollama_base_url": ollama_base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")}
    if fake_responses is not None:
        payload["fake_responses"] = fake_responses
    try:
        result = _invoke_worker("check_input", payload)
    except GuardrailsUnavailableError:
        if _FAIL_OPEN:
            log.error("llm_guardrails: check_input_rail unavailable, FAIL_OPEN set — allowing prompt unchecked")
            return
        raise
    if result.get("blocked"):
        raise BlockedByGuardrailsError(f"input blocked by {result.get('reason')}")


def check_output_rail(response_text: str, *, fake_responses: list[str] | None = None, ollama_base_url: str | None = None) -> None:
    """Run the NeMo Guardrails output rail (unsafe-content / credential-leak
    check) against a cloud model's `response_text`. Raises
    BlockedByGuardrailsError if blocked; returns None if allowed.
    """
    payload: dict[str, Any] = {"response_text": response_text, "ollama_base_url": ollama_base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")}
    if fake_responses is not None:
        payload["fake_responses"] = fake_responses
    try:
        result = _invoke_worker("check_output", payload)
    except GuardrailsUnavailableError:
        if _FAIL_OPEN:
            log.error("llm_guardrails: check_output_rail unavailable, FAIL_OPEN set — allowing response unchecked")
            return
        raise
    if result.get("blocked"):
        raise BlockedByGuardrailsError(f"output blocked by {result.get('reason')}")


def secure_outbound_prompt(prompt: str, *, _input_rail_fake_responses: list[str] | None = None) -> tuple[str, RedactionResult]:
    """The single call every cloud-egress dispatch point should make before
    sending `prompt` to an external provider: input-rail check (raises
    BlockedByGuardrailsError on a jailbreak/injection attempt) THEN PII
    redaction (raises GuardrailsUnavailableError on failure unless
    LLM_GUARDRAILS_FAIL_OPEN is set). Order matters: an attacker's own
    injection payload shouldn't get a free redaction pass before being
    judged.

    Returns (redacted_prompt, redaction_result) — send `redacted_prompt`,
    not the original, to the cloud provider.

    `_input_rail_fake_responses` is TEST-ONLY (see check_input_rail) —
    production callers must never pass it.
    """
    check_input_rail(prompt, fake_responses=_input_rail_fake_responses)
    redaction = redact_pii(prompt)
    if redaction.had_findings:
        log.info(
            "llm_guardrails: redacted %d PII/identifier finding(s) before cloud dispatch (%s)",
            len(redaction.findings),
            ", ".join(sorted({f.entity_type for f in redaction.findings})),
        )
    return redaction.redacted_text, redaction
