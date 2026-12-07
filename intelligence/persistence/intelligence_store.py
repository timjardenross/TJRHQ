"""
Persistence layer for the OR Intelligence Agent.
Thin wrapper over the existing Supabase PostgREST pattern used throughout
the platform (mirrors tools/supabase/client.py conventions).
"""

import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from core.platform.priority_engine import PriorityInputs, PriorityScore, score_event
from intelligence import attribution
from intelligence.alert_source_controls import blocked_sources, current_alerts

if TYPE_CHECKING:
    from core.llm.provider_chain import LLMCallResult
from intelligence import collection_permissions as permissions
from intelligence.config import SUPABASE_KEY, SUPABASE_URL
from intelligence.models import (
    RankedEvent,
    ResilienceBrief,
    SourceHealth,
    SourceRecord,
)
from intelligence.provenance import merge_verification_record, provenance_row_fields

# Mirrors AttentionThresholds.delayed_importance_floor (default 40). Events
# below this land in NEVER_INTERRUPT or SHOULD_SIMPLY_BE_REMEMBERED and carry
# no actionable priority signal — scoring them with placeholder weights would
# only produce misleading near-zero totals. CAN_BE_DELAYED and above are the
# tiers that matter for ranking (MSN-0306 wiring contract).
_PRIORITY_SCORING_IMPORTANCE_FLOOR = 40

log = logging.getLogger(__name__)


def _headers() -> dict:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _post(table: str, payload: dict, on_conflict: str | None = None) -> dict | None:
    if not SUPABASE_URL or not SUPABASE_KEY:
        log.warning("Supabase not configured — skipping persist for %s", table)
        return None

    url = f"{SUPABASE_URL}/rest/v1/{table}"
    if on_conflict:
        url += f"?on_conflict={on_conflict}"
    headers = _headers()
    prefer = "return=representation,resolution=merge-duplicates"
    headers["Prefer"] = prefer

    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
            result = json.loads(resp.read())
            return result[0] if isinstance(result, list) else result
    except urllib.error.HTTPError as exc:
        # 2026-08-09: str(exc) alone ("HTTP Error 400: Bad Request") gave no
        # way to diagnose why ~20 events/day were silently failing to
        # persist -- the actual reason (constraint violation, bad column
        # value, etc.) is in the response body, which this was discarding.
        detail = exc.read().decode("utf-8", errors="replace")
        log.error("Supabase insert failed (%s): HTTP %s: %s", table, exc.code, detail)
        return None
    except Exception as exc:  # noqa: BLE001 - generic Supabase insert wrapper — caller sees None and handles it; every failure mode (network, timeout, bad payload) is already logged
        log.error("Supabase insert failed (%s): %s", table, exc)
        return None


def patch_row(table: str, match: str, payload: dict) -> dict:
    """PATCH (update) rows matching a PostgREST filter (e.g. 'event_id=eq.<uuid>').

    Returns the updated row (representation) or {} on failure/misconfig. Used by
    the Phase A workflow repository (SupabaseRepository)."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        log.warning("Supabase not configured — skipping patch for %s", table)
        return {}

    url = f"{SUPABASE_URL}/rest/v1/{table}?{match}"
    headers = _headers()
    headers["Prefer"] = "return=representation"
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="PATCH")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
            result = json.loads(resp.read())
            return result[0] if isinstance(result, list) and result else (result or {})
    except Exception as exc:  # noqa: BLE001 - generic Supabase patch wrapper — caller sees {} and handles it; already logged
        log.error("Supabase patch failed (%s): %s", table, exc)
        return {}


def _publish_core_event(event_type: str, **kwargs) -> None:
    """SUOC Wave 3/MSN-0210K: thin-index mirror into the shared Event Bus
    (core_events). Best-effort, non-blocking — never raises, never affects
    intelligence_events/intelligence_briefs persistence, which remains the
    real source of truth for this domain exactly as before."""
    try:
        import sys
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from core.platform.event_bus import publish_event
        publish_event(event_type, domain="operational-resilience-intelligence", source="intelligence_store", **kwargs)
    except Exception as exc:  # noqa: BLE001 - best-effort event-bus publish; a bus outage must never block the underlying persistence operation
        log.debug("[intelligence_store] Failed to publish %s event: %s", event_type, exc)


# Part 2 of the 2026-08-09 Telegram usefulness + outage-alerts design
# (.claude/skills/bot-reviews/fixes-2026-08-09/telegram-usefulness-and-outage-alerts-design.md
# §2.3): live 30-day query against intelligence_events showed rank_score
# never crosses a usable threshold for outage-classified events (max 52.2
# in the sample), so the existing INTERRUPT_NOW path structurally never
# fires for this event type -- real severe outages sat silently with no
# push. customer_impact='high' is the field that actually encodes severity
# (keyword-evidenced critical/severe/widespread language only, 5% of
# events); confidence>=0.65 is a minimum-corroboration floor chosen from
# the same data (11/15 genuine severe events over 30 days would have
# fired at this floor, ~1 push every 2.7 days -- a sustainable cadence).
_OUTAGE_EVENT_TYPES = frozenset({"technology_outage", "telecom_outage"})
_OUTAGE_CUSTOMER_IMPACT_FLOOR = "high"
_OUTAGE_CONFIDENCE_FLOOR = 0.65

# 2026-08-10 fix (XO product review of this feature's first week): the three
# gates above alone let one real misclassification through — a political/
# regulatory story ("Trump wants 'fair treatment' ... Labor's levy on tech
# giants") landed on event_type='technology_outage' (root cause: bare,
# generic keywords in classifier.py's technology_outage rule list — notably
# "platform" and company names like "microsoft" — match any story that
# mentions a tech platform or vendor, not just outage reports; classifier.py
# tightened this exact bare-keyword-collision pattern for four other
# categories on 2026-07-18, but technology_outage itself was never audited).
# Not fixed at the classifier level here: a live check found 152/510
# (30%) of ALL technology_outage-tagged events over the last 30 days rely
# solely on these generic/bare keywords with no genuine incident-language
# signal — evidence the defect is real and pervasive, but also that
# reworking the shared keyword list is a platform-wide classification change
# (it feeds the weekly OSINT roll-up and every other technology_outage
# consumer, not just this push path) that needs its own scoped review, not
# a same-night reactive patch bundled with an unrelated UI fix set.
# This guard is a narrower, additive mitigation scoped to the push-alert
# trigger only: require genuine incident-language in the title/summary
# before pushing. Verified against 90 days of push-eligible
# (event_type in outage types, customer_impact=high, confidence>=0.65)
# events: excludes exactly 2 of 40 — the misclassified political story
# above, and a Telstra opinion/commentary piece written well after that
# outage ("... is a result of prioritising neoliberal 'competition' ...")
# that is analysis ABOUT an outage, not a report OF one occurring — and
# every one of the other 38 genuine live-incident reports still passes.
_OUTAGE_LANGUAGE_KEYWORDS = (
    "outage", "incident", "degrad", "unavailable", "unable to access",
    "service disruption", "system failure", "service interruption",
    "api failure", "latency", "error rate", "elevated error",
    "restored", "resolved", "mitigat", "impacted",
)


def _has_outage_language(event: RankedEvent) -> bool:
    """True if the event's own title/summary contains genuine incident-
    report language, not just an event_type/customer_impact/confidence
    combination the upstream keyword classifier can mis-assign to a story
    that merely mentions a tech platform or vendor. See the dated comment
    above _OUTAGE_LANGUAGE_KEYWORDS for the live-data verification behind
    this list."""
    text = f"{event.raw_title or ''} {event.raw_summary or ''}".lower()
    return any(kw in text for kw in _OUTAGE_LANGUAGE_KEYWORDS)


# 2026-08-10 fix (per .claude/skills/bot-reviews/fixes-2026-08-09/
# outage-scale-detection-proposal.md, Recommendation 1): customer_impact is a
# pure dramatic-adjective keyword match in classifier.py ("critical",
# "significant", "major", "widespread" etc.), not a scale/breadth signal --
# it fires identically on standard vendor status-page incident-report
# boilerplate as it does on a genuine nationwide outage. Confirmed against a
# live 30-day sample: the exact push-eligible bucket (event_type +
# customer_impact=high + confidence>=0.65 + _has_outage_language, i.e. every
# other gate above already satisfied) was 62.5% (5 of 8) single-vendor
# status-page blips -- GitHub "~39% of REST requests failed... in a single
# region", Supabase one-region "stuck state," DigitalOcean "one AI model on
# one product," Notion "one company's own customers" -- sitting alongside
# genuinely nationwide events (3 independently-corroborated ABC News/
# Guardian Australia stories on Telstra's nationwide mobile/triple-zero
# outage). All 8 satisfied every existing gate equally -- none of them
# distinguish blast radius.
#
# source_category/source_name (already on the RankedEvent this function
# receives -- no new join, no new DB read) explain the split: independent
# media coverage (source_category='media') is left as-is, unrestricted --
# that's where the real should-trigger signal lives in the sample. Vendor
# self-reports (source_category in cloud_technology/critical_infrastructure)
# are gated behind a short "foundational infrastructure" allowlist --
# hyperscalers and national carriers whose own outages are inherently
# national/global in blast radius even self-reported. Every other vendor
# status page in the registry (Notion, DocuSign, Canva, Zoom, Adobe, Miro,
# Twilio, Okta, ServiceNow, Salesforce, Slack, Atlassian, DigitalOcean,
# Vercel, Anthropic, OpenAI, GitHub, Oracle Cloud, etc.) is capped at "one
# company's own customers" scale by construction and suppressed here
# regardless of customer_impact wording, matching the Captain's own framing
# ("one company's specific product had a blip"). GitHub deliberately left
# off this allowlist -- a disclosed judgment call in the proposal doc: the
# one GitHub incident in the sample was a single-region API degradation, not
# internet-breaking; narrow-by-default unless redirected.
#
# Matched on substring-in-source_name (not an exact-string list) because the
# registry carries multiple source rows per Tier-A vendor with different
# exact names (e.g. "AWS Service Health", "AWS Service Health Dashboard",
# "AWS Sydney (ap-southeast-2)"; "TPG Service Status", "TPG Telecom Service
# Status") -- an exact-match list would silently miss registry variants.
#
# Known, disclosed residual gap (found during this fix's own verification,
# not by the original proposal): this vendor-identity gate is coarse -- it
# can't distinguish a Tier-A vendor's genuinely broad self-report from a
# narrow one on the same vendor's status page. Live data shows this is a
# real, recurring pattern, not hypothetical: a Google Cloud VMware Engine
# (GCVE) incident -- a niche enterprise product, explicitly named as one of
# the 5 false positives in the proposal's own evidence table -- still passes
# this gate because "Google Cloud" the vendor is Tier-A; likewise a
# single-availability-zone AWS power-outage self-report (ME-SOUTH-1) and
# repeated single-region "Delhi/Chennai/Mumbai" Google Cloud latency
# self-reports found in a 90-day spot check. This gate still closes 4 of the
# 5 documented false positives cleanly (GitHub, Supabase, DigitalOcean,
# Notion) and leaves all genuine Telstra media coverage untouched; the
# residual Tier-A-vendor-narrow-incident case is the exact scenario
# Recommendation 3's per-candidate LLM blast-radius check (not implemented
# here, disclosed as a future fallback) would resolve. Flagged for Captain
# visibility rather than silently expanding this fix's scope to build that
# now.
_FOUNDATIONAL_INFRA_VENDORS = (
    "aws", "amazon web services",
    "azure",
    "google cloud",
    "cloudflare",
    "nbn",
    "telstra",
    "optus",
    "tpg",
)
_VENDOR_SELF_REPORT_CATEGORIES = frozenset({"cloud_technology", "critical_infrastructure"})


def _passes_vendor_tier_gate(event: RankedEvent) -> bool:
    """True if this event is either independent media coverage (unrestricted
    -- current bar unchanged) or a vendor self-report from a Tier-A
    foundational-infrastructure vendor. Vendor self-reports from every other
    source are capped at "one company's own customers" scale by construction
    and excluded here regardless of customer_impact wording. See the dated
    comment above _FOUNDATIONAL_INFRA_VENDORS for the live-data verification
    (and disclosed residual gap) behind this gate."""
    if event.source_category not in _VENDOR_SELF_REPORT_CATEGORIES:
        return True
    name = (event.source_name or "").lower()
    return any(vendor in name for vendor in _FOUNDATIONAL_INFRA_VENDORS)


# 2026-08-10 fix (Captain-approved implementation of Recommendation 3 in
# .claude/skills/bot-reviews/fixes-2026-08-09/outage-scale-detection-proposal.md,
# after outage-scale-gate-implemented.md's own verification confirmed the
# Tier-A vendor allowlist above has a real, recurring residual gap): the
# allowlist gates on vendor IDENTITY, not per-INCIDENT scope -- a Tier-A
# vendor's own narrow self-report (single availability zone, single region)
# still passes because the vendor itself is broad-impact-capable even when
# this specific incident isn't. Confirmed live: the Google Cloud VMware
# Engine (GCVE) "zonal outages ... across multiple regions" incident, a
# single-Availability-Zone AWS ME-SOUTH-1 power outage self-report, and
# repeated single-region "Delhi/Chennai/Mumbai" Google Cloud latency
# self-reports all still pass every gate above despite being narrow --
# reconfirmed recurring (not a one-off) in a 90-day spot check.
#
# This is the 5th and FINAL guard, fired only after event_type,
# customer_impact, confidence, _has_outage_language, and
# _passes_vendor_tier_gate have ALL already passed -- i.e. on the same tiny,
# rare-volume set of candidates the existing gates already narrowed down to
# (roughly 1 event every 2-3 days per the floor documented above
# _OUTAGE_EVENT_TYPES), never per-ingested-item. Mirrors
# intelligence/ingestion/selective_augmentation.py's existing pattern for
# routing ambiguous heuristic output to a single extra LLM call: check cost
# governance, fire one call via the shared core/llm/provider_chain.py
# primitives (same never-raise, try-gemini-then-mistral-then-ollama fallback
# core/platform/infra_narrative.py already uses), log the call either way,
# never raise.
#
# Fail-safe default on total LLM failure (cost-governance denial, or all 3
# providers down/unparseable): ALLOW THROUGH, not suppress. Deliberate
# asymmetry, not an oversight -- this is the LAST guard before a real
# Telegram push, sitting on top of a candidate that has already satisfied
# every heuristic check above (genuine incident-report language, high
# customer_impact, a confidence floor, and either independent media or a
# Tier-A vendor). A false negative here (silently swallowing a genuine
# nationwide outage because every LLM provider happened to be unreachable at
# that moment) is worse than a false positive (one extra push for an
# incident that was already a credible candidate by every other measure) --
# for a system whose whole purpose is not missing real widespread outages,
# erring toward over-alerting on total tool failure is the safer failure
# mode. On failure this simply falls back to the pre-this-fix behaviour
# (Tier-A-gated push), not a new way for a real outage to go unreported.
# 2026-08-10 fix (Downdetector Australia adapter — crowdsourced report-volume
# outage signal, see intelligence/ingestion/downdetector_adapter.py and
# .claude/skills/bot-reviews/fixes-2026-08-09/downdetector-adapter-implemented.md):
# Downdetector-sourced events deliberately BYPASS guard 5
# (_passes_vendor_tier_gate) and guard 6 (_passes_blast_radius_check) below.
# This is a considered, disclosed design choice, not an oversight -- both of
# those guards exist to *approximate* genuine blast radius from vendor
# self-report TEXT (vendor identity allowlist, then an LLM reading title/
# summary prose) precisely because vendor status pages carry no native scale
# signal of their own. The Downdetector adapter already gates on a direct,
# numeric, ground-truth scale signal BEFORE an item is even emitted --
# Downdetector's own top status tier AND a real report-count spike cleared
# against evidence-grounded thresholds (see that adapter's module docstring)
# -- so re-applying vendor-identity or single-company-scoped text heuristics
# on top would be redundant at best.
#
# It would be actively WRONG at worst, for two separate, confirmed reasons:
#   1. Guard 5's Tier-A allowlist (_FOUNDATIONAL_INFRA_VENDORS: AWS/Azure/
#      Google Cloud/Cloudflare/NBN/Telstra/Optus/TPG only) would incorrectly
#      suppress every genuine, Downdetector-CONFIRMED outage for every
#      company this mission exists to add coverage for that isn't already on
#      that hyperscaler/carrier list -- Vodafone, every smaller ISP (iiNet,
#      Dodo, Aussie Broadband, Superloop, Activ8me), all four major banks,
#      and mygov/Centrelink/myID. That would silently defeat the entire
#      point of adding this source.
#   2. Guard 6's LLM prompt explicitly defines "narrow" as "confined to one
#      vendor's own service, product, or customer base (even if that vendor
#      is itself a large hyperscaler or carrier)". A real, Downdetector-
#      confirmed, nationwide outage of e.g. one bank's own banking app --
#      unable-to-access-your-money for millions of Australians, exactly the
#      kind of event this platform's own CPS230/banking_relevance framing
#      treats as first-class -- is still, by the letter of that prompt,
#      "confined to one company's own customer base", so the LLM would very
#      plausibly answer "no" (narrow) and suppress a genuine, materially
#      significant event. That prompt was calibrated for vendor
#      self-report/media text, not for "is this company-wide outage,
#      independently corroborated by real report-volume, big enough to
#      matter" -- a different question this source's own two-layer gate
#      already answers more directly.
#
# Detected via a source_name prefix match (same mechanism guard 5 already
# uses for its own vendor-identity check, for internal consistency), not
# source_category, so this bypass has zero effect on any other source's
# gating -- it only ever matches the 19 sources this mission registers, all
# named "Downdetector AU -- <Company>" (see tools/intelligence/sources_live.csv).
_DOWNDETECTOR_SOURCE_PREFIX = "downdetector au"


def _is_downdetector_source(event: RankedEvent) -> bool:
    return (event.source_name or "").strip().lower().startswith(_DOWNDETECTOR_SOURCE_PREFIX)


_BLAST_RADIUS_TASK_TYPE = "outage-blast-radius-check"

_BLAST_RADIUS_SYSTEM_PROMPT = (
    "You assess a single reported technology/telecom incident for USS "
    "Starship Endeavour's outage-alert pipeline. Answer exactly one "
    "question: does this incident describe a blast radius broader than one "
    "company's own product or customers -- i.e. does it affect multiple "
    "companies, a whole region's or country's general infrastructure, or "
    "the general public, rather than being confined to one vendor's own "
    "service, product, or customer base (even if that vendor is itself a "
    "large hyperscaler or carrier)? "
    "Only use the title, summary, and geography given below -- never "
    "invent, infer, or assume scope information that is not stated in the "
    "text. Do not reason from what you know about the company in general; "
    "reason only from what this specific text says happened. If the text "
    "describes one product, one availability zone, one region, or 'a "
    "subset of customers', that is narrow -- answer no. If the text "
    "describes national infrastructure, emergency services, multiple "
    "unrelated organisations, or explicitly nationwide/general-public "
    "impact, that is broad -- answer yes. "
    "Respond in exactly this format and nothing else:\n"
    "ANSWER: yes|no\n"
    "REASON: <one brief sentence, grounded only in the text given>"
)


def _blast_radius_llm_prompt(event: RankedEvent) -> str:
    return (
        f"Title: {event.raw_title or '(none provided)'}\n"
        f"Summary: {attribution.event_prompt_summary(event) or '(none provided)'}\n"
        f"Geography: {event.geography or '(not stated)'}"
    )


def _parse_blast_radius_answer(raw: str | None) -> bool | None:
    """Strict parse of the required 'ANSWER: yes|no' line. Returns None
    (treated as a provider failure by the caller, same as a transport error)
    if the model didn't follow the format."""
    if not raw:
        return None
    for line in raw.splitlines():
        line = line.strip()
        if line.upper().startswith("ANSWER:"):
            value = line.split(":", 1)[1].strip().lower()
            if value.startswith("yes"):
                return True
            if value.startswith("no"):
                return False
    return None


def _call_blast_radius_llm(
    event: RankedEvent,
) -> tuple[bool | None, str | None, str | None, "LLMCallResult | None"]:
    """Try the shared provider chain in order -- same fail-through pattern as
    core/platform/infra_narrative.py's _generate(). Returns
    (is_broad_or_None, provider_name_or_None, raw_response_or_None,
    usage_or_None). Never raises; a total failure returns
    (None, None, None, None)."""
    from core.llm.provider_chain import call_gemini, call_mistral, call_ollama

    prompt = _blast_radius_llm_prompt(event)
    gemini_key = os.getenv("GEMINI_API_KEY", "")
    mistral_key = os.getenv("MISTRAL_API_KEY", "")
    ollama_base = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    ollama_model = os.getenv("OLLAMA_OUTAGE_MODEL") or os.getenv("OLLAMA_MODEL", "qwen3:8b")

    providers = [
        ("gemini-3.5-flash-lite", lambda p: call_gemini(
            _BLAST_RADIUS_SYSTEM_PROMPT, p, api_key=gemini_key, max_output_tokens=200)),
        ("mistral-small", lambda p: call_mistral(
            _BLAST_RADIUS_SYSTEM_PROMPT, p, api_key=mistral_key, max_tokens=200)),
        (ollama_model, lambda p: call_ollama(
            _BLAST_RADIUS_SYSTEM_PROMPT, p, base_url=ollama_base, model=ollama_model, num_predict=150, cooldown=True)),
    ]
    for name, fn in providers:
        try:
            result = fn(prompt)
            answer = _parse_blast_radius_answer(result.text)
            if answer is not None:
                return answer, name, result.text, result
            log.warning(
                "[outage-alert] blast-radius LLM (%s) returned unparseable output: %r",
                name, result.text,
            )
        except Exception as exc:  # noqa: BLE001 - per-provider blast-radius LLM attempt inside a fallback chain — one provider failing must not abort the chain; already logged
            log.warning("[outage-alert] blast-radius LLM provider %s failed: %s", name, exc)
    return None, None, None, None


def _passes_blast_radius_check(event: RankedEvent, event_id: str | None) -> bool:
    """5th and final push-alert guard. See the dated comment above
    _BLAST_RADIUS_TASK_TYPE for full rationale, including why total LLM
    failure fails OPEN (allows the push through) rather than suppressing.

    Only called after event_type/customer_impact/confidence/
    _has_outage_language/_passes_vendor_tier_gate have all already passed --
    genuinely rare volume, not a per-ingested-item cost. Governed the same
    way selective_augmentation.py governs its own single extra LLM call:
    intelligence.governance.llm_cost_governance.LLMCostGovernance gates the
    call (can_call_llm) and logs it (log_call) under a dedicated task_type,
    so spend/volume for this specific guard is trackable like every other
    governed LLM call site in this codebase."""
    import time as _time

    cost_governor = None
    try:
        from intelligence.governance.llm_cost_governance import LLMCostGovernance
        cost_governor = LLMCostGovernance()
    except Exception as exc:  # noqa: BLE001 - best-effort cost-governor init, explicitly logged as 'proceeding ungoverned' — a governance-optional degrade path, not a silent swallow
        log.warning("[outage-alert] cost governor unavailable, proceeding ungoverned: %s", exc)

    if cost_governor is not None:
        check = cost_governor.can_call_llm(_BLAST_RADIUS_TASK_TYPE)
        if not check.allowed:
            log.info(
                "[outage-alert] blast-radius LLM check skipped (cost governance: "
                "%s) -- failing open (allow through) for event %s",
                check.reason, event_id,
            )
            return True

    start = _time.monotonic()
    is_broad, provider, raw, usage = _call_blast_radius_llm(event)
    latency_ms = int((_time.monotonic() - start) * 1000)

    if cost_governor is not None:
        cost_governor.log_call(
            task_type=_BLAST_RADIUS_TASK_TYPE,
            provider=provider or "unknown",
            model_name=usage.model if usage else None,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            latency_ms=latency_ms,
            success=is_broad is not None,
            failure_reason=None if is_broad is not None else "all_providers_failed_or_unparseable",
            event_id=event_id,
        )

    if is_broad is None:
        log.warning(
            "[outage-alert] blast-radius LLM check unavailable (all providers "
            "failed or returned unparseable output) -- failing open (allow "
            "through) for event %s",
            event_id,
        )
        return True

    if not is_broad:
        log.info(
            "[outage-alert] suppressed -- blast-radius LLM check (%s) answered "
            "'no' (narrow scope) for event %s: %s",
            provider, event_id, raw,
        )
    return is_broad


def _maybe_push_outage_alert(event: RankedEvent, event_id: str | None) -> None:
    """Push a Telegram alert for a newly-saved event that crosses the
    outage-severity threshold above.

    Domain-owned check living in save_event() (the single choke point every
    ranked event passes through, regardless of which scheduler job found
    it) rather than in core/platform/attention_engine.py -- the Attention
    Engine's own docstring states it is "a thin, pure routing table, not a
    rule engine that guesses at domain semantics"; adding outage-specific
    customer_impact logic there would violate that stated boundary and is
    a platform-wide-shared-module change requiring its own separate
    sign-off. Reuses the platform's one canonical
    core.platform.notification_service.notify() sender -- no new sender is
    introduced, per this platform's documented history of notification-
    sender duplication.

    Best-effort and non-blocking: any failure here (import, network,
    malformed data) is caught and logged, never raised -- it must not
    affect the caller's own event-persistence success/failure, matching
    every other post-persist side effect in this module (see
    _publish_core_event above).
    """
    try:
        if event.event_type not in _OUTAGE_EVENT_TYPES:
            return
        if event.customer_impact != _OUTAGE_CUSTOMER_IMPACT_FLOOR:
            return
        if event.confidence is None or float(event.confidence) < _OUTAGE_CONFIDENCE_FLOOR:
            return
        if not _has_outage_language(event):
            log.info(
                "[outage-alert] suppressed — %s/%s crossed the severity "
                "threshold but title/summary has no genuine incident "
                "language (event %s)",
                event.event_type, event.customer_impact, event_id,
            )
            return
        if _is_downdetector_source(event):
            # Guards 5/6 deliberately skipped here — see the dated comment
            # above _DOWNDETECTOR_SOURCE_PREFIX for the full, disclosed
            # reasoning (Downdetector's own two-layer report-volume gate
            # already is this source's scale signal).
            log.info(
                "[outage-alert] Downdetector-sourced event %s passed its own "
                "adapter-level two-layer gate — skipping vendor-tier and "
                "blast-radius guards (not applicable to this source shape)",
                event_id,
            )
        else:
            if not _passes_vendor_tier_gate(event):
                log.info(
                    "[outage-alert] suppressed — %s/%s from vendor self-report "
                    "%s (%s) is not on the foundational-infrastructure "
                    "allowlist (event %s)",
                    event.event_type, event.customer_impact, event.source_name,
                    event.source_category, event_id,
                )
                return
            if not _passes_blast_radius_check(event, event_id):
                return

        import sys
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from core.platform.notification_service import Severity, Transport, notify

        ref = event.canonical_url or (f"event_id={event_id}" if event_id else "no reference available")
        body = (
            f"Triggered: customer_impact={event.customer_impact}, "
            f"confidence={float(event.confidence):.2f}\n"
            f"Ref: {ref}"
        )
        result = notify(
            body,
            title=f"Outage — {event.event_type.replace('_', ' ')}: {event.raw_title}",
            severity=Severity.ALERT,
            template="alert",
            transport=Transport.TELEGRAM,
        )
        _log_outage_alert_fired(event, event_id, result)
    except Exception as exc:  # noqa: BLE001 - best-effort outage-alert push check, already logged with the event id
        log.warning("[outage-alert] push check failed for event %s: %s", event_id, exc)


def _log_outage_alert_fired(event: RankedEvent, event_id: str | None, result) -> None:
    """Durable record of this push firing (2026-08-10 fix, XO product review
    of this feature's first night, finding #5): notification_service.notify()'s
    only bookkeeping is an in-process `_CALL_LOG` list (core/platform/
    notification_service.py) that doesn't survive a process restart and isn't
    queryable -- there was no way to answer "how many outage alerts fired this
    week, and did the sends actually succeed" without re-running this exact
    intelligence_events filter by hand.

    Reuses the existing generic audit_events table (migration 0054,
    core/platform/audit_service.py) rather than adding a new table --
    audit_service.py's own docstring names 'notification activity' as
    exactly the kind of event this table exists for, and it's already the
    established pattern for this exact call (record_audit_event) at three
    other call sites in this codebase (intelligence/governance/
    workflow_gate.py's log_mutation, core/coordination/
    telegram_build_executor.py, platform-runtime/lib/comms/pipeline.py).

    Best-effort and non-blocking, matching this module's own contract (see
    _maybe_push_outage_alert's docstring) -- a failure here must never affect
    the alert that already fired or the caller's own persistence result."""
    try:
        import sys
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from core.platform.audit_service import record_audit_event

        record_audit_event(
            category="notification",
            actor="outage-alert-service",
            action="outage_alert_push",
            outcome="sent" if result.ok else "failed",
            details={
                "event_id": event_id,
                "event_title": event.raw_title,
                "event_type": event.event_type,
                "customer_impact": event.customer_impact,
                "confidence": float(event.confidence) if event.confidence is not None else None,
                "transport": result.transport.value,
                "error": result.error,
            },
        )
    except Exception as exc:  # noqa: BLE001 - best-effort audit log write, explicitly logged as non-blocking
        log.warning(
            "[outage-alert] audit log write failed (non-blocking) for event %s: %s",
            event_id, exc,
        )


def _get(path: str) -> list:
    if not SUPABASE_URL or not SUPABASE_KEY:
        return []
    url = f"{SUPABASE_URL}/rest/v1/{path}"
    req = urllib.request.Request(url, headers=_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
            return json.loads(resp.read())
    except Exception as exc:  # noqa: BLE001 - generic Supabase query wrapper — caller sees [] and handles it; already logged
        log.error("Supabase query failed (%s): %s", path, exc)
        return []


_WINDOW_FIELDS = ("event_id,source_id,raw_title,raw_summary,canonical_url,collected_at,published_at,event_type,rank_score,"
                  "dedup_hash,suppressed,disposition,brief_id,geography,sector,confidence")


def fetch_window_events(period_start, limit: int = 500) -> list:
    """Persisted, unsuppressed events collected since period_start, best first. Fails closed: raises if the store cannot be read,
    so an unreadable store is never mistaken for a quiet window."""
    since = period_start.isoformat() if hasattr(period_start, "isoformat") else str(period_start)
    return _get_strict(f"intelligence_events?select={_WINDOW_FIELDS}&collected_at=gte.{since}&suppressed=is.false"
                       f"&order=rank_score.desc&limit={int(limit)}")


def fetch_confirmed_cycles(period_start, limit: int = 20) -> list:
    """Morning cycles whose Captain's brief delivery was CONFIRMED since period_start, each with the events linked to it.
    Only confirmed deliveries count as communicated. Fails closed like fetch_window_events."""
    since = period_start.isoformat() if hasattr(period_start, "isoformat") else str(period_start)
    # captains_daily_briefs has no morning_cycle_id column. The authoritative publication record is the Captain's morning row:
    # its brief_date is the local (Melbourne) date, which is exactly intelligence_briefs.morning_cycle_id (morning_cycle.cycle_id_for).
    confirmed = _get_strict(f"captains_daily_briefs?select=brief_date&brief_type=eq.morning&telegram_status=eq.CONFIRMED"
                            f"&generated_at=gte.{since}&order=generated_at.desc&limit={int(limit)}")
    cycles = []
    dates = set()
    for row in confirmed:
        try:
            dates.add(date.fromisoformat(str(row.get("brief_date"))[:10]).isoformat())
        except ValueError:
            log.warning("confirmed morning row without a valid brief_date skipped")
    for cycle in sorted(dates, reverse=True):
        briefs = _get_strict(f"intelligence_briefs?select=brief_id&morning_cycle_id=eq.{cycle}")
        brief_ids = [b["brief_id"] for b in briefs if b.get("brief_id")]
        rows = []
        if brief_ids:
            rows = _get_strict(f"intelligence_events?select={_WINDOW_FIELDS}&brief_id=in.({','.join(brief_ids)})")
        cycles.append({"delivered": True, "cycle": cycle, "rows": rows})
    return cycles


def _get_strict(path: str, timeout: int = 10) -> list:
    """Like _get(), but raises instead of swallowing a failure into [].
    Some callers must distinguish "queried, found nothing" from "could not
    query" — Section 30 of BRIEFS_CANONICAL_UPLIFT.md: no missing coverage
    may be interpreted as nothing happened. Mirrors captains_brief.py's
    _sb_request()."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("Supabase not configured (SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY unset)")
    url = f"{SUPABASE_URL}/rest/v1/{path}"
    req = urllib.request.Request(url, headers=_headers(), method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
        return json.loads(resp.read())


# ─── External domain assessed-output reads (BRIEFS_CANONICAL_UPLIFT.md §4.1) ──
#
# Pure data-boundary reads for Briefs' cross-domain synthesis — each reads
# ONLY the domain's own already-assessed/curated rows, never importing that
# domain's ingestion/curation/scraper code (which would pull in LLM
# provider clients, Firecrawl/BrightData clients, government-feed scraper
# adapters, and an email sender — none of which Briefs needs to read data).
# Both raise on a genuine fetch failure (see _get_strict) rather than
# returning []; intelligence/brief/external_domains.py is what converts a
# raised exception into a disclosed "domain unavailable" coverage state.

def load_assessed_health_signals(since_iso: str, limit: int = 10) -> list[dict]:
    """Already-curated Health OSINT signals only (suppressed=false, set by
    tools/health-osint/health_signal_curation.py on publish — NOT imported
    here). Same read contract intelligence/captains_brief.py::
    _get_weekly_health_signals already uses cross-module."""
    return _get_strict(
        "health_signals?suppressed=eq.false"
        f"&collected_at=gte.{since_iso}"
        "&order=rank_score.desc"
        f"&limit={limit}"
        "&select=signal_id,title,description,signal_type,health_domain,severity,"
        "confidence_level,rank_score,collected_at,published_at,"
        "health_source_registry(source_name)"
    )


class AlertRows(list):
    """Current alerts, plus how many stored active ones were left out as expired or unverified."""

    unverified: int = 0


def load_active_emergency_alerts(limit: int = 10) -> AlertRows:
    """Already-assessed, currently-active emergency alerts only
    (is_active=true — a first-class lifecycle column, migration 0174; NOT
    a raw feed poll). Same read contract emergency_alert_summary.py's own
    digest already uses; no import of intelligence/emergency_alerts.py or
    its scraper adapters. Stored alerts of sources no longer collected are
    frozen, so they are left out rather than shown as current; so are rows
    past their expiry or not seen recently (counted in .unverified)."""
    blocked = blocked_sources()
    rows = _get_strict(
        "alerts?is_active=eq.true"
        + (f"&source_key=not.in.({','.join(sorted(blocked))})" if blocked else "") +
        "&order=last_seen_at.desc"
        # filtered below, so the caller's limit is applied to current rows only
        "&limit=1000"
        "&select=id,source_key,jurisdiction,alert_type,severity,status,headline,location,"
        "issued_at,last_seen_at,expiry,canonical_url"
    )
    current, unverified = current_alerts(rows)
    result = AlertRows(current[:limit])
    result.unverified = unverified
    return result


# ─── Source Registry ──────────────────────────────────────────────────────────

def load_source_registry() -> list[SourceRecord]:
    rows = _get("intelligence_source_registry?active=eq.true&order=priority_rank.asc")
    sources = []
    for r in rows:
        sources.append(SourceRecord(
            source_id=r["source_id"],
            source_name=r["source_name"],
            category=r["category"],
            priority_rank=r["priority_rank"],
            url=r["url"],
            source_type=r["source_type"],
            jurisdiction=r["jurisdiction"],
            confidence_weight=float(r.get("confidence_weight", 0.8)),
            active=r.get("active", True),
            rss_url=r.get("rss_url"),
            api_endpoint=r.get("api_endpoint"),
            notes=r.get("notes"),
            content_expectation=r.get("content_expectation") or "continuous",
        ))
    return sources


def load_source_registry_all() -> list[dict]:
    """Return raw dicts for API responses."""
    return _get("intelligence_source_registry?order=priority_rank.asc,category.asc")


def get_source_reliability_scores() -> list[dict]:
    """
    Fetch SRS (Source Reliability Scores) for all active sources.
    Returns: [{"source_id": "...", "reliability_score": 0.75, ...}]
    Used by ranker.py to weight events by source reliability.
    """
    return _get("intelligence_source_registry?select=source_id,source_name,reliability_score,reliability_tier&active=eq.true")


# ─── Source Health ────────────────────────────────────────────────────────────

def _source_health_row(health: SourceHealth) -> dict:
    return {
        "source_id": health.source_id,
        "checked_at": health.checked_at.isoformat(),
        "status": health.status,
        "items_retrieved": health.items_retrieved,
        "latency_ms": health.latency_ms,
        "error_message": health.error_message,
        "http_status": health.http_status,
        "content_valid": health.content_valid,
        "content_validity_reason": health.content_validity_reason,
    }


def save_source_health_batch(healths: list[SourceHealth]) -> None:
    """save_source_health() for a whole collection run: one array insert
    (return=minimal) instead of one POST per source that also downloaded the
    inserted row (~770 requests/day, usage review 2026-09-27). Failed sources
    still each publish their intelligence.source.failed core event."""
    if not healths:
        return
    if not SUPABASE_URL or not SUPABASE_KEY:
        log.warning("Supabase not configured — skipping persist for intelligence_source_health")
    else:
        headers = _headers()
        headers["Prefer"] = "return=minimal"
        req = urllib.request.Request(
            f"{SUPABASE_URL}/rest/v1/intelligence_source_health",
            data=json.dumps([_source_health_row(h) for h in healths]).encode(),
            headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15):  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
                pass
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            log.error("Supabase insert failed (intelligence_source_health x%d): HTTP %s: %s", len(healths), exc.code, detail)
        except Exception as exc:  # noqa: BLE001 - generic Supabase insert wrapper — failure is logged; source-health persistence is non-blocking for collection
            log.error("Supabase insert failed (intelligence_source_health x%d): %s", len(healths), exc)
    for health in healths:
        _publish_source_failure(health)


def save_source_health(health: SourceHealth) -> None:
    _post("intelligence_source_health", _source_health_row(health))
    _publish_source_failure(health)


def _publish_source_failure(health: SourceHealth) -> None:
    if health.status == "failed":
        _publish_core_event(
            "intelligence.source.failed",
            linked_entities=[health.source_id],
            # Signal-leakage fix: a collection failure's raw exception
            # message is an observation of what happened, not a recommended
            # action — it goes in `description`, not `recommended_action`
            # (see migration 0218). Fabricating a "recommendation" out of a
            # scraper error is exactly the leakage the Briefs/Captain's Brief
            # consolidation mission calls out.
            description=health.error_message,
        )


def load_latest_source_health() -> list[dict]:
    """Return most recent health row per source for dashboard display."""
    rows = _get(
        "intelligence_source_health"
        "?order=checked_at.desc&limit=500"
    )
    seen: dict[str, dict] = {}
    for row in rows:
        sid = row["source_id"]
        if sid not in seen:
            seen[sid] = row
    return list(seen.values())


# ─── Events ───────────────────────────────────────────────────────────────────

def event_hash_exists(dedup_hash: str) -> bool:
    rows = _get(f"intelligence_events?dedup_hash=eq.{dedup_hash}&limit=1")
    return len(rows) > 0


def event_canonical_url_exists(canonical_url: str) -> bool:
    """Check if any persisted event already has this canonical URL (cross-run dedup)."""
    import urllib.parse
    encoded = urllib.parse.quote(canonical_url, safe="")
    rows = _get(f"intelligence_events?canonical_url=eq.{encoded}&limit=1")
    return len(rows) > 0


def _in_filter_value(values: list[str]) -> str:
    """PostgREST `in.(...)` operand: each value double-quoted (so commas/
    parens in URLs are literal), then the whole thing URL-encoded."""
    import urllib.parse
    quoted = ",".join('"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"' for v in values)
    return urllib.parse.quote(f"({quoted})", safe="")


_STORED_COLUMNS = ("source_id", "raw_title", "raw_summary", "collected_at", "customer_impact", "canonical_url")
_PAGE = 1000                   # PostgREST caps a page: comparison reads every page
MAX_CHANGE_ALERTS = 5          # per collection run: a backlog can never become a flood
# When change capture may start alerting (ISO time, set at activation, after the backlog has been absorbed). Unset: never.
ALERTS_FROM_ENV = "CAPTURE_CHANGE_ALERTS_FROM"
CHANGE_ALERT_MAX_AGE = timedelta(days=30)


def _existing_rows(column: str, values: list[str], max_query_chars: int = 6000) -> dict[str, list[dict]]:
    """Stored rows for each of `values` of intelligence_events.<column>, newest first, every page, in as few GETs as fit under a safe
    URL length. A failed chunk counts as "none exist" — the same fail-open the per-item checks had (and save_event's
    on_conflict=dedup_hash upsert still backstops hash duplicates)."""
    found: dict[str, list[dict]] = {}
    columns = ",".join(dict.fromkeys((column, *_STORED_COLUMNS)))

    def read(chunk: list[str]) -> None:
        for page in range(100):
            batch = _get(f"intelligence_events?select={columns}&{column}=in.{_in_filter_value(chunk)}"
                         f"&order=collected_at.desc&limit={_PAGE}&offset={page * _PAGE}")
            for r in batch:
                if r.get(column):
                    found.setdefault(r[column], []).append(r)
            if len(batch) < _PAGE:
                return

    chunk: list[str] = []
    for value in dict.fromkeys(values):
        chunk.append(value)
        if len(_in_filter_value(chunk)) > max_query_chars and len(chunk) > 1:
            chunk.pop()
            read(chunk)
            chunk = [value]
    if chunk:
        read(chunk)
    return found


def _existing_values(column: str, values: list[str]) -> set[str]:
    """Which of `values` already exist in intelligence_events.<column>."""
    return set(_existing_rows(column, values))


def _address_is_identity(event) -> bool:
    """Downdetector builds its address as the key of one outage episode and puts a moving report count in the text: the address alone
    says whether it is already recorded."""
    return bool(getattr(event, "source_name", None)) and _is_downdetector_source(event)


def _alerting_live(event) -> bool:
    try:
        since = datetime.fromisoformat((os.environ.get(ALERTS_FROM_ENV) or "").replace("Z", "+00:00"))
        return event.collected_at >= since
    except (ValueError, TypeError):
        return False


def _is_new_listing_item(event) -> bool:
    """A different item on a shared listing page is its own incident. Quiet until change alerting is live, so a first run cannot flood."""
    return bool(getattr(event, "shared_address", False)) and _alerting_live(event)


def dedup_in_run(events: list) -> list:
    """Drop repeats within one collection run. Two items sharing an address or a title-and-date but saying different things are two
    records: the later one gets its own row identity."""
    from intelligence.classification.deduplicator import (
        content_key,
        incident_ref,
        revision_hash,
    )
    seen: set[tuple[str, str, str]] = set()
    hashes: set[str] = set()
    titles_at: dict[tuple, set[str]] = {}
    for event in events:
        if event.canonical_url:
            titles_at.setdefault((event.source_id, event.canonical_url), set()).add(" ".join((event.raw_title or "").casefold().split()))
    for event in events:                    # one address carrying several titles in a poll is a shared page, whatever it was declared
        if len(titles_at.get((event.source_id, event.canonical_url), ())) > 1:
            event.shared_address = True
    addresses: set[str] = set()
    kept = []
    for event in events:
        key = content_key(event.raw_title, event.raw_summary) + "|" + incident_ref(event.canonical_url)
        marks = {(event.source_id, m, key) for m in (event.dedup_hash, event.canonical_url) if m}
        if marks & seen:
            continue
        seen |= marks
        if event.canonical_url in addresses and not _is_new_listing_item(event):     # a further version of an item alerts only by escalation
            event.retained_change = True
        if event.dedup_hash in hashes:
            event.dedup_hash = revision_hash(event.dedup_hash, key)
            event.retained_change = not _is_new_listing_item(event) and (
                not incident_ref(event.canonical_url) or event.canonical_url in addresses)
        hashes.add(event.dedup_hash)
        if event.canonical_url:
            addresses.add(event.canonical_url)
        kept.append(event)
    return kept


def filter_unpersisted_events(events: list) -> list:
    """Drop events whose content is already recorded; keep changed content as a further record beside the earlier one.

    An item is identified by source, address and title: it is compared with the LATEST stored version of that identity, so a status
    that goes back to an earlier wording is recorded again. With no stored version of the identity, any stored row sharing the hash or
    address and saying the same thing makes it a repeat (second source, moved link). A match whose content cannot be read is treated
    as already recorded. Batched `in.(...)` lookups; order is preserved."""
    if not events:
        return events
    from intelligence.classification.deduplicator import (
        _normalise,
        content_key,
        incident_ref,
        revision_hash,
    )
    keyed = [e for e in events if _address_is_identity(e)]
    seen_hashes = _existing_values("dedup_hash", [e.dedup_hash for e in keyed if e.dedup_hash]) if keyed else set()
    seen_urls = _existing_values("canonical_url", [e.canonical_url for e in keyed if e.canonical_url]) if keyed else set()
    others = [e for e in events if not _address_is_identity(e)]
    by_hash = _existing_rows("dedup_hash", [e.dedup_hash for e in others if e.dedup_hash])
    by_url = _existing_rows("canonical_url", [e.canonical_url for e in others if e.canonical_url])
    # a report with no address is found again by its title: its revisions carry other row hashes
    by_title = _existing_rows("raw_title", [e.raw_title for e in others if not e.canonical_url and getattr(e, "source_id", None)])
    in_poll: dict[tuple, int] = {}
    for e in others:
        k = (getattr(e, "source_id", None), e.canonical_url, _normalise(e.raw_title))
        in_poll[k] = in_poll.get(k, 0) + 1
    fresh = []
    alerts = 0
    for event in events:
        if _address_is_identity(event):
            if event.dedup_hash not in seen_hashes and event.canonical_url not in seen_urls:
                fresh.append(event)
            continue
        stored = by_hash.get(event.dedup_hash, []) + by_url.get(event.canonical_url or "", [])
        source = getattr(event, "source_id", None)
        if not event.canonical_url:
            stored += [r for r in by_title.get(event.raw_title, []) if r.get("source_id") == source and not r.get("canonical_url")]
        observed_elsewhere = False
        if source and stored and all(r.get("source_id") for r in stored):        # another source's report is not this one's
            mine = [r for r in stored if r["source_id"] == source]
            observed_elsewhere, stored = not mine, mine
        ref = incident_ref(event.canonical_url)
        if ref:                                       # a different publisher incident identifier is a different item
            stored = [r for r in stored if incident_ref(r.get("canonical_url")) in ("", ref)]
        if not stored:
            if observed_elsewhere:
                event.retained_change = True              # a further observation of something already recorded: kept, no alert
            if event.dedup_hash in by_hash:           # same title and date as another incident: its own row, never an overwrite
                event.dedup_hash = revision_hash(event.dedup_hash, content_key(event.raw_title, getattr(event, "raw_summary", None)), ref)
            if not event.canonical_url and event.published_at and event_title_date_exists(
                    _normalise(event.raw_title), event.published_at.strftime("%Y-%m-%d")):
                continue
            fresh.append(event)
            continue
        if any("raw_title" not in r for r in stored):
            continue
        if permissions.is_metadata_only(getattr(event, "source_name", None), source):
            # only headlines are compared: text held from before the restriction would make every stored item look changed
            stored = [{**r, "raw_title": (r["raw_title"] or "")[:permissions.MAX_TITLE], "raw_summary": None} for r in stored]
        key = content_key(event.raw_title, getattr(event, "raw_summary", None))
        title = _normalise(event.raw_title)
        shared = getattr(event, "shared_address", False)
        # one page is one item whatever its title; on a shared listing the title tells the items apart
        same = [r for r in stored if r.get("source_id") == getattr(event, "source_id", None)
                and (_normalise(r["raw_title"] or "") == title or (not shared and event.canonical_url
                                                                     and r.get("canonical_url") == event.canonical_url))]
        latest = max(same, key=lambda r: r.get("collected_at") or "") if same else None
        # several items with one address and title in this poll cannot be told apart: any stored version means already recorded
        ambiguous = in_poll.get((source, event.canonical_url, title), 0) > 1
        compare = same if ambiguous and same else [latest] if latest else stored
        if any(content_key(r["raw_title"], r.get("raw_summary")) == key for r in compare):
            continue
        # (one stored row can be found by both its hash and its address: count versions, not matches)
        versions = {(r.get("collected_at"), r["raw_title"], r.get("raw_summary")) for r in same}
        # only a change of wording is bounded: a return to failure or to resolution, or a new impact, is always recorded
        moved = latest is not None and (_resolved(event.raw_title, getattr(event, "raw_summary", None))
                                        != _resolved(latest.get("raw_title"), latest.get("raw_summary"))
                                        or getattr(event, "customer_impact", None) != latest.get("customer_impact"))
        if not moved and sum(content_key(title_, summary_) == key for _when, title_, summary_ in versions) >= 2:
            continue                       # this wording has already come back once: a page that alternates cannot grow without end
        if event.dedup_hash in by_hash or (not event.canonical_url and same):
            previous = f"{latest.get('collected_at')}" if latest else ""
            event.dedup_hash = revision_hash(event.dedup_hash, key, previous)
        if shared and latest is None and _is_new_listing_item(event) and alerts < MAX_CHANGE_ALERTS:
            alerts += 1                                  # a new incident, treated as any new item; bounded per run
        else:
            event.retained_change = True
            if alerts < MAX_CHANGE_ALERTS and _alert_worthy_change(event, latest, same):
                event.alert_on_change, alerts = True, alerts + 1
            else:
                _mark_history(event, latest)
        fresh.append(event)
    return fresh


HISTORY_AGE_HOURS = 72


def _utc(when):
    """A time without a zone (a date-only publication) is read as UTC, so that it can be compared with a time that has one."""
    return when.replace(tzinfo=UTC) if isinstance(when, datetime) and when.tzinfo is None else when


def _recent(when, now) -> bool:
    if isinstance(when, str):
        try:
            when = datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            return False
    return bool(when and now and _utc(now) - _utc(when) <= timedelta(hours=HISTORY_AGE_HOURS))


# "fixed" and "closed" also describe things that are broken ("fixed line services down", "branches closed"): they count only as the
# verdict on the fault or the incident
_RESOLVED = re.compile(r"\b(?:restored|resolved|recovered|recovery complete|mitigated|resumed|all clear|back to normal|back online|"
                       r"operating normally|working again|returned to normal|(?:is|are|was|were|been|now) fixed(?! line)|fix (?:was |has been )?applied|"
                       r"(?:incident|issue|case|ticket)(?: is| has been| was)?(?: now)? closed)\b", re.IGNORECASE)
_NOT_YET = re.compile(r"\b(?:not|partial(?:ly)?|partly|until|yet to be|will be|expected to be|being|working to be)\s+(?:\w+\s+){0,4}?"
                      r"(?:restored|resolved|recovered|fixed|mitigated|resumed|back online|working again)\b", re.IGNORECASE)
_RECURRED = re.compile(r"\b(?:recurr\w+|(?<!working )again|has returned|re-?occurr\w+|resurfaced|relapsed)\b", re.IGNORECASE)
# a failure stated as happening: review wording around it changes nothing
_FAILING_NOW = re.compile(r"\b(?:is|are|has|have|remains?)\s+(?:now\s+|currently\s+|again\s+)?(?:been\s+)?(?:failed|failing|down|unavailable|disrupted)\b",
                          re.IGNORECASE)


def _is_review(text: str) -> bool:
    return bool(_REVIEW.search(text)) and not (_RECURRED.search(text) or _FAILING_NOW.search(text))


_REVIEW = re.compile(r"\b(?:post[- ]?incident|post[- ]?mortem|root cause (?:analysis|report)|incident review|retrospective)\b", re.IGNORECASE)


def _resolved(title: str, summary: str | None) -> bool:
    """The words say it is over. A recurrence, or a restoration not yet complete, is not over."""
    text = f"{title or ''}. {summary or ''}"
    if _RECURRED.search(text) or _FAILING_NOW.search(text):
        return False
    return bool(_RESOLVED.search(_NOT_YET.sub(" ", text)))


def _alert_worthy_change(event, latest: dict | None, versions: list[dict]) -> bool:
    """A change to a known incident that escalates it to high customer impact for the first time, or reopens it after a resolution,
    while the incident is current. Never for a resolution, a further update, or an incident last seen long ago."""
    if latest is None or not _alerting_live(event) or _resolved(event.raw_title, getattr(event, "raw_summary", None)):
        return False
    if _is_review(f"{event.raw_title}. {getattr(event, 'raw_summary', None) or ''}"):
        return False
    published = _utc(getattr(event, "published_at", None))
    if published and _utc(event.collected_at) - published > CHANGE_ALERT_MAX_AGE:
        return False
    reopened = _resolved(latest.get("raw_title"), latest.get("raw_summary"))
    escalated = getattr(event, "customer_impact", None) == "high" and not any(r.get("customer_impact") == "high" for r in versions)
    return reopened or escalated


def _closure_or_review(event) -> bool:
    summary = getattr(event, "raw_summary", None)
    text = f"{event.raw_title}. {summary or ''}"
    return not _FAILING_NOW.search(text) and (_resolved(event.raw_title, summary) or _is_review(text))


def _mark_history(event, latest: dict | None) -> None:
    """Keep as hidden history only what is not a current matter: a change to a report published long ago that nothing current is
    showing. A high-impact change is always shown, whatever its wording (the one exception: a plain resolution met in the first-run
    backlog), and so is a reopening. A lesser change is shown once change alerting is live unless it is a closure or review."""
    published, collected = _utc(getattr(event, "published_at", None)), _utc(getattr(event, "collected_at", None))
    if not published and latest is None and getattr(event, "shared_address", False) and not _alerting_live(event):
        event.suppressed, event.suppression_reason = True, "retained_history"      # first look at an undated listing: its backlog
        return
    if not (published and collected) or _recent(published, collected) or (latest and _recent(latest.get("collected_at"), collected)):
        return
    reopened = bool(latest) and _resolved(latest.get("raw_title"), latest.get("raw_summary")) and not _closure_or_review(event)
    if reopened:
        return
    if getattr(event, "customer_impact", None) == "high":
        if _alerting_live(event) or not _resolved(event.raw_title, getattr(event, "raw_summary", None)):
            return
    elif latest and _alerting_live(event) and (not _closure_or_review(event) or collected - published <= CHANGE_ALERT_MAX_AGE):
        return
    event.suppressed, event.suppression_reason = True, "retained_history"


def event_title_date_exists(normalised_title: str, date_str: str) -> bool:
    """Fallback cross-run dedup when canonical_url is null — match on title+date."""
    import urllib.parse
    enc_title = urllib.parse.quote(normalised_title, safe="")
    rows = _get(
        f"intelligence_events"
        f"?raw_title=ilike.{enc_title}"
        f"&published_at=gte.{date_str}T00:00:00"
        f"&published_at=lt.{date_str}T23:59:59"
        f"&limit=1"
    )
    return len(rows) > 0


# 2026-09-05 fix (OSINT Ingestion Quality & Relevance Mission): this
# allowlist was silently dropping score_method/score_provenance/
# llm_score_breakdown/llm_relevance_score/llm_risk_rating/llm_provider
# before every save_event() call since shadow mode (score_dual_path in
# intelligence/analysis/intelligence_analyst.py) went live 2026-07-30 —
# phase_a_enrichment.py's shadow branch computed these every run, but
# they never reached the DB. Confirmed live: 8445 events collected since
# 2026-07-30, 0 with llm_relevance_score/llm_score_breakdown/non-empty
# score_provenance despite ~66% of rows having the heuristic half. This
# starved evaluate_shadow_mode_data.py (Issue 15) and silently defeated
# selective_augmentation.py (Issue 16, which also depends on
# score_method actually reaching the DB to be inspectable/auditable).
_PHASE_A_FIELDS = (
    "source_tier", "signal_status", "score_breakdown", "relevance_score",
    "risk_rating", "canonical_signal_id", "cluster_similarity",
    "analysis_summary", "services_affected", "customers_affected",
    "confidence_level", "verified_against", "signal_owner",
    "score_method", "score_provenance", "llm_score_breakdown",
    "llm_relevance_score", "llm_risk_rating", "llm_provider",
    # OSINT Ingestion Quality & Relevance Mission Phase 4/6/8 — see
    # intelligence/classification/relevance_gate.py and disposition.py.
    "mission_relevance", "relevance_reason", "novelty",
    "disposition", "disposition_reason",
)


# 2026-08-22 fix (Attention Engine real-input wiring): the `importance` this
# module has been publishing to core_events since MSN-0210K was
# `round(event.rank_score)` — but rank_score (intelligence/ranking/ranker.py)
# is a *composite* score deliberately deflated by recency_decay and Source
# Reliability Score multipliers, both < 1.0 for almost every real row (it
# exists to rank items within a brief, not to answer "how severe is this").
# Live check against 1000 real non-suppressed events (2026-08-09 to
# 2026-08-22): rank_score's max in the sample was 70.80 — it has NEVER once
# crossed attention_engine.py's interrupt_importance_floor of 75. That is
# the reason core/platform/attention_engine.py's INTERRUPT_NOW category has
# never fired on real data — not a threshold problem (those are correct,
# per that module's own docstring), an input problem: importance was never
# actually carrying a severity signal.
#
# Replaces rank_score with a severity classification derived directly from
# the fields the classifier (intelligence/classification/classifier.py)
# already computes — the same RED/AMBER/GREEN vocabulary
# intelligence/brief/brief_generator.py's `_event_risk_rating` already uses
# for this exact purpose (customer_impact=='high' or banking_relevance
# =='high' => RED), reimplemented locally rather than imported to keep this
# module free of a dependency on intelligence/brief/ (mirrors this file's
# own _has_outage_language precedent for the same reasoning).
#
# Four tiers, calibrated against the same 1000-event live sample so the
# INTERRUPT_NOW floor (>=75) is reserved for genuine compound severity, not
# "RED = always fires" (the alert-fatigue failure mode named in this
# mission's brief — see also this file's own outage-alert guards 1-6 above,
# which exist for exactly the same reason on a different push path):
#
#   CRITICAL (importance=90): RED AND cps230_relevance=True. cps230_relevance
#     itself is already a confidence-gated flag (classifier.py requires
#     explicit "CPS 230"/"operational resilience"/"critical operations"
#     language, or 2+ operational-risk-keyword hits) — pairing it with RED
#     severity is a compound "this is both customer/bank-impactful AND
#     genuinely operational-resilience-relevant" signal, not a single
#     keyword hit. Live sample: 3/1000 events (0.30%) — about 1 every ~4.3
#     days at this collection rate. All 3 real examples also carried
#     classifier confidence 0.74-0.92, i.e. all 3 would have crossed BOTH
#     attention_engine floors and fired a real INTERRUPT_NOW. A cadence of
#     roughly 1 every 4-5 days is in the same order of magnitude as this
#     file's own outage-alert path (documented above as "~1 push every 2.7
#     days -- a sustainable cadence"), not a flood.
#   RED (importance=55): customer_impact=='high' or banking_relevance
#     =='high', without cps230 confirmation. Lands in attention_engine's
#     CAN_BE_DELAYED band (40-74) — worth surfacing, not worth a page. Live
#     sample: 96/1000 (9.6%) — deliberately NOT promoted to the interrupt
#     floor, since customer_impact=='high' alone is a keyword match
#     ("critical"/"severe"/"major" etc., classifier.py's
#     _HIGH_IMPACT_KEYWORDS) that fires constantly on routine CVE/threat-
#     intel advisories using standard CVSS-critical language — promoting
#     this tier alone to interrupt_now was tried against the same sample
#     (a first-draft formula) and produced 50/1000 (5.0%) events crossing
#     both floors, ~1 every 2.5 HOURS at this collection rate — exactly the
#     over-firing this task was warned against, so rejected.
#   AMBER (importance=42): customer_impact=='medium' or banking_relevance
#     =='medium', otherwise. Still in the delayed band's low end. Live
#     sample: 402/1000 (40.2%).
#   GREEN (importance=15): everything else — at/under the
#     never_interrupt_importance_ceiling (20), so routed to NEVER_INTERRUPT
#     rather than cluttering the delayed band. Live sample: 499/1000
#     (49.9%) — correctly the majority; most collected items are routine.
#
# `confidence` is deliberately left untouched below — event.confidence
# (intelligence/classification/classifier.py's own per-event classification
# confidence: source_confidence_weight weighted with keyword-match count,
# 0.0-1.0) was already being passed through correctly; it does not need to
# be invented or copied from importance.
def _derive_attention_importance(event: RankedEvent) -> int:
    is_red = event.customer_impact == "high" or event.banking_relevance == "high"
    is_amber = event.customer_impact == "medium" or event.banking_relevance == "medium"

    if is_red and event.cps230_relevance:
        return 90
    if is_red:
        return 55
    if is_amber:
        return 42
    return 15


def _priority_score_for_event(event: RankedEvent, attention_importance: int) -> PriorityScore | None:
    """Score one ranked event through the Priority Engine if it clears the
    CAN_BE_DELAYED attention floor.

    Returns None for NEVER_INTERRUPT / SHOULD_SIMPLY_BE_REMEMBERED events
    (attention_importance below _PRIORITY_SCORING_IMPORTANCE_FLOOR) — scoring
    near-zero-importance events with placeholder weights produces misleading
    output with no operational value.

    Fields with no real source yet (value_dimensions, opportunity_value,
    time_sensitivity) are passed as None/empty — score_event() handles absent
    inputs gracefully (Blueprint §14 Wave 3 will supply these once the
    Relationship Model and domain opportunity scorers are live).

    Never raises — callers log a warning and continue on any failure.
    """
    if attention_importance < _PRIORITY_SCORING_IMPORTANCE_FLOOR:
        return None
    inputs = PriorityInputs(
        event_id=getattr(event, "event_id", None),
        domain="operational-resilience-intelligence",
        event_type=event.event_type,
        importance=attention_importance,
        confidence=round(event.confidence * 100),
        relevance=round(event.operational_relevance * 100),
        # time_sensitivity: not a RankedEvent field today — Wave 3 supply path
        time_sensitivity=None,
        # value_dimensions: requires Relationship Model edges — Wave 3
        value_dimensions={},
        # opportunity_value: requires comms/opportunities.py integration — Wave 3
        opportunity_value=None,
    )
    return score_event(inputs)


def save_event(event: RankedEvent, ori: dict | None = None,
               phase_a: dict | None = None) -> str | None:
    """Persist a ranked event. Returns event_id or None on failure.

    `ori` optionally supplies the WP4 enrichment columns for digest-sourced
    events (source_document_id, source_ref, brief_date, organisation,
    regulatory_topic, resilience_themes, watch_item_status, executive_relevance).
    `phase_a` optionally supplies the Phase A workflow columns (migration 0077:
    source_tier, signal_status, score_breakdown, risk_rating, canonical_signal_id,
    cluster_similarity, ...). Existing callers pass neither and behaviour is
    unchanged.
    """
    row = {
        "source_id": event.source_id,
        "raw_title": event.raw_title,
        "raw_summary": event.raw_summary,
        "canonical_url": event.canonical_url,
        "published_at": event.published_at.isoformat() if event.published_at else None,
        "collected_at": event.collected_at.isoformat(),
        "event_type": event.event_type,
        "geography": event.geography,
        "sector": event.sector,
        "operational_relevance": float(event.operational_relevance),
        "customer_impact": event.customer_impact,
        "banking_relevance": event.banking_relevance,
        "cps230_relevance": event.cps230_relevance,
        "dependency_risk": event.dependency_risk,
        "confidence": float(event.confidence),
        "rank_score": float(event.rank_score),
        "dedup_hash": event.dedup_hash,
        "suppressed": event.suppressed,
        "suppression_reason": event.suppression_reason,
        "affected_cves": event.affected_cves or None,
    }
    if not permissions.ai_permitted(getattr(event, "source_name", None), event.source_id):
        log.warning("event not stored: its source has no permission for AI processing of headlines")
        return None
    if permissions.publisher_unpermitted(getattr(event, "source_name", None), event.source_id):
        log.warning("event not stored: its source is a publisher with no explicit permission")
        return None
    if permissions.withheld(event):
        log.info("event not stored: it carries content of a publisher without permission under another source")
        return None
    from intelligence.ingestion import publisher_verification
    if publisher_verification.pending(event):           # backstop for any caller that did not release its batch first
        log.info("event not stored: it is waiting for publisher verification")
        return None
    restricted = permissions.is_metadata_only(getattr(event, "source_name", None), event.source_id)
    if restricted:                                      # whoever built the event, its text is not stored
        row["raw_summary"] = None
        ori = None
    # Provenance columns: included only when INTEL_PROVENANCE_COLUMNS says the migration was applied (default OFF: row unchanged).
    provenance = getattr(event, "provenance", None)
    row.update(provenance_row_fields(permissions.metadata_provenance(provenance) if restricted else provenance))
    if ori:
        bd = ori.get("brief_date")
        row.update({
            "source_document_id":  ori.get("source_document_id"),
            "source_ref":          ori.get("source_ref"),
            "brief_date":          bd.isoformat() if hasattr(bd, "isoformat") else bd,
            "organisation":        ori.get("organisation"),
            "regulatory_topic":    ori.get("regulatory_topic"),
            "resilience_themes":   ori.get("resilience_themes"),
            "watch_item_status":   ori.get("watch_item_status"),
            "executive_relevance": ori.get("executive_relevance"),
        })
    if phase_a:
        row.update({k: phase_a[k] for k in _PHASE_A_FIELDS if k in phase_a})
    # Original-publisher verification outcome (only present when an eligible aggregator item was verified; see
    # intelligence/ingestion/publisher_verification.py). Merged AFTER phase_a so scoring provenance is kept alongside it.
    merge_verification_record(row, None if restricted else getattr(event, "provenance", None))
    # CVE usage licence: any copy reproduces MITRE's designation and the licence, so the stored record itself carries them
    cve = attribution.is_nvd_record(getattr(event, "source_name", None), event.canonical_url, event.raw_title)
    if cve:
        row["score_provenance"] = {**(row.get("score_provenance") or {}), "cve_licence": attribution.cve_licence_lines()}
    result = _post("intelligence_events", row, on_conflict="dedup_hash")
    if result:
        event_id = result.get("event_id")

        # 2026-08-31 (Miro Status false-alarm investigation): a suppressed
        # event ("GitHub Status" low-impact rule, "status_page_low_impact_
        # minor" etc — see filter.py's should_suppress()) still reached this
        # point and fired a real INTERRUPT_NOW-class Telegram alert, because
        # neither the core_events publish below nor _maybe_push_outage_alert
        # ever checked event.suppressed — suppression only ever controlled
        # what a brief/exec-summary READ later, not whether a live alert
        # fired at persist time. Concrete case: a resolved, 10-month-old,
        # [Impact: minor]-tagged Miro Status incident, correctly suppressed
        # in the DB, still triggered a real-time alert because its keyword-
        # derived customer_impact=high/cps230_relevance=true reached
        # attention_engine's INTERRUPT_NOW floor regardless. Suppression is
        # this platform's own judgment that an event isn't worth acting on;
        # publishing it as a live ranked signal or outage alert directly
        # contradicted that judgment. Skip both post-persist alert paths for
        # a suppressed event - it's still fully persisted/queryable, just
        # silent, matching every other suppressed row.
        # A retained change is evidence, not a new development: it alerts or publishes only if it escalated or reopened a current incident.
        if event.suppressed or (getattr(event, "retained_change", False) and not getattr(event, "alert_on_change", False)):
            return event_id

        attention_importance = _derive_attention_importance(event)

        # Priority Engine wiring (MSN-0306 → activated here). Score every event
        # that clears the CAN_BE_DELAYED floor — NEVER_INTERRUPT and
        # SHOULD_SIMPLY_BE_REMEMBERED events are excluded (see
        # _priority_score_for_event). The score travels with the event via the
        # `metrics` field on core_events so any downstream consumer (brief
        # orchestrator, LCARS, Telegram dispatch) can read it without a
        # separate query. Non-blocking: a scoring failure never affects
        # intelligence_events persistence.
        priority_score: PriorityScore | None = None
        try:
            priority_score = _priority_score_for_event(event, attention_importance)
            if priority_score is not None:
                log.debug(
                    "[priority-engine] event_id=%s event_type=%s score=%.2f %s",
                    event_id,
                    event.event_type,
                    priority_score.total_score,
                    priority_score.explanation,
                )
        except Exception as exc:  # noqa: BLE001 - best-effort priority scoring, explicitly logged as non-blocking
            log.warning(
                "[priority-engine] scoring failed for event_type=%s (non-blocking): %s",
                event.event_type,
                exc,
            )

        metrics: dict = {}
        if priority_score is not None:
            metrics["priority_score"] = {
                "total_score": priority_score.total_score,
                "urgency_score": priority_score.urgency_score,
                "importance_score": priority_score.importance_score,
                "time_sensitivity_score": priority_score.time_sensitivity_score,
                "value_score": priority_score.value_score,
                "risk_score": priority_score.risk_score,
                "opportunity_score": priority_score.opportunity_score,
                "dominant_value_dimension": priority_score.dominant_value_dimension,
                "explanation": priority_score.explanation,
            }

        _publish_core_event(
            "intelligence.signal.ranked",
            # 2026-08-22: was round(row["rank_score"]) — see the dated
            # comment above _derive_attention_importance for why rank_score
            # (deflated by recency_decay/SRS, never observed >75 in a live
            # 1000-event sample) never let the Attention Engine's
            # INTERRUPT_NOW floor fire on real data, and why this
            # classification-derived severity score replaces it here.
            importance=attention_importance,
            confidence=round(row["confidence"] * 100),
            relevance=round(row["operational_relevance"] * 100),
            linked_entities=[event_id] if event_id else [],
            # USS-TJR-MSN-0339 WP2 / Briefs consolidation signal-leakage fix:
            # without this, a dispatched INTERRUPT_NOW push had no readable
            # content — the Attention Engine's own `reason` field is a
            # scoring formula ("importance=X >= Y AND confidence=Z >= W"),
            # not what actually happened. The real title is genuine content,
            # not new judgment about the signal's meaning — but it is an
            # observation (a headline), not a recommended action, so it goes
            # in `description`; `recommended_action` stays unset here rather
            # than being fabricated from raw signal text (interrupt_dispatcher.py
            # falls back to `description` when no real recommendation exists).
            description=row["raw_title"],
            metrics=({**metrics, "cve_licence": attribution.cve_licence_lines()} if cve else metrics) or None,
        )
        _maybe_push_outage_alert(event, event_id)
        return event_id
    return None


# ─── ORI Source Documents (WP3/WP5 — preserve raw briefs) ──────────────────────

def document_version_exists(file_path: str, content_sha: str) -> bool:
    """Dedup Gate 1: has this exact file version already been imported?"""
    if not content_sha:
        return False
    rows = _get(
        f"ori_source_documents?file_path=eq.{file_path}"
        f"&content_sha=eq.{content_sha}&limit=1"
    )
    return len(rows) > 0


def save_source_document(doc: dict) -> str | None:
    """Persist a raw brief document. Returns document_id or None on failure.

    Expects keys: source_id, file_name, file_path, blob_url, brief_date,
    content_sha, format_version, region, classification, raw_front_matter,
    raw_markdown, parse_warnings.
    """
    bd = doc.get("brief_date")
    row = dict(doc)
    if hasattr(bd, "isoformat"):
        row["brief_date"] = bd.isoformat()
    result = _post("ori_source_documents", row, on_conflict="file_path,content_sha")
    if result:
        return result.get("document_id")
    return None


def link_events_to_brief(event_ids: list[str], brief_id: str) -> None:
    """Update brief_id on included events. Uses individual PATCH calls."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        return
    for eid in event_ids:
        url = f"{SUPABASE_URL}/rest/v1/intelligence_events?event_id=eq.{eid}"
        headers = {**_headers(), "Prefer": "return=minimal"}
        body = json.dumps({"brief_id": brief_id}).encode()
        req = urllib.request.Request(url, data=body, headers=headers, method="PATCH")
        try:
            with urllib.request.urlopen(req, timeout=10):  # nosec B310 - url is built from SUPABASE_URL env var, always https - reviewed 2026-09-12
                pass
        except Exception as exc:  # noqa: BLE001 - best-effort event-to-brief linking, already logged with both ids
            log.warning("Could not link event %s to brief %s: %s", eid, brief_id, exc)


def load_recent_events(days: int = 14, limit: int = 200) -> list[dict]:
    """2026-08-13: ranking used to be pure rank_score.desc within the window,
    so a 6-day-old 0.98 always beat a 1-hour-old 0.90 — the window bounded
    how far back staleness could reach, but did nothing to weight recency
    inside it. Over-fetches the window (up to 3x limit) then re-sorts by a
    score decayed with a 3-day half-life, so genuinely fresh events can
    outrank older-but-higher-scored ones without discarding real severity —
    a 0.98 from yesterday still beats a 0.50 from an hour ago."""
    from datetime import timedelta
    from math import exp

    since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    fetch_limit = min(limit * 3, 600)
    rows = _get(
        f"intelligence_events"
        f"?collected_at=gte.{since}"
        f"&suppressed=eq.false"
        f"&signal_status=neq.DUPLICATE"
        f"&order=rank_score.desc"
        f"&limit={fetch_limit}"
    )
    rows = permissions.mask_rows(rows)
    if not rows:
        return rows

    half_life_days = 3.0
    now = datetime.now(UTC)

    def _effective_score(row: dict) -> float:
        raw = row.get("rank_score") or 0.0
        collected = row.get("collected_at")
        if not collected:
            return raw
        try:
            ts = datetime.fromisoformat(collected.replace("Z", "+00:00"))
        except ValueError:
            return raw
        age_days = max(0.0, (now - ts).total_seconds() / 86_400)
        return raw * exp(-age_days / half_life_days * 0.6931471805599453)  # ln(2)

    rows.sort(key=_effective_score, reverse=True)
    return rows[:limit]


# ─── Briefs ───────────────────────────────────────────────────────────────────

def save_brief(brief: ResilienceBrief) -> str | None:
    """Persist a ResilienceBrief. Returns brief_id or None on failure."""
    import dataclasses

    def _serialise(obj):
        if dataclasses.is_dataclass(obj):
            return dataclasses.asdict(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        return str(obj)

    top_events_json = [
        {
            "event_id": e.event_id,
            "title": e.title,
            "location": e.location,
            "event_type": e.event_type,
            "risk_rating": e.risk_rating,
            "summary": e.summary,
            "operational_impact": e.operational_impact,
            "so_what": e.so_what,
            "status": e.status,
            "source_name": e.source_name,
            "canonical_url": e.canonical_url,
            "rank_score": e.rank_score,
        }
        for e in brief.top_events
    ]

    row = {
        "brief_id": brief.brief_id,
        "generated_at": brief.generated_at.isoformat(),
        "period_start": brief.period_start.strftime("%Y-%m-%d"),
        "period_end": brief.period_end.strftime("%Y-%m-%d"),
        "sources_checked": brief.sources_checked,
        "sources_available": brief.sources_available,
        "sources_failed": brief.sources_failed,
        "sources_stale": brief.sources_stale,
        "events_evaluated": brief.events_evaluated,
        "events_included": brief.events_included,
        "events_suppressed": brief.events_suppressed,
        "executive_snapshot": brief.executive_snapshot,
        "emerging_themes": brief.emerging_themes,
        "forward_watch": brief.forward_watch,
        "cps230_implications": brief.cps230_implications,
        "bottom_line": brief.bottom_line,
        "top_events": top_events_json,
        "overall_risk": brief.overall_risk,
        "llm_used": brief.llm_used,
        "provider_used": brief.provider_used,
        "confidence": float(brief.confidence) if brief.confidence else None,
        "narrative_available": brief.narrative_available,
        "trigger_type": brief.trigger_type,
        # 2026-08-22: this is a single-user platform — the IN_REVIEW /
        # QA_PASSED / PUBLISHED approval chain (intelligence/workflow/
        # service.py) was built for a multi-reviewer newsroom and had no
        # reachable "publish" action anywhere in the portal for this daily
        # path, so briefs piled up IN_REVIEW forever (26/28 rows, confirmed
        # live 2026-08-22). Auto-publish at generation time instead. The
        # workflow module itself is left in place, just unused by this path.
        "approval_status": "PUBLISHED",
        "published_at": brief.generated_at.isoformat(),
        # Briefs canonical uplift (BRIEFS_CANONICAL_UPLIFT.md) — additive
        # columns, all optional; None is stored as-is (not fabricated).
        "morning_cycle_id": brief.morning_cycle_id,
        "coverage": brief.coverage,
        "comparison": brief.comparison,
        "domain_picture": brief.domain_picture,
        "known_unknowns": brief.known_unknowns,
    }
    result = _post("intelligence_briefs", row)
    if result:
        brief_id = result.get("brief_id")
        _publish_core_event(
            "intelligence.brief.generated",
            confidence=round(brief.confidence * 100) if brief.confidence else None,
            linked_documents=[brief_id] if brief_id else [],
            # MSN-0328 Wave 3: Telegram's /brief reads this brief's rich
            # content (bottom_line/overall_risk/themes) directly from
            # intelligence_briefs today. Attaching it here means the
            # canonical pipeline's event carries the same substance,
            # not just "a brief exists" -- required for Telegram to
            # converge without losing what it currently shows.
            metrics={
                "overall_risk": brief.overall_risk,
                "bottom_line": brief.bottom_line,
                "emerging_themes": brief.emerging_themes,
                "forward_watch": brief.forward_watch,
                "brief_id": brief_id,
            },
        )
        return brief_id
    return None


def load_latest_brief() -> dict | None:
    rows = _get("intelligence_briefs?order=generated_at.desc&limit=1")
    return rows[0] if rows else None


def brief_exists_for_cycle(morning_cycle_id: str) -> bool:
    """Idempotency check for the readiness-polling scheduler job
    (intelligence/scheduler.py) — has today's morning cycle already
    produced a brief, across any of the poll's several fires?"""
    rows = _get(f"intelligence_briefs?morning_cycle_id=eq.{morning_cycle_id}&limit=1&select=brief_id")
    return len(rows) > 0


def load_brief_archive(limit: int = 20, offset: int = 0) -> list[dict]:
    return _get(
        f"intelligence_briefs"
        f"?order=generated_at.desc"
        f"&limit={limit}"
        f"&offset={offset}"
    )


# ─── Downdetector baseline history / learned thresholds (migration 0121) ──────
# See intelligence/ingestion/downdetector_adapter.py (writes observations on
# every real fetch) and intelligence/ingestion/downdetector_thresholds.py
# (reads history, writes the recomputed per-source threshold nightly).

def save_downdetector_observation(
    source_name: str, sector: str, status: str, report_count: int | None,
) -> None:
    """Log one real Downdetector fetch's parsed (status, report_count) —
    called from DowndetectorAdapter.collect() on EVERY real fetch, not just
    ones that pass the two-layer push-alert gate. This is the accumulation
    ledger downdetector_thresholds.py::recompute_all() reasons over.
    Best-effort: _post() already logs and returns None on any failure
    rather than raising, so a Supabase hiccup here can never break the
    calling collect()."""
    _post("downdetector_baseline_history", {
        "source_name": source_name,
        "sector": sector,
        "status": status,
        "report_count": report_count,
    })


def load_downdetector_history(source_name: str, since_iso: str) -> list[dict]:
    """Real observation history for one source, oldest-first, since
    `since_iso` (an ISO-8601 timestamp). Used by recompute_all() to build
    the quiet-baseline distribution + known spike events the LLM reasons
    over. Returns [] (not an exception) on any read failure — the caller
    treats an empty/short history as insufficient, which is the correct,
    safe behaviour (falls back to the bootstrap default) either way."""
    import urllib.parse
    encoded_name = urllib.parse.quote(source_name, safe="")
    encoded_since = urllib.parse.quote(since_iso, safe="")
    return _get(
        f"downdetector_baseline_history"
        f"?source_name=eq.{encoded_name}"
        f"&observed_at=gte.{encoded_since}"
        f"&order=observed_at.asc"
        f"&limit=5000"
    )


def save_downdetector_threshold(
    source_name: str,
    sector: str,
    threshold_value: int,
    threshold_source: str,
    reasoning: str | None,
    history_days_used: int,
    llm_provider: str | None = None,
) -> None:
    """Upsert the current threshold in force for one source. threshold_source
    always records HOW this value was reached (bootstrap vs. LLM-learned vs.
    a bootstrap fallback after an LLM failure/sanity-guard rejection) — see
    migration 0121's table comment. Called once per source per nightly
    recompute run."""
    from datetime import datetime
    _post(
        "downdetector_learned_thresholds",
        {
            "source_name": source_name,
            "sector": sector,
            "threshold_value": threshold_value,
            "threshold_source": threshold_source,
            "reasoning": reasoning,
            "history_days_used": history_days_used,
            "llm_provider": llm_provider,
            "computed_at": datetime.now(UTC).isoformat(),
        },
        on_conflict="source_name",
    )


def load_all_downdetector_thresholds() -> dict[str, dict]:
    """Bulk read of every source's current learned/bootstrap threshold, keyed
    by source_name — used by downdetector_adapter.py's short-TTL in-process
    cache so a per-fetch gate check never needs its own live Supabase round
    trip (relevant now that the 6 tiered-cadence priority sources can be
    checked up to ~12x/day, see scheduler.py's _priority_tiered_collection_job).
    Returns {} (not an exception) on any read failure — callers fall back to
    the sector bootstrap default, which is the safe behaviour."""
    rows = _get("downdetector_learned_thresholds?select=*")
    return {row["source_name"]: row for row in rows}


def load_downdetector_thresholds_strict() -> dict[str, dict]:
    """As load_all_downdetector_thresholds(), but raises when the read fails, so
    the recompute job can tell "no stored rows" from "could not look"."""
    rows = _get_strict("downdetector_learned_thresholds?select=*")
    return {row["source_name"]: row for row in rows}
