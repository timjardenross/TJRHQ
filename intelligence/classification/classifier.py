"""
Event classifier — 100% rule-based, no LLM dependency.

Classifies each IntelligenceItem across:
  - event_type
  - geography
  - sector
  - operational_relevance (0.0–1.0)
  - customer_impact (low/medium/high)
  - banking_relevance (low/medium/high)
  - cps230_relevance (bool)
  - dependency_risk (bool)
  - confidence (0.0–1.0)

All rules are keyword-based against title + summary text.
Rules are additive: later rules can increase scores, not decrease them.
"""

import os
import re

from intelligence.classification.deduplicator import compute_hash
from intelligence.models import ClassifiedEvent, IntelligenceItem

# ─── Keyword tables ───────────────────────────────────────────────────────────

_EVENT_TYPE_RULES: list[tuple[str, list[str]]] = [
    ("cyber",                ["cyber", "ransomware", "malware", "phishing", "breach", "vulnerabilit",
                              "exploit", "cve", "ddos", "intrusion", "threat actor", "zero-day",
                              "data leak", "credential", "acsc", "incident response", "patch",
                              "critical security", "advisory"]),
    ("regulatory",           ["apra", "asic", "rba", "oaic", "asd", "austrac", "accc",
                              "regulation", "compliance", "cps 230", "cps230", "prudential",
                              "enforcement", "licence", "penalty", "breach notice",
                              "consultation paper", "information paper", "policy", "legislation"]),
    # 2026-08-10 fix (USS-TJR-MSN-0361): a live 30-day audit found 152/510
    # (30%) of ALL technology_outage-tagged events relied solely on the
    # bare vendor/platform terms below ("microsoft", "platform", "cloud",
    # "aws", etc.) with zero genuine outage-indicating language anywhere in
    # the text -- any story that merely mentions a tech vendor (earnings,
    # product launches, regulatory/political stories, unrelated tech news)
    # got tagged a technology_outage regardless of content. Same defect
    # class already fixed for 4 other categories on 2026-07-18, but those
    # were fixed by deleting ambiguous common-English-word substrings
    # ("port", "cards", "ses"...). That approach doesn't work here: these
    # terms are real vendor/product names that ARE the correct signal when
    # they co-occur with genuine incident language, so deleting them would
    # cost recall on real outages, not just cut false positives. Fix
    # instead requires each generic term below (see _TECH_OUTAGE_GENERIC /
    # _TELECOM_OUTAGE_GENERIC and the count-gating logic in classify())
    # to co-occur with at least one _OUTAGE_INDICATOR_TERMS hit before it
    # counts toward the category score -- mirrors _has_outage_language() in
    # intelligence_store.py (the narrower mitigation shipped 2026-08-09/10,
    # scoped only to the outage-push-alert trigger), applied here at the
    # classification source so every consumer (weekly report severity
    # counts, general signal feed, push alerts) benefits, not just one.
    # Re-verified against the same 30-day/664-event live sample: see
    # .claude/skills/bot-reviews/fixes-2026-08-09/msn-0361-classifier-fix.md
    # for full before/after numbers.
    ("technology_outage",    ["outage", "incident", "degraded", "unavailable", "service disruption",
                              "system failure", "service interruption", "aws", "azure", "google cloud",
                              "microsoft", "salesforce", "servicenow", "cloud", "platform",
                              "api failure", "latency", "error rate"]),
    ("telecom_outage",       ["telstra", "optus", "tpg", "vodafone", "nbn", "network outage",
                              "mobile network", "broadband", "telecommunications", "telco",
                              "internet outage", "connectivity"]),
    ("seismic_event",        ["earthquake", "magnitude", "seismic", "tremor"]),
    # 2026-07-18: removed "payment" (bare), "cards", "atm", "settlement", "swift"
    # (bare) after live-data review found 44/44 events in this category over 30
    # days were false positives — "payment" matched lawsuit/donation/budget
    # articles, "cards" matched "recession off the cards", "atm" matched
    # substrings inside unrelated words, "swift" matched Taylor Swift, not the
    # SWIFT payments network. Kept only terms specific enough that a genuine
    # hit means an actual payments-system story.
    ("payments_disruption",  ["eftpos", "bpay", "osko", "npp", "rba payment",
                              "clearing", "swift network", "swift payment",
                              "payments outage", "payment system outage", "payments system",
                              "auspaynet", "direct entry", "pe/cs", "high value payment", "hvcs"]),
    # 2026-07-18: same substring-collision defect found and fixed in
    # payments_disruption (see below) also present here, confirmed against
    # real data — "generation" false-matched "next-generation monetary and
    # financial system" (an unrelated finance piece) and "nem" is a substring
    # of "enemy", a common word in any conflict/rivalry article. Tightened to
    # phrases specific enough that a hit means genuine energy-grid content.
    ("energy_disruption",    ["aemo", "power outage", "electricity", "gas supply", "energy grid",
                              "grid", "load shedding", "blackout", "power generation",
                              "electricity generation", "nem market", "national electricity market"]),
    # 2026-07-18: "ses" (bare) false-matched "purposes" — "ses" is a common
    # English suffix (causes, expenses, licenses, businesses), so this was a
    # near-guaranteed false positive on any text discussing reasons/effects.
    # Tightened to require the acronym in an unambiguous SES context.
    ("severe_weather",       ["storm", "cyclone", "flood", "bushfire", "fire warning", "wildfire",
                              "grassfire", "heatwave", "fire danger", "bush fire", "grass fire",
                              "bom", "bureau of meteorology", "emergency warning", "evacuation",
                              "cfa", "nsw ses", "state emergency service", "rfs",
                              "severe weather", "rainfall", "wind warning"]),
    # 2026-07-18: "disruption" (bare) is the transport-category equivalent of
    # the payments_disruption bug — a generic word that appears in any
    # market/industry/political "disruption" story regardless of domain.
    # "train" false-matched "constraints" (consTRAINts) and the ML sense of
    # "train a model"; "bus" false-matched "abuse" (aBUSe). Tightened all
    # three; kept "airport"/"transurban"/"freeway"/etc as-is since compound,
    # multi-syllable terms don't have the same collision risk.
    ("transport_disruption", ["ptv", "train delay", "train cancelled", "train service", "trains cancelled",
                              "tram", "bus service", "bus route", "buses cancelled", "airport", "flight",
                              "transurban", "toll", "road closure", "freeway", "motorway",
                              "sydney trains", "metro", "transport disruption", "transport delay"]),
    ("physical_security",    ["physical security", "bomb threat", "suspicious package",
                              "armed robbery", "protest", "blockade", "building evacuation",
                              "lockdown", "security incident"]),
    ("third_party_disruption", ["third party", "vendor", "supplier", "outsourced", "managed service",
                                "service provider", "contractor", "dependency failure"]),
    ("geopolitical",         ["sanctions", "geopolitical", "nation state", "espionage",
                              "critical infrastructure attack", "state-sponsored", "tariff",
                              "trade disruption", "diplomatic"]),
    # 2026-07-18: "port" (bare) false-matched "support" and "reported" —
    # a 4-letter substring embedded in extremely common English words.
    # "import" is literally embedded in "important" (imPORTant). Tightened
    # to compound terms specific to actual port/import disruption.
    ("supply_chain",         ["supply chain", "logistics disruption", "port congestion", "port closure",
                              "port delay", "container port", "customs",
                              "import delay", "import ban", "shipping delay", "procurement"]),
    ("workforce",            ["strike", "industrial action", "workforce", "staffing",
                              "pandemic", "covid", "illness", "absenteeism"]),
]

# 2026-08-10 fix (USS-TJR-MSN-0361, see the dated comment above the
# technology_outage/telecom_outage entries for the full defect writeup):
# these terms are legitimate vendor/product/industry names, not the kind of
# common-English-word substring collision the 2026-07-18 fixes removed —
# they're the correct signal *when paired with genuine outage language*.
# Listed here, they only count toward their category's match score in
# classify() below if the text also contains an _OUTAGE_INDICATOR_TERMS hit.
_TECH_OUTAGE_GENERIC_TERMS = frozenset({
    "incident", "aws", "azure", "google cloud", "microsoft", "salesforce",
    "servicenow", "cloud", "platform",
})
_TELECOM_OUTAGE_GENERIC_TERMS = frozenset({
    "telstra", "optus", "tpg", "vodafone", "nbn", "mobile network",
    "broadband", "telecommunications", "telco", "connectivity",
})
_GENERIC_TERMS_REQUIRE_OUTAGE_LANGUAGE = {
    "technology_outage": _TECH_OUTAGE_GENERIC_TERMS,
    "telecom_outage": _TELECOM_OUTAGE_GENERIC_TERMS,
}

# Genuine outage/incident-report language. Mirrors (independently defined,
# to keep intelligence/classification/ free of a dependency on
# intelligence/persistence/) _OUTAGE_LANGUAGE_KEYWORDS in
# intelligence_store.py, which was verified against 90 days of push-eligible
# events: excludes exactly the known-bad matches while keeping every genuine
# incident report. Extended slightly here (a few more natural phrasings,
# e.g. "went down", "not working") since this list now gates classification
# for the full 30-day/664-event population, not just the push-eligible
# subset — see the fix's write-up for the re-verification against that
# broader sample.
#
# 2026-08-10 addendum to the fix above: the first cut of this list (plain
# dramatic-incident vocabulary) was verified against the 664-event sample
# and correctly excluded the unrelated-news false positives, but a second
# pass over what got EXCLUDED (per this mission's own instruction to sanity
# check the exclusions, not just the inclusions) surfaced real regressions
# -- genuine vendor status-page incidents ("Incident with Actions" /
# GitHub Actions capacity/failure reports, "R2 Availability Issues",
# "Network Performance Issues in Hamburg, Germany", "Workflow Send and
# Review Errors") that never use words like "outage"/"resolved"/"degraded"
# while the incident is still open, and so were wrongly demoted to "other".
# These status-page feeds (GitHub, Cloudflare, DocuSign, Zoom, Canva, etc.)
# share a distinctive structural fingerprint instead: timestamped status
# labels like "Investigating - ...", "Identified - ...", "Monitoring -
# ...", "Update - ...", "Scheduled - ..." (the Statuspage.io/similar
# incident-log template). That label format is specific enough to be a
# reliable standalone outage-indicator -- ordinary news prose doesn't write
# "Identified - " or "Investigating - " with that exact space-hyphen
# punctuation -- so it's added below alongside a few plain-English phrases
# the regression cases also used ("issue affecting", "rollback", etc).
_OUTAGE_INDICATOR_TERMS = (
    "outage", "degrad", "unavailable", "unable to access", "can't access",
    "cannot access", "service disruption", "disrupted", "disruption to",
    "system failure", "service interruption", "api failure", "elevated error",
    "error rate", "latency", "down for", "went down", "back online",
    "back up", "restored", "resolved", "mitigat", "network outage",
    "internet outage", "connectivity issue", "connectivity problem",
    "not working", "experiencing issues", "experiencing problems",
    "reported issues", "users reported", "users are reporting",
    "investigating -", "identified -", "monitoring -", "resolved -",
    "update -", "in progress -", "completed -", "scheduled -",
    "issue affecting", "availability issue", "errors accessing",
    "issues accessing", "experience errors", "experiencing errors",
    "rollback", "network disruption", "network problem",
)

# 2026-09-02 (Platform Health investigation): distinct from the outage
# vocabulary above — that list detects an item IS an incident report at all,
# this one detects the incident is now CLOSED. Statuspage.io-style feeds
# (Cloudflare, GitHub, etc.) mark closure with "This incident has been
# resolved" / a trailing "(resolved)" / "resolved -" timeline label; kept
# narrow and phrase-based (not bare "resolved") so an ongoing report that
# merely mentions a fix being "in progress" doesn't get misread as closed.
_RESOLVED_INDICATOR_PHRASES = (
    "this incident has been resolved", "(resolved)", "resolved -",
    "issue has been resolved", "has been fully resolved",
    "postmortem", "post-incident review",
)


def is_resolved_incident(title: str | None, summary: str | None = None) -> bool:
    """True if the title/summary explicitly marks the incident as closed.
    Used to keep closed incidents from outranking live ones in risk scoring
    and brief rendering (see intelligence_analyst.py, captains_brief.py)."""
    text = f"{title or ''} {summary or ''}".lower()
    return any(phrase in text for phrase in _RESOLVED_INDICATOR_PHRASES)


_GEOGRAPHY_AU = [
    "australia", "australian", "victoria", "new south wales", "queensland",
    "south australia", "western australia", "tasmania", "northern territory",
    "act", "canberra", "melbourne", "sydney", "brisbane", "perth", "adelaide",
    "hobart", "darwin", "apra", "asic", "rba", "acsc", "asd", "aemo",
    "bom", "cfa", "ses", "ptv", "transurban", "telstra", "optus", "nbn",
    "vic", "nsw", "qld", "sa", "wa", "tas", "nt",
]

# Australian institutions and operators whose names carry no Australian marker word. Demonstrated defect (24 Nov): 'NAB customers
# experiencing phone and internet banking outages', 'Coles Group investigating a cyber incident', 'Woolworths apologises after customers
# report drained gift card balances', 'Qantas ...', 'TPG Telecom ...', 'Commonwealth Bank ...' were all stored as geography=GLOBAL, so the
# ranker gave them the lowest geography weight. <=4-char names need a whole-word match (see classify()); longer names match as substrings.
_GEOGRAPHY_AU_ENTITIES = [
    "commonwealth bank", "commbank", "westpac", "anz", "cba", "national australia bank", "macquarie bank", "macquarie group", "suncorp",
    "bendigo bank", "bank of queensland", "bankwest", "st.george bank", "amp bank",
    "vocus", "aussie broadband", "vodafone australia", "tpg telecom", "tpg", "superloop", "singtel optus",
    "services australia", "mygov", "centrelink", "ato", "australia post", "auspost", "qantas", "virgin australia", "jetstar",
    "woolworths", "coles", "ausgrid", "endeavour energy", "western power", "powercor", "jemena", "ausnet", "energyaustralia", "origin energy",
    "agl", "asx", "auspaynet", "eftpos", "bpay", "pexa", "equifax australia",
]
# 'NAB' is also an English verb ('police nab suspect'): only the upper-case token counts.
_NAB_UPPER = re.compile(r"\bNAB\b")

_GEOGRAPHY_APAC = [
    "asia pacific", "apac", "singapore", "new zealand", "hong kong", "japan",
    "china", "india", "south korea", "indonesia", "malaysia", "philippines",
    "thailand", "taiwan",
]

_BANKING_KEYWORDS = [
    "bank", "banking", "financial institution", "anz", "cba", "nab", "westpac",
    "big four", "big 4", "macquarie", "credit union", "building society",
    "superannuation", "super fund", "insurance", "apra regulated",
    "payment system", "clearing", "settlement", "npp", "osko",
]

# CPS 230 keywords by confidence tier
# Tier 3 (High) — explicitly references CPS 230 or direct operational obligations
_CPS230_HIGH = [
    "cps 230", "cps230", "operational resilience", "material service provider",
    "critical operations", "critical functions", "service continuity",
    "business continuity obligation", "bcp requirement", "drp",
]
# Tier 2 (Medium) — operational risk / third-party risk signals
_CPS230_MEDIUM = [
    "operational risk", "third party risk", "outsourcing risk",
    "business continuity", "disaster recovery", "incident management",
    "service disruption", "technology risk", "concentration risk",
    "outsourced", "managed service", "cloud provider",
    # Added 2026-08-31 (validation suite regression, fortinet_credential_
    # exposure case): the medium tier was written from a third-party/
    # outsourcing/business-continuity lens, so a real cyber incident about
    # "credential exposure"/"malicious campaign" against firewalls/VPN
    # gateways matched zero keywords despite event_type=="cyber" already
    # putting it on the medium-hits-required path (line ~360). Checked
    # live: 1758 of 1760 event_type="cyber" rows have cps230_relevance=
    # false — this was a systemic gap in cyber-incident-severity language,
    # not an isolated miss. These terms are scoped to fire only after
    # event_type is already one of the cyber/outage/disruption tuple
    # below, so they can't inflate cps230_confidence for an unrelated
    # (e.g. regulatory) event_type on their own.
    "credential exposure", "malicious campaign", "compromised", "compromise",
    "exploited", "exploitation", "unauthorized access", "unauthorised access",
    "zero-day", "ransomware", "data breach", "security breach",
]
# Legacy combined list for backward compat in other modules
_CPS230_KEYWORDS = _CPS230_HIGH + _CPS230_MEDIUM

_DEPENDENCY_KEYWORDS = [
    "cloud", "aws", "azure", "google cloud", "microsoft", "salesforce",
    "servicenow", "third party", "outsourced", "managed service",
    "vendor", "supplier", "service provider", "critical dependency",
    "telstra", "optus", "nbn", "swift", "visa", "mastercard",
]

_HIGH_IMPACT_KEYWORDS = [
    "critical", "severe", "major", "significant", "widespread", "nationwide",
    "national outage", "extended outage", "data breach", "ransomware", "zero-day",
    "emergency", "evacuation", "fatalities", "mass disruption",
]

_MEDIUM_IMPACT_KEYWORDS = [
    "degraded", "partial", "some customers", "intermittent", "delays",
    "affected users", "impacted", "disruption", "warning", "advisory",
]

# Category → base operational relevance
_CATEGORY_RELEVANCE = {
    "regulatory":             0.7,
    "emergency_management":   0.6,
    "critical_infrastructure": 0.75,
    "cloud_technology":       0.65,
    "banking_payments":       0.80,
    "transport":              0.35,
    "media":                  0.25,
}


# ─── AU relevance gate (default OFF) ──────────────────────────────────────────
# Measured 2026-11-24 (30 days): 475 events scored operational_relevance >= 0.85, 301 of them geography=AU, and 183 of those 301 are
# event_type=regulatory (base 0.70 + the 0.15 AU lift = exactly 0.85) - political news, APRA/ASIC statistics, speeches, IT-channel partner
# news. The AU lift rewards mentioning an Australian institution, not an operational disruption. With the flag on, HIGH relevance (>= 0.85)
# requires a stated disruption/consequence signal in the text; without one the score is capped at AU_GATE_CAP (below HIGH). Read at call time.
AU_GATE_FLAG = "AU_RELEVANCE_DISRUPTION_GATE_V1"
AU_GATE_CAP = 0.80
HIGH_RELEVANCE = 0.85
# Only \b, alternation, \s, \w and ? are used so the same pattern runs unchanged in PostgreSQL (\b -> \y) for A/B measurement.
DISRUPTION_SIGNAL_PATTERN = (
    r"\b(?:outages?|disrupt\w*|offline|unavailable|interruptions?|blackouts?|power cuts?|without power|knocked out|grounded|cancell?ed|cancell?ations|"
    r"(?:went|goes|is|are|was|were|been|still|remain\w*) down|systems? down|unable to|cannot (?:access|log|use|connect)|can't (?:access|log|use|connect)|"
    r"locked out|degraded|failures?|failed|crash\w*|evacuat\w*|floods?|flooding|flooded|bushfires?|cyclones?|heatwaves?|storms?|"
    r"ransomware|data breach|breach\w*|hack\w*|infiltrat\w*|intrusions?|cyber ?attacks?|cyber incidents?|compromised|stolen|leaked|exploited|actively exploited|zero-day|"
    r"affected customers|customers affected|impacted customers|customers impacted|emergency warnings?|"
    r"wildfires?|fire warnings?|fire emergency|emergency fire|fire danger|shelter in place|shelter indoors|"
    r"vulnerabilit(?:y|ies)|critical (?:flaws?|bugs?)|remote code execution|rce|"
    r"(?:attack|attacked)s? (?:on|against))\b"
)
_DISRUPTION_SIGNAL_RX = re.compile(DISRUPTION_SIGNAL_PATTERN, re.IGNORECASE)


def au_gate_enabled() -> bool:
    return os.getenv(AU_GATE_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def has_disruption_signal(text: str) -> bool:
    """True when the text states an operational disruption or consequence (outage, offline, breach, evacuation ...), as opposed to
    merely naming an institution, a regulator, a policy or a statistic."""
    return bool(_DISRUPTION_SIGNAL_RX.search(text or ""))


_LEGISLATION_SOURCE = "Federal Register of Legislation"
_AU_GOVERNMENT_SOURCES = frozenset({_LEGISLATION_SOURCE, "NSW Ministerial Releases"})     # each speaks for its own jurisdiction
_CVE_PATTERN = re.compile(r"CVE-\d{4}-\d{4,7}", re.IGNORECASE)


def extract_cves(title: str, summary: str | None) -> list[str]:
    """Real CVE IDs found in title/summary text, deduped, uppercased.
    Cheap regex extraction — no NVD/CISA KEV cross-referencing (that would
    determine mitigation_available/known_exploit_public, a separate,
    heavier follow-up requiring an external API integration)."""
    text = f"{title} {summary or ''}"
    return sorted({m.upper() for m in _CVE_PATTERN.findall(text)})


def classify(item: IntelligenceItem) -> ClassifiedEvent:
    """
    Classify a single IntelligenceItem.
    All scoring is deterministic and LLM-free.
    """
    text = f"{item.raw_title} {item.raw_summary or ''}".lower()
    words = set(re.findall(r"[\w\-']+", text))

    # ── Event type ────────────────────────────────────────────────────────────
    event_type = "other"
    best_match = 0
    for etype, keywords in _EVENT_TYPE_RULES:
        generic_terms = _GENERIC_TERMS_REQUIRE_OUTAGE_LANGUAGE.get(etype)
        if generic_terms:
            # USS-TJR-MSN-0361: a bare vendor/platform/"incident" hit only
            # counts here if genuine outage language is also present —
            # otherwise a story that merely mentions "Microsoft" or
            # "platform" (earnings, product launch, regulatory news, etc.)
            # would tag as an outage regardless of content.
            has_outage_language = any(kw in text for kw in _OUTAGE_INDICATOR_TERMS)
            count = sum(
                1 for kw in keywords
                if kw in text and (kw not in generic_terms or has_outage_language)
            )
        else:
            count = sum(1 for kw in keywords if kw in text)
        if count > best_match:
            best_match = count
            event_type = etype

    if item.source_name == _LEGISLATION_SOURCE:
        event_type = "regulatory"       # the register holds law: its titles need not say so

    # ── Geography ─────────────────────────────────────────────────────────────
    # 2026-09-04: short state-abbreviation keywords ("wa", "sa", "act",
    # "nt") were matched with plain substring `kw in text`, which matches
    # inside completely unrelated words — "wa" inside "Water"/"software"/
    # "malware"/"firmware", "sa" inside "USA"/"necessary", "act" inside
    # "impact"/"contact"/"exact". Confirmed live: a CISA advisory for a
    # Netherlands-HQ'd vendor ("IXON VPN Client", worldwide deployment, zero
    # AU content) was tagged geography=AU purely because its CISA
    # boilerplate mentions "Water and Wastewater" — the false AU tag then
    # added +0.15 to operational_relevance, part of why it capped at 1.00
    # and got pushed to Telegram as if genuinely AU/Captain-relevant. Short
    # (<=4 char) keywords now require a whole-word match against the
    # already-tokenized `words` set; longer/multi-word phrases
    # ("australia", "new south wales") keep substring matching since they
    # can't collide this way.
    au_hits = sum(
        1 for kw in _GEOGRAPHY_AU
        if (kw in words if len(kw) <= 4 else kw in text)
    )
    apac_hits = sum(
        1 for kw in _GEOGRAPHY_APAC
        if (kw in words if len(kw) <= 4 else kw in text)
    )
    entity_text = text.replace("south africa", " ")          # South African Woolworths/Coles-named items are not Australian
    entity_hits = sum(
        1 for kw in _GEOGRAPHY_AU_ENTITIES
        if (kw in words if len(kw) <= 4 else kw in entity_text)
    )
    if "south africa" in text:
        entity_hits -= int("woolworths" in text)
    if au_hits > 0 or entity_hits > 0 or _NAB_UPPER.search(f"{item.raw_title or ''} {item.raw_summary or ''}"):
        geography = "AU"
    elif apac_hits > 0:
        geography = "APAC"
    else:
        geography = "GLOBAL"

    if item.source_name in _AU_GOVERNMENT_SOURCES:
        geography = "AU"                # an Australian government's own register or releases

    # ── Sector ────────────────────────────────────────────────────────────────
    sector = _infer_sector(event_type, text)

    # ── Operational relevance ─────────────────────────────────────────────────
    # Start from category base, boost for AU geography and high-impact signals
    # We don't have category here — use event_type to approximate
    op_rel = _base_op_relevance(event_type)
    if geography == "AU":
        op_rel = min(1.0, op_rel + 0.15)
    if any(kw in text for kw in _HIGH_IMPACT_KEYWORDS):
        op_rel = min(1.0, op_rel + 0.20)
    if au_gate_enabled() and op_rel >= HIGH_RELEVANCE and not has_disruption_signal(text):
        op_rel = min(op_rel, AU_GATE_CAP)       # HIGH needs a stated disruption/consequence, not an AU institution mention alone

    # ── Customer impact ───────────────────────────────────────────────────────
    if any(kw in text for kw in _HIGH_IMPACT_KEYWORDS):
        customer_impact = "high"
    elif any(kw in text for kw in _MEDIUM_IMPACT_KEYWORDS):
        customer_impact = "medium"
    else:
        customer_impact = "low"

    # ── Banking relevance ─────────────────────────────────────────────────────
    banking_hits = sum(1 for kw in _BANKING_KEYWORDS if kw in text)
    if banking_hits >= 3 or event_type in ("regulatory", "payments_disruption"):
        banking_relevance = "high"
    elif banking_hits >= 1 or event_type in ("technology_outage", "cyber"):
        banking_relevance = "medium"
    else:
        banking_relevance = "low"

    # ── CPS 230 relevance — confidence-gated (0=none, 1=low, 2=medium, 3=high) ─
    # Only set cps230_relevance=True at confidence >= 2.
    # Routine APRA statistics and speeches never qualify without explicit CPS230 language.
    _routine_publication = any(re.search(pat, text) for pat in [
        r"statistics for (january|february|march|april|may|june|july|august|september|october|november|december)",
        r"quarterly (statistics|data)",
        r"monthly (statistics|authorised deposit)",
        r"(remarks|speech|address|keynote) (to|at) the",
    ])
    high_hits   = sum(1 for kw in _CPS230_HIGH   if kw in text)
    medium_hits = sum(1 for kw in _CPS230_MEDIUM if kw in text)

    if high_hits >= 1:
        cps230_confidence = 3
    elif medium_hits >= 2:
        cps230_confidence = 2
    elif medium_hits >= 1 and event_type in (
        "technology_outage", "cyber", "telecom_outage", "third_party_disruption", "payments_disruption",
    ):
        # payments_disruption added 2026-07-18: live data showed 44 payments_disruption
        # events over 30 days (avg operational_relevance 1.0, the maximum) with zero
        # flagged cps230_relevance — this event_type was missing from the medium-hits
        # path even though payments/clearing/settlement disruption is CPS230 heartland
        # (a "critical operation" almost by definition). It could previously only be
        # flagged via high_hits>=1 (literal "CPS 230" text), which payments-outage news
        # essentially never contains.
        cps230_confidence = 2
    elif event_type == "regulatory" and not _routine_publication and banking_hits >= 2:
        cps230_confidence = 2
    elif event_type == "regulatory" and not _routine_publication and medium_hits >= 1:
        # Substantive (non-routine) regulatory content carrying an operational-risk
        # signal (e.g. "APRA draft guidance on business continuity") is CPS 230
        # heartland. The routine-publication guard already excludes statistics /
        # speeches (which have 0 medium hits), so this keeps recall on real guidance
        # without reopening the false-positive hole cc9f1307 closed.
        cps230_confidence = 2
    elif medium_hits >= 1 or (event_type == "regulatory" and not _routine_publication):
        cps230_confidence = 1
    else:
        cps230_confidence = 0

    cps230_relevance = cps230_confidence >= 2

    # ── Dependency risk ───────────────────────────────────────────────────────
    dep_hits = sum(1 for kw in _DEPENDENCY_KEYWORDS if kw in text)
    dependency_risk = dep_hits >= 2 or event_type in ("technology_outage", "telecom_outage", "third_party_disruption")

    # ── Confidence ────────────────────────────────────────────────────────────
    # Source confidence weight + signal strength (more keyword hits = higher confidence)
    confidence = round(
        min(1.0, item.source_confidence_weight * 0.7 + min(best_match, 5) * 0.06), 2
    )

    dedup_hash = compute_hash(item)
    affected_cves = extract_cves(item.raw_title, item.raw_summary)

    return ClassifiedEvent(
        event_id=str(__import__("uuid").uuid4()),
        source_id=item.source_id,
        source_name=item.source_name,
        source_priority=item.source_priority,
        source_confidence_weight=item.source_confidence_weight,
        source_category=item.source_category,
        raw_title=item.raw_title,
        shared_address=item.shared_address,
        raw_summary=item.raw_summary,
        canonical_url=item.canonical_url,
        published_at=item.published_at,
        collected_at=item.collected_at,
        dedup_hash=dedup_hash,
        event_type=event_type,
        geography=geography,
        sector=sector,
        operational_relevance=round(op_rel, 2),
        customer_impact=customer_impact,
        banking_relevance=banking_relevance,
        cps230_relevance=cps230_relevance,
        dependency_risk=dependency_risk,
        confidence=confidence,
        affected_cves=affected_cves,
        provenance=getattr(item, "provenance", None),
    )


def _base_op_relevance(event_type: str) -> float:
    return {
        "regulatory":              0.70,
        "cyber":                   0.75,
        "technology_outage":       0.65,
        "telecom_outage":          0.60,
        "payments_disruption":     0.80,
        "energy_disruption":       0.65,
        "severe_weather":          0.55,
        "transport_disruption":    0.35,
        "physical_security":       0.45,
        "third_party_disruption":  0.60,
        "geopolitical":            0.40,
        "supply_chain":            0.40,
        "workforce":               0.35,
        "other":                   0.20,
    }.get(event_type, 0.20)


def _infer_sector(event_type: str, text: str) -> str:
    if event_type in ("regulatory", "payments_disruption") or any(k in text for k in ["bank", "financial"]):
        return "financial_services"
    if event_type in ("technology_outage", "telecom_outage"):
        return "technology"
    if event_type == "energy_disruption":
        return "energy"
    if event_type == "severe_weather":
        return "emergency_management"
    if event_type == "transport_disruption":
        return "transport"
    if event_type == "cyber":
        return "cyber_security"
    return "cross_sector"
