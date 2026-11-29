"""
Daily Digest — platform-domain narrative for Telegram delivery.

2026-09 (Briefs canonical uplift, Section 26): this module used to also
blend the OSINT/world brief's own executive_snapshot/themes into this same
LLM call — a second, independent re-synthesis of the canonical brief's
content, which is exactly the "second interpretation of the same morning"
BRIEFS_CANONICAL_UPLIFT.md eliminates. The OSINT/intelligence posture is now
rendered deterministically from the canonical intelligence_briefs row (see
intelligence/brief/render.py, used by captains_brief.py's
generate_morning_brief() directly) and is no longer an input here.

This module's only remaining job: synthesise the platform's own
multi-domain events (health/engineering/learning/opportunities/
operational_intelligence — core/platform/event_bus.py's poll_events(), the
same call core/context-assembly/context_service.py's /brief/full endpoint
makes for the Captain's Brief Workbench) plus individual HIGH/MEDIUM
intelligence_events signals into one educational narrative. The CVE-shaped
classify/rank pipeline is the wrong shape for a health or engineering
event, so these are never forced through it — instead reused verbatim via
assemble_captain_brief_document(), the same domain-grouping engine System B
already runs.

Persists nothing itself. Never raises — degrades to None on any failure so
a caller's existing per-domain formatting still works.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from core.platform.captain_brief_orchestrator import assemble_captain_brief_document
from core.platform.event_bus import CAPTAIN_BRIEF_COLUMNS, poll_events
from intelligence import attribution
from intelligence.brief.domains_view import _readable_text
from intelligence.brief.llm_provider import LLMProvider

log = logging.getLogger(__name__)

_OFF = {"0", "false", "no", "off"}

_llm = LLMProvider()

_DOMAIN_SECTIONS = (
    ("Health", "health"),
    ("Engineering", "engineering"),
    ("Learning", "learning"),
    ("Opportunities", "opportunities"),
    ("Operational Intelligence (platform)", "operational_intelligence"),
)


_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


def _unwrap_if_json(text: str) -> str:
    """Defense-in-depth: this narrative is requested as plain paragraphs
    (see the prompt built below), but the shared LLMProvider pipeline
    (intelligence/brief/llm_provider.py) is also used by brief_generator.py,
    which DOES want JSON — confirmed live 2026-08-23 that a Model Router
    outage made this exact path return raw ResilienceBrief JSON
    (executive_snapshot/bottom_line/etc) instead of prose, because this
    caller had no unwrap step. The root cause is fixed in llm_provider.py's
    Stage 4 prompt, but an LLM can still ignore instructions — this is the
    backstop so a recurrence degrades to readable text instead of a raw
    JSON dump reaching Captain TJR's Telegram."""
    stripped = text.strip()
    if not stripped.startswith(("{", "```")):
        return text
    match = _JSON_BLOCK_RE.search(stripped)
    if not match:
        return text
    try:
        data = json.loads(match.group())
    except (json.JSONDecodeError, TypeError):
        return text
    if not isinstance(data, dict):
        return text
    parts = []
    for key in ("executive_snapshot", "bottom_line"):
        val = data.get(key)
        if val:
            parts.append(str(val))
    themes = data.get("emerging_themes")
    if themes:
        parts.append("Themes: " + ", ".join(str(t) for t in themes[:5]))
    if not parts:
        # Unrecognised JSON shape — better to say nothing than show raw JSON.
        log.warning("[daily_digest] LLM returned unrecognised JSON shape, discarding")
        return ""
    return " ".join(parts)


def _format_domain_events(doc) -> str:
    """Plain-text rollup of the platform's own multi-domain events, grouped
    by section, for the LLM prompt. Only non-empty sections are included —
    an all-empty digest is a real, common state (see BriefView.tsx's own
    "No New Signals" handling), not something to pad with invented content."""
    blocks = []
    for label, attr in _DOMAIN_SECTIONS:
        items = getattr(doc, attr, None) or []
        if not items:
            continue
        # The event's readable text (recommendation, else description) — never
        # `_routing_reason`, the Attention Engine's internal scoring/aggregation
        # trail (see domains_view._readable_text). `CaptainBriefItem.reason` was
        # renamed `_routing_reason`; this still read `.reason` and raised
        # AttributeError whenever any domain section had items (TJRHQ#398).
        texts = [t for t in (_readable_text(i) for i in items[:10]) if t]
        if not texts:
            continue
        lines = "\n".join(f"- {t}" for t in texts)
        blocks.append(f"{label}:\n{lines}")
    return "\n\n".join(blocks)


def _format_signal_events(signals: list[dict]) -> str:
    """Plain-text rollup of individual HIGH/MEDIUM intelligence_events
    (captains_brief.py's _get_recent_signals) for the LLM prompt. These used
    to render as their own raw 📡 headline-dump block in the morning brief,
    separate from this narrative — Captain feedback 2026-08-26: fold them
    in as one synthesized daily summary instead of two competing sections."""
    picked = [s for s in signals if s.get("risk_rating") in ("HIGH", "MEDIUM")][:8]
    if not picked:
        return ""
    lines = []
    for s in picked:
        title = s.get("raw_title") or "—"
        summary = attribution.row_prompt_summary(s).strip()
        lines.append(f"- [{s.get('risk_rating')}] {title}" + (f" — {summary}" if summary else ""))
    return "Individual news signals (highest-ranked first):\n" + "\n".join(lines)


def build_daily_digest(hours: int = 24, signals: list[dict] | None = None) -> str | None:
    """
    signals: optional raw HIGH/MEDIUM intelligence_events (same shape as
    captains_brief.py's _get_recent_signals) to fold into the narrative
    instead of rendering as a separate raw headline-dump block.
    Returns one educational narrative covering every platform domain
    actually represented, or None if there's nothing to synthesise or the
    LLM chain is unavailable. Never raises. Does NOT cover the OSINT/world
    intelligence picture — see this module's docstring.
    """
    since = datetime.now(timezone.utc) - timedelta(hours=hours)

    try:
        events = poll_events(since=since, limit=200, columns=CAPTAIN_BRIEF_COLUMNS)
    except Exception as exc:  # noqa: BLE001 - best-effort events poll, already logged; caller falls back to an empty event list
        log.warning("[daily_digest] poll_events failed: %s", exc)
        events = []

    doc = None
    if events:
        try:
            doc = assemble_captain_brief_document(events)
        except Exception as exc:  # noqa: BLE001 - best-effort document assembly, already logged; caller falls back to empty domain_text
            log.warning("[daily_digest] assemble_captain_brief_document failed: %s", exc)

    domain_text = _format_domain_events(doc) if doc else ""
    signal_text = _format_signal_events(signals or [])

    if not domain_text and not signal_text:
        return None

    parts: list[str] = []

    # Public-source news signals: the one input that may use the cloud tier (Gemini Flash-Lite via
    # the normal chain, Mistral pipeline skipped). generate() still keeps any prompt that looks like
    # personal health content on this host. BRIEF_SIGNAL_NARRATIVE_CLOUD=0 restores local-only.
    if signal_text:
        cloud_ok = os.getenv("BRIEF_SIGNAL_NARRATIVE_CLOUD", "1").strip().lower() not in _OFF
        part = _synthesise(
            "Write today's educational news digest for Captain TJR from the individual news "
            "signals below — a few short paragraphs, plain language, explain why the notable "
            "ones matter for the Captain rather than listing them.\n\n" + signal_text,
            local_only=not cloud_ok,
            use_mistral_pipeline=False,
        )
        if part:
            parts.append(part)

    # Platform-domain events (health, capacity, engineering...) never leave this host.
    if domain_text:
        part = _synthesise(
            "Write today's educational platform digest for Captain TJR from the platform events "
            "below — a few short paragraphs, plain language, explain why things matter, not just "
            "what happened. Cover every domain actually present; don't force a section for a "
            "domain with no input.\n\n" + domain_text,
            local_only=True,
        )
        if part:
            parts.append(part)

    if not parts:
        return None
    log.info("[daily_digest] narrative generated (%d part(s))", len(parts))
    return "\n\n".join(parts)


def _synthesise(prompt: str, *, local_only: bool, use_mistral_pipeline: bool = True) -> str | None:
    """One LLM call; None on any failure so the caller falls back to the deterministic block."""
    try:
        text, provider = _llm.generate(prompt, use_mistral_pipeline=use_mistral_pipeline, local_only=local_only)
    except Exception as exc:  # noqa: BLE001 - best-effort LLM synthesis, already logged; caller treats None as 'digest unavailable'
        log.warning("[daily_digest] LLM synthesis failed: %s", exc)
        return None
    if not text:
        return None
    text = _unwrap_if_json(text)
    if text:
        log.info("[daily_digest] narrative part generated via %s", provider)
    return text or None
