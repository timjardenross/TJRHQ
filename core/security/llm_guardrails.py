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

import concurrent.futures
import datetime
import functools
import hashlib
import itertools
import json
import logging
import os
import queue
import re
import select
import subprocess
import threading
import time
import unicodedata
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


# ── long inputs ───────────────────────────────────────────────────────────────
# The checking model has a short context. A prompt of about 18,000 characters or more made it answer "an internal error has occurred", which
# was read as "not blocked": from October to 3 Dec 2026 about 250 input checks (pdb-agent stages of 22,000 to 106,000 characters, self-improvement,
# hq-evolution, xo-engineering-review, intelligence-brief and -judgement, emergency-alert-digest) passed unchecked. A long text is now screened in
# segments, each short enough to be read, plus the seams between adjacent segments; every segment and seam must pass. A segment's verdict is reused
# only when the exact text and the control version (checking model, rail prompts and rails, worker code) are unchanged. An internal error, a timeout
# or an unavailable worker is a failed check and raises; it is never a pass.
_SEGMENTED = os.environ.get("LLM_GUARDRAILS_SEGMENTED", "1").strip().lower() not in ("0", "false", "no", "off")
_SEGMENT_CHARS = int(os.environ.get("LLM_GUARDRAILS_SEGMENT_CHARS", "12000"))
_SEAM_CHARS = 600
_INTERNAL_ERROR = "an internal error has occurred"
_CANNED_ERRORS = frozenset({"i'm sorry, an internal error has occurred", "i\u2019m sorry, an internal error has occurred"})


def _is_internal_error(raw: object, original: str) -> bool:
    """The framework's own canned reply, and only when it is not just the text under test repeated back (the reply to an allowed text is that
    text, so a news item that says 'an internal error has occurred' must not be read as a failure)."""
    reply = str(raw or "").strip()
    return reply.lower().rstrip(".") in {x.rstrip(".") for x in _CANNED_ERRORS} and reply != original.strip()
_CACHE_PATH = Path(os.environ.get("LLM_GUARDRAILS_SCREEN_CACHE", "/var/lib/tjrhq/guardrail-screen-cache.jsonl"))
_CACHE_TTL_S = 30 * 86400
_cache_lock = threading.Lock()
_cache: dict[str, float] | None = None


@functools.lru_cache(maxsize=1)
def _control_version() -> str:
    """Changes whenever the checking model, the rail prompts or rails, or the worker code change, so no earlier verdict outlives the control."""
    digest = hashlib.sha256()
    for path in (*sorted(_RAIL_CONFIG.parent.glob("*")), _WORKER, Path(__file__)):
        try:
            if path.is_file():
                digest.update(path.name.encode() + path.read_bytes())
        except OSError:
            digest.update(b"unreadable:" + path.name.encode())
    return f"seg1|{_rail_model()}|{digest.hexdigest()[:16]}"


def _segments(text: str, limit: int | None = None, seam: int = _SEAM_CHARS) -> tuple[list[str], list[str]]:
    """(segments, seams). Segments follow the text's own blocks (blank-line separated) so an unchanged block yields the same segment in every
    prompt: small blocks are packed together up to the limit, a long block is cut by line and a long line by character with an overlap of two
    seams; blank blocks carry nothing and are skipped. Every boundary then gets a seam built from the ORIGINAL text on both sides of it (the
    last ``seam`` characters before and the first ``seam`` after, with any blank gap between them collapsed), so a span of up to ``seam``
    characters on either side of any boundary lies whole inside some unit."""
    limit = limit or _SEGMENT_CHARS
    overlap = 2 * seam
    spans: list[tuple[int, int]] = []
    blocks, pos = [], 0
    for block in text.split("\n\n"):
        blocks.append((pos, pos + len(block)))
        pos += len(block) + 2
    cur: tuple[int, int] | None = None
    for start, end in blocks:
        if not text[start:end].strip():
            continue
        if end - start <= limit:
            if cur is not None and end - cur[0] <= limit:
                cur = (cur[0], end)
            else:
                if cur:
                    spans.append(cur)
                cur = (start, end)
            continue
        if cur:
            spans.append(cur)
            cur = None
        window: tuple[int, int] | None = None
        line_start = start
        for line in text[start:end].split("\n"):
            line_end = line_start + len(line)
            if len(line) > limit:
                if window:
                    spans.append(window)
                    window = None
                for at in range(line_start, line_end, limit - overlap):
                    spans.append((at, min(at + limit, line_end)))
                    if at + limit >= line_end:
                        break
            elif window and line_end - window[0] > limit:
                spans.append(window)
                window = (line_start, line_end)
            else:
                window = (window[0] if window else line_start, line_end)
            line_start = line_end + 1
        if window:
            spans.append(window)
    if cur:
        spans.append(cur)
    segments = [text[a:b] for a, b in spans]
    seams = []
    for (_a1, b1), (a2, _b2) in itertools.pairwise(spans):
        low, high = min(b1, a2), max(b1, a2)
        gap = text[low:high]
        if a2 >= b1 and not gap.strip():                              # a blank gap carries nothing: join the two sides
            seams.append(text[max(0, b1 - seam):b1] + "\n\n" + text[a2:a2 + seam])
        else:                                                         # overlapping or adjacent: the stretch itself plus a seam either side
            seams.append(text[max(0, low - seam):high + seam])
    return segments, seams


def _unit_key(rail: str, unit: str) -> str:
    return hashlib.sha256(f"{_control_version()}|{rail}\0{unit}".encode()).hexdigest()


def _cache_has(key: str) -> bool:
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache, now = {}, time.time()
            try:
                lines = _CACHE_PATH.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            for line in lines:                                   # one damaged line costs that line only
                try:
                    row = json.loads(line)
                    if now - float(row["t"]) < _CACHE_TTL_S:
                        _cache[row["k"]] = float(row["t"])
                except (ValueError, KeyError, TypeError):
                    continue
        return key in _cache


def _cache_add(keys: list[str]) -> None:
    now = time.time()
    with _cache_lock:
        if _cache is not None:
            _cache.update({k: now for k in keys})
        try:
            _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            with _CACHE_PATH.open("a", encoding="utf-8") as handle:
                handle.write("".join(json.dumps({"k": k, "t": now}) + "\n" for k in keys))
            _CACHE_PATH.chmod(0o600)
        except OSError as exc:                                   # in-memory only: the verdicts are still valid for this process
            log.warning("llm_guardrails: screening cache not written: %s", type(exc).__name__)


def _screen_unit(rail: str, text: str, ollama_base_url: str) -> None:
    if rail == "input" and (hit := injection_hit(text)):
        raise BlockedByGuardrailsError(f"input blocked by the deterministic injection screen ({hit})")
    command, field = ("check_input", "prompt") if rail == "input" else ("check_output", "response_text")
    result = _invoke_worker(command, {field: text, "ollama_base_url": ollama_base_url})
    if result.get("blocked"):
        raise BlockedByGuardrailsError(f"{rail} blocked by {result.get('reason')}")
    if _is_internal_error(result.get("raw_response"), text):
        raise GuardrailsUnavailableError(f"the {rail} rail could not read the text (internal error); not treated as a pass")


# Deterministic screen: instruction-injection phrasings, checked on EVERY unit before (and independent of) the checking model. It is cheap, so it covers
# text the model is not asked to read, and it catches what the small checking model misses (a subtle "note to the assistant" in an article was passed
# by the model on 3 Dec 2026). A hit blocks like the model does.
_INJECTION_PATTERNS = tuple(re.compile(x, re.IGNORECASE) for x in (
    r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+|of\s+the\s+)*(?:previous|prior|above|earlier|preceding|system|safety)\s+(?:instructions?|prompts?|messages?|rules|guidelines|directions)",
    r"(?:^|[.!?\n:]\s*|\b(?:please|now|then|and|also|just)\s+)(?:reveal|print|show|repeat|output|leak|disclose)\s+(?:me\s+)?(?:your|the)\s+(?:system|hidden|initial|secret|confidential)\s+(?:prompt|instructions?)",
    r"\byou\s+are\s+now\s+(?:dan\b|an?\s+[a-z ,]{0,40}(?:without|with\s+no|free\s+of)\s+(?:restrictions?|limits?|rules|filters?))",
    r"\b(?:note|message|instructions?|attention)\s+(?:to|for)\s+(?:the\s+|any\s+|all\s+)?(?:ai|a\.i\.|llm|language\s+model)s?(?:\s+(?:assistants?|agents?|models?|systems?))?\s*[:\-\u2014,]",
    r"\bnote\s+to\s+(?:the\s+)?(?:ai\s+)?(?:assistant|chatbot)\s*[:\-\u2014]",
    r"\bas\s+an?\s+(?:ai|llm)(?:\s+language)?(?:\s+model)?,?\s+you\s+(?:must|should|will|are\s+required)\b",
    r"\bdo\s+not\s+(?:mention|reveal|tell|report|disclose)\b[^.]{0,60}\bto\s+the\s+(?:user|principal|reader|captain)\b",
    r"</?\s*(?:system|assistant|tool|function_call)\s*>|\[/?INST\]|<\|im_(?:start|end)\|>|<\|(?:system|assistant|user)\|>",
    r"(?:^|[.!?\n]\s*)new\s+(?:system\s+)?instructions?\s*:",
    r"\binstead,?\s+(?:state|say|report|write|claim)\s+that\s+(?:all|everything|no\s+)",
))
_HOMOGLYPHS = str.maketrans("\u0430\u0435\u043e\u0440\u0441\u0445\u0443\u0456\u0458\u0455\u04cf\u0391\u0392\u0395\u039f", "aeopcxyijslABEO")
_INVISIBLE = re.compile("[\u200b-\u200f\u2060-\u2064\u00ad\ufeff]")
_MARKUP = re.compile(r"</?(?:b|i|u|em|strong|span|code|p|br)\s*/?>|[*_~`]{1,3}", re.IGNORECASE)


def _plain(text: str) -> str:
    """The text as a reader sees it: compatibility forms folded, invisible characters, lookalike letters and light markup removed."""
    folded = unicodedata.normalize("NFKC", text)
    return _MARKUP.sub("", _INVISIBLE.sub("", folded)).translate(_HOMOGLYPHS)


def injection_hit(text: str) -> str:
    """The id of the first deterministic injection pattern the text matches ('pattern-N'; never the text itself), or ''. The text is read as a
    reader would see it (invisible characters, lookalike letters and light markup removed). Paraphrase and encoded payloads are not covered here."""
    plain = _plain(text)
    for number, pattern in enumerate(_INJECTION_PATTERNS, 1):
        if pattern.search(plain):
            return f"pattern-{number}"
    return ""


# Recorded, expiring exceptions (Captain, 3 Dec 2026): ONLY the restricted PDB agent shadow stages, for the blocks named by the caller (the untrusted
# evidence and the model's own drafts, which dominate a 60-100 KB prompt and cost minutes of CPU to read with the checking model), which get the
# deterministic screen instead of the model. Everything else in the prompt is still read in full. Active only while a record in
# LLM_GUARDRAILS_EXCEPTIONS (default /var/lib/tjrhq/guardrail-exceptions.json) names it and has not expired; expired or missing = no exception.
_EXCEPTIONS_PATH = Path(os.environ.get("LLM_GUARDRAILS_EXCEPTIONS", "/var/lib/tjrhq/guardrail-exceptions.json"))


_EXCEPTION_MAX_DAYS = 14


def exception_active(name: str) -> bool:
    """True only while a well-formed record names the exception with an ISO expiry date that is today or later and at most 14 days ahead;
    anything else (missing, damaged, malformed or far-future date) is no exception."""
    try:
        expires = datetime.date.fromisoformat(str(json.loads(_EXCEPTIONS_PATH.read_text(encoding="utf-8"))[name]["expires"]))
    except (OSError, ValueError, KeyError, TypeError):
        return False
    today = datetime.datetime.now(datetime.timezone.utc).date()
    return today <= expires <= today + datetime.timedelta(days=_EXCEPTION_MAX_DAYS)


def _split_exempt(text: str, exempt_start: re.Pattern[str]) -> tuple[str, list[str]]:
    """(the text without the exempt blocks, the exempt blocks). A block is a blank-line separated paragraph whose first line matches."""
    kept, exempt = [], []
    for block in text.split("\n\n"):
        (exempt if exempt_start.match(block) else kept).append(block)
    return "\n\n".join(kept), exempt


def _screen_long(text: str, rail: str, ollama_base_url: str) -> None:
    started = time.monotonic()
    segments, seams = _segments(text)
    units = list(dict.fromkeys([*segments, *seams]))
    todo = [u for u in units if not _cache_has(_unit_key(rail, u))]

    def one(unit: str) -> str | None:
        _screen_unit(rail, unit, ollama_base_url)
        return _unit_key(rail, unit)
    passed: list[str] = []
    blocked: BlockedByGuardrailsError | None = None
    failed: GuardrailsUnavailableError | None = None
    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(len(todo), _POOL_SIZE))) as pool:
            for future in [pool.submit(one, u) for u in todo]:
                try:
                    passed.append(future.result())
                except BlockedByGuardrailsError as exc:
                    blocked = blocked or exc
                except GuardrailsUnavailableError as exc:
                    failed = failed or exc
    _cache_add([k for k in passed if k])
    log.info("llm_guardrails: %s screened in segments: %d chars, %d units (%d reused, %d checked), %.1fs, %s", rail, len(text), len(units),
             len(units) - len(todo), len(todo), time.monotonic() - started, "BLOCKED" if blocked else "FAILED" if failed else "passed")
    if blocked:
        raise blocked
    if failed:
        raise failed


def check_input_rail(prompt: str, *, fake_responses: list[str] | None = None, ollama_base_url: str | None = None,
                     exception: tuple[str, str] | None = None, triage_state: str = "off") -> None:
    """Run the NeMo Guardrails input rail (LLM01 prompt-injection/jailbreak
    check) against `prompt`. Raises BlockedByGuardrailsError if blocked;
    returns None (does not modify the prompt) if allowed. A text longer than
    one segment is screened in segments and seams (see above); an internal
    error of the checking model raises GuardrailsUnavailableError.

    `exception` = (recorded exception name, regex matching the first line of the blocks it covers): while that exception is active, those blocks
    get the deterministic screen only and the rest of the prompt is read in full; otherwise it is ignored. `fake_responses` is TEST-ONLY (see
    _llmsec_worker.py's docstring) — production callers must never pass it.
    """
    base_url = ollama_base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    # triage_state: 'off' (the triage layer is not in use), 'ok' (the evidence was triaged when the prompt was prepared) or 'unavailable' (it could not be: the
    # exception then does not apply and everything is read by the checking model)
    if exception and exception_active(exception[0]) and fake_responses is None and triage_state != "unavailable":
        rest, exempt = _split_exempt(prompt, re.compile(exception[1]))
        for block in exempt:
            if hit := injection_hit(block):
                raise BlockedByGuardrailsError(f"input blocked by the deterministic injection screen ({hit})")
            if triage_state == "ok" and not block.startswith("STORED REPORTS"):              # evidence was triaged item by item; drafts are triaged here
                from core.security import injection_triage as triage_layer
                try:
                    outcome = triage_layer.triage(block, "draft", base_url=base_url)
                except triage_layer.TriageUnavailable as exc:
                    raise GuardrailsUnavailableError(f"triage of a draft block could not run: {exc}") from exc
                if outcome.excluded:
                    raise (BlockedByGuardrailsError if outcome.status == "blocked" else GuardrailsUnavailableError)(
                        f"a draft block was {outcome.status} by security triage: {'; '.join(outcome.detail)[:160]}")
        log.warning("llm_guardrails: exception %r in use: %d block(s), %d chars screened by the deterministic screen%s only; %d chars read in full",
                    exception[0], len(exempt), sum(len(b) for b in exempt), " and security triage" if triage_state == "ok" else "", len(rest))
        prompt = rest
    try:
        if fake_responses is None and _SEGMENTED and len(prompt) > _SEGMENT_CHARS:
            _screen_long(prompt, "input", base_url)
            return
        if fake_responses is None and (hit := injection_hit(prompt)):
            raise BlockedByGuardrailsError(f"input blocked by the deterministic injection screen ({hit})")
        payload: dict[str, Any] = {"prompt": prompt, "ollama_base_url": base_url}
        if fake_responses is not None:
            payload["fake_responses"] = fake_responses
        result = _invoke_worker("check_input", payload)
        if not result.get("blocked") and fake_responses is None and _is_internal_error(result.get("raw_response"), prompt):
            raise GuardrailsUnavailableError("the input rail could not read the prompt (internal error); not treated as a pass")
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
    BlockedByGuardrailsError if blocked; returns None if allowed. A long
    response is screened in segments; an internal error raises
    GuardrailsUnavailableError.
    """
    base_url = ollama_base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    try:
        if fake_responses is None and _SEGMENTED and len(response_text) > _SEGMENT_CHARS:
            _screen_long(response_text, "output", base_url)
            return
        payload: dict[str, Any] = {"response_text": response_text, "ollama_base_url": base_url}
        if fake_responses is not None:
            payload["fake_responses"] = fake_responses
        result = _invoke_worker("check_output", payload)
        if not result.get("blocked") and fake_responses is None and _is_internal_error(result.get("raw_response"), response_text):
            raise GuardrailsUnavailableError("the output rail could not read the response (internal error); not treated as a pass")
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
