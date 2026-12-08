#!/usr/bin/env python3
"""
Health OSINT auto-curation (2026-08-22 — Captain's direct request: "I don't
want to" manually run the Sunday-night review).

health_signal_ingestion.py (this same directory) lands every auto-ingested
signal `suppressed=true, auto_ingest_reviewed=false` — conservative by
design, waiting on a human to publish or reject each one via
/health-osint-curation. In practice that Sunday 8-10pm review window never
actually happened: confirmed live 2026-08-22, 141 signals pending, 1
published, 3 rejected, since the feature launched.

HEALTH_OSINT_IMPLEMENTATION.md's own curation section already describes
this as a fast, mostly-obvious binary call: "~5-10min review time, most
are obvious signal or noise... approve the ~80% that are genuine signals."
That's the criteria this script applies via LLM judgment instead of a
human — reusing core/llm/provider_chain.py directly (the same shared
chain intelligence/captains_brief.py and core/platform/infra_narrative.py
already use for one-off narrative/judgment calls), not the brief-specific
LLMProvider orchestration in intelligence/brief/llm_provider.py, which is
built around a different (multi-stage Mistral agent) use case.

Three-way decision per signal, not two — this is the actual design point:
- PUBLISH  — clearly a genuine signal (matches the doc's "obvious signal")
- REJECT   — clearly noise/manufacturer-claim/outlier/duplicate/mangled
             parse (matches the doc's "obvious noise")
- ESCALATE — genuinely ambiguous. Do nothing — auto_ingest_reviewed stays
             false, so the signal simply remains in /health-osint-curation
             for a human, same as today. Never silently publish or reject
             something the model isn't confident about (Captain's explicit
             choice when this was scoped, over "default to reject" or
             "default to publish").

Usage:
    python3 tools/health-osint/health_signal_curation.py
    python3 tools/health-osint/health_signal_curation.py --dry-run
    python3 tools/health-osint/health_signal_curation.py --limit 20
    python3 tools/health-osint/health_signal_curation.py --limit 100 --time-budget 780
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT))
# tools/health-osint's own hyphenated dirname makes `from tools.health-osint.X
# import Y` a syntax error (see health_signal_ingestion.py's own note on this) —
# add this directory directly so sibling modules (priority_domains.py) import
# as plain top-level names instead.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import curation_guard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("health_signal_curation")

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:8b")
# Curation-specific model. 8 Dec 2026 health information incident: the former default (gpt-oss:20b-cloud) is an
# Ollama Cloud model that the local daemon forwards to ollama.com, so "local Ollama" sent the Principal's personal
# health information off the host. There is NO default now: an unset model abstains (every signal ESCALATEs to a
# human). Any configured model is used only after verify_local_model() positively establishes local execution.
CURATION_OLLAMA_MODEL = os.environ.get("HEALTH_CURATION_OLLAMA_MODEL", "").strip()
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
_OLLAMA_BLOBS = "/usr/share/ollama/.ollama/models/blobs/"
_MIN_LOCAL_WEIGHTS_BYTES = 50_000_000      # cloud stubs are a few hundred bytes; real local weights are far larger


class NotLocal(RuntimeError):
    """Local execution could not be positively established: the workload abstains."""


def verify_local_model(base_url: str, model: str) -> None:
    """Raise NotLocal unless inference for `model` at `base_url` is positively established as on this host.

    A loopback endpoint does not prove local inference (the daemon forwards cloud models), and a model name proves
    nothing, so all of these must hold: a loopback http endpoint; the daemon lists the exact model with no remote
    host/model and with real weight size; /api/show names a GGUF weights file under the daemon's local blob store;
    that file exists on this disk with that size. Anything unreadable or unexpected raises (fail closed)."""
    import urllib.parse
    import urllib.request

    if not model:
        raise NotLocal("no curation model configured (HEALTH_CURATION_OLLAMA_MODEL unset)")
    parsed = urllib.parse.urlparse(base_url or "")
    if parsed.scheme != "http" or (parsed.hostname or "") not in _LOCAL_HOSTS or parsed.path not in ("", "/"):
        raise NotLocal(f"Ollama endpoint is not a loopback http address: {base_url!r}")
    if re.search(r"(?i)cloud", model):
        raise NotLocal(f"model {model!r} is named as a cloud model")
    root = f"http://{parsed.netloc}"
    try:
        with urllib.request.urlopen(f"{root}/api/tags", timeout=10) as resp:  # nosec B310 - loopback only, checked above
            tags = json.loads(resp.read())
        req = urllib.request.Request(f"{root}/api/show", data=json.dumps({"model": model}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - loopback only, checked above
            show = json.loads(resp.read())
    except Exception as exc:
        raise NotLocal(f"model metadata unavailable ({type(exc).__name__})") from exc
    listed = [m for m in tags.get("models") or [] if m.get("name") == model or m.get("model") == model]
    if len(listed) != 1:
        raise NotLocal(f"model {model!r} is not listed exactly once by the daemon")
    entry = listed[0]
    if entry.get("remote_host") or entry.get("remote_model") or show.get("remote_host") or show.get("remote_model") \
            or show.get("error"):
        raise NotLocal(f"model {model!r} is executed remotely")
    size = int(entry.get("size") or 0)
    if size < _MIN_LOCAL_WEIGHTS_BYTES or (show.get("details") or {}).get("format") != "gguf":
        raise NotLocal(f"model {model!r} has no local GGUF weights")
    weights = re.findall(r"^FROM (\S+)$", str(show.get("modelfile") or ""), re.MULTILINE)
    if len(weights) != 1 or not weights[0].startswith(_OLLAMA_BLOBS):
        raise NotLocal(f"model {model!r} does not name a local weights file")
    try:
        on_disk = os.stat(weights[0]).st_size
    except OSError as exc:
        raise NotLocal(f"weights file for {model!r} is not readable on this host") from exc
    if on_disk < _MIN_LOCAL_WEIGHTS_BYTES or on_disk > size:
        raise NotLocal(f"weights file for {model!r} does not match the daemon's model size")
CURATION_OLLAMA_NUM_PREDICT = int(os.environ.get("HEALTH_CURATION_OLLAMA_NUM_PREDICT", "1500"))
# 8 Dec 2026: Model Router, Gemini and Mistral fallbacks removed (health information incident containment).

_SYSTEM_PROMPT = """You are curating auto-ingested health OSINT signals for Captain TJR aboard
USS Starship Endeavour, before they reach his main health dashboard.

Each signal was auto-fetched from a real source (FDA MedWatch, CDC, ClinicalTrials.gov,
bioRxiv, WHO, NIH) and parsed automatically — the parse can occasionally be mangled, and
some sources carry routine noise alongside genuine signals.

For each signal, decide exactly one of:
- PUBLISH  — a genuine, parseable health signal worth Captain TJR seeing
- REJECT   — noise: a manufacturer marketing claim, a statistical outlier with no real
             substance, an obvious duplicate, or a mangled/incoherent parse
- ESCALATE — genuinely ambiguous — you are not confident either way

Default to ESCALATE over guessing. A wrong PUBLISH or REJECT is worse than asking a human —
this is health data. Only choose PUBLISH or REJECT when the call is actually clear, matching
how a human reviewer described this exact task: "most are obvious signal or noise."

Each signal below is marked PRIORITY AREA or not — Captain TJR named 7 areas of personal
importance (Mental Health, ADHD, Autism, AUDHD, Chronic Pain, Supplement, Performance), and
the health_domain tags covering those areas are flagged as such. This changes the evidence
bar, not the honesty of your judgment — never invent substance a PRIORITY AREA signal doesn't
have:
- PRIORITY AREA: if it's a genuine, parseable signal, lean PUBLISH over ESCALATE on borderline
  calls — Captain TJR would rather see a moderately-clear priority-area signal than miss it.
- Not a priority area: lean the other way on borderline calls — ESCALATE or REJECT rather than
  PUBLISH — this is general biomedical/outbreak noise he asked to see less of by default.
A signal that is clearly noise (manufacturer claim, mangled parse, obvious duplicate) is still
REJECT regardless of priority — the priority flag only moves genuinely borderline calls.

In addition to the decision, also assess (these never change the PUBLISH/REJECT/ESCALATE
decision above — they are separate, additive metadata for the human curator and the
workbench, not a second gate):
- mission_relevance: "RELEVANT" (fits an explicitly monitored domain), "LOW_CONFIDENCE"
  (might be relevant but you're not sure), or "NOT_RELEVANT" (credible medicine, but not
  something TJR HQ's health intelligence mission tracks).
- evidence_contribution: one of CONFIRMS (strengthens an existing position), CHALLENGES
  (contradicts/weakens one), EXTENDS (a genuinely new dimension/finding), REPLICATION
  (meaningfully strengthens confidence via replication), SAFETY (material adverse-event/
  safety information), BACKGROUND (relevant but doesn't change the current picture), or
  UNRESOLVED (relevant but evidence quality/conflict is insufficient to say more). You do
  not have TJR's full existing evidence base to compare against — give your best single-signal
  judgment; BACKGROUND or UNRESOLVED are honest answers when you can't tell more from this
  signal alone.
- population_fit: one short sentence on whether the study population matches TJR HQ's
  monitored populations (autistic/ADHD/AuDHD/neurodivergent working-age adults, chronic pain
  patients, burnout/occupational populations) — or "not applicable" if this isn't a population
  study (e.g. a regulatory alert).
- safety_relevance: true only if this signal carries a plausible adverse-event/safety
  implication for an actively-monitored intervention or exposure — per mission policy this can
  be true even for a signal that is REJECT or not a priority area; a real safety signal must
  never be hidden by ordinary topic filtering. Default false.

Respond with ONLY a JSON object:
{"decision": "PUBLISH"|"REJECT"|"ESCALATE", "reason": "<one short sentence>",
 "mission_relevance": "RELEVANT"|"LOW_CONFIDENCE"|"NOT_RELEVANT",
 "evidence_contribution": "CONFIRMS"|"CHALLENGES"|"EXTENDS"|"REPLICATION"|"SAFETY"|"BACKGROUND"|"UNRESOLVED",
 "population_fit": "<one short sentence>",
 "safety_relevance": true|false}
"""

# Worst case for one _classify() is every provider timing out in turn:
# model-router 20s + gemini 30s + mistral 30s + ollama 60s = 140s. Anything
# past that means a call is hung beyond its own socket timeout — stop the
# run rather than let one signal eat the scheduler's whole 900s window
# (2026-09-19 and 2026-09-26 both timed out with zero signals applied).
_CLASSIFY_DEADLINE_S = 150


class ClassifyHung(RuntimeError):
    pass


# Curation scope (Captain 2026-11-01). The auto-ingest backlog was ~3600
# signals, two thirds ClinicalTrials.gov registry entries (mostly protocols
# with no results). Default scope "now" curates only the Captain's priority
# areas and defers the rest — deferred signals are NOT touched (stay pending,
# no DB writes), they are just not selected. "all" restores the old
# behaviour. Supplement (contextual tier) and the low-priority general
# biomedical/epi/vaccine/treatment domains are deferred.
NOW_DOMAIN_PREFIXES = ("mental_health", "performance", "neuro", "chronic_pain", "factor")
DEFERRED_SOURCE_NAMES = ("ClinicalTrials.gov",)

_VALID_MISSION_RELEVANCE = {"RELEVANT", "LOW_CONFIDENCE", "NOT_RELEVANT"}
_VALID_EVIDENCE_CONTRIBUTION = {
    "CONFIRMS", "CHALLENGES", "EXTENDS", "REPLICATION", "SAFETY", "BACKGROUND", "UNRESOLVED",
}


def _client():
    from supabase import create_client
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY not set in environment")
    return create_client(SUPABASE_URL, SUPABASE_KEY)


def _fallback_classification(reason: str) -> dict[str, Any]:
    return {
        "decision": "ESCALATE", "reason": reason,
        "mission_relevance": None, "evidence_contribution": None,
        "population_fit": None, "safety_relevance": False,
    }


def _parse_classification(raw: str, name: str) -> dict[str, Any] | None:
    """Parses one provider's raw text response into the classification
    shape, or returns None (caller falls through to the next provider) if
    the response is empty/unparseable/an unrecognised decision. Shared by
    the Model Router path and the direct-provider-chain fallback so the two
    can't drift on validation rules."""
    if not raw:
        return None
    if curation_guard.guard_enabled():
        # HEALTH_CURATION_GUARD_V1: strict schema validation. A malformed or
        # object-less response falls through to the next provider (raises);
        # any other schema violation escalates instead of guessing.
        try:
            return curation_guard.validate_model_output(raw)
        except curation_guard.SchemaError as exc:
            code = str(exc)
            log.warning("[curation] %s output failed schema validation (%s) — escalating", name, code)
            if code in ("malformed_json", "no_object"):
                raise
            return _fallback_classification(f"model output failed schema validation ({code}) via {name}")
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    data = json.loads(match.group() if match else raw)
    decision = str(data.get("decision", "")).upper().strip()
    reason = str(data.get("reason", "")).strip()
    if decision not in ("PUBLISH", "REJECT", "ESCALATE"):
        log.warning("[curation] %s returned unrecognised decision %r — escalating", name, decision)
        return _fallback_classification(f"unrecognised model output via {name}")

    mission_relevance = str(data.get("mission_relevance", "")).upper().strip()
    if mission_relevance not in _VALID_MISSION_RELEVANCE:
        mission_relevance = None

    evidence_contribution = str(data.get("evidence_contribution", "")).upper().strip()
    if evidence_contribution not in _VALID_EVIDENCE_CONTRIBUTION:
        evidence_contribution = None

    return {
        "decision": decision,
        "reason": reason or f"(no reason given, via {name})",
        "mission_relevance": mission_relevance,
        "evidence_contribution": evidence_contribution,
        "population_fit": (str(data.get("population_fit", "")).strip() or None),
        "safety_relevance": bool(data.get("safety_relevance", False)),
    }



def _classify(signal: dict[str, Any]) -> dict[str, Any]:
    """Runs one signal through a positively verified LOCAL model only (no remote provider or fallback).
    Returns a dict with decision/reason plus the additive mission_relevance/
    evidence_contribution/population_fit/safety_relevance fields (mission
    Phase 4/7 — see module docstring). Never raises — any provider failure
    or unparseable response degrades to ESCALATE with the additive fields
    left None/False, the same safe default as low confidence, not a crash
    and not a silent guess."""
    from priority_domains import is_priority_domain

    from core.llm.provider_chain import call_ollama

    priority_tag = "PRIORITY AREA" if is_priority_domain(signal.get("health_domain")) else "not a priority area"

    if curation_guard.guard_enabled():
        # HEALTH_CURATION_GUARD_V1: untrusted fields are stripped of hidden/
        # control characters and markup and length-capped before prompting.
        _clean = curation_guard.sanitise_text
        signal = {
            **signal,
            "title": _clean(signal.get("title"), 500),
            "description": _clean(signal.get("description"), 4000),
            "contributing_factor_type": _clean(signal.get("contributing_factor_type"), 200),
            "population_description": _clean(signal.get("population_description"), 1000),
            "study_design": _clean(signal.get("study_design"), 200),
            "adverse_event_text": _clean(signal.get("adverse_event_text"), 2000),
            "canonical_url": _clean(signal.get("canonical_url"), 500),
        }

    prompt = (
        f"Title: {signal.get('title')}\n"
        f"Description: {signal.get('description') or '(none)'}\n"
        f"Signal type: {signal.get('signal_type')}\n"
        f"Health domain: {signal.get('health_domain')} ({priority_tag})\n"
        f"Contributing factor type: {signal.get('contributing_factor_type') or '(none)'}\n"
        f"Population description: {signal.get('population_description') or '(none)'}\n"
        f"Study design: {signal.get('study_design') or '(none)'}\n"
        f"FDA flagged: {signal.get('fda_flagged') or False}\n"
        f"Adverse event text: {signal.get('adverse_event_text') or '(none)'}\n"
        f"Source: {signal.get('source_name')}\n"
        f"URL: {signal.get('canonical_url') or '(none)'}\n"
    )

    # Local-only (8 Dec 2026 incident containment): no Model Router, Gemini, Mistral or any other fallback. The model
    # is re-verified as local immediately before every call; if that fails the signal ESCALATEs to a human.
    def _local():
        verify_local_model(OLLAMA_BASE_URL, CURATION_OLLAMA_MODEL)
        return call_ollama(_SYSTEM_PROMPT, prompt, base_url=OLLAMA_BASE_URL, model=CURATION_OLLAMA_MODEL,
                           temperature=0.1, num_predict=CURATION_OLLAMA_NUM_PREDICT, timeout=90, local_only=True).text
    providers = [("ollama-local-verified", _local)]

    for name, fn in providers:
        try:
            raw = fn()
            result = _parse_classification(raw, name)
            if result is not None:
                return result
        except Exception as exc:  # noqa: BLE001 - per-provider attempt inside a fallback chain — one provider failing must not abort the chain; already logged
            log.warning("[curation] provider %s failed for signal %s: %s", name, signal.get("signal_id"), exc)
            continue

    return _fallback_classification("all LLM providers unavailable")


def _classify_with_deadline(signal: dict[str, Any], deadline_s: float) -> dict[str, Any]:
    """_classify() in a daemon thread so a hung provider call can't block
    past deadline_s. A daemon thread left running doesn't keep the process
    alive at exit, so raising here lets main() finish and report."""
    box: dict[str, Any] = {}
    t = threading.Thread(target=lambda: box.setdefault("r", _classify(signal)), daemon=True)
    t.start()
    t.join(deadline_s)
    if "r" not in box:
        raise ClassifyHung(f"classification of signal {signal.get('signal_id')} exceeded {deadline_s:.0f}s")
    return box["r"]


class HealthSignalCurator:
    def __init__(self, dry_run: bool = False, limit: int | None = None, time_budget: float | None = None, scope: str = "now"):
        if scope not in ("now", "all"):
            raise ValueError(f"scope must be 'now' or 'all', got {scope!r}")
        self.scope = scope
        self.dry_run = dry_run
        self.limit = limit
        self.time_budget = time_budget
        self.supabase = None if dry_run else _client()

    @staticmethod
    def _dedup_key(signal: dict[str, Any]) -> str:
        """2026-08-22 — the first live backlog run published 3 near-identical
        WHO outbreak bulletins independently ("Ebola disease caused by
        Bundibugyo virus, Democratic Republic of the Congo & Ug...", each
        with a slightly different trailing location list) because the
        classifier judges one signal at a time with no memory across the
        batch — exact-duplicate detection already happens upstream at
        ingestion (dedup_hash on source_id + canonical URL), this catches
        the case that slips past that: the same underlying bulletin
        mirrored/re-published under a different URL. Same source + same
        normalized title prefix = same real-world signal; deciding it once
        and applying that decision to every signal in the group is cheaper
        and more consistent than asking the LLM the same question 3 times
        and risking 3 different answers."""
        title = (signal.get("title") or "").lower()
        normalized = re.sub(r"[^a-z0-9 ]", "", title)
        normalized = re.sub(r"\s+", " ", normalized).strip()
        return f"{signal.get('source_id')}::{normalized[:60]}"

    def _pending(self) -> list[dict[str, Any]]:
        query = (
            self.supabase.table("health_signals")
            .select(
                "signal_id, title, description, signal_type, health_domain, "
                "contributing_factor_type, source_id, canonical_url, "
                "population_description, study_design, fda_flagged, adverse_event_text, "
                + ("severity, " if curation_guard.guard_enabled() else "")
                + "health_source_registry(source_name)"
            )
            .eq("auto_ingested", True)
            .eq("auto_ingest_reviewed", False)
            # Skip signals the model already ESCALATEd (mission_relevance is
            # written on every real model answer). They're waiting on a
            # human at /health-osint-curation; re-asking every week only
            # re-escalates them, and with oldest-first ordering they'd
            # gradually fill every --limit slot and starve new arrivals.
            # The "all LLM providers unavailable" fallback leaves
            # mission_relevance NULL, so those still get retried.
            .is_("mission_relevance", "null")
            # Oldest-first — --limit's own help text ("the rest next run")
            # only holds if older pending rows aren't perpetually pushed
            # behind newer arrivals.
            .order("collected_at", desc=False)
        )
        if self.scope == "now":
            clauses = []
            for prefix in NOW_DOMAIN_PREFIXES:
                clauses += [f"health_domain.eq.{prefix}", f"health_domain.like.{prefix}_*"]
            clauses.append("fda_flagged.eq.true")  # safety signals are always in scope
            query = query.or_(",".join(clauses))
            deferred = (
                self.supabase.table("health_source_registry").select("source_id")
                .in_("source_name", list(DEFERRED_SOURCE_NAMES)).execute().data or []
            )
            if deferred:
                query = query.not_.in_("source_id", [d["source_id"] for d in deferred])
        if self.limit:
            query = query.limit(self.limit)
        rows = query.execute().data or []
        for r in rows:
            r["source_name"] = (r.get("health_source_registry") or {}).get("source_name")
        return rows

    def _apply(self, signal_id: str, classification: dict[str, Any], signal: dict[str, Any] | None = None) -> None:
        if curation_guard.guard_enabled():
            # HEALTH_CURATION_GUARD_V1: last gate before any write. Idempotent
            # with the per-signal guard in run(); with no source context a
            # REJECT fails closed to ESCALATE.
            classification, _codes = curation_guard.apply_guard(signal, classification)
        decision = classification["decision"]
        # Additive metadata (mission Phase 4/7) is written regardless of
        # decision, including ESCALATE — a human curator benefits from
        # seeing the model's relevance/evidence-contribution read even on
        # signals it wasn't confident enough to publish/reject outright.
        from intelligence.classification.disposition import health_disposition
        disposition, disposition_reason = health_disposition(
            {"suppressed": decision == "REJECT", "auto_ingested": True, "auto_ingest_reviewed": decision != "ESCALATE",
             "safety_relevance": classification.get("safety_relevance", False)},
            curator_decision=decision,
        )
        fields = {
            "mission_relevance": classification.get("mission_relevance"),
            "relevance_reason": classification.get("reason"),
            "evidence_contribution": classification.get("evidence_contribution"),
            "population_fit": classification.get("population_fit"),
            "safety_relevance": classification.get("safety_relevance", False),
            "disposition": disposition,
            "disposition_reason": disposition_reason,
        }

        if decision == "PUBLISH":
            fields.update({"suppressed": False, "auto_ingest_reviewed": True})
        elif decision == "REJECT":
            fields.update({"suppressed": True, "auto_ingest_reviewed": True})
        # ESCALATE: suppressed/auto_ingest_reviewed stay untouched — the
        # signal stays exactly as ingestion left it, still visible in
        # /health-osint-curation for a human. The additive fields above
        # still get written so the human sees the model's read.

        self.supabase.table("health_signals").update(fields).eq("signal_id", signal_id).execute()

    def run(self) -> dict[str, Any]:
        if self.dry_run:
            log.info("[dry-run] would query health_signals for the pending auto-ingest queue")
            return {"total": 0, "fetched": 0, "stopped_reason": None, "published": 0, "rejected": 0, "escalated": 0, "details": []}

        pending = self._pending()
        log.info("Curating %d pending signal(s)", len(pending))

        groups: dict[str, list[dict[str, Any]]] = {}
        for signal in pending:
            groups.setdefault(self._dedup_key(signal), []).append(signal)
        if len(groups) < len(pending):
            log.info("Deduped %d signal(s) into %d group(s) before classifying", len(pending), len(groups))

        counts = {"PUBLISH": 0, "REJECT": 0, "ESCALATE": 0}
        details = []
        started = time.monotonic()
        stopped_reason = None
        hung_in_a_row = 0
        skipped_hung = 0
        for gi, group in enumerate(groups.values()):
            elapsed = time.monotonic() - started
            if self.time_budget is not None and elapsed + _CLASSIFY_DEADLINE_S > self.time_budget:
                stopped_reason = (
                    f"time budget {self.time_budget:.0f}s reached after {gi}/{len(groups)} group(s) "
                    f"({elapsed:.0f}s elapsed) — rest stay pending for next run"
                )
                log.warning(stopped_reason)
                break
            representative = group[0]
            t0 = time.monotonic()
            try:
                classification = _classify_with_deadline(representative, _CLASSIFY_DEADLINE_S)
            except ClassifyHung as exc:
                # One hung signal must not block the queue (it is oldest-first,
                # so it would be picked first every run). Skip it — it stays
                # pending and untouched — and carry on. Two in a row means the
                # provider chain itself is down: stop the run (exit 2).
                hung_in_a_row += 1
                skipped_hung += 1
                log.error("Skipping hung signal: %s", exc)
                if hung_in_a_row >= 2:
                    raise
                continue
            hung_in_a_row = 0
            classify_s = time.monotonic() - t0
            decision = classification["decision"]
            reason = classification["reason"]
            if len(group) > 1:
                classification = {**classification, "reason": f"{reason} (applied to {len(group)} near-duplicate signals from the same source)"}
                reason = classification["reason"]

            for signal in group:
                if curation_guard.guard_enabled():
                    # Per member, not per group: near-duplicate grouping is by
                    # title only, so source fields differ within a group.
                    member_cls, guard_codes = curation_guard.apply_guard(signal, classification)
                    member_decision, member_reason = member_cls["decision"], member_cls["reason"]
                    if guard_codes:
                        log.warning("[curation] integrity guard escalated signal %s [%s]", signal["signal_id"], ",".join(guard_codes))
                    counts[member_decision] += 1
                    self._apply(signal["signal_id"], member_cls, signal=signal)
                    details.append({
                        "signal_id": signal["signal_id"],
                        "title": signal.get("title"),
                        "decision": member_decision,
                        "reason": member_reason,
                        "mission_relevance": member_cls.get("mission_relevance"),
                        "evidence_contribution": member_cls.get("evidence_contribution"),
                    })
                    continue
                counts[decision] += 1
                self._apply(signal["signal_id"], classification)
                details.append({
                    "signal_id": signal["signal_id"],
                    "title": signal.get("title"),
                    "decision": decision,
                    "reason": reason,
                    "mission_relevance": classification.get("mission_relevance"),
                    "evidence_contribution": classification.get("evidence_contribution"),
                })

            dup_note = f" (dup x{len(group)})" if len(group) > 1 else ""
            log.info("[%s]%s (%.1fs) %s — %s", decision, dup_note, classify_s, (representative.get("title") or "")[:80], reason)

        if skipped_hung and not stopped_reason:
            stopped_reason = f"{skipped_hung} hung signal(s) skipped, left pending"
        return {
            "total": len(details),
            "fetched": len(pending),
            "stopped_reason": stopped_reason,
            "published": counts["PUBLISH"],
            "rejected": counts["REJECT"],
            "escalated": counts["ESCALATE"],
            "details": details,
        }


# Principal-level suspension (8 Dec 2026 health incident). While this file exists, curation does nothing: no database
# read, no model. Fixed path, no environment override. Removing it is a Principal decision; deploying this script is not.
SUSPENSION_SENTINEL = "/etc/tjrhq/suspensions/health-signal-curation"


def _suspended() -> bool:
    try:
        return os.path.lexists(SUSPENSION_SENTINEL)
    except Exception:  # noqa: BLE001 - cannot establish the suspension state: treat as suspended
        return True


def main() -> None:
    if _suspended():
        print("Suspended: health signal curation is suspended by Principal direction; nothing read or classified")
        return
    parser = argparse.ArgumentParser(description="Health OSINT auto-curation — LLM-judged publish/reject/escalate")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=None, help="Only process this many pending signals (oldest-first review still applies to the rest next run)")
    parser.add_argument("--time-budget", type=float, default=None, help="Stop starting new classifications once this many seconds have elapsed; exits 0 with partial counts")
    parser.add_argument("--scope", choices=("now", "all"), default="now", help="now = priority domains only, ClinicalTrials.gov deferred (default); all = whole pending queue")
    args = parser.parse_args()

    curator = HealthSignalCurator(dry_run=args.dry_run, limit=args.limit, time_budget=args.time_budget, scope=args.scope)
    try:
        result = curator.run()
    except ClassifyHung as exc:
        log.error("Stopping: %s — LLM provider chain is hung; signals already applied this run are kept", exc)
        sys.exit(2)
    summary = (
        f"Done: {result['total']} of {result['fetched']} curated — {result['published']} published, "
        f"{result['rejected']} rejected, {result['escalated']} escalated to human review"
        + (f" ({result['stopped_reason']})" if result["stopped_reason"] else "")
    )
    log.info(summary)
    # stdout too: the scheduler stores stdout[-500:] as the heartbeat detail.
    print(summary)


if __name__ == "__main__":
    main()
