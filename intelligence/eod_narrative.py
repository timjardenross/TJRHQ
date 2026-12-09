"""EOD narrative through the existing authorised narrative route (flag EOD_NARRATIVE_V1, default OFF).

No new provider and no new allowance. It calls the same LLMProvider.generate the morning brief uses; the cloud route is used only
when the scheduler's existing OLLAMA_CLOUD_NARRATIVE flag is on AND an event passes the existing cloud eligibility gate
(brief_generator.cloud_eligible_event). Accounting, caller authorisation, reservation and back-off stay in the existing route.
Any failure or empty answer returns None, and the EOD keeps its deterministic content (fallback). A successful model call is not
evidence of adequate intelligence coverage; that is reported separately by the caller.
"""
from __future__ import annotations

import logging
import os
from types import SimpleNamespace

log = logging.getLogger(__name__)

FLAG = "EOD_NARRATIVE_V1"
MAX_CHARS = 700
MIN_EVENTS = 1


def enabled() -> bool:
    return os.getenv(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def _as_eligibility_view(event: dict):
    return SimpleNamespace(source_name=event.get("source_name") or "", title=event.get("title") or event.get("raw_title") or "",
                           summary=event.get("summary") or event.get("raw_summary") or "",
                           canonical_url=event.get("canonical_url") or event.get("url") or "")


def eligible_events(events: list[dict]) -> list[dict]:
    from intelligence.brief.brief_generator import cloud_eligible_event
    return [e for e in events if cloud_eligible_event(_as_eligibility_view(e))]


def build_prompt(events: list[dict]) -> str:
    lines = []
    for e in events[:12]:
        title = (e.get("title") or e.get("raw_title") or "").strip()
        source = (e.get("source_name") or "").strip()
        lines.append(f"- {title} ({source})")
    return ("Write two or three plain sentences summarising what changed today, using only the items below. Do not add facts, "
            "names or numbers that are not in the list. Do not give advice.\n" + "\n".join(lines))


def generate(events: list[dict], provider=None, *, cloud_flag: bool | None = None) -> str | None:
    """Narrative text, or None (deterministic EOD stands). provider: an LLMProvider (injected in tests)."""
    if not enabled():
        return None
    eligible = eligible_events(events)
    if len(eligible) < MIN_EVENTS:
        return None           # nothing eligible: no call at all
    if provider is None:
        from intelligence.brief.llm_provider import LLMProvider
        provider = LLMProvider()
    if cloud_flag is None:
        from intelligence.brief import llm_provider as lp
        cloud_flag = lp._ollama_cloud_enabled()
    try:
        text, _provider_name = provider.generate(build_prompt(eligible), cloud_eligible=bool(cloud_flag), local_only=not cloud_flag)
    except Exception as exc:  # noqa: BLE001 - narrative is additive; the deterministic EOD stands
        log.warning("[eod-narrative] generation failed, deterministic EOD kept: %s", type(exc).__name__)
        return None
    text = (text or "").strip()
    if not text:
        return None
    return text[:MAX_CHARS]
