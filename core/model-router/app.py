#!/usr/bin/env python3
"""
Starship Endeavour Model Router — on-call Ollama crew dispatcher.

Routes requests to local Ollama models with explicit keep_alive values.
No model stays loaded all day — each task type specifies its own keep_alive.

Endpoints:
    POST /api/model/classify-capture    qwen3:8b
    POST /api/model/summarise-note      qwen3:8b
    POST /api/model/classify-document   qwen3:8b   (MSN-0205C)
    POST /api/model/summarise-document  qwen3:8b   (MSN-0205C)
    POST /api/model/intelligence-brief  gemini-flash-latest  (cloud, GEMINI_API_KEY — moved 2026-08-23, local mistral-small3.2:24b too slow on this CPU-only box)
    POST /api/model/embed               nomic-embed    keep_alive 1m
    POST /api/model/escalate            glm-5.3:cloud -> glm-5.2:cloud -> qwen3:8b (FND-001; cloud stubs removed 8 Dec 2026)
    POST /api/model/billing-report       gemini-flash-latest  (cloud, GEMINI_BILLING_API_KEY)
    POST /api/model/self-improvement-analyse   gemini-flash-latest  (cloud, GEMINI_API_KEY)
    POST /api/model/self-improvement-critique  gemini-flash-latest  (cloud, GEMINI_API_KEY)
    POST /api/model/self-improvement-mission   gemini-flash-latest  (cloud, GEMINI_API_KEY)
    POST /api/model/hq-evolution-investigate   gemini-flash-latest  (cloud, GEMINI_API_KEY)
    POST /api/model/hq-evolution-evaluate-outcome  gemini-flash-latest  (cloud, GEMINI_API_KEY)
    POST /api/model/hq-evolution-external-fit  gemini-flash-latest  (cloud, GEMINI_API_KEY)
    POST /api/model/health-signal-curation     gemini-flash-latest  (cloud, GEMINI_API_KEY)
    POST /api/model/adhd-decompose      gemini (TASK_POLICY)   (Ready Room workbench)
    GET  /api/model/status              Ollama status + loaded models
    GET  /api/model/recent-calls        Last N calls from log

Port: MODEL_ROUTER_PORT (default 8891)
Ollama: OLLAMA_BASE_URL (default http://localhost:11434)
Gemini: GEMINI_API_KEY (self-improvement routes) and GEMINI_BILLING_API_KEY
(billing-report only, kept separate so its usage/cost stays isolated).

No external dependencies — stdlib only.
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [model-router] %(levelname)s %(message)s",
)
log = logging.getLogger("model-router")

# LLM application security baseline (USS-TJR-MSN-0366 Stream 5): every
# cloud-API dispatch in this file (the Gemini branch in _run_task) goes
# through core.security.llm_guardrails first — Presidio PII/PHI redaction
# (OWASP LLM02) and a NeMo Guardrails input rail (OWASP LLM01 prompt
# injection) before the prompt leaves this process, plus an output rail on
# the response. That module is stdlib-only, same constraint as this file
# ("No external dependencies — stdlib only." above) — the actual Presidio/
# NeMo Guardrails packages live in an isolated venv
# (platform-runtime/.venv-llmsec) and are invoked via subprocess, never
# imported in-process here. This import is therefore NOT optional/best-
# effort like the OTel tracing import below: an unavailable guardrails venv
# fails the cloud dispatch closed (see llm_guardrails.py's _FAIL_OPEN) rather
# than silently sending an unredacted, unchecked prompt to Google/Mistral.
# See docs/decisions/ADR-llm-application-security-baseline.md for the full
# picture. glm-*:cloud (Ollama Cloud) is covered too since USS-TJR-MSN-0412
# Stream 5: _run_task guards any model whose tag ends in ":cloud".
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from core.llm import paid_policy as _paid
from core.security import personal_data_policy as _data_policy
from core.security import public_agent_route as _agent_route
from core.security import public_digest_route as _digest_route
from core.security import public_judgement_route as _judgement_route

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ollama_cloud as _ollama_cloud  # router-only Ollama Cloud narrative client (7 Dec 2026 directive)

from core.security.llm_guardrails import (
    check_input_rail,
    check_output_rail,
    redact_pii,
    secure_outbound_prompt,
)

# Optional OTel tracing — stdlib-only fallback when platform-runtime venv is
# not available (model-router runs under system Python with no external deps).
try:
    # append, not insert(0): don't shadow model-router's own site-packages
    # for any package name platform-runtime's venv also happens to have
    # (see core/llm/provider_chain.py for the tg-revs crash-loop this
    # caused elsewhere, 2026-09-15). This path is a fallback for names
    # absent locally (opentelemetry, platform_runtime.lib), not a priority
    # override.
    sys.path.append('/opt/starship-endeavour/platform-runtime/.venv/lib/python3.12/site-packages')
    from opentelemetry import trace as _otel_trace

    from platform_runtime.lib.telemetry import configure_tracing as _configure_tracing
    _configure_tracing("model-router")
    _ROUTER_TRACING_AVAILABLE = True
except Exception:  # noqa: BLE001 - availability/optional-dependency guard; only ImportError-vs-not matters, sentinel value signals unavailability to callers
    _ROUTER_TRACING_AVAILABLE = False


def _emit_router_span(task_type: str, model: str, duration_ms: int, success: bool) -> None:
    """
    Fire a completed OTel span recording one model-router dispatch outcome.

    Called immediately after _log_call() in _run_task() so every routed
    request appears in the trace backend alongside the structured log entry.
    No-ops silently when tracing is unavailable.

    Args:
        task_type:   Router task key (e.g. "classify-capture")
        model:       Model name that served the request
        duration_ms: Wall-clock duration of the full dispatch
        success:     Whether the dispatch returned a non-error result
    """
    if not _ROUTER_TRACING_AVAILABLE:
        return
    try:
        tracer = _otel_trace.get_tracer("model_router")
        with tracer.start_as_current_span(
            f"router.{task_type}",
            attributes={
                "router.task_type": task_type,
                "router.model": model,
                "router.duration_ms": duration_ms,
                "router.success": success,
            },
        ):
            pass  # span closes immediately; timing is recorded in attributes
    except Exception:  # noqa: BLE001,S110 - tracing is best-effort observability; must never break the router it's instrumenting
        pass

_PORT = int(os.environ.get("MODEL_ROUTER_PORT", "8891"))
_HOST = os.environ.get("MODEL_ROUTER_HOST", "127.0.0.1")
_OLLAMA_BASE = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
_LOG_FILE = Path(__file__).parent / "call_log.jsonl"
_LOG_LIMIT = int(os.environ.get("MODEL_ROUTER_LOG_LIMIT", "200"))
_AUTH_TOKEN = os.environ.get("MODEL_ROUTER_AUTH_TOKEN", "").strip()
_CORS_ORIGIN = os.environ.get("MODEL_ROUTER_CORS_ORIGIN", "").strip()
_MAX_BODY_BYTES = int(os.environ.get("MODEL_ROUTER_MAX_BODY_BYTES", "65536"))
if _HOST not in {"127.0.0.1", "localhost", "::1"} and not _AUTH_TOKEN:
    raise RuntimeError("MODEL_ROUTER_AUTH_TOKEN is required when MODEL_ROUTER_HOST is not loopback")

# ── Model catalogue ──────────────────────────────────────────────────────────

# 8 Dec 2026 (Principal: minimum viable AI estate): two core local models. qwen3:8b for every router task here;
# qwen2.5:1.5b-instruct only for the validated guardrail rails (core/security/guardrails/config/config.yml), not
# for general classification (Principal, 8 Dec: parser compatibility alone is not validation). gemma3:4b,
# gemma4:12b and the removed models are no longer named here.
MODEL_MID   = "qwen3:8b"           # general local generation / summariser
MODEL_LARGE = "mistral-small3.2:24b" # RETIRED 8 Dec 2026 (model removed): no task uses it; kept so the FND-001 guard stays meaningful. HEAVY / DELIBERATE local capability for scheduled,
                                       # cost-budgeted task types (e.g. intelligence-signals) that
                                       # explicitly accept its multi-minute CPU-only latency. MUST NOT
                                       # be used as an automatic cloud-unavailability fallback (FND-001,
                                       # 2026-09-12) — see MODEL_ESCALATION_SAFE_LOCAL.
MODEL_EMBED = "nomic-embed-text:latest"  # embeddings — matches Ollama's own canonical tag
                                          # (self-improvement audit FND-002, 2026-08-29:
                                          # bare "nomic-embed-text" never actually broke
                                          # embed calls — Ollama resolves it via its own
                                          # implicit :latest default — but it string-
                                          # mismatched the exact name in `ollama list`,
                                          # so the model-catalogue-drift check flagged
                                          # it every cycle. Cosmetic fix, verified via
                                          # call_log.jsonl: embed calls were 0-failure
                                          # before this change too.
MODEL_CLOUD = "glm-5.3:cloud"         # preferred cloud escalation target (no keep_alive)
                                       # FND-001 root cause (2026-09-08 - 2026-09-12): bumped from
                                       # glm-5.2:cloud on GLM 5.3's release, but `ollama pull
                                       # glm-5.3:cloud` was never actually run on this host — the tag
                                       # was configured here without ever being registered, so
                                       # _available_model_names() correctly reported it absent on
                                       # EVERY call and correctly fell through to its only fallback,
                                       # MODEL_LARGE — a 24B CPU-only model this host cannot serve
                                       # within any real timeout (see MODEL_ESCALATION_SAFE_LOCAL
                                       # below). Confirmed live via call_log.jsonl (repeated 300s
                                       # "escalate" timeouts) and independently confirmed the tag
                                       # itself is genuine and fast once pulled (`ollama pull
                                       # glm-5.3:cloud` succeeds; a real generate call completed in
                                       # ~1.8s). This was a registration/naming-drift defect, not a
                                       # liveness gap in the model itself — see _resolve_cloud_escalation()
                                       # for the fix (a real degrade chain instead of one all-or-nothing
                                       # local fallback).
MODEL_CLOUD_ALT = "glm-5.2:cloud"     # approved alternate cloud target for escalate/fallback-complex,
                                       # used only when MODEL_CLOUD isn't registered on this host.
                                       # Confirmed live 2026-09-12 (PR #113's real Dual Commander run).
MODEL_ESCALATION_SAFE_LOCAL = MODEL_MID  # (8 Dec 2026: qwen3:8b) the ONLY local model an automatic cloud-degrade path may
                                       # select. Deliberately MODEL_MID, not MODEL_LARGE: this host has
                                       # no GPU, 8 CPU cores, and Ollama runs with -np 1 (no parallel
                                       # request slots), so MODEL_LARGE (mistral-small3.2:24b) routinely
                                       # takes minutes under real load — safe for a deliberate, scheduled
                                       # task that budgets for it (e.g. intelligence-signals), never safe
                                       # as something an availability check reaches for automatically.
MODEL_CODE  = MODEL_MID              # engineering review (qwen2.5-coder:7b removed 8 Dec 2026)
MODEL_GEMINI = "gemini-flash-latest"  # billing reports (Gemini API, not Ollama)

_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"

# keep_alive values per task type
TASK_POLICY: dict[str, dict[str, Any]] = {
    "classify-capture":      {"model": MODEL_MID,     "keep_alive": "5m",  "timeout": 300},
    "summarise-note":        {"model": MODEL_MID,   "keep_alive": "5m",  "timeout": 300},
    # MSN-0205C: document processing pipeline. Deliberately separate task
    # types from classify-capture/summarise-note (not aliases) — capture
    # classification has its own escalation-trigger logic keyed to
    # task_type == "classify-capture" that document prompts should not
    # inherit, and separate task types keep the call log distinguishable.
    # keep_alive raised to 15m (from 5m) and num_predict capped: on this
    # CPU-only box a batch run marches many docs through the same stage in a
    # row (see worker.py process_batch's stage-batched ordering), so the
    # model needs to survive longer gaps than a single interactive call, and
    # the JSON outputs here are short — no need to let decode run unbounded.
    "classify-document":     {"model": MODEL_MID,     "keep_alive": "15m", "timeout": 300, "num_predict": 220},
    # num_predict 400 was too tight — some summaries run past it and get cut
    # off mid-sentence before closing their JSON, so the response fails to
    # parse (observed on Coco_babyVet.pdf). Bumped to 700 to give the model
    # room to actually finish the JSON object; watch for the same truncation
    # symptom if a doc still overruns this.
    "summarise-document":    {"model": MODEL_MID,   "keep_alive": "15m", "timeout": 300, "num_predict": 700},
    # xo-response: RETIRED 8 Dec 2026 (local chat never met its 20 s client timeout on this CPU-only host).
    # 2026-08-23: moved from local MODEL_LARGE (mistral-small3.2:24b) to
    # Gemini — same reasoning as captain-insight-synthesis/
    # captain-reasoning-synthesis below, which were fixed for this exact
    # problem on 2026-08-22 but this sibling task (identical tier: "large
    # model", CPU-only local Ollama, quality-sensitive not latency-
    # sensitive) was missed in that pass. Confirmed live 2026-08-23: a real
    # call took 238870ms — squarely in the 168-238s range that already
    # triggered the other two tasks' migration, and every caller
    # (intelligence/brief/llm_provider.py's _model_router(), used by both
    # captains_brief.py's daily digest and brief_generator.py's ORI brief)
    # only waits 60s before giving up, so this task had NEVER once
    # successfully served a caller in production — every real request fell
    # through to the caller's own cloud fallback chain instead. See
    # `esc_policy` in _run_task() below for classify-capture's escalation
    # path, deliberately decoupled from this entry rather than reused now
    # that the two have different provider shapes.
    "intelligence-brief":    {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 120, "thinking_level": "low"},
    "intelligence-signals":  {"model": MODEL_MID, "keep_alive": "10m", "timeout": 300},
    # Public-source judgements only. Deliberately NOT in TASK_ROUTES: it never takes a bare prompt (own handler, own boundary).
    "intelligence-judgement": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 120, "thinking_level": "low",
                               "public_source_boundary": True, "data_class": _paid.PUBLIC, "store": False},   # not kept in the provider's project logs
    # Autonomous intelligence agent (principal-approved 1 Dec 2026). NOT in TASK_ROUTES: own handler, router reads the evidence itself;
    # unattended by design, payload audit kept instead of a hold. See core/security/public_agent_route.py.
    "pdb-agent": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": _agent_route.KEY_ENV, "timeout": 400, "thinking_level": "medium",
                  "public_source_boundary": True, "unattended_audit": True, "store": False,
                  # free_ok stays False: the assembled prompt carries the principal's preferences and requirements, so it is not public-only
                  # (publicly sourced evidence does not make the whole prompt suitable for free-tier processing). Captain approval first.
                  "free_ok": False, "free_api_key_env": "PDB_AGENT_GEMINI_FREE_API_KEY"},
    # Emergency alert daily digest, public alert data only. NOT in TASK_ROUTES: own handler builds the prompt (public_digest_route).
    # Own key variable: giving this route a key gives no other Gemini route one.
    "emergency-alert-digest": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": _digest_route.KEY_ENV, "timeout": 120, "thinking_level": "low",
                               "preserve_entities": _digest_route.PRESERVE, "data_class": _paid.PUBLIC, "store": False,
                               # public alert data only: eligible for a free-tier key once one is configured (none is today, so this is inert)
                               "free_ok": True, "free_api_key_env": "EMERGENCY_ALERTS_GEMINI_FREE_API_KEY"},
    # MSN-0329 Phase 2: Captain Intelligence's Understanding/Insight Engine.
    # Same tier as intelligence-brief: infrequent, quality-sensitive, not
    # latency-sensitive. Per the Captain's resolved hybrid design, this
    # call synthesizes cross-domain meaning ONLY over items the
    # deterministic Attention/Priority gate already surfaced — it never
    # decides surfacing itself. num_predict added MSN-0329 Phase 3 (real
    # production call, 2026-07-07): the unbounded default let a real
    # mistral-small3.2:24b response run past its own JSON object before
    # finishing, producing an unparseable truncated response — same
    # failure mode this file's own summarise-document entry already
    # documents for a different task_type.
    # 2026-08-22: moved from local MODEL_LARGE (mistral-small3.2:24b) to
    # Gemini — same reasoning as self-improvement-* below. Real observed
    # latency on this CPU-only box was 168-238s per call, occasionally
    # exceeding even the 300s timeout outright ("unexpected=timed out" in
    # this service's own log, every ~4h, matching the scheduled job that
    # calls this task type). When that happened the caller gave up and
    # closed its connection before this service finished, so the eventual
    # response write hit a dead socket -- BrokenPipeError, every time,
    # confirmed live via journalctl. Also kept a 15GB model resident in
    # RAM (of 23GB total) for the run's duration, on the very first LLM
    # tier every pipeline on this platform tries before anything else.
    # Uses the shared GEMINI_API_KEY (not the billing-report key -- these
    # aren't billing/cost-report calls).
    "captain-insight-synthesis": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 120, "thinking_level": "low"},
    # MSN-0329 Phase 2 Step 4: Reasoning Engine. Separate task_type from
    # captain-insight-synthesis (different prompt/purpose) so the call
    # log stays distinguishable, matching this file's own established
    # convention (see classify-document vs summarise-note's comment).
    # Consumes a Step 3 Insight, never the raw event stream directly.
    # Moved to Gemini 2026-08-22 for the same reason as the entry above.
    "captain-reasoning-synthesis": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 120, "thinking_level": "low"},
    "embed":                 {"model": MODEL_EMBED, "keep_alive": "1m",  "timeout": 30},
    # 2026-09-08: moved from local MODEL_LARGE (mistral-small3.2:24b) to GLM 5.3
    # cloud, same reasoning as intelligence-brief/captain-insight-synthesis/
    # captain-reasoning-synthesis above (identical tier: "large model", CPU-only
    # local Ollama, quality-sensitive not latency-sensitive — see those entries'
    # comments for the 168-238s local-latency evidence this migration class is
    # based on). Caller is _router_endpoint_for_specialists() in
    # platform-runtime/llm.py, which routes Research-Officer-style
    # discovery/deep-analysis/trade-off prompts here — the same "infrequent,
    # not latency-sensitive" shape as the other Gemini migrations, just routed
    # to GLM cloud instead since this task doesn't need the Gemini-specific
    # provider branch. keep_alive "0" matches the MODEL_CLOUD convention used
    # by fallback-complex below (no local model stays resident for a cloud call).
    # escalate/fallback-complex both route through _resolve_cloud_escalation()'s
    # shared degrade chain: MODEL_CLOUD -> MODEL_CLOUD_ALT -> MODEL_ESCALATION_SAFE_LOCAL
    # (never MODEL_LARGE automatically — see FND-001, resolved 2026-09-12).
    "escalate":              {"model": MODEL_CLOUD, "keep_alive": "0",   "timeout": 300},
    "fallback-complex":      {"model": MODEL_CLOUD, "keep_alive": "0",   "timeout": 120},
    # keep_alive raised to 20m (from 10m, MSN-1788771576677): mission-engineering-dispatch.timer
    # fires every 15m, so 10m keep_alive meant the model unloaded between ticks,
    # forcing a cold Ollama load almost every call (24.64s avg, 4.26-59.29s range
    # across 15 sampled calls). 20m comfortably outlasts the 15m dispatch interval.
    "engineering-review":    {"model": MODEL_CODE,  "keep_alive": "20m", "timeout": 300},
    # Gemini API (not Ollama) — separate provider branch in _run_task.
    # Uses GEMINI_BILLING_API_KEY, a dedicated key so billing-report cost
    # tracking stays isolated from the shared GEMINI_API_KEY used elsewhere.
    "billing-report":        {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_BILLING_API_KEY", "timeout": 120, "thinking_level": "low"},
    # Self-improvement system (MSN-0099): moved from local MODEL_MID
    # (gemma3:4b) to Gemini — evidence-analysis quality needs a stronger
    # model than the CPU-only VM can serve locally in reasonable time.
    # Uses the shared GEMINI_API_KEY (not the billing-report key — this
    # isn't a billing/cost-report call, so it doesn't belong on that
    # isolated key).
    "self-improvement-analyse":  {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 600, "thinking_level": "low"},
    "self-improvement-critique": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 600, "thinking_level": "low"},
    "self-improvement-mission":  {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 600, "thinking_level": "low"},
    # HQ Evolution (follow-up to MSN-0099's self-improvement system):
    # per-opportunity investigation synthesis. Smaller, bounded input than
    # self-improvement-analyse (one opportunity's evidence bundle, not the
    # whole repo evidence payload) — shorter timeout accordingly. Same
    # shared GEMINI_API_KEY as the rest of this family.
    "hq-evolution-investigate":  {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 300, "thinking_level": "low"},
    # HQ Evolution V2: post-observation-window outcome evaluation. Input is
    # a bounded evidence bundle (outcome_contract + baseline + collected
    # evidence), not a re-run of the original investigation — same timeout
    # class as hq-evolution-investigate.
    "hq-evolution-evaluate-outcome": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 300, "thinking_level": "low"},
    # HQ Evolution (follow-up to MSN-0099): README-grounded fit assessment
    # for a bounded top-N of external-discovery candidates per cycle (see
    # scripts/self_improvement/external_enrichment.py and router_client.py's
    # assess_external_candidate). This entry was missing entirely — the
    # client called POST /api/model/hq-evolution-external-fit against a
    # route that didn't exist here, so every enrichment call 404'd and was
    # silently swallowed by enrich()'s fail-open per-candidate handling.
    # Net effect: every external candidate kept external_discovery.py's
    # metadata-only fit="moderate"/evidence_strength="moderate" defaults
    # forever, which relevance.py's score_candidate() can never raise
    # above ~0.42 — under min_relevance_score_to_investigate (0.5) — so no
    # external candidate could ever clear the relevance gate. Same bounded
    # input shape (one candidate + a truncated README excerpt) as
    # hq-evolution-investigate — same timeout class.
    #
    # timeout here only budgets the Gemini leg itself (_gemini_generate's
    # own urlopen) — the caller (router_client.py) separately budgets the
    # WHOLE round trip including the input/output guardrail checks around
    # it. Raised 300->400 alongside router_client.py's own timeout
    # (2026-09-22): the guardrail model swap + Ollama serialization lock
    # made genuine round trips land at 302-323s under load, past the old
    # 300s on both sides — router_client gave up seconds before the router
    # actually finished successfully (confirmed via call_log.jsonl).
    "hq-evolution-external-fit": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 400, "thinking_level": "low"},
    # 2026-09-26: the XO engineering-review gate (core/engineering/
    # xo_review.py) for auto-generated version-bump PRs — an independent
    # review pass, never the same model that generated the patch. Ports
    # .claude/skills/xo/SKILL.md's Gatekeeper-mode rubric into a real
    # model call so it runs unattended (a Claude Code Skill only runs
    # inside an interactive session). Same timeout class as the other
    # single-diff review call above.
    "xo-engineering-review": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 300, "thinking_level": "low"},
    # HQ V1 Integration QA §28 fix: tools/health-osint/health_signal_curation.py
    # previously called core/llm/provider_chain.py directly, bypassing this
    # router entirely (the one confirmed Model Router bypass found in that
    # audit). Single-signal classification prompt, same bounded shape as
    # hq-evolution-investigate — same timeout class.
    "health-signal-curation": {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 60, "thinking_level": "low"},
    # Ready Room workbench (Life Admin + Task Decomposition), tier-0 target
    # for intelligence.adhd.task_decomposition.TaskDecomposer._model_router.
    # Do NOT have this route call decompose_task() itself — that function
    # tries this exact endpoint first, which would recurse.
    # 2026-08-23: moved from local gemma3:4b to Gemini — same reasoning as
    # intelligence-brief/captain-insight-synthesis/self-improvement-* above:
    # this CPU-only box's single Ollama inference slot (llama-server -np 1)
    # serializes with every other scheduler job hitting model-router, so a
    # decompose call could sit behind a 50-90s classify-document/summarise-
    # document job and blow its own budget. Confirmed live 2026-08-23: a
    # real call timed out at 60s while a concurrent job was running. This
    # is a one-line "tiny first step" suggestion — latency-sensitive (it's
    # an interactive UI/Telegram call, not a background synthesis job) —
    # so it belongs on the fast, uncontended cloud tier instead of fighting
    # local jobs for the one CPU inference slot.
    "adhd-decompose":        {"model": MODEL_GEMINI, "provider": "gemini", "api_key_env": "GEMINI_API_KEY", "timeout": 30, "thinking_level": "low"},
}

# System prompt for adhd-decompose — intentionally duplicated from (not
# imported from) intelligence/adhd/task_decomposition.py's _SYSTEM_PROMPT:
# that module is the CALLER of this endpoint (its tier-0 provider), so
# importing it here would risk a circular call path. Keep the two in sync
# by hand if the decomposition prompt changes.
_ADHD_DECOMPOSE_SYSTEM_PROMPT = (
    "You are a task decomposition specialist helping someone with ADHD break "
    "down overwhelming tasks into tiny, startable first steps.\n\n"
    "Your job: given a task description, propose ONE concrete, small, specific "
    "action that could be taken RIGHT NOW to make progress. This action should:\n"
    "- Be completable in 5-15 minutes\n"
    "- Require no setup, research, or decision-making\n"
    "- Be concrete and specific, not abstract\n"
    "- Not repeat the original task description\n\n"
    "Respond with ONLY the micro-action, nothing else. No preamble, no explanation."
)

# Mission 4: opt-in only (appended when the caller sent a `posture` field at
# all — see _handle_adhd_decompose) so this never changes behaviour for
# intelligence/adhd/task_decomposition.py's TaskDecomposer._model_router,
# which calls this same endpoint with a bare {"task": ...} body and treats
# whatever string comes back as a literal micro-action — a "CLARIFY: ..."
# response would silently corrupt that caller's output with no way for it
# to recognise the prefix. Ready Room's route always sends `posture`
# (getReadyRoomContext never returns undefined), so this only ever fires
# for Ready Room's own UI, which knows how to render the prefix.
_ADHD_DECOMPOSE_CLARIFY_SUFFIX = (
    "\n\nIf the task description is too vague or ambiguous to identify any "
    "concrete action (e.g. \"sort out the specialist thing\") — not merely "
    "big, but genuinely unclear what it refers to — respond with exactly "
    "\"CLARIFY: \" followed by ONE short, specific question that would "
    "unblock you. Only use this for genuine ambiguity, not for tasks that "
    "are simply large or vague-but-actionable. Otherwise respond with ONLY "
    "the micro-action as above."
)

_ADHD_DECOMPOSE_SMALLER_SUFFIX = (
    "\n\nThe person tried the first action above and it still feels too big. "
    "Propose an even smaller sub-step of that SAME action — something "
    "completable in 1-5 minutes, not a new direction. Respond with ONLY the "
    "smaller action, nothing else."
)

_ADHD_DECOMPOSE_ANOTHER_SUFFIX = (
    "\n\nThe person doesn't want to do the first action above, even though it "
    "may be valid. Propose a DIFFERENT concrete first action toward the same "
    "goal — not a bigger plan, not the same action reworded. Respond with "
    "ONLY the alternative action, nothing else."
)

# Mission 4 (Executive Function & Regulation): appended only for
# PROTECT/RECOVER posture (Ready Room's own ReadyRoomPosture, read
# server-side and passed through untouched — this endpoint never derives
# or validates it, matching this router's existing thin-proxy contracts
# elsewhere). Gives the model permission to suggest regulation/rest as a
# legitimate answer instead of always forcing an executable step, per
# mission spec §7/§14 ("regulation/recovery may be more useful than
# execution"). Still respects Captain choice — the UI always offers "I'd
# still like to try something small" alongside it.
_ADHD_DECOMPOSE_LOW_CAPACITY_SUFFIX = (
    "\n\nImportant context: the person's current capacity/regulation state "
    "is constrained right now (posture: {posture}). If, given that, doing "
    "literally anything on this task right now doesn't seem like the right "
    "call — e.g. it needs energy or focus they may not have — you may "
    "instead respond with exactly \"REGULATE: \" followed by one short, "
    "warm, non-clinical sentence suggesting rest or a pause is a reasonable "
    "choice right now. Only use this when it's genuinely a better answer "
    "than a tiny action would be — most tasks still have SOME 5-15 minute "
    "step that's fine even on a constrained day, so don't reach for this by "
    "default."
)

_LOW_CAPACITY_POSTURES = {"PROTECT", "RECOVER", "RESET"}

# do_POST's generic dispatch table: POST path -> TASK_POLICY key. Every
# TASK_POLICY entry except "adhd-decompose" (its own handler, different
# request/response shape — see _handle_adhd_decompose) must have a route
# here, or a client calling that task_type 404s silently forever (see
# "hq-evolution-external-fit"'s own TASK_POLICY comment for the real
# incident this caused). tests/test_model_router_route_contract.py
# enforces this invariant against router_client.py's actual call sites —
# update both together.
TASK_ROUTES: dict[str, str] = {
    "/api/model/classify-capture":     "classify-capture",
    "/api/model/summarise-note":       "summarise-note",
    "/api/model/classify-document":    "classify-document",
    "/api/model/summarise-document":   "summarise-document",
    "/api/model/intelligence-brief":   "intelligence-brief",
    "/api/model/intelligence-signals": "intelligence-signals",
    "/api/model/embed":                "embed",
    "/api/model/escalate":             "escalate",
    "/api/model/fallback-complex":     "fallback-complex",
    "/api/model/engineering-review":   "engineering-review",
    "/api/model/captain-insight-synthesis": "captain-insight-synthesis",
    "/api/model/captain-reasoning-synthesis": "captain-reasoning-synthesis",
    "/api/model/billing-report":        "billing-report",
    "/api/model/self-improvement-analyse": "self-improvement-analyse",
    "/api/model/self-improvement-critique": "self-improvement-critique",
    "/api/model/self-improvement-mission": "self-improvement-mission",
    "/api/model/hq-evolution-investigate": "hq-evolution-investigate",
    "/api/model/hq-evolution-evaluate-outcome": "hq-evolution-evaluate-outcome",
    "/api/model/hq-evolution-external-fit": "hq-evolution-external-fit",
    "/api/model/health-signal-curation": "health-signal-curation",
    "/api/model/xo-engineering-review": "xo-engineering-review",
}

# Escalation triggers — checked against PROMPT ONLY (not response) for classify-capture.
# Narrow and intent-based: matches things the Captain is actually asking to do,
# not words that naturally appear in classification tags/summaries.
ESCALATION_TRIGGERS = [
    "build request",
    "build this",
    "please build",
    "please implement",
    "operational resilience",
    "is this a risk",
    "health risk",
    "mission critical",
    "generate report",
    "low confidence",
    "not sure what",
    "needs research",
    "requires investigation",
]


# ── Ollama client ─────────────────────────────────────────────────────────────

def _ollama_generate(model: str, prompt: str, keep_alive: str, timeout: int, num_predict: int | None = None) -> dict[str, Any]:
    """POST /api/generate. Returns parsed response dict."""
    url = f"{_OLLAMA_BASE}/api/generate"
    options = {"temperature": 0.2}
    if num_predict is not None:
        options["num_predict"] = num_predict
    # 8 Dec 2026: Ollama's default (all 8 cores) oversubscribes this shared host: measured 0.28 tok/s at 8 threads
    # against 1.10 at 6. OLLAMA_NUM_THREAD caps it (deployment sets 6).
    _threads = os.environ.get("OLLAMA_NUM_THREAD", "").strip()
    if _threads.isdigit() and int(_threads) > 0:
        options["num_thread"] = int(_threads)
    payload = json.dumps({
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": keep_alive,
        "think": False,      # 8 Dec 2026: qwen3 would otherwise spend its token budget and the timeout reasoning
        "options": options,
    }).encode()
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - url built from OLLAMA_BASE_URL env var, fixed local/internal endpoint - reviewed 2026-09-12
        return json.loads(resp.read().decode())


def _ollama_embed(model: str, input_text: str, keep_alive: str, timeout: int) -> dict[str, Any]:
    """POST /api/embed. Returns parsed response dict."""
    url = f"{_OLLAMA_BASE}/api/embed"
    payload = json.dumps({
        "model": model,
        "input": input_text,
        "keep_alive": keep_alive,
    }).encode()
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - url built from OLLAMA_BASE_URL env var, fixed local/internal endpoint - reviewed 2026-09-12
        return json.loads(resp.read().decode())


def _gemini_generate(
    model: str, prompt: str, timeout: int, api_key_env: str = "GEMINI_API_KEY", thinking_level: str | None = None,
    store: bool | None = None, search: bool = False, max_output_tokens: int | None = None,
) -> dict[str, Any]:
    """POST /v1beta/models/{model}:generateContent. Returns parsed response dict.

    2026-09-26: every Gemini-routed task_type left `generationConfig`
    unset, so `gemini-flash-latest` (currently resolving to Gemini 3.8
    Flash) applied its default `thinking_level: "medium"` to every call.
    Confirmed live via call_log.jsonl: hq-evolution-external-fit calls
    with ~1400 prompt tokens and ~80 output tokens (candidatesTokenCount)
    were taking 220-300s each — a ratio only explained by large amounts
    of invisible thinking-token generation the router never asked for or
    logged. `thinking_level` is `TASK_POLICY`'s per-task lever for this;
    None (the default) omits `generationConfig` entirely, preserving
    exact prior behaviour for any Gemini task_type that doesn't set it."""
    api_key = os.environ.get(api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"{api_key_env} is not set. Add it to .env before using this Gemini-backed route.")
    url = f"{_GEMINI_BASE}/models/{model}:generateContent"
    body: dict[str, Any] = {"contents": [{"parts": [{"text": prompt}]}]}
    if thinking_level:
        body["generationConfig"] = {"thinkingConfig": {"thinking_level": thinking_level}}
    if max_output_tokens:                     # the per-call money limit, enforced before the call rather than after it
        body.setdefault("generationConfig", {})["maxOutputTokens"] = max_output_tokens
    if search:                                # grounded web search (agent route only); the same key and endpoint
        body["tools"] = [{"google_search": {}}]
    if store is not None:                     # request-level logging setting; takes precedence over the project's
        body["store"] = store
    payload = json.dumps(body).encode()
    req = urllib.request.Request(
        url, data=payload,
        headers={"Content-Type": "application/json", "X-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - url is fixed _GEMINI_BASE literal prefix + model name in path, scheme hardcoded regardless of model value - reviewed 2026-09-12
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        # the provider's own explanation (never the request, so never a key): a 402 and a 429 mean different things and need different people
        try:
            body = exc.read().decode("utf-8", "replace")[:300].replace("\n", " ")
        except Exception:  # noqa: BLE001 - the status code alone is still raised
            body = ""
        log.error("gemini HTTP %s on credential %s: %s", exc.code, api_key_env, body)
        raise


# ── Gemini consumption, ceiling and tier routing ──────────────────────────────
# Standing policy (Captain, 3 Dec 2026): eligible free-tier capacity first, then the authorised paid route; every call is booked by provider, model,
# credential NAME, billing tier and workload in one ledger; the delegated monthly ceiling (default US$15, GEMINI_MONTHLY_CEILING_USD) is enforced
# before any paid call is sent. Prepaid credit does not raise it. A task uses a free key only when its policy says free_ok AND a free key is
# configured (free_api_key_env): free-tier content may be used by the provider to improve its products, so nothing is free_ok until the Captain has
# approved that class of prompt. No key is ever created or shared by this code; nothing is retried against an exhausted limit.
_DEFAULT_SPEND_FILE = Path("/var/lib/tjrhq/provider-spend.json")
_SPEND_FILE = Path(os.environ.get("PROVIDER_SPEND_FILE", str(_DEFAULT_SPEND_FILE)))
_SPEND_LOCK = threading.Lock()
# USD per million tokens (input, output including thinking), official pricing 1 Dec 2026; first match on the model the provider served wins.
_PRICES = (("carbon", (4.00, 20.00)), ("hydrogen", (1.50, 7.50)), ("pro", (2.00, 12.00)), ("flash", (0.75, 3.75)))
_FREE_BLOCK: dict[str, float] = {}                   # key env name -> time before which no free call is attempted (after a 429)
_BUDGET_WARNED = [0.0]


_AGENT_EXEMPT_BLOCKS = r"(?:STORED REPORTS|OFFICIAL PAGES|DRAFT TO VERIFY|DRAFT|YOUR DRAFT|THE CHALLENGE)\b"


def _capture_agent_prompt(prompt: str, keep: int = 80) -> str:
    """Keeps the exact redacted prompt the agent sent (owner-only, newest ``keep`` files) so a stage can be replayed on captured evidence with a
    different setting (reasoning level) without new collection. Returns its sha256, which the call log records."""
    sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    try:
        folder = _agent_route.agent_dir() / "prompts"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = folder / f"{sha}.txt"
        if not target.exists():
            target.write_text(prompt, encoding="utf-8")
            target.chmod(0o600)
        for old in sorted(folder.glob("*.txt"), key=lambda p: p.stat().st_mtime)[:-keep]:
            old.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("agent prompt not kept for replay: %s", type(exc).__name__)
        return ""
    return sha


def gemini_ceiling_usd() -> float:
    try:
        return float(os.environ.get("GEMINI_MONTHLY_CEILING_USD", "15"))
    except ValueError:
        return 15.0


def _usd_for(token_info: dict[str, Any] | None, model: str) -> float:
    info = token_info or {}
    served = str(info.get("model_version") or model or "")
    price = next((p for name, p in _PRICES if name in served), (4.00, 20.00))
    read = int(info.get("prompt_eval_count") or 0)
    written = int(info.get("eval_count") or 0) + int(info.get("thoughts_token_count") or 0)
    return (read * price[0] + written * price[1]) / 1_000_000


def _spend_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


# Flag PDB_P3_SPEND_LEDGER_STRICT (default OFF): a ledger that is missing or cannot be read refuses paid calls instead of being rebuilt lower.
_LEDGER_FLAG = "PDB_P3_SPEND_LEDGER_STRICT"
_LEDGER_BLOCKED = [""]                              # set when strict and a booked call could not be kept: no paid call until a restart


def _ledger_strict() -> bool:        # an allowance or a reserve means nothing on a ledger that can be rebuilt lower
    return os.environ.get(_LEDGER_FLAG, "").strip().lower() in ("1", "true", "yes", "on") or _paid.required()


def _spend_check_readable() -> None:
    """Raises unless the existing ledger can be read and holds a usable figure. First use needs ``init-spend-ledger``."""
    try:
        data = json.loads(_SPEND_FILE.read_text(encoding="utf-8"))
        paid = data["paid_usd"]
        if not re.fullmatch(r"\d{4}-\d{2}", data["month"]) or not isinstance(data["by"], dict) or isinstance(paid, bool) \
                or not isinstance(paid, (int, float)) or not 0 <= paid < float("inf"):
            raise ValueError("unusable figure")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Gemini spend ledger cannot be read ({type(exc).__name__}); no paid call was made") from None


def _spend_load() -> dict[str, Any]:
    """The ledger. First use in a month is seeded from the PDB agent's own run records (they carry what each run cost), so the month so far is
    not forgotten when this ledger starts."""
    if _ledger_strict():
        _spend_check_readable()
    month = _spend_month()
    try:
        data = json.loads(_SPEND_FILE.read_text(encoding="utf-8"))
        if data.get("month") == month:
            return data
    except (OSError, ValueError):
        pass
    seeded = 0.0
    try:
        for path in (_agent_route.agent_dir() / "runs").glob(f"{month.replace('-', '')}*.json"):
            seeded += float((json.loads(path.read_text(encoding="utf-8")).get("cost") or {}).get("usd") or 0)
    except (OSError, ValueError):
        pass
    return {"month": month, "paid_usd": round(seeded, 4), "free_usd": 0.0, "seeded_from_runs_usd": round(seeded, 4), "calls": 0, "by": {}}


def _spend_purpose(task_type: str) -> str:
    """replay = a re-send of a kept prompt for comparison; shadow = the PDB agent while it is not publishing (development of the product);
    routine = everything else (the digest and any other operational call)."""
    if task_type.endswith("-replay"):
        return "replay"
    return "shadow" if task_type == "pdb-agent" and os.environ.get("PDB_AGENT_PUBLISH", "").strip().lower() not in ("1", "true", "yes", "on") else "routine"


def _spend_write(data: dict[str, Any]) -> None:
    _SPEND_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _SPEND_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(_SPEND_FILE)


def _held_usd(data: dict[str, Any], task: str | None = None) -> float:
    return sum(float(h["usd"]) for h in (data.get("held") or {}).values() if task is None or h["task"] == task)


def _spend_drop(hold: str) -> None:
    """Releases a worst-case hold for a request the provider refused. If that cannot be written the hold stays counted."""
    with _SPEND_LOCK:
        try:
            data = _spend_load()
            (data.get("held") or {}).pop(hold, None)
            _spend_write(data)
        except (OSError, RuntimeError) as exc:
            log.warning("spend hold stays counted: %s", type(exc).__name__)


def _spend_add(task_type: str, key_env: str, tier: str, model: str, token_info: dict[str, Any] | None, usd: float | None = None,
               hold: tuple[str, float] | None = None) -> float:
    if hold and usd is None and (token_info or {}).get("prompt_eval_count") is None:
        usd = hold[1]                                       # usage not reported: the worst case stays booked
    usd = _usd_for(token_info, model) if usd is None else usd
    if os.environ.get("PYTEST_CURRENT_TEST") and _SPEND_FILE == _DEFAULT_SPEND_FILE:      # a test run never books into the real ledger
        return usd
    with _SPEND_LOCK:
        try:
            data = _spend_load()
        except RuntimeError as exc:                 # strict only: the call has happened; keep its answer, send no further paid call
            _LEDGER_BLOCKED[0] = str(exc)
            log.error("spend not booked: %s", exc)
            return usd
        data["paid_usd" if tier == "paid" else "free_usd"] = round(float(data.get("paid_usd" if tier == "paid" else "free_usd", 0.0)) + usd, 6)
        data["calls"] = int(data.get("calls", 0)) + 1
        row = data["by"].setdefault(f"{task_type}|{model}|{key_env}|{tier}", {"calls": 0, "usd": 0.0})
        row["calls"] += 1
        row["usd"] = round(row["usd"] + usd, 6)
        row["purpose"] = _spend_purpose(task_type)
        purposes = data.setdefault("by_purpose", {}).setdefault(row["purpose"], {"calls": 0, f"{tier}_usd": 0.0})
        purposes["calls"] += 1
        purposes[f"{tier}_usd"] = round(purposes.get(f"{tier}_usd", 0.0) + usd, 6)
        data["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if hold:                                            # the booked figure replaces the hold in one write
            (data.get("held") or {}).pop(hold[0], None)
        try:
            _spend_write(data)
        except OSError as exc:
            log.warning("spend ledger not written: %s", exc)
            if _ledger_strict():
                _LEDGER_BLOCKED[0] = "Gemini spend ledger cannot be written"
    return usd


def gemini_month_paid_usd() -> float:
    with _SPEND_LOCK:
        return float(_spend_load().get("paid_usd", 0.0))


def _check_gemini_budget() -> None:
    """No paid call is sent once the month's estimated paid spend has reached the delegated ceiling."""
    if _ledger_strict() and _LEDGER_BLOCKED[0]:
        raise RuntimeError(f"{_LEDGER_BLOCKED[0]}; no paid call was made")
    spent, ceiling = gemini_month_paid_usd(), gemini_ceiling_usd()
    if spent >= ceiling:
        raise RuntimeError(f"Gemini monthly ceiling reached (estimated US${spent:.2f} of US${ceiling:.2f}); no call was made")
    if spent >= 0.8 * ceiling and time.time() - _BUDGET_WARNED[0] > 3600:
        _BUDGET_WARNED[0] = time.time()
        log.warning("Gemini spend at %.0f%% of the monthly ceiling (estimated US$%.2f of US$%.2f)", 100 * spent / ceiling, spent, ceiling)


def _free_usable(key_env: str) -> bool:
    return bool(os.environ.get(key_env, "").strip()) and time.time() >= _FREE_BLOCK.get(key_env, 0.0)


def _free_env(policy: dict[str, Any]) -> str:
    """The free key variable this call may use, else "". Under paid authority a free key alone does not make a task eligible."""
    name = str(policy.get("free_api_key_env") or "")
    if not policy.get("free_ok") or not name:
        return ""
    if _paid.required() and not _paid.may_send("gemini-free", policy.get("data_class", _paid.INTERNAL)):
        return ""
    return name


# ── Paid authority (flag PDB_P3_PAID_AUTHORITY_REQUIRED, default OFF; core/llm/paid_policy.py) ───────────────────────
_PAID_LOCK = threading.Lock()
_PAID_IN_FLIGHT: dict[str, float] = {}               # task -> money committed to calls not yet answered
_MIN_OUTPUT_TOKENS = 512                             # a call that cannot afford a usable reply is not sent
_DEFER_FREE = "deferred, the free-tier limit is reached; no paid call is made in its place"


def _paid_preflight(policy: dict[str, Any], search: bool) -> None:
    """Refuses, before any screening or audit work, a request that could neither go free nor be paid for."""
    free = _free_env(policy)
    if free and os.environ.get(free, "").strip():
        if _free_usable(free):
            return
        raise _paid.PaidRefused(_DEFER_FREE)
    if policy.get("free_only"):
        raise _paid.PaidRefused("deferred, no eligible free route for this data")
    if search:
        raise _paid.PaidRefused("refused, grounded search fees are not accounted, so no paid authority covers them")
    if policy.get("mandate_units") is None and _paid.limits(policy.get("task", ""))[2] <= 0:
        raise _paid.PaidRefused(f"refused, no mandate or operator allowance for {policy.get('task') or 'this task'}")


def _task_paid_usd(data: dict[str, Any], task: str) -> float:
    return sum(float(row.get("usd", 0.0)) for key, row in data.get("by", {}).items()
               if key.startswith(f"{task}|") and key.endswith("|paid"))


def _output_cap(model: str, prompt: str, limit_usd: float) -> int:
    price = next((p for name, p in _PRICES if name in model), (4.00, 20.00))
    # PDB_P3_SPEND_CAPS: a token is at least one byte, so this cannot understate the input. Otherwise a generous estimate.
    read = len(prompt.encode("utf-8")) / (1 if _paid.caps() else 3)
    cap = int((limit_usd - read * price[0] / 1_000_000) / price[1] * 1_000_000)
    if cap < _MIN_OUTPUT_TOKENS:
        raise _paid.PaidRefused(f"refused, this call cannot fit the per-call limit of US${limit_usd:g}")
    return cap


def _paid_call(model: str, prompt: str, timeout: int, policy: dict[str, Any], extra: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
    """One paid call under a mandate reservation or an operator allowance, inside the monthly ceiling less the protected reserve."""
    task = str(policy.get("task") or "")
    per_call, reserve, allowance = _paid.limits(task)
    granted = policy.get("mandate_units")                               # set by this process only, never from a request body
    limit = per_call if granted is None else min(per_call, float(granted))
    cap = _output_cap(model, prompt, limit)
    key_env = policy.get("api_key_env", "GEMINI_API_KEY")
    if not os.environ.get(key_env, "").strip():
        raise _paid.PaidRefused(f"refused, {key_env} is not set")
    with _PAID_LOCK:
        try:
            _check_gemini_budget()
            with _SPEND_LOCK:
                data = _spend_load()
        except RuntimeError as exc:
            raise _paid.PaidRefused(str(exc)) from None
        # The ledger holds survive a crash and cover the gap between a reply and its booking; the in-memory figure covers a month turning.
        spent = float(data.get("paid_usd", 0.0)) + max(_held_usd(data), sum(_PAID_IN_FLIGHT.values()))
        if spent + limit > gemini_ceiling_usd() - reserve + 1e-9:
            raise _paid.PaidRefused(f"refused, no room for another call below the protected reserve of US${reserve:g} "
                                    f"(delegated limit US${gemini_ceiling_usd():g} a month)")      # not a payment stop for a mandate
        if granted is None:
            if allowance <= 0:
                raise _paid.PaidRefused(f"refused, no mandate or operator allowance for {task or 'this task'}")
            pending = max(_held_usd(data, task), _PAID_IN_FLIGHT.get(task, 0.0))
            if _task_paid_usd(data, task) + pending + limit > allowance + 1e-9:
                raise _paid.PaidRefused(f"refused, the operator allowance for {task} is used up")
        hold = (uuid.uuid4().hex, limit)    # written before anything is sent: no record, no call
        try:
            with _SPEND_LOCK:                   # read again and write in one step: a booking made meanwhile is not overwritten
                data = _spend_load()
                data.setdefault("held", {})[hold[0]] = {"task": task, "usd": limit}
                _spend_write(data)
        except (OSError, RuntimeError) as exc:
            raise _paid.PaidRefused(f"refused, the worst-case cost cannot be reserved ({type(exc).__name__})") from None
        _PAID_IN_FLIGHT[task] = _PAID_IN_FLIGHT.get(task, 0.0) + limit
    try:
        raw = _gemini_generate(model, prompt, timeout, key_env, policy.get("thinking_level"), max_output_tokens=cap, **extra)
    except urllib.error.HTTPError as exc:
        if exc.code >= 500:                                             # outcome unknown: counted at the most it could have cost
            _spend_add(task, key_env, "paid", model, None, usd=limit, hold=hold)
        else:
            _spend_drop(hold[0])
        raise
    except Exception:
        _spend_add(task, key_env, "paid", model, None, usd=limit, hold=hold)
        raise
    finally:
        with _PAID_LOCK:
            _PAID_IN_FLIGHT[task] -= limit
    raw["_hold"] = hold
    return raw, "paid", key_env


def _gemini_call_tiered(model: str, prompt: str, timeout: int, policy: dict[str, Any], search: bool = False) -> tuple[dict[str, Any], str, str]:
    """(response, tier, credential env name). The free key first when the task is approved for it and the key is configured and not exhausted;
    a 429 on it ends free attempts for an hour and the same request goes to the paid route (ceiling permitting). The paid route is the only
    route otherwise. Under paid authority a free 429 defers instead, and the paid route needs a mandate or an allowance."""
    extra: dict[str, Any] = {**({"store": policy["store"]} if "store" in policy else {}), **({"search": True} if search else {})}
    guarded = _paid.required()
    if guarded:
        _paid_preflight(policy, search)
    free_env = _free_env(policy)
    if free_env and _free_usable(free_env):
        try:
            return _gemini_generate(model, prompt, timeout, free_env, policy.get("thinking_level"), **extra), "free", free_env
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            _FREE_BLOCK[free_env] = time.time() + 3600
            if guarded:
                log.warning("free-tier limit reached on %s; deferred, no paid call", free_env)
                raise _paid.PaidRefused(_DEFER_FREE) from None
            log.warning("free-tier limit reached on %s; no free call for an hour, using the paid route", free_env)
    if guarded:
        return _paid_call(model, prompt, timeout, policy, extra)
    _check_gemini_budget()
    paid_env = policy.get("api_key_env", "GEMINI_API_KEY")
    return _gemini_generate(model, prompt, timeout, paid_env, policy.get("thinking_level"), **extra), "paid", paid_env


def _ollama_status() -> dict[str, Any]:
    """GET /api/ps — loaded models. Returns dict."""
    try:
        with urllib.request.urlopen(f"{_OLLAMA_BASE}/api/ps", timeout=5) as resp:  # nosec B310 - url built from OLLAMA_BASE_URL env var, fixed local/internal endpoint - reviewed 2026-09-12
            return json.loads(resp.read().decode())
    except Exception as exc:  # noqa: BLE001 - status probe; error is returned to the caller in the response dict, not swallowed
        return {"error": str(exc)}


def _ollama_tags() -> dict[str, Any]:
    """GET /api/tags — available models."""
    try:
        with urllib.request.urlopen(f"{_OLLAMA_BASE}/api/tags", timeout=5) as resp:  # nosec B310 - url built from OLLAMA_BASE_URL env var, fixed local/internal endpoint - reviewed 2026-09-12
            return json.loads(resp.read().decode())
    except Exception as exc:  # noqa: BLE001 - status probe; error is returned to the caller in the response dict, not swallowed
        return {"error": str(exc)}


# ── Research mandates ─────────────────────────────────────────────────────────
# Flag PDB_P3_ROUTER_REQUIRE_MANDATE (default OFF): every pdb-agent research stage needs a live mandate, reserved before each metered call and
# settled after it. Covers this route only; the other metered paths are listed in intelligence/commissioning/paths.py.
_MANDATE_FLAG = "PDB_P3_ROUTER_REQUIRE_MANDATE"
_PAYMENT_CODES = (402, 432, 433)                  # payment required; the search provider's plan and pay-as-you-go limits


_UNBOOKED: set[str] = set()              # mandates with a call this process could not book: nothing more is sent under them until a restart


def _mandate_required() -> bool:
    return os.environ.get(_MANDATE_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


class _Mandate:
    """One request's authority. Never retries, never tries another account."""

    def __init__(self, mandate_id: str, purpose: str):
        from intelligence import commissioning
        from intelligence.commissioning import config, records
        self.api, self.config, self.records, self.id, self.purpose = commissioning, config, records, mandate_id, purpose
        config.require_on()
        if purpose not in records.live_mandate(mandate_id)["purposes"]:
            raise commissioning.Refused("out of scope: purpose is not in the mandate")

    def brief(self) -> dict:
        """The investigation every stage of this request is held to, from the approved record only. Refused when it cannot be sent
        as approved: the general cycle is never run instead."""
        outcomes = [r for r in self.records.of_type("mandate_outcome") if r.get("mandate") == self.id]
        brief = _agent_route.mandate_brief(self.records.live_mandate(self.id), outcomes[-1].get("open_questions") or [] if outcomes else [])
        with _OLLAMA_LOCK:
            for text in (brief["question"], *brief["scope"]):
                if redact_pii(text, preserve_entities=_judgement_route.PRESERVE).redacted_text != text:
                    raise self.api.Refused("the approved question cannot be sent unaltered: redaction would change it")
        return brief

    def reserve(self, provider: str, account: str, at_least: float = 0.0):
        if self.id in _UNBOOKED:
            raise self.api.Refused("an earlier call could not be booked: outcome unknown")
        from intelligence.commissioning import ledger
        units = max(ledger.per_call(self.id, f"{provider}/{account}"), at_least)
        return self.api.authorise(self.id, purpose=self.purpose, provider=provider, account=account, units=units)

    def book(self, reservation, actual: float | None, outcome: str = "ok") -> None:
        try:
            self.api.settle(reservation, actual, outcome)
        except Exception as exc:  # noqa: BLE001 - the reservation stays held and counted in full
            _UNBOOKED.add(self.id)
            log.error("reservation %s not settled, stays counted: %s", reservation.id, type(exc).__name__)

    def model_task(self, prompt: str, extra: dict[str, Any]) -> dict[str, Any]:
        try:
            reservation = self.reserve("gemini", "paid")
        except self.api.Refused as exc:
            return {"success": False, "error": f"mandate refused: {exc}", "refused": True}
        try:
            result = _run_task(_agent_route.TASK, prompt, {**extra, "mandated": True},
                               **({"mandate_units": reservation.units} if _paid.required() else {}))
        except BaseException:
            self.book(reservation, None, "failed")                          # it may have been sent
            raise
        error = str(result.get("error") or "")
        if result.get("success"):
            tokens = result.get("token_info") or {}
            known = tokens.get("prompt_eval_count") is not None
            self.book(reservation, _usd_for(tokens, result.get("model", "")) if known else None)
        elif "monthly ceiling" in error:                                    # refused here before anything was sent
            self.book(reservation, 0.0, "payment_stop")
        elif result.get("outcome") != "provider_failure" or "spend ledger" in error:
            self.api.release(reservation)                                   # never sent
        else:
            self.book(reservation, None, "payment_stop" if re.search(r"\b402\b", error) else "failed")
        return result


@contextlib.contextmanager
def _booked_if_raised(mandate, reservation):
    """A search that ends in an unexpected error may have been charged: book it as failed, which stops the mandate, before it propagates."""
    try:
        yield
    except _agent_route.Rejected:
        raise                                       # booked by the caller, which knows a payment refusal from a failure
    except BaseException:
        if reservation:
            mandate.book(reservation, None, "failed")
        raise


def _search_failure(exc: Exception) -> str:
    return "payment_stop" if getattr(exc.__cause__, "code", None) in _PAYMENT_CODES else "failed"


# ── Call log ──────────────────────────────────────────────────────────────────
# Lock guards the shared log file now that ThreadingHTTPServer can run
# multiple requests' _log_call() concurrently — without it, interleaved
# writes from different threads could corrupt a JSON line.
_LOG_LOCK = threading.Lock()

# Serializes every local-Ollama-bound call this process makes — both the
# direct _ollama_generate()/_ollama_embed() dispatch AND the llmsec worker
# subprocess the guardrails gate spawns (core/security/llm_guardrails.py,
# secure_outbound_prompt/check_output_rail — itself a separate process
# hitting Ollama's /v1 endpoint, not routed through _ollama_generate).
# ThreadingHTTPServer means two concurrent requests can otherwise both
# start CPU-only Ollama inference at once on this GPU-less VM; 2026-09-22
# investigation measured two such jobs fighting for the same cores
# (498%/437% CPU each) and pushing guardrail check latency past 240s.
# Holding this only around the actual Ollama-bound call (not the whole
# request) still lets unrelated work — e.g. a Gemini network round-trip —
# proceed concurrently; it just stops two LOCAL inferences overlapping.
_OLLAMA_LOCK = threading.Lock()


def _log_call(entry: dict[str, Any]) -> None:
    # 8 Dec 2026 test-log isolation: only a production process (systemd service cgroup + INVOCATION_ID, never under
    # pytest) appends to the production ledger; anything else goes to the non-production file beside it.
    try:
        from core.llm import execution_context
        target = execution_context.ledger_path(_LOG_FILE)
    except Exception:  # noqa: BLE001 - identity unavailable: never the production ledger
        target = _LOG_FILE.with_name("call_log.nonproduction.jsonl")
    try:
        with _LOG_LOCK, target.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001 - already logs the causing exception at this boundary; broad catch is deliberate so one failure mode can't silently escape
        log.warning("call log write failed: %s", exc)


def _recent_calls(n: int = 20, include_direct: bool = True) -> list[dict[str, Any]]:
    """Newest-first call log entries.

    Entries with "source": "direct" are local Ollama calls made by other programs
    (core/llm/call_log.py, USS-TJR-MSN-0412 Stream 6). They are listed for visibility but
    must not feed the router's own health numbers, so /health passes include_direct=False.
    """
    if not _LOG_FILE.exists():
        return []
    lines = _LOG_FILE.read_text(encoding="utf-8").splitlines()
    out = []
    for ln in reversed(lines[-_LOG_LIMIT:]):
        try:
            entry = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if not include_direct and entry.get("source") == "direct":
            continue
        out.append(entry)
        if len(out) >= n:
            break
    return out


# ── Routing logic ─────────────────────────────────────────────────────────────

def _check_escalation_needed(prompt: str, response_text: str) -> tuple[bool, str]:
    """Return (should_escalate, reason). Checks prompt only — not the model response.
    Avoids false-positives from classification tags like 'develop', 'report', 'research'."""
    prompt_lower = prompt.lower()
    for trigger in ESCALATION_TRIGGERS:
        if trigger in prompt_lower:
            return True, f"trigger:{trigger.strip()}"
    return False, ""


def _available_model_names() -> set[str]:
    """Return set of installed model names (without :latest normalisation)."""
    tags = _ollama_tags()
    names: set[str] = set()
    for m in tags.get("models", []):
        n = m.get("name", "")
        names.add(n)
        names.add(n.split(":")[0])  # bare name match too
    return names


_CLOUD_ESCALATION_TASK_TYPES = ("escalate", "fallback-complex")


def _resolve_cloud_escalation(task_type: str, policy: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
    """Shared degrade chain for cloud-first task types (escalate, fallback-complex):

        preferred cloud (MODEL_CLOUD)
            -> approved alternate cloud (MODEL_CLOUD_ALT)
            -> host-safe local fallback (MODEL_ESCALATION_SAFE_LOCAL)

    FND-001 (introduced 2026-09-08, detected by self-improvement on
    2026-09-10 and 2026-09-11, root-caused and fixed 2026-09-12): the
    previous version of this guard had exactly one fallback step — straight
    to MODEL_LARGE (mistral-small3.2:24b) — and it fired on every single
    call, because MODEL_CLOUD (glm-5.3:cloud) had been configured here
    without ever being pulled/registered on this host. The guard never
    failed at its actual job: _available_model_names() correctly reported
    the tag absent every time. The defect was that its only fallback
    destination was itself unsafe to select automatically — a 24B CPU-only
    model on a no-GPU, 8-core host running Ollama with -np 1, which
    call_log.jsonl shows repeatedly hit the full 300s timeout under real
    load. MODEL_LARGE stays available for OTHER, deliberate task types that
    budget for its latency explicitly; this path must never reach for it
    automatically again.

    Returns (possibly-modified policy, route_tier, route_reason) so the
    caller can log which tier actually served the request. route_tier is
    one of "cloud_primary", "cloud_alt", "local_safe_degraded".
    """
    available = _available_model_names()

    def _is_available(name: str) -> bool:
        return name in available or name.split(":")[0] in available

    if _is_available(MODEL_CLOUD):
        return policy, "cloud_primary", ""

    if _is_available(MODEL_CLOUD_ALT):
        log.info("%s: %s not available, falling back to alternate cloud %s", task_type, MODEL_CLOUD, MODEL_CLOUD_ALT)
        return {**policy, "model": MODEL_CLOUD_ALT}, "cloud_alt", f"{MODEL_CLOUD} unavailable"

    log.info(
        "%s: neither %s nor %s available, degrading to host-safe local %s (NOT %s - see FND-001)",
        task_type, MODEL_CLOUD, MODEL_CLOUD_ALT, MODEL_ESCALATION_SAFE_LOCAL, MODEL_LARGE,
    )
    return (
        {**policy, "model": MODEL_ESCALATION_SAFE_LOCAL, "keep_alive": "5m"},
        "local_safe_degraded",
        f"{MODEL_CLOUD} and {MODEL_CLOUD_ALT} both unavailable",
    )


def _is_cloud_model(model: str) -> bool:
    """True for Ollama Cloud tags (e.g. glm-5.3:cloud), which are served off-host."""
    return model.endswith(":cloud")


def _run_task(task_type: str, prompt: str, extra: dict[str, Any], *, mandate_units: float | None = None, local_model: str = "",
              free_only: bool = False) -> dict[str, Any]:
    """Execute routing policy and return result dict. The keyword arguments are this process's own routing decisions: ``extra`` can be
    a caller's request body, so authority is never read from it."""
    policy = TASK_POLICY.get(task_type)
    if not policy:
        return {"success": False, "error": f"unknown task_type: {task_type}"}

    # engineering-review: prefer qwen3-coder:30b, fall back to MODEL_CLOUD (glm-5.3:cloud)
    if task_type == "engineering-review":
        available = _available_model_names()
        if MODEL_CODE not in available and MODEL_CODE.split(":")[0] not in available:
            log.info("engineering-review: %s not installed, falling back to %s", MODEL_CODE, MODEL_CLOUD)
            policy = {**policy, "model": MODEL_CLOUD, "keep_alive": "0"}

    # escalate / fallback-complex: shared cloud-first degrade chain — see
    # _resolve_cloud_escalation()'s docstring for FND-001's full history.
    route_tier = "n/a"
    route_reason = ""
    if task_type in _CLOUD_ESCALATION_TASK_TYPES:
        policy, route_tier, route_reason = _resolve_cloud_escalation(task_type, policy)

    if policy.get("unattended_audit") and extra.get("model"):          # the agent route's own per-stage model choice
        policy = {**policy, "model": extra["model"], "thinking_level": "high"}
    # a mandated call goes to the account it was reserved on: no free key, so no switch to the paid one after a refusal
    if policy.get("unattended_audit") and not extra.get("mandated") and (extra.get("prepared") or {}).get("stage") in _agent_route.FREE_ELIGIBLE_STAGES:
        policy = {**policy, "free_ok": True}              # prompt = reviewed standing judgements only: free-tier eligible once a free key is configured
    degraded = ""
    if _paid.required():
        policy = {**policy, "task": task_type, **({"mandate_units": mandate_units} if mandate_units is not None else {}),
                  **({"free_ok": True, "free_only": True} if free_only else {})}
        if local_model:                                   # a research stage configured to stay on this host
            policy = {"model": local_model, "keep_alive": "5m", "timeout": policy["timeout"]}
        elif _is_cloud_model(policy["model"]) and (_paid.closed() or not _paid.may_send("ollama-cloud", policy.get("data_class", _paid.INTERNAL))):
            policy = {**policy, "model": MODEL_ESCALATION_SAFE_LOCAL, "keep_alive": "5m"}
            degraded = "external model has no spend control" if _paid.closed() else "external model not eligible for internal data"
        if degraded:
            route_tier, route_reason = "local_safe_degraded", degraded
    model = policy["model"]
    keep_alive = policy.get("keep_alive", "n/a")
    timeout = policy["timeout"]
    escalated = False
    escalation_reason = ""
    billing_tier, billing_key, usd_est, prompt_sha = "local", "", 0.0, ""

    t0 = time.time()
    dispatched = False                # public-source route only: has the payload gone to the provider?

    def _outcome(exc: Exception) -> dict[str, str]:
        if not policy.get("public_source_boundary"):
            return {}
        return {"outcome": "provider_failure" if dispatched else getattr(exc, "outcome", "not_sent")}

    try:
        if policy.get("provider") == "gemini":
            if _paid.closed() and extra.get("search"):         # ``extra`` can be a caller's request body: no route buys a search
                raise _paid.PaidRefused("refused, grounded search is closed: its fees are not accounted")
            if _paid.required():
                _paid_preflight(policy, bool(extra.get("search")))
            # Guardrails gate (see the module-level comment above): raises
            # BlockedByGuardrailsError/GuardrailsUnavailableError, both
            # RuntimeError subclasses caught by this function's own
            # `except Exception` below, on a blocked prompt or an
            # unreachable guardrails venv — either way, nothing reaches
            # Gemini until the prompt has been checked and redacted.
            with _OLLAMA_LOCK:
                if policy.get("public_source_boundary"):
                    # the agent's untrusted evidence and model drafts: deterministic screen only, under a recorded, expiring exception
                    check_input_rail(prompt, exception=("pdb-agent-shadow-evidence", _AGENT_EXEMPT_BLOCKS) if policy.get("unattended_audit") else None,
                                     triage_state=str((extra.get("prepared") or {}).get("triage") or "off"))
                    # redact_pii directly, preserving exactly the four reviewed types; no fail-open on this route
                    _redaction = redact_pii(prompt, preserve_entities=_judgement_route.PRESERVE)
                    safe_prompt = _redaction.redacted_text
                    if policy.get("unattended_audit"):
                        _agent_route.audit(extra["prepared"], safe_prompt, _redaction.findings)                    # no record, no send
                        prompt_sha = _capture_agent_prompt(safe_prompt)
                    else:
                        payload_id = _judgement_route.audit(extra["event_ids"], safe_prompt, _redaction.findings,  # no record, no send
                                                            extra.get("minimised"))
                elif policy.get("preserve_entities"):
                    check_input_rail(prompt)
                    safe_prompt = redact_pii(prompt, preserve_entities=policy["preserve_entities"]).redacted_text
                else:
                    safe_prompt, _redaction = secure_outbound_prompt(prompt)
            if policy.get("public_source_boundary"):
                # outside the lock: a held payload must not stall other router work. Raises unless this payload is released.
                if not policy.get("unattended_audit"):
                    _judgement_route.await_release(payload_id, safe_prompt)
                dispatched = True
            raw, billing_tier, billing_key = _gemini_call_tiered(model, safe_prompt, timeout, policy, search=bool(extra.get("search")))
            usage = raw.get("usageMetadata", {})
            token_info = {
                "prompt_eval_count": usage.get("promptTokenCount"),
                "eval_count": usage.get("candidatesTokenCount"),
                # 2026-09-26: thinking tokens are billed/timed but were
                # previously invisible in this log — see
                # _gemini_generate()'s own docstring for why that mattered.
                "thoughts_token_count": usage.get("thoughtsTokenCount"),
                "model_version": raw.get("modelVersion"),           # what an alias such as "-latest" actually served
                "total_token_count": usage.get("totalTokenCount"),
            }
            held = {"hold": raw.pop("_hold")} if "_hold" in raw else {}
            if _ledger_strict():        # a reply the output rail then blocks was still charged: book it first
                usd_est = _spend_add(task_type, billing_key, billing_tier, model, token_info, **held)
            candidates = raw.get("candidates", [])
            parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
            response_text = "".join(p.get("text", "") for p in parts).strip()
            with _OLLAMA_LOCK:
                check_output_rail(response_text)
            embeddings = None
            if not _ledger_strict():
                usd_est = _spend_add(task_type, billing_key, billing_tier, model, token_info)
        elif task_type == "embed":
            with _OLLAMA_LOCK:
                raw = _ollama_embed(model, prompt, keep_alive, timeout)
            response_text = ""
            embeddings = raw.get("embeddings", raw.get("embedding", []))
            token_info = {"prompt_eval_count": raw.get("prompt_eval_count")}
        else:
            # Ollama Cloud models (glm-*:cloud) leave the host through the local
            # Ollama daemon, so they get the same gate as the Gemini branch:
            # nothing goes to any cloud model unredacted (USS-TJR-MSN-0412
            # Stream 5). Local models are unchanged.
            outbound = prompt
            if _is_cloud_model(model):
                with _OLLAMA_LOCK:
                    outbound, _redaction = secure_outbound_prompt(prompt)
            with _OLLAMA_LOCK:
                raw = _ollama_generate(model, outbound, keep_alive, timeout, policy.get("num_predict"))
            response_text = raw.get("response", "").strip()
            if _is_cloud_model(model):
                with _OLLAMA_LOCK:
                    check_output_rail(response_text)
            embeddings = None
            token_info = {
                "prompt_eval_count": raw.get("prompt_eval_count"),
                "eval_count": raw.get("eval_count"),
            }

            # Escalation: classify-capture escalates to the large local model
            # if triggers detected. 2026-08-23: used to read
            # TASK_POLICY["intelligence-brief"] for this — that entry moved
            # to Gemini (see its own comment above) and no longer has a
            # keep_alive value or an Ollama-installed model name, so reusing
            # it here would KeyError and then try to run "gemini-flash-latest"
            # against local Ollama. This escalation genuinely wants the local
            # large model (classify-capture needs an Ollama round-trip, not a
            # cloud one, to stay in the same fast local tier it started in),
            # so it's now its own explicit policy rather than borrowed from a
            # task whose requirements have diverged.
            if task_type == "classify-capture" and not extra.get("skip_escalation"):
                needs_esc, reason = _check_escalation_needed(prompt, response_text)
                if needs_esc:
                    esc_model, esc_keep_alive, esc_timeout = MODEL_MID, "15m", 300   # 8 Dec 2026: was MODEL_LARGE (removed)
                    with _OLLAMA_LOCK:
                        esc_raw = _ollama_generate(esc_model, prompt, esc_keep_alive, esc_timeout)
                    response_text = esc_raw.get("response", "").strip()
                    model = esc_model
                    keep_alive = esc_keep_alive
                    escalated = True
                    escalation_reason = reason
                    token_info = {
                        "prompt_eval_count": esc_raw.get("prompt_eval_count"),
                        "eval_count": esc_raw.get("eval_count"),
                    }

        duration_ms = int((time.time() - t0) * 1000)
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "task_type": task_type,
            "model": model,
            "keep_alive": keep_alive,
            "duration_ms": duration_ms,
            "escalated": escalated,
            "escalation_reason": escalation_reason,
            "route_tier": route_tier,
            "route_reason": route_reason,
            "token_info": token_info,
            "prompt_len": len(prompt),
            "response_len": len(response_text),
            "success": True,
            **({"billing_tier": billing_tier, "credential": billing_key, "usd_est": round(usd_est, 6)} if billing_tier != "local" else {}),
            **({"prompt_sha": prompt_sha} if prompt_sha else {}),
        }
        _log_call(entry)
        _emit_router_span(task_type, model, duration_ms, True)
        log.info(
            "task=%s model=%s duration_ms=%d escalated=%s route_tier=%s",
            task_type, model, duration_ms, escalated, route_tier,
        )

        sent_view = ({"projection": _judgement_route.projection(safe_prompt)}
                     if policy.get("public_source_boundary") and not policy.get("unattended_audit") else {})
        if extra.get("search"):
            meta = (candidates[0].get("groundingMetadata") or {}) if candidates else {}
            ran = meta.get("webSearchQueries")
            sent_view = {"found_links": [str((c.get("web") or {}).get("uri") or "") for c in meta.get("groundingChunks") or []],
                         "searches": len(ran) if isinstance(ran, list) else None}
        result = {
            **sent_view,
            "success": True,
            "task_type": task_type,
            "model": model,
            "keep_alive": keep_alive,
            "response": response_text,
            "duration_ms": duration_ms,
            "escalated": escalated,
            "route_tier": route_tier,
            "route_reason": route_reason if route_reason else None,
            "escalation_reason": escalation_reason if escalation_reason else None,
            "token_info": token_info,
        }
        if embeddings is not None:
            result["embeddings"] = embeddings
        return result

    except urllib.error.URLError as exc:
        duration_ms = int((time.time() - t0) * 1000)
        _log_call({"ts": datetime.now(timezone.utc).isoformat(), "task_type": task_type, "model": model,
                   "duration_ms": duration_ms, "success": False, "error": str(exc),
                   "route_tier": route_tier, "route_reason": route_reason})
        log.error("task=%s model=%s route_tier=%s error=%s", task_type, model, route_tier, exc)
        return {"success": False, "task_type": task_type, "model": model, "error": str(exc),
                "duration_ms": duration_ms, "route_tier": route_tier, "route_reason": route_reason or None, **_outcome(exc)}
    except Exception as exc:  # noqa: BLE001 - top-level dispatch boundary; catches anything the specific urllib.error branch above doesn't, already logged via log.error() and returned in the response
        duration_ms = int((time.time() - t0) * 1000)
        _log_call({"ts": datetime.now(timezone.utc).isoformat(), "task_type": task_type, "model": model,
                   "duration_ms": duration_ms, "success": False, "error": str(exc),
                   "route_tier": route_tier, "route_reason": route_reason})
        log.error("task=%s model=%s route_tier=%s unexpected=%s", task_type, model, route_tier, exc)
        return {"success": False, "task_type": task_type, "model": model, "error": str(exc),
                "duration_ms": duration_ms, "route_tier": route_tier, "route_reason": route_reason or None, **_outcome(exc),
                **({"deferred": True, "outcome": exc.outcome} if isinstance(exc, _paid.PaidRefused) else {})}


# ── HTTP handler ──────────────────────────────────────────────────────────────

class RouterHandler(BaseHTTPRequestHandler):
    # BaseHTTPRequestHandler defaults to HTTP/1.0 (connection closed after
    # every response) unless told otherwise. Node's fetch (undici) pools
    # connections assuming HTTP/1.1 keep-alive by default — a long-lived
    # caller (lcars-portal's Next.js server, running for hours) could reuse
    # a pooled socket this server had already closed, surfacing as an
    # intermittent "TypeError: fetch failed" on requests after the first
    # (confirmed live 2026-08-23: direct curl, always a fresh connection,
    # never reproduced it; the recurring failures were all through the
    # portal's persistent Next.js process). Declaring HTTP/1.1 here lets
    # the client's keep-alive assumption match reality instead of racing a
    # connection the server already tore down.
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        log.debug(fmt, *args)

    def _send_json(self, code: int, body: dict | list) -> None:
        payload = json.dumps(body, ensure_ascii=False).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            if _CORS_ORIGIN:
                self.send_header("Access-Control-Allow-Origin", _CORS_ORIGIN)
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            # 2026-08-22: a slow task (captain-insight-synthesis on the old
            # 24b local model, confirmed live, real latency 168-238s
            # sometimes exceeding its own timeout) meant the caller had
            # already given up and closed its connection by the time this
            # response was ready to write -- this raised an unhandled
            # exception through socketserver's request-handling machinery,
            # logging a full traceback every time it happened rather than
            # the one-line "client already gone" this actually is. The
            # slow-task root cause is fixed separately (that task now
            # routes to Gemini), but any task type can still race a client
            # timeout in principle, so this stays as a general guard.
            log.warning("client disconnected before response could be sent")

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        if length > _MAX_BODY_BYTES:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode())
        except json.JSONDecodeError:
            return {}

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        if _CORS_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", _CORS_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path != "/health" and not self._authorised():
            self._send_json(401, {"error": "unauthorised"})
            return
        if self.path == "/api/model/status":
            self._handle_status()
        elif self.path.startswith("/api/model/recent-calls"):
            self._handle_recent_calls()
        elif self.path == "/health":
            self._send_json(200, {"status": "ok", "port": _PORT})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._authorised():
            self._send_json(401, {"error": "unauthorised"})
            return
        path = self.path.rstrip("/")

        if path == "/api/model/adhd-decompose":
            self._handle_adhd_decompose()
            return
        if path == "/api/model/intelligence-judgement":
            self._handle_judgement()
            return

        if path == "/api/model/pdb-agent":
            self._handle_agent()
            return

        if path == "/api/model/emergency-alert-digest":
            self._handle_emergency_digest()
            return

        if path == "/api/model/pdb-agent-replay":
            self._handle_agent_replay()
            return

        if path == "/api/model/" + _ollama_cloud.TASK:
            self._handle_narrative_cloud()
            return

        task_type = TASK_ROUTES.get(path)
        if task_type is None:
            self._send_json(404, {"error": f"unknown route: {path}"})
            return
        body = self._read_body()
        prompt = body.get("prompt", "")
        if not prompt:
            self._send_json(400, {"error": "prompt is required"})
            return
        result = _run_task(task_type, prompt, body)
        code = 200 if result.get("success") else 500
        self._send_json(code, result)

    def _handle_narrative_cloud(self) -> None:
        """Brief narrative via Ollama Cloud (direct API, router namespace only). One attempt, no retries.

        Gates, in order: workload must be the brief workload; personal-health default-deny; input rail and PII
        redaction before anything is sent; the client's own refusals (key, ledger, ceiling, busy, size); output rail
        on the reply. Every refusal returns without contacting the provider.
        """
        unit = _ollama_cloud.caller_unit(self.client_address, self.connection.getsockname())
        if unit != _ollama_cloud.ALLOWED_CALLER_UNIT:
            # Identity by process: only the intelligence-scheduler service may ask. A workload string is not identity.
            log.warning("ollama-cloud narrative refused a caller (unit=%s)", unit or "unknown")
            self.close_connection = True                 # the body is not read for a refused caller
            self._send_json(403, {"success": False, "code": "caller", "error": "caller not permitted"})
            return
        body = self._read_body()
        prompt = body.get("prompt", "")
        workload = body.get("workload", "")
        if not prompt:
            self._send_json(400, {"success": False, "error": "prompt is required"})
            return
        try:
            _data_policy.assert_authorised_workload(workload)
            # Data minimisation: the principal's name is removed from the outbound prompt, and any remaining
            # occurrence refuses the call. Redaction alone is not permission (privacy policy 27 Nov 2026).
            minimised = prompt.replace("Captain TJR", "the Captain")
            if re.search(r"\bTJR\b", minimised):
                raise _ollama_cloud.CloudRefused("identifier", "principal identifier present after minimisation")
            _data_policy.assert_may_leave_host(minimised, route="Ollama Cloud narrative (router)")
            safe_prompt, _redaction = secure_outbound_prompt(minimised)
            result = _ollama_cloud.generate(safe_prompt)
            check_output_rail(result["text"])
        except _ollama_cloud.CloudRefused as exc:
            log.warning("ollama-cloud narrative refused: %s", exc.code)
            self._send_json(503, {"success": False, "provider": "ollama-cloud", "code": exc.code, "error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001 - every failure returns without content; the caller falls back
            log.warning("ollama-cloud narrative failed: %s", type(exc).__name__)
            self._send_json(502, {"success": False, "provider": "ollama-cloud", "code": "failed",
                                  "error": type(exc).__name__})
            return
        self._send_json(200, {
            "success": True, "provider": "ollama-cloud", "response": result["text"], "model": result["model"],
            "token_info": {"prompt_eval_count": result["in_tokens"], "eval_count": result["out_tokens"]},
        })

    def _handle_judgement(self) -> None:
        """Root callers only, identifiers only; the router reads the records itself. See core/security/public_judgement_route.py."""
        uid = _judgement_route.caller_uid(self.client_address, self.connection.getsockname())
        if uid != 0:
            log.warning("judgement route refused a caller (uid=%s)", uid)
            self.close_connection = True                 # the body is not read for a refused caller
            self._send_json(403, {"error": "caller not permitted"})
            return
        body = self._read_body()                      # over the size cap reads as empty and is rejected below
        if not _judgement_route.enabled():
            self._send_json(403, {"error": "judgement route is off"})
            return
        try:
            prepared = _judgement_route.prepare(body)
        except Exception as exc:  # noqa: BLE001 - anything that prevents preparation refuses the request
            reason = str(exc) if isinstance(exc, _judgement_route.Rejected) else f"could not prepare ({type(exc).__name__})"
            log.warning("judgement route rejected a request: %s", reason)
            self._send_json(400, {"error": reason})
            return
        prompt, refs = _judgement_route.build_prompt(prepared)
        result = _run_task(_judgement_route.TASK, prompt,
                           {"event_ids": list(refs.values()), "minimised": prepared["minimised"]})
        if result.get("success"):
            _judgement_route.record_outputs(result.get("response", ""))
            result["refs"] = refs
            result["dropped"] = prepared["dropped"]
        self._send_json(200 if result.get("success") else 500, result)

    def _handle_agent(self) -> None:
        """Root callers only; identifiers and permitted official addresses only. See core/security/public_agent_route.py."""
        if _judgement_route.caller_uid(self.client_address, self.connection.getsockname()) != 0:
            self.close_connection = True                 # the body is not read for a refused caller
            self._send_json(403, {"error": "caller not permitted"})
            return
        body = self._read_body()
        if not _agent_route.enabled():
            self._send_json(403, {"error": "agent route is off"})
            return
        mandate, held_to = None, {}
        if _mandate_required():                       # before anything is read, fetched or sent for this request
            try:
                body = dict(body)
                mandate = _Mandate(str(body.pop("mandate_id", "")), str(body.pop("purpose", "")))
                held_to = {"brief": mandate.brief()}      # the question comes from the approved record, never from the caller
            except Exception as exc:  # noqa: BLE001 - no established authority, no research
                log.warning("agent route refused without a live mandate: %s", type(exc).__name__)
                self._send_json(403, {"error": f"mandate refused: {str(exc)[:200]}"})
                return
        try:
            prepared = _agent_route.prepare(body, **held_to)
        except Exception as exc:  # noqa: BLE001 - anything that prevents preparation refuses the request
            reason = str(exc) if isinstance(exc, _agent_route.Rejected) else f"could not prepare ({type(exc).__name__})"
            log.warning("agent route rejected a request: %s", reason)
            self._send_json(400, {"error": reason})
            return
        if prepared["stage"] == "search":
            self._send_json(200, self._agent_search(prepared, mandate))
            return
        stage, refs = prepared["stage"], {}
        if stage == "learn":
            prompt = _agent_route.learn_prompt(prepared)
        elif stage == "synthesise":
            prompt = _agent_route.synthesis_prompt(prepared)
        elif stage == "hypothesise":
            prompt = _agent_route.hypothesis_prompt(prepared)
        else:
            prompt, refs = _agent_route.build_prompt(prepared)
        extra = {"event_ids": list(prepared["records"]), "prepared": prepared}
        stronger = ({"model": _agent_route.PRO_MODEL}
                    if stage in _agent_route.PROFILE_STAGES.get(prepared.get("profile"), ()) else {})
        route = {"route": "paid"}
        if _paid.required():                                           # which tier this stage is configured to use
            try:
                route = _paid.stage_route(stage)
                if route["route"] == "deterministic":
                    raise _paid.PaidRefused(f"deferred, stage {stage} is configured to call no model")
                if route["route"] == "local" and (len(prompt) > route["max_chars"] or _data_policy.is_cloud_hosted_model(route["model"])):
                    raise _paid.PaidRefused(f"deferred, stage {stage} cannot run on the configured local model")
            except _paid.PaidRefused as exc:
                self._send_json(500, {"success": False, "deferred": True, "error": str(exc)})
                return
        if route["route"] in ("local", "free"):                        # nothing paid, so nothing to reserve
            result = _run_task(_agent_route.TASK, prompt, extra,
                               **({"local_model": route["model"]} if route["route"] == "local" else {"free_only": True}))
        elif mandate:                                                  # one reservation, one call: no fallback model
            result = mandate.model_task(prompt, {**extra, **stronger})
            if result.get("refused"):
                self._send_json(403, {"error": result["error"]})
                return
        else:
            result = _run_task(_agent_route.TASK, prompt, {**extra, **stronger})
            # quota or availability: the faster model rather than nothing. Not after a refusal's flags: one refusal, no second call.
            if stronger and not result.get("success") and not (_paid.caps() or _paid.closed()):
                result = _run_task(_agent_route.TASK, prompt, extra)
        if result.get("success"):
            reply = str(result.get("response") or "").strip()
            _agent_route.record_output(reply)
            if mandate:
                _agent_route.bind_reply(reply, mandate.id)
            _agent_route.record_refs(reply, refs)
            # what this reply answered: challenge -> the analyst's draft; revise -> that same draft; verify -> the analysis it checked
            _agent_route.remember_reply(reply, prepared.get("parent", "") if stage == "revise" else prepared.get("draft", ""))
            result["evidence"] = _agent_route.evidence_view(prepared, refs) if refs else {}
            result["dropped"] = prepared["dropped"]
        self._send_json(200 if result.get("success") else 500, result)

    def _agent_search(self, prepared: dict, mandate=None) -> dict:
        """One search per question; only addresses leave this function, never the provider's summary."""
        found: list[str] = []
        ran_total, capped, unreported, tokens, result_model = 0, "", False, {}, None
        unreported_failure = False
        provider = _agent_route.search_provider()
        checked = None
        queries = prepared["queries"]
        if mandate and provider != "tavily":             # grounded search has no per-mandate accounting
            queries, capped = [], "mandate refused: no accounted search provider"
        if _paid.closed() and provider != "tavily":      # no count is touched and nothing is dispatched
            queries, capped = [], "refused: grounded search is closed, its fees are not accounted"
        if _paid.required() and not mandate:             # the questions derive from internal priorities: only a mandate approves them
            queries, capped = [], "paid authority: deferred, no mandate approves sending these search questions to an external provider"
        if provider == "tavily" and len(queries) > 1:
            # every question still gets its own input-rail check; they run side by side (the rail waits on a local model, about 20 s each)
            # instead of one after another. A blocked or failed check is acted on at that question's turn below, exactly as before.
            def rail(text: str):
                try:
                    check_input_rail(text)
                except Exception as exc:  # noqa: BLE001 - acted on in the loop: nothing is sent for this question
                    return exc
                return None
            with _OLLAMA_LOCK, concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                checked = list(pool.map(rail, queries))
        for index, question in enumerate(queries):
            if provider == "tavily":
                # the same rails, redaction and audit record as a model call: no record, no send
                try:
                    with _OLLAMA_LOCK:
                        if checked is None:
                            check_input_rail(question)
                        elif checked[index] is not None:
                            raise checked[index]
                        redaction = redact_pii(question, preserve_entities=_judgement_route.PRESERVE)
                        _agent_route.audit(prepared, redaction.redacted_text, redaction.findings)
                except Exception as exc:  # noqa: BLE001 - any failure of the checks means nothing is sent
                    capped = f"search question not sent ({type(exc).__name__})"
                    break
                question = redaction.redacted_text
            if provider == "tavily" and ran_total + _agent_route.TAVILY_MAX_CREDITS > _agent_route.TAVILY_RUN_CREDITS:
                capped = capped or "run credit allowance reached"       # the worst case of the next request is checked before it is sent
                break
            reservation = None
            if mandate:
                try:
                    mandate.records.check_text(mandate.id, question)
                    reservation = mandate.reserve("tavily", "primary", _agent_route.TAVILY_MAX_CREDITS)
                except mandate.api.Refused as exc:
                    capped = capped or f"mandate refused: {exc}"
                    break
            try:
                _agent_route.reserve_search(provider)                    # no room or no count: no request
            except _agent_route.Rejected as exc:
                capped = str(exc)
                if reservation:
                    mandate.api.release(reservation)
                break
            if provider == "tavily":
                try:
                    with _booked_if_raised(mandate, reservation):
                        addresses, credits = _agent_route.tavily_links(question, os.environ.get(_agent_route.TAVILY_KEY_ENV, ""),
                                                                       domains=_agent_route.sector_domains(question) or None)
                except _agent_route.Rejected as exc:
                    capped = str(exc)
                    if reservation:
                        mandate.book(reservation, None, _search_failure(exc))
                    _agent_route.settle_search(_agent_route.TAVILY_MAX_CREDITS, provider)    # the month and day ledgers carry the same estimate
                    ran_total += _agent_route.TAVILY_MAX_CREDITS         # outcome unknown: counted at the most it could have used, as an estimate
                    unreported_failure = True
                    continue                                             # the credit stays reserved: it may have been used
                _agent_route.settle_search(credits, provider)          # the credits the provider reports, not the number of requests
                if reservation:
                    mandate.book(reservation, credits)
                ran_total += credits
                usable = [x for x in dict.fromkeys(_agent_route.resolve_found(a, prepared["blocked"]) for a in addresses) if x and x not in found]
                if len(usable) < 2 and _agent_route.sector_domains(question) and ran_total + _agent_route.TAVILY_MAX_CREDITS <= _agent_route.TAVILY_RUN_CREDITS:
                    # the authorities had little: refine once across the open web (same screened question, same accounting)
                    second, reserved = None, True
                    if mandate:
                        try:
                            second = mandate.reserve("tavily", "primary", _agent_route.TAVILY_MAX_CREDITS)
                        except mandate.api.Refused as exc:
                            capped, reserved = f"mandate refused: {exc}", False
                    try:
                        if reserved:
                            _agent_route.reserve_search(provider)
                    except _agent_route.Rejected as exc:
                        capped, reserved = str(exc), False               # nothing was sent
                        if second:
                            mandate.api.release(second)
                    if reserved:
                        try:
                            with _booked_if_raised(mandate, second):
                                more, credits = _agent_route.tavily_links(question, os.environ.get(_agent_route.TAVILY_KEY_ENV, ""))
                        except _agent_route.Rejected as exc:
                            capped = str(exc)
                            if second:
                                mandate.book(second, None, _search_failure(exc))
                            _agent_route.settle_search(_agent_route.TAVILY_MAX_CREDITS, provider)
                            ran_total += _agent_route.TAVILY_MAX_CREDITS  # outcome unknown: counted at the most it could have used
                            unreported_failure = True
                        else:
                            _agent_route.settle_search(credits, provider)
                            if second:
                                mandate.book(second, credits)
                            ran_total += credits
                            addresses = [*addresses, *more]
            else:
                result = _run_task(_agent_route.TASK, _agent_route.search_prompt(question), {"prepared": prepared, "search": True})
                if not result.get("success"):
                    # dispatched, outcome unknown: the reservation stands and is reported as an estimate, never as zero searches
                    ran_total += _agent_route.SEARCH_RESERVE
                    capped = "search failed after dispatch; counted at the reservation and stopped"
                    unreported = True
                    break
                result_model = result.get("model") or result_model
                _agent_route.settle_search(result.get("searches"), provider)
                for key in ("prompt_eval_count", "eval_count", "thoughts_token_count", "total_token_count"):
                    tokens[key] = tokens.get(key, 0) + int((result.get("token_info") or {}).get(key) or 0)
                tokens["model_version"] = (result.get("token_info") or {}).get("model_version") or tokens.get("model_version")
                if result.get("searches") is None:
                    # not reported: the whole reservation stays counted as an estimate, and nothing more is sent this call
                    ran_total += _agent_route.SEARCH_RESERVE
                    capped = "search usage not reported; counted at the reservation and stopped"
                    unreported = True
                else:
                    ran_total += result["searches"]
                addresses = result.get("found_links", [])
            links = (_agent_route.resolve_found(x, prepared["blocked"]) for x in addresses)
            found += [x for x in dict.fromkeys(links) if x and x not in found][:_agent_route.PER_QUESTION]
            if unreported:
                break
        _agent_route.remember_found(found)
        return {"success": True, "response": "searched", "evidence": {}, "found": found, "searches": ran_total, "capped": capped,
                "searches_estimated": unreported or unreported_failure, "token_info": tokens or None, "model": result_model}

    def _handle_emergency_digest(self) -> None:
        """Root callers only, identifiers only; the router reads the records itself. See core/security/public_digest_route.py."""
        if _judgement_route.caller_uid(self.client_address, self.connection.getsockname()) != 0:
            self.close_connection = True                 # the body is not read for a refused caller
            self._send_json(403, {"error": "caller not permitted"})
            return
        try:
            prompt = _digest_route.build_prompt(self._read_body(), _judgement_route.read_rows)
        except _digest_route.Rejected as exc:
            self._send_json(400, {"error": str(exc)})
            return
        result = _run_task(_digest_route.TASK, prompt, {})
        self._send_json(200 if result.get("success") else 500, result)

    def _handle_agent_replay(self) -> None:
        """Root callers only, and only while PDB_AGENT_REPLAY_ENABLED=1 (set for a replay session, then removed). Re-sends ONE prompt this router
        itself kept (owner-only, already screened, redacted and audited when first sent) to the same model and key at a different reasoning
        level, to compare quality, latency and cost. The caller names the prompt by its sha256 and the level; nothing else is accepted, so it
        cannot send a new prompt. Booked in the spend ledger (ceiling applies); no retry."""
        if _mandate_required() or _paid.closed():     # a replay is metered and belongs to no mandate
            self.close_connection = True
            self._send_json(403, {"error": "mandate refused: replay is not a commissioned stage"})
            return
        if os.environ.get("PDB_AGENT_REPLAY_ENABLED") != "1" or _judgement_route.caller_uid(self.client_address, self.connection.getsockname()) != 0:
            self.close_connection = True
            self._send_json(403, {"error": "replay not enabled for this caller"})
            return
        try:
            body = self._read_body()
            sha, level = str(body["sha"]), str(body["thinking_level"])
            if not re.fullmatch(r"[0-9a-f]{64}", sha) or level not in ("minimal", "low", "medium", "high"):
                raise ValueError("bad request")
            prompt = (_agent_route.agent_dir() / "prompts" / f"{sha}.txt").read_text(encoding="utf-8")
        except (OSError, ValueError, KeyError, TypeError):
            self._send_json(400, {"error": "unknown prompt or level"})
            return
        policy = {**TASK_POLICY["pdb-agent"], "thinking_level": level, "task": "pdb-agent-replay"}
        started = time.time()
        try:
            raw, tier, key_env = _gemini_call_tiered(policy["model"], prompt, policy["timeout"], policy)
        except Exception as exc:  # noqa: BLE001 - reported to the caller, never retried
            self._send_json(500, {"error": f"{type(exc).__name__}: {str(exc)[:200]}"})
            return
        usage = raw.get("usageMetadata", {})
        info = {"prompt_eval_count": usage.get("promptTokenCount"), "eval_count": usage.get("candidatesTokenCount"),
                "thoughts_token_count": usage.get("thoughtsTokenCount"), "model_version": raw.get("modelVersion")}
        usd = _spend_add("pdb-agent-replay", key_env, tier, policy["model"], info,
                         **({"hold": raw.pop("_hold")} if "_hold" in raw else {}))
        parts = ((raw.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        self._send_json(200, {"response": "".join(p.get("text", "") for p in parts).strip(), "token_info": info, "usd_est": round(usd, 6),
                              "seconds": round(time.time() - started, 1), "thinking_level": level})

    def _authorised(self) -> bool:
        if not _AUTH_TOKEN:
            return True
        return self.headers.get("Authorization", "") == f"Bearer {_AUTH_TOKEN}"

    def _handle_adhd_decompose(self) -> None:
        """POST /api/model/adhd-decompose — {"task": str} -> {"action": str|null}.

        Distinct body/response shape from the generic prompt routes because
        this mirrors TaskDecomposer._model_router's existing contract
        (task_decomposition.py) rather than the {"prompt"}/{"response"}
        convention used everywhere else in this router.

        Mission 4: optional `posture` (Ready Room's ReadyRoomPosture)
        conditions the prompt only — the response stays the same single
        string field. It may come back prefixed "CLARIFY: " (ambiguous
        task — model wants one clarifying question) or "REGULATE: "
        (PROTECT/RECOVER/RESET only — model judges rest is a better answer
        than an action). Callers that don't check for these prefixes just
        treat them as the micro-action text, which degrades acceptably.
        """
        body = self._read_body()
        task_text = (body.get("task") or "").strip()[:2000]
        if not task_text:
            self._send_json(400, {"error": "task is required"})
            return
        mode = body.get("mode") or "first"
        previous_action = (body.get("previous_action") or "").strip()[:500]
        # Mission 4: Ready Room's own ReadyRoomPosture, passed through
        # as-is (this endpoint doesn't re-derive it, same boundary as the
        # rest of this router's proxy handlers). Presence of the key (not
        # just its value) is also the opt-in signal for CLARIFY — see
        # _ADHD_DECOMPOSE_CLARIFY_SUFFIX.
        is_ready_room_caller = "posture" in body
        posture = (body.get("posture") or "").strip().upper()[:20]
        prompt = f"{_ADHD_DECOMPOSE_SYSTEM_PROMPT}\n\nTask: {task_text}"
        if mode == "smaller" and previous_action:
            prompt += f"\n\nFirst action given: {previous_action}{_ADHD_DECOMPOSE_SMALLER_SUFFIX}"
        elif mode == "another" and previous_action:
            prompt += f"\n\nFirst action given: {previous_action}{_ADHD_DECOMPOSE_ANOTHER_SUFFIX}"
        if is_ready_room_caller:
            prompt += _ADHD_DECOMPOSE_CLARIFY_SUFFIX
        if posture in _LOW_CAPACITY_POSTURES:
            prompt += _ADHD_DECOMPOSE_LOW_CAPACITY_SUFFIX.format(posture=posture)
        result = _run_task("adhd-decompose", prompt, body)
        if not result.get("success"):
            self._send_json(502, {"action": None, "error": result.get("error")})
            return
        self._send_json(200, {"action": result.get("response") or None})

    def _handle_status(self) -> None:
        ps = _ollama_status()
        tags = _ollama_tags()
        loaded = []
        for m in ps.get("models", []):
            loaded.append({
                "name": m.get("name"),
                "size_vram": m.get("size_vram"),
                "expires_at": m.get("expires_at"),
            })
        available = [m.get("name") for m in tags.get("models", [])]
        calls = _recent_calls(5, include_direct=False)
        avg_ms = None
        if calls:
            times = [c.get("duration_ms", 0) for c in calls if c.get("success")]
            avg_ms = int(sum(times) / len(times)) if times else None
        failed = sum(1 for c in calls if not c.get("success"))
        # Expose the live routing policy so the UI renders the real task→model
        # mapping instead of a hardcoded copy that drifts (MSN-0351). Order is
        # preserved from TASK_POLICY's declaration order.
        routing_policy = [
            {
                "task_type": name,
                "model": policy["model"],
                "keep_alive": policy.get("keep_alive", "n/a"),
            }
            for name, policy in TASK_POLICY.items()
        ]
        self._send_json(200, {
            "ollama_url": _OLLAMA_BASE,
            "ollama_reachable": "error" not in ps,
            "loaded_models": loaded,
            "available_models": available,
            "router_port": _PORT,
            "log_file": str(_LOG_FILE),
            "recent_avg_ms": avg_ms,
            "recent_failed": failed,
            "routing_policy": routing_policy,
        })

    def _handle_recent_calls(self) -> None:
        import urllib.parse
        qs = urllib.parse.urlparse(self.path).query
        params = dict(urllib.parse.parse_qsl(qs))
        n = int(params.get("n", 20))
        self._send_json(200, {"calls": _recent_calls(n)})


# ── Entrypoint ────────────────────────────────────────────────────────────────

def main() -> int:
    if _ollama_cloud.load_key_from_held_path():
        log.warning("ollama-cloud narrative key loaded for this process")
    # Load .env from repo root or platform-runtime
    _load_dotenv()
    log.info("Model Router starting on %s:%d", _HOST, _PORT)
    log.info("Ollama base: %s", _OLLAMA_BASE)
    log.info("Call log: %s", _LOG_FILE)
    # ThreadingHTTPServer (not plain HTTPServer): the plain server processes
    # one connection at a time with a small OS backlog — a single slow job
    # (classify-document/summarise-document routinely take 50-90s per the
    # call log) blocked every other caller behind it, and once the backlog
    # filled, new connections were refused outright rather than queued
    # (confirmed live: Ready Room's adhd-decompose calls threw "TypeError:
    # fetch failed" from Node's fetch — undici's wording for a refused/reset
    # connection, not a timeout — while the scheduler's periodic jobs were
    # mid-request). Threaded so concurrent callers get their own thread;
    # Ollama itself still serializes generate() calls internally, so this
    # doesn't overload the model, it just stops the HTTP layer from
    # rejecting connections while one caller waits.
    #
    # Threading alone doesn't fix bursts, though: ThreadingHTTPServer still
    # inherits socketserver's default listen() backlog of 5. A burst of
    # concurrent callers (morning brief's multiple pipeline stages, daily
    # digest, XO, etc. all landing in the same window) filled that backlog
    # and the kernel reset the excess connections outright — seen live as
    # "Model Router unavailable: Connection reset by peer" even though the
    # router process was healthy and just busy. Raised to give bursts room
    # to queue instead of being dropped.
    ThreadingHTTPServer.request_queue_size = 128
    server = ThreadingHTTPServer((_HOST, _PORT), RouterHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def _load_dotenv() -> None:
    """2026-08-29: migrated onto core/platform/configuration_service.py's
    load_dotenv_files() (see tools/check_config_loaders.py) — was a
    hand-rolled copy of the same loop."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from core.platform.configuration_service import load_dotenv_files

    load_dotenv_files([repo_root / ".env", repo_root / "platform-runtime" / ".env"])


if __name__ == "__main__":
    sys.exit(main())
