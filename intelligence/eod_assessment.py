"""End-of-day executive intelligence assessment (flag BRIEF_EOD_ASSESSMENT_V1, default OFF).

Answers one question: how has the resilience environment changed since this morning, and what matters overnight and tomorrow?

Deterministic and pure: no model call, no network, no write. It reuses the shared evidence foundation (``brief_evidence``), incident
clustering (``incident_clustering``) and the morning brief that was actually stored. It takes no capacity input, so personal data
cannot enter it; the capacity block is rendered separately by ``captains_brief``.

It has no dependency on the judgement capability (``intelligence.judgements``).

Line labels:
  FACT       officially confirmed
  REPORTED   stated by publishers, not officially confirmed (strength is shown)
  FORECAST   warning, forecast or dated future notice
  ASSESSMENT rule-based reading of the above; potential effects are worded as potential
"""
from __future__ import annotations

import html
import logging
import os
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from intelligence import brief_evidence as be
from intelligence import event_detection as ed
from intelligence import freshness as fr
from intelligence import incident_clustering as ic
from intelligence import requirements as req
from intelligence import tiered_brief as tb
from intelligence.brief import significance_edition as se
from intelligence.brief import story_consolidation as sc
from intelligence.brief_reliability import MORNING_TIME

log = logging.getLogger("eod_assessment")

FLAG = "BRIEF_EOD_ASSESSMENT_V1"
WINDOW_HOURS = 72
CHANGE_LIMIT = 6
SECTION_LIMIT = 4
WATCH_LIMIT = 6
POLICY_LIMIT = 6              # a lower limit hid a rates-and-lending decision behind two repeats of other stories

NEW = "NEW"
ESCALATING = "ESCALATING"
DETERIORATING = "DETERIORATING"
IMPROVING = "IMPROVING"
RESOLVED = "RESOLVED"
STRENGTHENED = "CONFIRMATION STRENGTHENED"
UPDATED = "CONTINUING, further reporting"
UNCHANGED = "CONTINUING, no new reporting"
NOT_COMPARED = "NOT COMPARED"
REPORTING = "NEW REPORTING, currency not verified"   # never counted as a change: the event may be old
CHANGE_STATES = (DETERIORATING, ESCALATING, NEW, RESOLVED, IMPROVING, STRENGTHENED)
_STATUS_CHANGES = (DETERIORATING, RESOLVED, IMPROVING)
_CHANGE_ORDER = (DETERIORATING, RESOLVED, IMPROVING, ESCALATING, NEW, STRENGTHENED)    # what is listed first when the list is capped

_PRIORITY_RANK = {"REFERENCE": 0, "WATCH": 1, "VERIFY": 2, "ESCALATE": 3}
_EVIDENCE_RANK = {"unverified": 0, "reported": 1, "corroborated": 2, "officially_confirmed": 3}
_FIRM = ("officially_confirmed", "corroborated")
_STATE_WORDS = {"ongoing": "ongoing", "partially_restored": "partially restored", "restored": "restored", "unknown": "current status unknown"}

_SECTOR_EFFECT = {
    "telecom": "could affect voice, data, emergency calls and services that depend on connectivity, including payments",
    "finance": "could affect customers' access to money and payments, and attract regulatory attention to operational resilience",
    "energy": "could affect sites and services that depend on grid supply, including communications and water",
    "cloud_platform": "could affect organisations that depend on the same provider, wherever they are",
    "health": "could affect patient care and clinical systems",
    "aviation": "could affect travel and time-critical freight",
    "transport_water": "could affect movement of people and goods or water supply",
    "government": "could affect access to government services and payments",
    "emergency_services": "could affect public safety response",
    "retail_food": "could affect supply and payment at the point of sale",
}
_SECTOR_NAMES = {"telecom": "telecommunications", "finance": "banking and finance", "energy": "energy", "cloud_platform": "cloud and platforms",
                 "health": "health", "aviation": "aviation", "transport_water": "transport and water", "government": "government services",
                 "emergency_services": "emergency services", "retail_food": "retail and food supply", "consumer_service": "consumer services"}
_PROFESSIONAL = ("finance", "telecom")
# The stored sector ``transport_water`` covers two services. Water is claimed only when the reporting names it.
_WATER_RX = re.compile(r"\b(?:water|sewage|sewerage|wastewater|dams?|desalination)\b", re.IGNORECASE)
_TRANSPORT_RX = re.compile(r"\b(?:rail\w*|trains?|trams?|bus(?:es)?|ferr(?:y|ies)|ports?|freight|roads?|highway|tunnel|bridge|transport)\b", re.IGNORECASE)


def _sector_words(sector: str, text: str) -> tuple[str, str | None]:
    """(name, potential effect) for a sector, narrowed for transport and water."""
    if sector == "transport_water":
        water, transport = bool(_WATER_RX.search(text)), bool(_TRANSPORT_RX.search(text))
        if transport and not water:
            return "transport", "could affect movement of people and goods"
        if water and not transport:
            return "water", "could affect water supply"
    return _SECTOR_NAMES[sector], _SECTOR_EFFECT.get(sector)

# Australian regulators and agencies. A headline counts as a regulatory item when one of them is the actor (name followed by what it
# did), or when the report comes from the body's own feed.
_REGULATORS = r"APRA|ASIC|ACMA|OAIC|RBA|ACCC|AUSTRAC|AEMO|ACSC|Treasury"
_REGULATOR_SOURCE_RX = re.compile(rf"\b(?:{_REGULATORS})\b")
# Order matters: an explicit proposal or comment is never promoted to a decision.
_POLICY_KINDS = (
    (1, "PROPOSAL or consultation (no decision yet)", r"consult\w*|propos\w+|draft\w*|discussion paper|seeks? (?:feedback|views|submissions)"),
    (3, "COMMENTARY (not a decision)", r"says?|said|speech|remarks|calls? for|urges?|warns?|flags?|flagging|signals?"),
    (0, "DECISION or enforcement action", (r"su(?:es|ed|ing)|fin(?:es|ed)|penali[sz]\w+|commenc\w+|bans?|banned|disqualif\w+|cancel\w*|suspend\w*|"
                                         r"impos\w+|orders?|ordered|accepts?|finali[sz]\w+|sets?|keeps?|kept|retains?|holds?|releases?|released|launche[sd]")),
    (2, "GUIDANCE (not a rule change)", r"guidance|guide"),
)
_ACTOR_RX = [(rank, label, re.compile(rf"\b({_REGULATORS})\b(?!'s )[^,;:|]{{0,40}}?\b(?:{verbs})\b", re.IGNORECASE)) for rank, label, verbs in _POLICY_KINDS]
_GUIDANCE_RX = re.compile(r"\bguidance\b", re.IGNORECASE)
_FILLER = frozenset(["the", "a", "an", "to", "of", "for", "on", "in", "and", "with", "as", "at", "by", "its", "new", "over", "after", "despite", "more", "australia", "australian", "s", "apra", "asic", "acma", "oaic", "rba", "accc", "austrac", "aemo", "acsc", "treasury", "sues", "sued", "finalises", "finalizes", "sets", "keeps", "kept", "retains", "holds", "releases", "released", "publishes", "issues", "says", "rules", "requirements"])
# A disruption announced for later is not one in progress.
_PLANNED_RX = re.compile(r"\b(?:to be|could be|will be|set to be|are to be)\b[^.]{0,40}\b(?:disrupted|cancelled|offline|replaced|suspended|shut)\b"
                         r"|\bfrom (?:next )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.IGNORECASE)
# Industrial action affirmed as stopped: the subject and the verb must be adjacent, so "trains suspended due to strike" does not match.
_ACTION = r"(?:strikes?|industrial action|stoppage|walk[- ]?out)"
_STOOD_DOWN_RX = re.compile(
    rf"\b{_ACTION}(?: action)? (?:(?:has|have) been |was |is |are )?(?:suspended|called off|cancelled|averted|abandoned|scrapped|halted)\b"
    rf"|\b(?:suspends|calls off|halts|blocks|averts|ends) (?:the |a |planned )?(?:[a-z]+ ){{0,2}}?{_ACTION}\b", re.IGNORECASE)
_HEDGE_RX = re.compile(r"\?|\b(?:could|may|might|bid|seek\w*|asks?|asked|appl\w+|not|refus\w+|reject\w+|whether|unless|if|calls? for|push\w*|"
                       r"part(?:ly|ial\w*)|one|some)\b", re.IGNORECASE)
_INDUSTRIAL_RX = re.compile(r"\b(?:strikes?|industrial|stoppage|walk[- ]?out|fair work commission)\b", re.IGNORECASE)
_PLACE_RX = re.compile(r"\b(?:nsw|new south wales|sydney|victoria|melbourne|queensland|brisbane|western australia|perth|south australia|"
                       r"adelaide|tasmania|hobart|act|canberra|northern territory|darwin)\b", re.IGNORECASE)
_PLACES = {"new south wales": "nsw", "sydney": "nsw", "melbourne": "victoria", "brisbane": "queensland", "perth": "western australia",
           "adelaide": "south australia", "hobart": "tasmania", "canberra": "act", "darwin": "northern territory"}
_ACTION_GENERIC = frozenset(["strike", "industrial", "action", "suspended", "fair", "work", "commission", "hearing", "decision", "union",
                             "planned", "friday", "week", "rail"])
# Consequences that, appearing for the first time after the morning brief, make an incident worse rather than merely re-reported.
_CONSEQUENCE_RX = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\b(?:destroy\w*|homes? lost|damaged)\b", r"\b(?:killed|dead|deaths?|injur\w+)\b", r"\bevacuat\w+\b",
    r"\b(?:cancel\w*|replaced by|suspended)\b", r"\b(?:passport\w*|customer (?:data|records)|stolen data)\b"))
# Words that cannot by themselves show two reports are about the same thing.
_LINK_GENERIC = frozenset(["service", "services", "outage", "disruption", "disrupted", "after", "could", "from", "week", "with", "that", "this", "have",
                           "been", "will", "their", "says", "more", "australia", "australian", "customer", "customers", "major", "decision"])
_HAZARD_OUTLOOK_RX = re.compile(r"\b(?:risk|outlook|forecast|expected|could|may|season|prepar\w+|warning of)\b", re.IGNORECASE)


def enabled() -> bool:
    return os.getenv(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


# Priority 3, Increment 1. Both default OFF; with both unset the output is unchanged.
FIXES_FLAG = "PDB_P3_BRIEF_FIXES"                  # direction of change, regulator publications, repeats, coverage and portal wording
SELECTION_FLAG = "PDB_P3_CONSEQUENCE_SELECTION"    # "1" adds the items; "shadow" only logs what would have been added
SELECTION_LIMIT = 2                                # a cap, never a quota
CHANGE_ASSESSMENT_HEADING = "CHANGE SINCE 07:00 (assessed)"
SELECTED_HEADING = "SELECTED ON STATED CONSEQUENCE"
EVENING_CHANGE_LIMIT = 4


def fixes_enabled() -> bool:
    return os.getenv(FIXES_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


CONSOLIDATION_FLAG = "EDITION_CONSOLIDATION_V1"


PUBLISHED_WINDOW_FLAG = "EDITION_PUBLISHED_WINDOW_V1"


def published_window_enabled() -> bool:
    """New means published within the edition window (Captain, 8 Dec). Default OFF in production; always on with the significance
    edition, whose breadth view already applies it."""
    return any(os.getenv(f, "").strip().lower() in ("1", "true", "yes", "on") for f in (PUBLISHED_WINDOW_FLAG, "EDITION_SIGNIFICANCE_V1"))


PUB_NEW, PUB_EARLIER, PUB_UNDATED, PUB_TIME_UNKNOWN = "new", "published earlier", "undated", "same day, time not stated"


def publication_status(e: dict, since: datetime) -> str:
    """How an item collected since ``since`` stands against the edition window, from what the item itself states. Never assumes a time:
    a stamp at exactly midnight UTC may be a date without a time (the collector stores dates that way), so it is new only when its
    date is after the window opened (local date), earlier when before, and otherwise ``PUB_TIME_UNKNOWN``. Publication status never
    changes which items are available: availability is decided by collection time alone, so no assumed time can add hindsight."""
    p = _when(e.get("published_at"))
    if p is None:
        return PUB_UNDATED
    if (p.hour, p.minute, p.second) == (0, 0, 0):
        opened = since.astimezone(ZoneInfo("Australia/Melbourne")).date()
        return PUB_NEW if p.date() > opened else PUB_EARLIER if p.date() < opened else PUB_TIME_UNKNOWN
    return PUB_NEW if p >= since else PUB_EARLIER


def dating_label(e: dict, status: str) -> str:
    """The reader's label for an item whose publication time is not established; "" for a newly published item."""
    if status == PUB_TIME_UNKNOWN:
        return f"dated {str(e.get('published_at'))[:10]}, time not stated; newly collected, not confirmed as newly published"
    if status == PUB_UNDATED:
        return "publication date not stated; newly collected, not confirmed as newly published"
    return ""


def published_since(e: dict, since: datetime) -> bool:
    """True only when the item itself establishes publication within the edition window."""
    return publication_status(e, since) == PUB_NEW


def consolidation_enabled() -> bool:
    """Story-level consolidation and significance-led ordering in the delivered edition (Transform increment 2). Default OFF."""
    return os.getenv(CONSOLIDATION_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def selection_mode() -> str:
    """"on", "shadow" or "off"."""
    value = os.getenv(SELECTION_FLAG, "").strip().lower()
    return "on" if value in ("1", "true", "yes", "on") else "shadow" if value == "shadow" else "off"


def source_limitations() -> list[str]:
    """Known collection gaps that apply to any public-source product."""
    return ["Reduced Telstra coverage: the Telstra service-alert feed is inactive. A quiet Telstra picture is not evidence of no disruption."]


# ── the morning record ────────────────────────────────────────────────────────

@dataclass
class MorningRecord:
    """What the stored morning brief actually carried. Only ids and incident entry lines are read from it; no other text is reused."""
    generated_at: datetime
    report_ids: frozenset
    incident_ids: frozenset
    entries: dict            # incident id -> (headline, restoration state words)
    text: str
    caveat: str | None = None


_ENTRY_RX = re.compile(r"^- (.+) \((ongoing|partially restored|restored|current status unknown|current hazard|hazard downgraded or contained|hazard, currency not verified|announced, not started|action suspended|suspension unverified|forecast, not an incident|currency not verified|no restoration status); \d+ reports; (inc-[0-9a-f]{10})\)", re.MULTILINE)


# The untiered Morning V1 line: "- [TAG] headline — facts; confidence [inc-xxxxxxxxxx; ...]".
_ENTRY_V1_RX = re.compile(r"^- \[[^\]]*\] (.+) — ([^\[\n]*)\[(inc-[0-9a-f]{10});", re.MULTILINE)


def _entries(text: str) -> dict:
    found = {}
    for m in _ENTRY_V1_RX.finditer(text):
        state = next((w for w in ("partially restored", "ongoing", "restored") if re.search(rf"\b{w}\b", m.group(2))), "current status unknown")
        found[m.group(3)] = (m.group(1), state)
    found.update({m.group(3): (m.group(1), m.group(2)) for m in _ENTRY_RX.finditer(text)})
    return found


def parse_morning(row: dict | None) -> MorningRecord | None:
    """``row``: a captains_daily_briefs record (brief_text, generated_at, collection_caveat). None when it cannot be compared against."""
    if not row or not row.get("brief_text") or not row.get("generated_at"):
        return None
    try:
        at = datetime.fromisoformat(str(row["generated_at"]).replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    text = html.unescape(str(row["brief_text"]))
    short = set(re.findall(r"#([0-9a-f]{8})", text)) | set(re.findall(r"\[([0-9a-f]{8})\]", text))
    entries = _entries(text)
    return MorningRecord(at, frozenset(short), frozenset(re.findall(r"inc-[0-9a-f]{10}", text)), entries, text, row.get("collection_caveat"))


# ── items ─────────────────────────────────────────────────────────────────────

@dataclass
class Item:
    view: be.IncidentView
    state: str               # lifecycle relative to the morning record
    restoration: str
    carried: bool            # shown in this morning's brief
    known_before: bool       # collected before this morning's brief
    area: str                # national | professional | international | other
    linked: tuple = ()       # morning report ids this item continues although clustering kept them apart
    continues: str = ""      # the morning headline, when linked

    @property
    def sectors(self) -> list[str]:
        return [s for s in self.view.record.get("critical_service_dependencies") or [] if s in _SECTOR_NAMES]

    foreign_indicator: bool = False
    hazard: str = ""             # "" | current | ended | stale (``_hazard_state``)
    quiet_since_morning: bool = False    # in the morning brief, nothing collected since: the only items a follow-up may be joined to
    stood_down: bool = False     # the latest reporting says the announced industrial action was suspended or called off
    supersedes: tuple = ()       # headlines of the earlier notices this reporting replaces
    note: str = ""               # a later denial or restoration (flag PDB_OPEN_INCIDENTS), in place of the lifecycle words

    @property
    def status_words(self) -> str:
        """Lifecycle words that agree with the rest of the entry: restoration is claimed only for a current outage."""
        if self.note:
            return self.note
        if self.stood_down:
            return "suspension unverified" if self.view.evidence_status == "unverified" else "action suspended"
        if self.planned:
            return "announced, not started"
        if self.hazard:
            return _HAZARD_WORDS[self.hazard]
        if self.is_forecast:
            return "forecast, not an incident"
        if self.currency_unverified:
            return "currency not verified"
        if self.view.event_type != "outage":
            return "no restoration status"
        return _STATE_WORDS.get(self.restoration, "current status unknown")

    @property
    def is_forecast(self) -> bool:
        if self.stood_down or self.hazard:
            return False
        if self.view.event_type == "hazard" and _HAZARD_OUTLOOK_RX.search(self.view.headline):
            return True
        return self.view.impact_status in ("warning", "forecast")

    @property
    def planned(self) -> bool:
        if self.stood_down or self.view.event_type != "outage" or self.restoration in ("restored", "partially_restored"):
            return False
        text = " ".join([self.view.headline] + [str(r.get("title") or "") for r in self.view.reports])
        return bool(_PLANNED_RX.search(text))

    @property
    def currency_unverified(self) -> bool:
        """An outage seen only through aggregators: the article date does not show the disruption is happening now."""
        return not self.stood_down and self.view.event_type == "outage" and self.view.evidence_status == "unverified"

    @property
    def is_disruption(self) -> bool:
        """A stated service disruption. Cyber compromise, hazards and vulnerabilities are described as what they are, not as outages."""
        return (self.view.impact_status == "stated" and self.view.event_type == "outage" and not self.planned and not self.currency_unverified
                and not self.stood_down)

    @property
    def unresolved(self) -> bool:
        return self.restoration in ed.CURRENT_DISRUPTION and not self.planned and not self.currency_unverified and not self.stood_down


def _when(value) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _area(view: be.IncidentView) -> str:
    if ed.NZ_REASON in view.reasons:
        return "international"
    cls = be._relevance_class(view)
    sectors = set(view.record.get("critical_service_dependencies") or [])
    platform_only = "cloud_platform" in sectors and not sectors & set(_PROFESSIONAL)
    # an Australian payment provider's or rail's disruption is Australian even where the stored row carries no geography
    payments = "Australian relevance: Australian payment provider or payment rail" in view.reasons or (
        "finance" in sectors and any((r.get("source_name") or "").strip().casefold() in ed.AU_PAYMENT_FEEDS for r in view.reports))
    australian = cls == "relevant" and (payments or be._wk_au(view) or (not platform_only and any((r.get("geography") or "").upper() == "AU" for r in view.reports)))
    if australian:
        return "professional" if sectors & set(_PROFESSIONAL) else "national"
    if cls == "plausible" or (cls == "relevant" and sectors & {"cloud_platform"}):
        return "international"
    return "other"


_LEADING_SECTORS = frozenset(["telecom", "finance", "energy", "cloud_platform", "transport_water", "government", "aviation", "health"])


def _leading_indicator(view: be.IncidentView) -> bool:
    """A material development abroad that is worth watching although no direct Australian dependency is established: an officially
    confirmed vulnerability, or a reported outage or cyber incident affecting a critical service. Aggregator-only reports and
    reference-grade news do not qualify."""
    if be._wk_au(view) or any((r.get("geography") or "").upper() == "AU" for r in view.reports) or be._relevance_class(view) != "editorial":
        return False
    if not (view.priority in ("ESCALATE", "WATCH") or (view.priority == "VERIFY" and view.materiality == "high")):
        return False
    if view.event_type == "vulnerability":
        return view.evidence_status == "officially_confirmed" and view.materiality != "low"
    return (view.event_type in ("outage", "cyber_incident") and view.evidence_status != "unverified"
            and bool(set(view.record.get("critical_service_dependencies") or []) & _LEADING_SECTORS))


# A hazard happening now is not a forecast. Headline wording only; the latest report that says either way decides.
_HAZARD_NOW_RX = re.compile(r"\b(?:emergency warnings?|watch and act|out of control|evacuate (?:now|immediately)|leave now|too late to leave|"
                            r"threaten(?:s|ing) (?:\w+ ){0,2}?(?:homes|lives|properties))\b", re.IGNORECASE)
_HAZARD_AHEAD_RX = re.compile(r"\b(?:forecast|outlook|expected|could|may|might|likely|predicted|possible)\b(?:\s+\w+){0,3}?\s+"
                              r"(?:emergency warnings?|watch and act|out of control)\b", re.IGNORECASE)
_HAZARD_NOT_OVER_RX = re.compile(r"\b(?:not|yet to be|still not)\s+(?:yet\s+)?(?:contained|under control|downgraded|lifted)\b", re.IGNORECASE)
_HAZARD_OVER_RX = re.compile(r"\b(?:downgraded|all.clear|warnings? (?:lifted|cancelled)|contained|under control|extinguished)\b", re.IGNORECASE)
HAZARD_CURRENT_HOURS = 24
_HAZARD_WORDS = {"current": "current hazard", "ended": "hazard downgraded or contained", "stale": "hazard, currency not verified"}


def _hazard_state(view, now: datetime) -> str:
    """"" (not a hazard happening now or since), "current", "ended", or "stale" (reported as happening, nothing recent)."""
    if view.event_type != "hazard":
        return ""
    reports = sorted(view.reports, key=_reported_at, reverse=True)
    for n, r in enumerate(reports):
        title = str(r.get("title") or "")
        happening = bool(_HAZARD_NOW_RX.search(title)) and not _HAZARD_AHEAD_RX.search(title)
        if _HAZARD_OVER_RX.search(_HAZARD_NOT_OVER_RX.sub(" ", title)):
            earlier = any(_HAZARD_NOW_RX.search(str(x.get("title") or "")) for x in reports[n + 1:])
            return "ended" if earlier or happening else ""
        if happening:
            return "current" if now - _reported_at(r) <= timedelta(hours=HAZARD_CURRENT_HOURS) else "stale"
    return ""


# Reporting about one person's alleged conduct, and sport, is not resilience intelligence unless an essential service is affected.
# Headline wording only: a narrow exclusion that will miss other phrasings, not a relevance or privacy control.
_PERSON_ROLE_RX = re.compile(r"\b(?:teacher|principal|doctor|nurse|paramedic|officer|worker|employee|coach|player|priest|councillor|man|woman)(?:'s)?\b",
                             re.IGNORECASE)
_CONDUCT_RX = re.compile(r"\b(?:alleg\w+|charged|investigation|court|offences?|offending|abuse|assault\w*|jail\w*|sentenced|misconduct)\b", re.IGNORECASE)
_SPORT_RX = re.compile(r"\b(?:cricket|ball.tampering|sandpapergate|footy|afl|nrl|rugby|tennis|golf|olympi\w+)\b", re.IGNORECASE)


def _out_of_scope(view) -> bool:
    sectors = set(view.record.get("critical_service_dependencies") or []) & set(_SECTOR_NAMES)
    headline = view.headline
    if _PERSON_ROLE_RX.search(headline) and _CONDUCT_RX.search(headline):
        # "police", "hospital" and the like name the person's setting, not an affected service, so they do not keep the item in.
        return not sectors - {"emergency_services", "health"}
    return bool(not sectors and _SPORT_RX.search(headline))


def _material(i: Item) -> bool:
    v = i.view
    if _out_of_scope(v):
        return False
    if i.supersedes and i.area != "other":     # replaces a notice that would otherwise have been shown
        return True
    if i.carried and i.state in _STATUS_CHANGES and i.area != "other":    # a change of status to something already reported
        return True
    if i.area == "other" or v.impact_status == "retrospective" and not i.carried:
        return False
    if i.state == UNCHANGED and i.restoration == "restored" and not i.carried:   # an old, closed event is not part of today's picture
        return False
    if v.event_type == "vulnerability" and v.materiality == "low":
        return False
    if v.priority in ("ESCALATE", "WATCH"):
        return True
    return v.priority == "VERIFY" and v.materiality == "high"


def _lifecycle(view, restoration: str, known_before: bool, new_reports: bool, before: tuple | None, morning_entry: tuple | None) -> str:
    if not known_before:
        return NEW
    if not new_reports:
        return UNCHANGED
    b_view, b_restoration = before if before else (None, None)
    if morning_entry:                                  # what the morning brief actually printed wins over a reconstruction
        b_restoration = next((k for k, w in _STATE_WORDS.items() if w == morning_entry[1]), b_restoration)
    if b_restoration is not None:
        if restoration == "restored" and b_restoration != "restored":
            return RESOLVED
        if restoration == "partially_restored" and b_restoration == "ongoing":
            return IMPROVING
        if restoration == "ongoing" and b_restoration in ("restored", "partially_restored"):
            return DETERIORATING
    if b_view is not None:
        if _PRIORITY_RANK[view.priority] > _PRIORITY_RANK[b_view.priority]:
            return ESCALATING
        if _EVIDENCE_RANK[view.evidence_status] > _EVIDENCE_RANK[b_view.evidence_status]:
            return STRENGTHENED
    return UPDATED


def _views(events: list[dict], now: datetime) -> tuple[list[be.IncidentView], dict]:
    """Evidence incidents with canonical ids, plus restoration state per report id from the clustered lifecycle."""
    if not events:
        return [], {}
    ev = be.build_evidence(events, now=now, window_hours=WINDOW_HOURS)
    clustered = ic.cluster_incidents(events, now=now, force=True)
    restoration = {r.event_id: inc.restoration_status for inc in clustered for r in inc.reports}
    seen, views = set(), []
    for v in tb.v1_additive_view(ev, clustered).incidents:
        key = (v.incident_id, tuple(sorted(v.report_ids)))
        if key not in seen:
            seen.add(key)
            views.append(v)
    return views, restoration


def _restoration_of(view, by_report: dict) -> str:
    if view.event_type != "outage":                    # restoration is a property of a service outage only
        return "unknown"
    states = [by_report.get(r) for r in view.report_ids]
    for s in ("ongoing", "partially_restored", "restored"):
        if s in states:
            return s
    return view.record.get("restoration_status") or "unknown"


def _text(report: dict) -> str:
    return f"{report.get('title') or ''} {report.get('summary') or ''}"


def _words(view) -> set:
    found = re.findall(r"[a-z]{4,}", " ".join(_text(r) for r in view.reports).lower())
    return {w.rstrip("s") for w in found if w not in _LINK_GENERIC and w.rstrip("s") not in _LINK_GENERIC}


def _worse(view, morning: MorningRecord, collected: dict, headline: str = "") -> bool:
    """A consequence stated since the morning brief that neither the brief's headline nor earlier reporting stated."""
    def after(r):
        t = collected.get(str(r.get("report_id")))
        return bool(t and t > morning.generated_at)
    new = " ".join(_text(r) for r in view.reports if after(r))
    old = " ".join([headline] + [_text(r) for r in view.reports if not after(r)])
    return any(rx.search(new) and not rx.search(old) for rx in _CONSEQUENCE_RX)


def _link_continuations(items: list[Item], morning: MorningRecord, collected: dict) -> list[Item]:
    """Clustering can keep a follow-up apart from the incident the morning brief carried. Join them in this product only, when they share a
    service sector and at least three specific words, so one disruption is not reported both as new and as unchanged."""
    dropped: set = set()
    for new in [i for i in items if i.state == NEW]:
        for old in items:
            if (old.quiet_since_morning and old.state == UNCHANGED and id(old) not in dropped and set(old.sectors) & set(new.sectors)
                    and len(_words(old.view) & _words(new.view)) >= 3):
                headline = old.view.headline
                new.carried, new.known_before, new.continues = True, True, headline
                new.linked = tuple(str(r) for r in old.view.report_ids)
                new.state = ESCALATING if _worse(new.view, morning, collected, headline) else UPDATED
                dropped.add(id(old))
                break
    return [i for i in items if id(i) not in dropped]


def _stand_down_text(report: dict) -> str | None:
    """The report's wording if it affirms the action stopped: its headline, or the headline slug of its address (publishers rewrite
    an article in place and the stored title can lag)."""
    slug = urlsplit(str(report.get("url") or "")).path.rstrip("/").split("/")
    for text in (str(report.get("title") or ""), " ".join(slug[-2:]).replace("-", " ")):
        found = _STOOD_DOWN_RX.search(text)
        if found and not _HEDGE_RX.search(text[:found.end()]):
            return text
    return None


def _reported_at(report: dict) -> datetime:
    return (_when(report.get("published_at")) or _when(report.get("collected_at")) or _when(report.get("first_seen"))
            or datetime.min.replace(tzinfo=timezone.utc))


def _places(view) -> set:
    found = _PLACE_RX.findall(" ".join(_text(r) for r in view.reports))
    return {_PLACES.get(x.lower(), x.lower()) for x in found}


def _same_action(old: Item, new: Item) -> bool:
    evidence = " ".join(f"{_text(r)} {urlsplit(str(r.get('url') or '')).path.replace('-', ' ').replace('/', ' ')}" for r in old.view.reports)
    a, b = _places(old.view), _places(new.view)
    return bool(_INDUSTRIAL_RX.search(evidence) and set(old.sectors) & set(new.sectors) and (not a or not b or a & b)
                and (_words(old.view) & _words(new.view)) - _ACTION_GENERIC)


def _reconcile_stand_downs(items: list[Item], times: dict) -> list[Item]:
    """An announced disruption and the later suspension of the action behind it are one story, told with its latest state. Only
    notices that have not started and are older than the suspension are replaced; an actual disruption is never closed this way."""
    def stand(i: Item):
        reports = [(times.get(str(r.get("report_id")), _reported_at(r)), r) for r in i.view.reports]
        if not reports:
            return None
        at, report = max(reports, key=lambda x: x[0])
        return (at, report) if _stand_down_text(report) else None

    def latest(i: Item) -> datetime:
        return max((times.get(str(r.get("report_id")), _reported_at(r)) for r in i.view.reports), default=_reported_at({}))

    stands = sorted([(i, s) for i in items if (s := stand(i))], key=lambda x: x[1][0], reverse=True)
    dropped: set = set()
    for new, (at, report) in stands:
        if id(new) in dropped:
            continue
        olds = [o for o in items if o is not new and id(o) not in dropped and not stand(o) and o.planned and latest(o) <= at
                and _same_action(o, new)]
        earlier = [o.view.headline for o in olds]
        earlier += [h for h in (new.continues, new.view.headline) if h and not _STOOD_DOWN_RX.search(h)]
        title = str(report.get("title") or "")
        if _STOOD_DOWN_RX.search(title):
            new.view = replace(new.view, headline=title)
        elif earlier:                                      # only the address carries the change: say so in the headline
            new.view = replace(new.view, headline="Industrial action behind an announced disruption reported suspended")
        new.stood_down, new.supersedes, new.continues = True, tuple(dict.fromkeys(earlier)), ""
        for old in olds:
            new.carried, new.known_before = new.carried or old.carried, new.known_before or old.known_before
            new.linked = tuple(new.linked) + tuple(str(r) for r in old.view.report_ids) + tuple(old.linked)
            new.area = old.area if new.area == "other" else new.area
            dropped.add(id(old))
        if new.state in (ESCALATING, DETERIORATING, UPDATED):          # a suspension is not a worsening
            new.state = IMPROVING
    return [i for i in items if id(i) not in dropped]


def superseded_report_ids(events: list[dict], now: datetime) -> set[str]:
    """Reports of announced disruptions that later reporting replaced. Other consumers of the evidence must not treat them as current."""
    return {str(r) for i in build_items(events, None, now) if i.stood_down for r in i.linked}


def _item(view, state: str, restoration: str, carried: bool, known_before: bool) -> Item:
    area = _area(view)
    indicator = area == "other" and _leading_indicator(view)
    return Item(view, state, restoration, carried, known_before, "international" if indicator else area, foreign_indicator=indicator)


def _printed(record: MorningRecord, view) -> bool:
    """The brief stated this item's headline. An incident or report id on its own (a count, a list of ids) is not reporting."""
    text = " ".join(record.text.split())
    return any(len(t) >= 15 and t[:60] in text for r in view.reports if (t := " ".join(str(r.get("title") or "").split())))


def build_items(events: list[dict], morning: MorningRecord | None, now: datetime, latest: MorningRecord | None = None) -> list[Item]:
    """``morning``: the morning brief compared against. ``latest``: a later published assessment (yesterday evening's); an item whose
    headline it stated is compared with what was true then instead."""
    views, restoration = _views(events, now)
    from intelligence import open_incidents as oi  # lazy: it reads this module
    if oi.enabled():
        oi.identify(views, "\n".join(r.text for r in (morning, latest) if r))
    latest = latest if latest and morning and latest.generated_at > morning.generated_at else None
    collected = {str(e.get("id")): _when(e.get("collected_at")) for e in events}

    def snapshot(record):
        earlier = [e for e in events if (t := _when(e.get("collected_at"))) and t <= record.generated_at]
        b_views, b_rest = _views(earlier, record.generated_at)
        return {rid: (v, _restoration_of(v, b_rest)) for v in b_views for rid in v.report_ids}

    before = {record.generated_at: snapshot(record) for record in (morning, latest) if record}
    items = []
    for v in views:
        rest = _restoration_of(v, restoration)
        hazard = _hazard_state(v, now)
        if not morning:
            item = _item(v, NOT_COMPARED, rest, False, False)
            item.hazard = hazard
            items.append(item)
            continue
        ids = [str(r) for r in v.report_ids]
        stated = bool(latest and _printed(latest, v))
        base = latest if stated else morning
        carried = stated or v.incident_id in morning.incident_ids or any(r[:8] in morning.report_ids for r in ids)
        known = carried or any((t := collected.get(r)) and t <= base.generated_at for r in ids)
        fresh = any((t := collected.get(r)) and t > base.generated_at for r in ids)
        prior = next((before[base.generated_at][r] for r in ids if r in before[base.generated_at]), None)
        state = _lifecycle(v, rest, known, fresh, prior, base.entries.get(v.incident_id))
        if prior and fresh and state not in _STATUS_CHANGES:
            was = _hazard_state(prior[0], base.generated_at)
            if hazard == "current" and was != "current":
                state = ESCALATING
            elif hazard == "ended" and was != "ended":
                state = IMPROVING
        if state == UPDATED and _worse(v, base, collected):
            state = ESCALATING
        item = _item(v, state, rest, carried, known)
        item.hazard = hazard
        in_morning = v.incident_id in morning.incident_ids or any(r[:8] in morning.report_ids for r in ids)
        item.quiet_since_morning = in_morning and not any((t := collected.get(r)) and t > morning.generated_at for r in ids)
        items.append(item)
    if morning:
        items = _link_continuations(items, morning, collected)
        for i in items:
            if i.currency_unverified and i.state in CHANGE_STATES:
                i.state = REPORTING
    items = _reconcile_stand_downs(items, {str(e.get("id")): _reported_at(e) for e in events})
    if oi.enabled():
        for i in items:
            if i.view.event_type == "cyber_incident":
                _first, later = oi.linked(i.view, events)
                i.note = oi.latest_words(later)
                if oi.later_state(later) == "restored":
                    i.restoration = "restored"
    items.sort(key=_rank)
    return items


def _rank(i: Item):
    """Materiality and decision value, not headline severity."""
    v = i.view
    return (0 if i.state in CHANGE_STATES else 1, 0 if i.carried else 1, 0 if i.unresolved or i.planned else 1, -_PRIORITY_RANK[v.priority],
            -_EVIDENCE_RANK[v.evidence_status], v.sector_tier or 9, -(v.last_seen.timestamp() if v.last_seen else 0), v.incident_id)


# ── wording ───────────────────────────────────────────────────────────────────

def _short_headline(text: str, limit: int = 110) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _claim(i: Item) -> str:
    v = i.view
    if i.is_forecast:
        return "FORECAST"
    return f"{_HAZARD_WORDS[i.hazard]}; {_basis(v)}" if i.hazard else _basis(v)


def _basis(v) -> str:
    if v.evidence_status == "officially_confirmed":
        return "FACT, officially confirmed"
    if v.evidence_status == "corroborated":
        return f"REPORTED, corroborated by {v.independent_publishers} publishers"
    return "REPORTED, single source" if v.evidence_status == "reported" else "REPORTED, unverified"


def _kind(i: Item) -> str:
    if i.hazard:
        return {"current": "current hazard; no service disruption established", "ended": "hazard reported downgraded or contained",
                "stale": "hazard reported earlier, currency not verified"}[i.hazard]
    if i.is_forecast:
        return "warning or forecast, not an incident"
    if i.view.event_type == "vulnerability" or i.view.impact_status == "potential":
        return "potential exposure, no disruption established"
    if i.stood_down:
        if i.view.evidence_status == "unverified":
            return "industrial action reported suspended but not verified; the earlier notice may still apply"
        return "industrial action reported suspended or called off; resumption of services not established"
    if i.planned:
        return "announced disruption, not reported as started"
    if i.currency_unverified:
        return "disruption reported, but not verified as current; may be historical"
    if i.is_disruption:
        return "actual service disruption"
    if i.view.event_type == "cyber_incident":
        return "cyber compromise; service disruption not established"
    if i.view.event_type == "hazard":
        return "hazard or emergency; effect on services not established"
    return "impact not established"


def _why(i: Item) -> str:
    sectors = sorted(i.sectors, key=lambda s: ed.SECTOR_TIER.get(s, 9))
    words = [_sector_words(s, i.view.headline) for s in sectors]
    effect = next((e for _, e in words if e), None)
    if effect:
        effect = ("if it persists it " if i.is_disruption else "potential only: it ") + effect
    if i.view.event_type == "cyber_incident" and not i.is_disruption:
        effect = "watch for confirmation of what data or systems were affected, regulator involvement and follow-on fraud"
    where = " / ".join(n for n, _ in words[:2]) or "no recognised essential service"
    bits = [f"{where}; {_kind(i)}"]
    if ed.NZ_REASON in i.view.reasons:
        bits = [f"New Zealand official warning, not an Australian event; {where}; {_kind(i)}"]
    if i.foreign_indicator:
        bits.append("international leading indicator; no direct Australian dependency established")
    customers = i.view.record.get("affected_customers")
    if customers:
        bits.append(f"{customers:,} customers reported affected")
    if i.stood_down:
        pass
    elif i.restoration == "restored":
        bits.append("service reported restored, so the remaining questions are cause and recurrence")
    elif effect:
        bits.append(effect)
    return "; ".join(bits)


def _decision(i: Item) -> str:
    if i.stood_down:
        if i.view.evidence_status == "unverified":
            return "check: confirm with the operator whether the announced disruption still applies"
        return "check: confirm with the operator that services are running before relying on them"
    if i.planned:
        return "prepare: check the operator's timetable and own travel or freight exposure from the stated start; confirm with a second source"
    if i.currency_unverified:
        return "investigate: establish whether it is happening now before any action"
    if i.view.evidence_status not in _FIRM:
        return "investigate: confirm with a primary or second source before acting"
    if i.restoration == "restored":
        return "no immediate action; watch for cause and recurrence"
    if i.is_disruption and i.unresolved:
        return "prepare: check own exposure and follow restoration"
    if i.view.event_type == "cyber_incident":
        return "monitor: check whether you or your suppliers are exposed"
    return "monitor"


def _supersedes_lines(i: Item) -> list[str]:
    label = ("Earlier notice, may no longer be current (suspension unverified)" if i.view.evidence_status == "unverified"
             else "Replaces earlier notice (no longer current)")
    return [f"    {label}: {_short_headline(h, 90)}" for h in i.supersedes[:3]]


def _detail(i: Item) -> list[str]:
    flag = "" if i.carried or i.state in (NEW, NOT_COMPARED) or not i.known_before else f" (known at {MORNING_TIME}, not in the morning brief)"
    state = "" if i.state == NOT_COMPARED else f"[{i.state}]{flag} "
    restore = ("" if i.is_forecast or i.planned or i.stood_down or i.currency_unverified or i.restoration == "unknown"
               else f"; {_STATE_WORDS[i.restoration]}")
    follows = [f"    Continues this morning's item: {_short_headline(i.continues, 90)}"] if i.continues else []
    return [f"- {state}{_short_headline(i.view.headline, 150)}", *follows, *_supersedes_lines(i),
            f"    {_claim(i)}{restore} {be._cite(i.view)}",
            f"    ASSESSMENT: {_why(i)}. Decision: {_decision(i)}."]


def _brief_line(i: Item) -> str:
    if i.note:                                   # a later report is named: never say there was none
        return f"- Continuing ({i.note}): {_short_headline(i.view.headline, 90)} [{i.view.incident_id}]"
    words = "" if i.status_words in ("no restoration status", "current status unknown") else f", {i.status_words}"
    if i.status_words == "restored":
        return f"- Restored earlier, no new reporting since {MORNING_TIME}: {_short_headline(i.view.headline, 90)} [{i.view.incident_id}]"
    line = f"- Continuing, no new reporting since {MORNING_TIME}{words}: {_short_headline(i.view.headline, 90)} [{i.view.incident_id}]"
    return "\n".join([line, *_supersedes_lines(i)])


def _area_shown(items: list[Item], area: str) -> list[Item]:
    pool = [i for i in items if i.area == area]
    return [i for i in pool if i.state != UNCHANGED][:SECTION_LIMIT] + [i for i in pool if i.state == UNCHANGED][:3]


def _area_section(items: list[Item], area: str, empty: str) -> list[str]:
    pool = [i for i in items if i.area == area]
    detailed = [i for i in pool if i.state != UNCHANGED]
    lines: list[str] = []
    for i in _area_shown(items, area):
        lines += _brief_line(i).splitlines() if i.state == UNCHANGED else _detail(i)
    if len(detailed) > SECTION_LIMIT:
        lines.append(f"- {len(detailed) - SECTION_LIMIT} further item(s) in this area not shown.")
    return lines or [f"- {empty}"]


@dataclass
class PolicyItem:
    rank: int
    kind: str
    actor: str
    title: str
    words: set
    outlets: set
    ref: str
    official: bool
    seen_before: bool = False      # a related headline was collected before the morning brief, so it is not claimed as new
    reason: str = ""               # why it was classified so (PDB_P3_BRIEF_FIXES only)
    significance: float = 0.0      # highest stored rank_score among the joined reports (EDITION_CONSOLIDATION_V1 only)
    story: object = None           # story_consolidation.Story of the joined reports (EDITION_CONSOLIDATION_V1 only)
    dating: str = ""               # publication time not established: newly collected, not claimed as newly published

    def line(self) -> str:
        basis = "FACT, from the body's own publication" if self.official else f"REPORTED by {len(self.outlets)} outlet(s)"
        earlier = "; related reporting predates the morning brief" if self.seen_before else ""
        earlier += f"; {self.dating}" if self.dating else ""
        why = f"; {self.reason}" if self.reason else ""
        notes = "".join(f"; {n}" for n in self.story.notes() if not n.endswith("independent sources")) if self.story else ""
        return f"- {self.kind}: {_short_headline(self.title)} ({basis}{earlier}{why}{notes}) [{self.ref}]"


# Words too common in regulatory headlines to identify a story on their own.
_GENERIC_WORDS = frozenset(["insurer", "insurers", "bank", "banks", "licence", "license", "firm", "company", "super", "fund", "financial",
                            "former", "director", "court", "action", "takes", "against", "data"])


# Words that name the same subject in one regulator's headlines. Kept per regulator: "director" is not one subject elsewhere.
_SUBJECT = {"APRA": {"board": "governance", "tenure": "governance", "director": "governance"}}


def _stem(word: str, actor: str) -> str:
    word = word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word
    return _SUBJECT.get(actor, {}).get(word, word)


def _same_story(a: set, b: set) -> bool:
    shared = a & b
    return bool(shared - _GENERIC_WORDS) or len(shared) >= 3


_REGISTER_SOURCE = "Federal Register of Legislation"
_REGISTER_ZONE = ZoneInfo("Australia/Canberra")   # register dates are Canberra dates
REGISTER_NEW_DAYS = 7          # a re-read of an older registration is not a new development
_REGISTERED_RX = re.compile(r"registered (\d{4}-\d{2}-\d{2}); commencement (\d{4}-\d{2}-\d{2})")
_IN_FORCE_RX = re.compile(r"in force from (\d{4}-\d{2}-\d{2})")


def _register_item(e: dict, now: datetime, title: str) -> PolicyItem | None:
    """A register entry, with registration and commencement stated apart. None when it was registered (or, without that date,
    commenced) too long ago to be a development, or says neither. Compared with the report's date, not the collection date."""
    summary, today = e.get("summary") or "", now.astimezone(_REGISTER_ZONE).date()
    if m := _REGISTERED_RX.search(summary):
        registered, commences = (date.fromisoformat(x) for x in m.groups())
        kind = f"legislation registered {registered}, " + (f"commences {commences} (forthcoming, not yet in force)" if commences > today
                                                           else f"commencement {commences}")
        dated = registered
    elif m := _IN_FORCE_RX.search(summary):
        dated = date.fromisoformat(m.group(1))
        kind = f"legislation version in force from {dated}"
    else:
        return None
    if (today - dated).days > REGISTER_NEW_DAYS:
        return None
    return PolicyItem(2, kind, _REGISTER_SOURCE, title, set(), {_REGISTER_SOURCE}, f"{_REGISTER_SOURCE} #{str(e.get('id'))[:8]}", True)


# A regulator releasing notes, minutes or figures has published something; it has not decided or enforced anything.
_PUBLICATION_RX = re.compile(r"\b(?:notes?|minutes|round[- ]?tables?|speech|statistics|data|insights|bulletin|newsletter|summary|snapshot|"
                             r"findings|report|paper|webinar|forum|corporate plan|update)\b", re.IGNORECASE)
_ENFORCEMENT_RX = re.compile(r"\b(?:su(?:es|ed|ing)|fin(?:es|ed)|penal\w+|commenc\w+|bans?|banned|disqualif\w+|cancel\w*|suspend\w*|impos\w+|orders?|"
                             r"ordered|accepts?|enforceable|final(?:i[sz]\w+)?|determin\w+|prudential standard|designat\w+)\b", re.IGNORECASE)
_DECISION_WORD_RX = re.compile(r"\b(?:" + next(verbs for rank, _label, verbs in _POLICY_KINDS if rank == 0) + r")\b", re.IGNORECASE)


def _classified(core: str, hit: tuple) -> tuple[tuple, str]:
    """(classification, reason in words) from the headline alone."""
    if hit[0] != 0:
        word = {1: "proposal or consultation wording", 3: "statement or warning wording"}.get(hit[0], "")
        return hit, f"classified on {word} in the headline" if word else "nature taken from the headline only"
    if (what := _PUBLICATION_RX.search(core)) and not _ENFORCEMENT_RX.search(core):
        label = "PUBLICATION (not a decision or enforcement action)"
        return (2, label, hit[2]), f"classified as a publication: headline names '{what.group(0).lower()}' and no enforcement or decision act"
    found = _ENFORCEMENT_RX.search(core) or _DECISION_WORD_RX.search(core)
    return hit, f"classified on the headline wording '{found.group(0).lower()}'" if found else ""


_DECIDED_LINE_RX = re.compile(r"^- (NEW regulatory decision or enforcement action|DECISION or enforcement action): (.*?)((?: \(FACT| \(REPORTED).*)?$")


def relabel_publications(text: str) -> str:
    """PDB_P3_BRIEF_FIXES: a stored line that calls a publication a decision is relabelled before it is delivered, by the same headline
    rule event assembly uses (``_classified``). A full text assembled without the fixes is otherwise recomposed with the old label."""
    out = []
    for line in text.split("\n"):
        found = _DECIDED_LINE_RX.match(line)
        if found and _PUBLICATION_RX.search(found.group(2)) and not _ENFORCEMENT_RX.search(found.group(2)):
            label = ("NEW regulator publication, not a decision" if found.group(1).startswith("NEW")
                     else "PUBLICATION (not a decision or enforcement action)")
            line = f"- {label}: {found.group(2)}{found.group(3) or ''}"
        out.append(line)
    return "\n".join(out)


def policy_items(events: list[dict], since: datetime, now: datetime | None = None) -> list[PolicyItem]:
    """Regulatory developments collected since ``since``, separating decisions from proposals, guidance and commentary, from the headline
    only. Reports of the same actor about the same subject are one item."""
    items: list[PolicyItem] = []
    now = now or datetime.now(timezone.utc)
    consolidation = consolidation_enabled()
    published_window = published_window_enabled()
    ordered = sorted(events, key=lambda e: (not _REGULATOR_SOURCE_RX.search(e.get("source") or ""), str(e.get("collected_at")), str(e.get("id"))))
    for e in ordered:
        t = _when(e.get("collected_at"))
        source, title = e.get("source") or "", " ".join((e.get("title") or "").split())
        if not t or t <= since or not title:
            continue
        # register entries carry their own registration and commencement dates and are judged on them in _register_item. Otherwise an
        # item stated to be published before the window is not a development; one whose time (or date) is not stated is kept, labelled as
        # newly collected and never claimed as newly published
        dating = ""
        if source != _REGISTER_SOURCE and published_window:
            status = publication_status(e, since)
            if status == PUB_EARLIER:
                continue
            dating = dating_label(e, status)
        if source == _REGISTER_SOURCE:                  # titles name instruments, not actors: never merged by similar wording
            if entry := _register_item(e, now, title):
                if consolidation:
                    entry.significance = float(e.get("rank_score") or 0)
                items.append(entry)
            continue
        own = bool(_REGULATOR_SOURCE_RX.search(source)) and not source.startswith("Google News")
        core = ed.core_title(title)
        hit = next(((rank, label, m.group(1).upper()) for rank, label, rx in _ACTOR_RX if (m := rx.search(core))), None)
        if hit and _GUIDANCE_RX.search(core) and hit[0] == 0:
            hit = (2, "GUIDANCE (not a rule change)", hit[2])
        if not hit:
            if not own:
                continue
            hit = (2, "publication, nature not established from the headline", _REGULATOR_SOURCE_RX.search(source).group(0))
        reason = ""
        if fixes_enabled():
            hit, reason = _classified(core, hit)
        rank, kind, actor = hit
        words = {_stem(w, actor) for w in re.findall(r"[a-z]+", core.lower()) if len(w) > 2 and w not in _FILLER}
        words -= {"rule", "requirement"}
        outlet = title[len(core):].strip(" -–|") or source
        if consolidation:
            report = sc.Report(id=str(e.get("id")), title=core, summary=e.get("summary") or "", source=source,
                               family=outlet if not own else source, url=e.get("url") or "", collected_at=str(e.get("collected_at") or ""))
            same = next((p for p in items if p.actor == actor and p.story is not None and _joins(p, words, report, actor)), None)
        else:
            same = next((p for p in items if p.actor == actor and _same_story(p.words, words)), None)
        if same:
            same.outlets.add(outlet)
            if not dating:                              # one report confirmed as newly published dates the whole story
                same.dating = ""
            if rank < same.rank:
                same.rank, same.kind, same.reason = rank, kind, reason
            if consolidation:
                same.significance = max(same.significance, float(e.get("rank_score") or 0))
            continue
        items.append(PolicyItem(rank, kind, actor, core, words, {outlet}, f"{source} #{str(e.get('id'))[:8]}", own, reason=reason,
                                dating=dating))
        if consolidation:
            items[-1].story = sc.Story(reports=[report])
            items[-1].significance = float(e.get("rank_score") or 0)
    if consolidation:          # most significant first within each kind; title is only the last tie-break
        items.sort(key=lambda p: (p.rank, -p.significance, not p.official, -len(p.outlets), p.title))
    else:
        items.sort(key=lambda p: (p.rank, not p.official, -len(p.outlets), p.title))
    return items


_ACT_WORDS_RX = re.compile(r"^(?:" + "|".join(verbs for _rank, _label, verbs in _POLICY_KINDS) + r")$", re.IGNORECASE)


def _same_subject(a: set, b: set) -> bool:
    """The legacy same-story test without its over-merge: a shared action word (sues, bans, warns) is not a shared subject, so two
    different actions by one regulator stay apart; a shared subject word (complaint, governance) or three shared words still join."""
    shared = (a & b) - _GENERIC_WORDS
    return bool({w for w in shared if not _ACT_WORDS_RX.match(w)}) or len(a & b) >= 3


def _joins(item, words: set, report, actor: str) -> bool:
    """EDITION_CONSOLIDATION_V1: join a report to a regulatory story only when it describes the same development."""
    story = item.story
    generic = _GENERIC_WORDS | _FILLER | {actor.casefold()}
    rels = [sc.relate(x, report, generic) for x in story.reports]
    if not any(rel in sc.SAME_DEVELOPMENT for rel in rels):
        if not _same_subject(item.words, words):
            return False
        rels = [sc.within(x, report, generic) for x in story.reports]
    order = (sc.CONTRADICTION, sc.ESCALATION, sc.NEW_EVIDENCE, sc.CORROBORATION, sc.DUPLICATE)
    story.relations.append(next(rel for rel in order if rel in rels))
    story.reports.append(report)
    return True


def policy_lines(items: list[PolicyItem]) -> list[str]:
    lines = [p.line() for p in items[:POLICY_LIMIT]]
    if len(items) > POLICY_LIMIT:
        lines.append(f"- {len(items) - POLICY_LIMIT} further regulatory item(s) not shown.")
    return lines


def dependency_lines(items: list[Item]) -> list[str]:
    """Only what the evidence supports: one provider appearing in several separate incidents, or one disruption whose reporting names
    several services. Neither establishes cause."""
    by_subject: dict[str, list[Item]] = {}
    for i in items:
        for s in ic.subjects(i.view.headline):
            by_subject.setdefault(s, []).append(i)
    lines = []
    for subject, group in sorted(by_subject.items()):
        ids = sorted({i.view.incident_id for i in group})
        if len(ids) > 1 and any(i.is_disruption or i.view.event_type == "vulnerability" for i in group):
            lines.append(f"- ASSESSMENT: {len(ids)} separate items involve {subject.replace('_', ' ')} [{', '.join(ids[:3])}]. "
                         "A shared provider is a possible concentration point; no link between them is established.")
    for i in items:
        if i.view.event_type == "hazard" and i.sectors and not i.is_forecast:
            lines.append(f"- REPORTED: hazard reporting involves {', '.join(_SECTOR_NAMES[s] for s in i.sectors)}: "
                         f"{_short_headline(i.view.headline, 80)} [{i.view.incident_id}]. Extent of any service effect is not established.")
    for i in items:
        if i.is_disruption and i.restoration != "restored" and len(i.sectors) > 1:
            lines.append(f"- REPORTED: one disruption touches {', '.join(_SECTOR_NAMES[s] for s in i.sectors)}: "
                         f"{_short_headline(i.view.headline, 80)} [{i.view.incident_id}]. Cascade beyond what is reported is not established.")
    return lines[:4] or ["- No dependency, concentration or cascading effect is supported by the evidence collected."]


def _morning_open(morning: MorningRecord) -> list[tuple[str, str, str, set]]:
    """The morning brief's incident entries above its background section: (incident id, headline, class, report ids)."""
    text = morning.text.split("WORTH KNOWING")[0]
    entries = _entries(text)
    kinds, reports, kind, current = {}, {}, "open", None
    for line in text.splitlines():
        upper = line.strip()
        if upper.startswith(("MATERIAL INCIDENTS", "EMERGING EXPOSURES", "MONITORING")):
            kind = "exposure" if upper.startswith("EMERGING") else "watch" if upper.startswith("MONITORING") else "open"
        found = re.search(r"inc-[0-9a-f]{10}", line)
        if line.startswith("- "):
            current = found.group(0) if found else None
        inc = found.group(0) if found else current
        if not inc:
            continue
        kinds.setdefault(inc, kind)
        if "retrospective" in line:
            kinds[inc] = "retrospective"
        elif "emerging exposure" in line:
            kinds[inc] = "exposure"
        reports.setdefault(inc, set()).update(re.findall(r"#([0-9a-f]{8})", line) + re.findall(r"\[([0-9a-f]{8})\]", line))
    return [(inc, h, kinds.get(inc, "open"), reports.get(inc, set())) for inc, (h, _state) in entries.items()]


_OPEN_WORDS = (("open", "Reported this morning, no further reporting matched"),
               ("exposure", "Technology exposure still open, no update on exploitation or patching"),
               ("retrospective", "Regulatory finding about a past incident, not a current disruption"),
               ("watch", "Still unverified from this morning"))


def _carried_unmatched(shown: list[Item], morning: MorningRecord | None) -> list[str]:
    """Every morning incident that the sections above do not cover. Silence is never read as resolution, whatever state it had."""
    if not morning:
        return []
    ids = {str(r)[:8] for i in shown for r in (*i.view.report_ids, *i.linked)}
    incidents = {i.view.incident_id for i in shown} | {be._incident_id(i.view.report_ids) for i in shown}
    headlines = {" ".join(i.view.headline.split()) for i in shown}
    left = [(kind, inc, h) for inc, h, kind, reports in _morning_open(morning)
            if inc not in incidents and not reports & ids and " ".join(h.split()) not in headlines]
    return [f"- {words}: {_short_headline(h, 90)} [{inc}]. Not treated as resolved."
            for key, words in _OPEN_WORDS for kind, inc, h in left if kind == key]


def watch_lines(items: list[Item], events: list[dict], now: datetime) -> list[str]:
    lines = []
    for i in [x for x in items if x.stood_down][:2]:
        check = ("whether the announced disruption still applies" if i.view.evidence_status == "unverified"
                 else "operator confirmation that services are running, and any notice of further action")
        lines.append(f"- Resumption: {_short_headline(i.view.headline, 90)} [{i.view.incident_id}]. Next check: {check}")
    for i in [x for x in items if x.planned][:2]:
        lines.append(f"- Announced disruption: {_short_headline(i.view.headline, 90)} [{i.view.incident_id}]. Next check: operator timetable and "
                     "any industrial or regulatory decision before the stated start")
    for i in [x for x in items if x.view.event_type in ("hazard", "cyber_incident") and not x.is_forecast and x.state != UNCHANGED][:2]:
        label = "Hazard" if i.view.event_type == "hazard" else "Cyber follow-up"
        lines.append(f"- {label}: {_short_headline(i.view.headline, 90)} [{i.view.incident_id}]. Next check: {i.view.record['next_verification_action']}")
    for i in [x for x in items if x.unresolved][:3]:
        lines.append(f"- Restoration: {_short_headline(i.view.headline, 90)} [{i.view.incident_id}]. Next check: {i.view.record['next_verification_action']}")
    for i in [x for x in items if x.is_forecast][:2]:
        lines.append(f"- FORECAST: {_short_headline(i.view.headline, 100)} [{i.view.incident_id}]")
    if events:
        ev = be.build_evidence(events, now=now, window_hours=WINDOW_HOURS)
        for v, day in [x for x in be.forward_dated_items(ev, hours=48) if x[1].date() >= now.date()][:2]:
                lines.append(f"- FORECAST, dated {day.strftime('%d %b')}: {_short_headline(v.headline, 100)} [{v.incident_id}]")
    for i in [x for x in items if x.view.evidence_status not in _FIRM and not x.is_forecast and not x.unresolved and x.state != UNCHANGED
              and x.restoration != "restored"][:2]:
        lines.append(f"- Confirm: {_short_headline(i.view.headline, 90)} [{i.view.incident_id}]. Next check: {i.view.record['next_verification_action']}")
    once: dict[str, str] = {}                      # one watchpoint per incident: the first, most specific one
    for line in lines:
        found = re.search(r"inc-[0-9a-f]{10}", line)
        once.setdefault(found.group(0) if found else line, line)
    return list(once.values())[:WATCH_LIMIT] or ["- No specific watchpoint is supported by the evidence collected. This is not an all-clear."]


def _confidence(material: list[Item], morning, since_count: int, caveat: str | None) -> str:
    firm = sum(1 for i in material if i.view.evidence_status in _FIRM)
    if not morning or not since_count or caveat:
        why = "no morning record to compare against" if not morning else f"nothing collected since {MORNING_TIME}" if not since_count else "collection was degraded"
        return f"LOW ({why})"
    if material and firm == len(material):
        return f"MODERATE TO HIGH (all {firm} material item(s) officially confirmed or corroborated)"
    if firm:
        return f"MODERATE ({firm} of {len(material)} material item(s) officially confirmed or corroborated)"
    return "LOW TO MODERATE (no material item is officially confirmed or corroborated)" if material else "MODERATE (coverage of collected sources only)"


def _lead_order(i: Item) -> int:
    return 0 if i.is_disruption else 1 if i.hazard == "current" else 2


def _bottom_line(material: list[Item], morning, since_count: int, carried_forward: int, confidence: str,
                 decisions: list[PolicyItem]) -> list[str]:
    if not morning:
        lines = ["- Change since this morning CANNOT BE ASSESSED: no comparable morning record. What follows is the current picture only."]
    elif not since_count:
        lines = ["- Change since this morning CANNOT BE ASSESSED: nothing was collected after the morning brief. This is not an all-clear."]
    else:
        changed = [i for i in material if i.state in CHANGE_STATES]
        if changed or decisions:
            counts = [f"{n} {s.lower()}" for s in CHANGE_STATES if (n := sum(1 for i in changed if i.state == s))]
            counts += [f"{len(decisions)} regulatory decision(s) or action(s)"] if decisions else []
            lines = [f"- {len(changed) + len(decisions)} material change(s) since the morning brief: {', '.join(counts)}."]
        else:
            lines = [f"- NO MATERIAL CHANGE since the morning brief across {since_count} report(s) collected since then."]
    open_au = [i for i in material if i.unresolved and i.area in ("national", "professional")]
    unconfirmed = sum(1 for i in open_au if i.view.evidence_status not in _FIRM)
    local = [i for i in material if i.area in ("national", "professional")]
    pending = [f"{n} {words}" for n, words in ((sum(1 for i in local if i.hazard == "current"), "current hazard(s)"),
                                             (sum(1 for i in local if i.is_forecast), "forecast(s), not incidents"),
                                             (sum(1 for i in local if i.planned), "announced and not yet started"),
                                             (sum(1 for i in local if i.currency_unverified), "reported but not verified as current")) if n]
    lines.append(f"- Australian service disruptions still open: {len(open_au)}" + (f" ({unconfirmed} not yet confirmed)" if unconfirmed else "") + (f"; also {', '.join(pending)}" if pending else "")
                 + (f"; {carried_forward} item(s) from this morning not otherwise covered (section 6)" if carried_forward else "") + ".")
    if decisions:
        lines.append(f"- Regulatory: {_short_headline(decisions[0].title, 100)}"
                     + (f" (+{len(decisions) - 1} more, section 4)." if len(decisions) > 1 else "."))
    australian = [i for i in material if i.area in ("national", "professional") and not i.is_forecast]
    lead = min(australian, key=lambda i: (_lead_order(i), _rank(i)), default=material[0] if material else None)
    if lead:
        lines.append(f"- Most decision-relevant: {_short_headline(lead.view.headline, 100)} ({_claim(lead).lower()}). {_decision(lead).capitalize()}.")
    lines.append(f"- Overall confidence: {confidence}.")
    return lines


# ── direction and change since the morning brief (PDB_P3_BRIEF_FIXES) ───────────

_LOCAL = ("national", "professional")
# the headline reports a response measure or the aftermath: it is not itself a worsening of the position
_RESPONSE_OR_AFTERMATH_RX = re.compile(r"\b(?:activat\w+|resigns?|resigned|inquiry|inquest|sues?|sued|lawsuit|fined|sentenced)\b", re.IGNORECASE)


def _movement(i: Item, morning: MorningRecord, collected: dict) -> tuple[str, str]:
    """("worse" | "better" | "", basis). Only severity, duration, exposure or consequence count: new reporting, a raised reporting
    priority or stronger confirmation do not."""
    if i.state == DETERIORATING:
        return "worse", "duration: a service reported restored or partly restored is reported disrupted again"
    if i.state == RESOLVED:
        return "better", "duration: service reported restored"
    if i.state == IMPROVING:
        return "better", "duration or severity: partial restoration, a downgraded hazard or a suspended action is reported"
    if i.state == ESCALATING and not _RESPONSE_OR_AFTERMATH_RX.search(i.view.headline):
        if _worse(i.view, morning, collected, i.continues):
            return "worse", "consequence: reporting since 07:00 states a consequence not stated before"
        if i.hazard == "current":
            return "worse", "severity: hazard now reported as happening"
    if i.state == NEW and i.view.evidence_status != "unverified":
        if i.is_disruption and i.unresolved:
            return "worse", "consequence: a service disruption not reported this morning"
        if i.hazard == "current":
            return "worse", "exposure: a current hazard not reported this morning"
        if i.view.event_type == "cyber_incident" and i.view.impact_status == "stated" and i.view.materiality == "high":
            return "worse", "consequence: a cyber incident with a stated impact"
    return "", ""


_QUIET = ("- No material change in monitored events or regulator actions since 07:00. This applies to collected sources only and is not "
          "an all-clear.")
_QUIET_BUT_SELECTED = ("- Nothing met the change threshold since 07:00; reports first collected since then are listed separately for their stated "
                       "consequence. This applies to collected sources only and is not an all-clear.")


def change_assessment(material: list[Item], morning: MorningRecord | None, since_count: int, collected: dict,
                      policy: list) -> list[str]:
    """The direction of the position and what materially changed since the morning brief, or that nothing did."""
    if not morning or not since_count:
        why = "there is no comparable morning record" if not morning else "nothing was collected after the morning brief"
        return [f"- Direction: cannot be assessed: {why}.", f"- Change since 07:00 cannot be assessed: {why}. This is not an all-clear."]
    changed = sorted((i for i in material if i.state in CHANGE_STATES),
                     key=lambda i: (0 if i.area in _LOCAL else 1, _CHANGE_ORDER.index(i.state)))
    moved = [(i, *_movement(i, morning, collected)) for i in changed if i.area in _LOCAL]
    worse, better = [m for m in moved if m[1] == "worse"], [m for m in moved if m[1] == "better"]
    if worse or better:
        word = "mixed" if worse and better else "deteriorated" if worse else "improved"
        first = (worse or better)[0]
        basis = f"{first[2]} ({_short_headline(first[0].view.headline, 90)})"
        extra = len(worse) + len(better) - 1
        direction = f"- Direction: {word}: {basis}" + (f"; and {extra} further movement(s) listed below" if extra else "") + "."
    else:
        direction = ("- Direction: cannot be assessed: no change in severity, duration, exposure or consequence is established for Australia. "
                     "New reporting or a change in listed warnings alone does not set this direction.")
    lines, minor = [], set()
    for i in changed:
        where = "" if i.area in _LOCAL else ", international"
        state = i.state
        if state == ESCALATING and not where and not _movement(i, morning, collected)[0]:
            state = "FURTHER REPORTING"                             # never "escalating" beside "no movement established"
        lines.append(f"- {state[0] + state[1:].lower()}{where}: {_short_headline(i.view.headline, 110)} ({_claim(i).lower()})"
                     + _effect(i, *(_movement(i, morning, collected) if not where else ("", ""))))
        if _no_stated_consequence(i) and not _movement(i, morning, collected)[0]:
            minor.add(lines[-1])
    new_policy = [p for p in policy if not p.seen_before]
    lines += [f"- Regulatory decision or action: {_short_headline(p.title, 100)}" + (f" ({p.reason})" if p.reason else "")
              + " Effect: cannot be assessed from the headline." for p in new_policy if p.rank == 0]
    lines += [f"- Regulator publication, not a decision: {_short_headline(p.title, 100)} ({p.reason})"
              for p in new_policy if p.reason.startswith("classified as a publication")]
    if len(lines) > EVENING_CHANGE_LIMIT:
        lines = lines[:EVENING_CHANGE_LIMIT] + [f"- {len(lines) - EVENING_CHANGE_LIMIT} further change(s) not listed."]
    # ordered after the cap, so ranking never decides what is left out
    lines.sort(key=lambda x: x in minor or x.startswith("- Regulator publication"))
    return [direction, *(lines or [_QUIET])]


def _no_stated_consequence(i: Item) -> bool:
    """No essential service, affected customers, disruption, current hazard or cyber compromise is recorded, and there is nothing to
    do but monitor. From the item's own fields."""
    return (not i.sectors and not i.view.record.get("affected_customers") and i.hazard != "current" and i.view.event_type != "cyber_incident"
            and not i.is_disruption and _decision(i) == "monitor")


def _effect(i: Item, direction: str, basis: str) -> str:
    """Why a listed change matters, only as far as the movement rules show it. The wording avoids the words the brief-consistency
    pass reads as "not an incident"."""
    if not direction:
        return " Effect: cannot be assessed from the reporting held."
    kind = basis.split(":", 1)[0]
    return f" Why it matters: the position is {'worse' if direction == 'worse' else 'better'} on {kind}."


# ── what the midday update already gave (PDB_P3_BRIEF_FIXES) ────────────────────

def _changed_since(old: Item, new: Item, seen: MorningRecord, collected: dict) -> str:
    """What changed since the midday update, in words; "" when nothing did. Further reporting alone is not a change."""
    changes = []
    if _EVIDENCE_RANK[new.view.evidence_status] > _EVIDENCE_RANK[old.view.evidence_status]:
        changes.append("now " + {"corroborated": "corroborated", "officially_confirmed": "officially confirmed"}.get(
            new.view.evidence_status, new.view.evidence_status))
    if new.view.event_type == "outage" and new.restoration not in (old.restoration, "unknown"):
        changes.append(f"service now reported {_STATE_WORDS[new.restoration]}")
    if new.hazard and new.hazard != old.hazard:
        changes.append(f"now a {_HAZARD_WORDS[new.hazard]}")
    if new.stood_down and not old.stood_down:
        changes.append("the action is now reported suspended")
    if _worse(new.view, seen, collected):
        changes.append("a consequence not stated at midday is now reported")
    return ", ".join(changes)


def headline_key(title: str) -> str:
    """The start of a headline, as it survives shortening: how one brief's line is found in another."""
    return " ".join(ed.core_title(html.unescape(str(title or ""))).split()).casefold()[:60]


def given_at_midday(events: list[dict], midday_row: dict | None, now: datetime) -> dict[str, tuple[str, str]]:
    """{headline key: (incident, what changed since)} for everything today's midday update gave; "" means nothing changed."""
    seen = parse_morning(midday_row)
    if not seen:
        return {}
    text = " ".join(seen.text.split()).casefold()
    collected = {str(e.get("id")): _when(e.get("collected_at")) for e in events}
    earlier = [e for e in events if (t := _when(e.get("collected_at"))) and t <= seen.generated_at]
    before = {r: i for i in build_items(earlier, None, seen.generated_at) for r in i.view.report_ids}
    found: dict[str, tuple[str, str]] = {}
    for i in build_items(events, None, now):
        keys = {headline_key(r.get("title")) for r in i.view.reports} | {headline_key(i.view.headline)}
        if not any(len(k) >= 15 and k in text for k in keys):
            continue
        old = next((before[r] for r in i.view.report_ids if r in before), None)
        change = _changed_since(old, i, seen, collected) if old else ""
        found.update({k: (i.view.incident_id, change) for k in keys if len(k) >= 15})
    for e in events:                                       # given at midday but formed no incident
        k = headline_key(e.get("title"))
        if len(k) >= 15 and k in text:
            found.setdefault(k, (k, ""))
    return found


# a regulator or agency item that warns of something is never treated as a mere publication
_WARNS_RX = re.compile(r"\b(?:alerts?|advisor\w+|warn\w*|critical|exploit\w*|vulnerabilit\w+|incident|emergency|outage|disrupt\w+|breach\w*|"
                       r"cyber[ -]?attack|ransom\w*|scams?|fraud\w*|consult\w*|propos\w+|draft)\b", re.IGNORECASE)


def is_publication(title: str, source: str) -> bool:
    """A regulator releasing notes, a speech or figures: neither a decision nor an incident. From the headline only."""
    core = ed.core_title(title or "")
    regulator = _REGULATOR_SOURCE_RX.search(source or "") or any(rx.search(core) for _rank_, _label, rx in _ACTOR_RX)
    return bool(regulator and _PUBLICATION_RX.search(core) and not _ENFORCEMENT_RX.search(core) and not _WARNS_RX.search(core))


# ── selection on stated consequence (PDB_P3_CONSEQUENCE_SELECTION) ──────────────
# Two established omissions (4 December): an operator's declared incident whose headline carries no event word the detector knows, and
# an incident abroad with a stated consequence that the Australian-relevance gate keeps as reference. Both are added beside the normal
# selection: no priority, evidence status or relevance verdict changes.

_OPERATOR_INCIDENT_RX = re.compile(
    r"\b(?:major|critical|significant|serious) incident\b|\b(?:incident|glitch|fault|failure|problem)s? (?:with|in|affecting) "
    r"(?:its |their |the )?(?:[\w\u2019'-]+ ){0,3}?(?:systems?|apis?|platforms?|network|services?)\b", re.IGNORECASE)
_NOT_STATED_NOW_RX = re.compile(r"\?|\b(?:could|may|might|would|if|risk of|prepar\w+|exercise|simulat\w+|inquiry|inquest|review|lawsuit|sues?|"
                                r"fined|sentenced|anniversary|lessons?|report on)\b", re.IGNORECASE)
_CONSEQUENCE_STATED_RX = re.compile(
    r"\b(?:disrupt(?:s|ed|ing|ion)\b|outage|offline|halt(?:s|ed)\b|suspend(?:s|ed)\b)|"
    r"\b(?:expos(?:es|ed|ing)|st(?:eals|ole|olen)|leak(?:s|ed))\b[^.;]{0,40}?\b(?:customers?|clients?|data|accounts?|cards?)\b", re.IGNORECASE)
_OPERATOR_SECTORS = frozenset(["energy", "telecom", "finance", "government", "health", "transport_water", "aviation", "emergency_services"])
_SYSTEMIC_SECTORS = frozenset(["finance", "telecom", "energy"])


def _selection_reason(i: Item) -> str:
    v = i.view
    if _material(i) or _out_of_scope(v) or v.evidence_status == "unverified" or _NOT_STATED_NOW_RX.search(v.headline):
        return ""
    if v.impact_status == "retrospective":
        return ""
    australian = any((r.get("geography") or "").upper() == "AU" for r in v.reports)
    if australian and set(i.sectors) & _OPERATOR_SECTORS and _OPERATOR_INCIDENT_RX.search(v.headline):
        return "a system incident at an essential service is stated; effect on services not established"
    if (not australian and v.event_type == "cyber_incident" and v.impact_status == "stated" and v.materiality == "high"
            and set(i.sectors) & _SYSTEMIC_SECTORS and _CONSEQUENCE_STATED_RX.search(v.headline)):
        return "abroad, with a stated effect on customers or services; no Australian link established"
    return ""


def selected_on_consequence(items: list[Item], events: list[dict], since: datetime, seen: MorningRecord | None = None,
                            limit: int = SELECTION_LIMIT) -> list[tuple[Item, str]]:
    """At most ``limit`` items the normal selection leaves out, first reported after ``since`` and not already printed in ``seen``.
    Australian first, then newest."""
    collected = {str(e.get("id")): _when(e.get("collected_at")) for e in events}
    found = []
    for i in items:
        times = [t for r in i.view.report_ids if (t := collected.get(str(r)))]
        if not times or min(times) <= since or (seen and _printed(seen, i.view)):
            continue
        if reason := _selection_reason(i):
            found.append((i, reason, max(times)))
    found.sort(key=lambda f: (not any((r.get("geography") or "").upper() == "AU" for r in f[0].view.reports), -f[2].timestamp()))
    return [(i, reason) for i, reason, _at in found[:limit]]


def selected_lines(found: list[tuple[Item, str]]) -> list[str]:
    lines = []
    for i, reason in found:
        publisher = next((str(r.get("source_name") or r.get("publisher") or "") for r in i.view.reports), "")
        lines.append(f"- {_short_headline(i.view.headline, 150)} ({_basis(i.view).lower()}; {publisher}). Selected because {reason}. "
                     f"[{i.view.incident_id}]")
    return lines


def _selection_section(items: list[Item], events: list[dict], since: datetime, seen: MorningRecord | None) -> list[tuple[str, list[str]]]:
    """[] unless the flag adds items; in shadow mode what would have been added is logged and nothing else."""
    mode = selection_mode()
    if mode == "off":
        return []
    try:
        lines = selected_lines(selected_on_consequence(items, events, since, seen))
    except Exception as exc:  # noqa: BLE001 - additive selection; the brief must still be produced
        log.warning("[consequence-selection] unavailable: %s", exc)
        return []
    if mode == "shadow":
        log.info("[consequence-selection] shadow: %d item(s) would be added %s", len(lines), re.findall(r"inc-[0-9a-f]{10}", " ".join(lines)))
        return []
    return [(SELECTED_HEADING, lines)] if lines else []


def assess(events: list[dict], morning_row: dict | None, *, now: datetime | None = None, caveat: str | None = None,
           coverage: list[str] | None = None, limitations: list[str] | None = None,
           edition_rows: list[dict] | None = None) -> list[tuple[str, list[str]]]:
    """Return [(heading, lines)] for sections 1 to 8. Plain text (the caller escapes). ``events`` as ``brief_evidence.load_events``.
    ``edition_rows``: stored editions of the last two weeks, today's morning included (related history; evening revisit)."""
    now = now or datetime.now(timezone.utc)
    morning = parse_morning(morning_row)
    items = build_items(events, morning, now)
    material = [i for i in items if _material(i)]
    since = morning.generated_at if morning else now - timedelta(hours=24)
    since_count = sum(1 for e in events if (t := _when(e.get("collected_at"))) and t > since)
    shown = [i for area in ("national", "professional", "international") for i in _area_shown(material, area)]
    # a story left out for relevance is accounted for: it must not come back through the list of morning items not otherwise covered
    carried_forward = _carried_unmatched(shown + [i for i in items if _out_of_scope(i.view)], morning)
    confidence = _confidence(material, morning, since_count, caveat)
    policy = [p for p in policy_items(events, since, now) if not (morning and p.ref.rsplit("#", 1)[1] in morning.report_ids)]
    if morning:
        earlier = policy_items([e for e in events if (t := _when(e.get("collected_at"))) and t <= since], datetime.min.replace(tzinfo=timezone.utc), now)
        for p in policy:
            p.seen_before = any(q.actor == p.actor and q.words & p.words for q in earlier)
    decisions = [p for p in policy if p.rank == 0 and not p.seen_before]

    if not morning:
        changes = ["- Not assessed: there is no comparable morning record, so nothing is labelled new or changed."]
    else:
        changed = sorted((i for i in material if i.state in CHANGE_STATES), key=lambda i: _CHANGE_ORDER.index(i.state))
        changes = [f"- {i.state}: {_short_headline(i.view.headline, 100)} [{i.view.incident_id}]" for i in changed[:CHANGE_LIMIT]]
        if len(changed) > CHANGE_LIMIT:
            changes.append(f"- {len(changed) - CHANGE_LIMIT} further change(s) not shown.")
        changes += [f"- NEW regulatory {p.kind.lower()}: {_short_headline(p.title, 90)}" for p in decisions[:3]]
        changes = changes or ["- No material change identified." if since_count else "- Not assessed: nothing collected since the morning brief."]

    professional = _area_section(material, "professional", "No material banking or telecommunications development identified.")
    professional += ["Regulation and policy since " + ("the morning brief:" if morning else "24 hours ago:")]
    professional += policy_lines(policy) or ["- No regulatory development identified in collected reporting."]

    lifecycle = []
    if morning:
        restored_earlier = [i for i in material if i.state == UNCHANGED and i.status_words == "restored"]
        if restored_earlier:
            lifecycle.append(f"- Restored earlier, no new reporting: {len(restored_earlier)} [{', '.join(i.view.incident_id for i in restored_earlier[:4])}]")
        for s in (NEW, ESCALATING, DETERIORATING, IMPROVING, RESOLVED, STRENGTHENED, UPDATED, REPORTING, UNCHANGED):
            group = [i for i in material if i.state == s and i not in restored_earlier]
            if group:
                lifecycle.append(f"- {s[0] + s[1:].lower()}: {len(group)} [{', '.join(i.view.incident_id for i in group[:4])}{' …' if len(group) > 4 else ''}]")
    else:
        for state, words in _STATE_WORDS.items():
            group = [i for i in material if i.view.event_type == "outage" and i.restoration == state and not i.is_forecast]
            if group:
                lifecycle.append(f"- Service outages, {words}: {len(group)}")
        other = [i for i in material if i.view.event_type != "outage" or i.is_forecast]
        if other:
            lifecycle.append(f"- Cyber, hazard and other items (no restoration state): {len(other)}")
    if morning and not any(i.state == RESOLVED for i in material):
        lifecycle.append("- No incident is confirmed resolved since the morning brief.")
    lifecycle += carried_forward

    gaps = [f"- Overall confidence: {confidence}."]
    if caveat:
        gaps.append(f"- Collection: {caveat}.")
    if morning and morning.caveat:
        gaps.append(f"- This morning's brief carried a coverage caveat: {morning.caveat}.")
    unconfirmed = sum(1 for i in material if i.view.evidence_status not in _FIRM)
    gaps.append(f"- {unconfirmed} of {len(material)} material item(s) rest on a single or unverified source.")
    hidden = sum(1 for i in items if not _material(i))
    gaps.append(f"- {len(items)} incident(s) formed from {len(events)} report(s) in {WINDOW_HOURS} h; {hidden} below the materiality or relevance bar.")
    gaps += [f"- {x}" for x in limitations or []]
    gaps += list(coverage or [])
    gaps.append("- Assessment lines are rule-based from headline and summary evidence; they are not analyst or model judgement and can miss "
                "connections or misread wording.")

    extra: list[tuple[str, list[str]]] = []
    if fixes_enabled():
        try:
            collected = {str(e.get("id")): _when(e.get("collected_at")) for e in events}
            extra.append((CHANGE_ASSESSMENT_HEADING, change_assessment(material, morning, since_count, collected, policy)))
        except Exception as exc:  # noqa: BLE001 - additive block; the assessment is still produced without it
            log.warning("[change-assessment] unavailable: %s", type(exc).__name__)
    selected = _selection_section(items, events, since, morning)
    if selected:
        # never "no material change" beside items first reported since 07:00 that the same brief lists
        extra = [(heading, [_QUIET_BUT_SELECTED if x == _QUIET else x for x in body]) for heading, body in extra]
    extra += selected
    if revisit_enabled() and se.enabled():
        # the evening revisits the morning across every domain, not only resilience: developments since 07:00 that add to what the
        # morning (or an earlier edition) carried are shown with their history; repeats of what was already given are folded
        try:
            policy_today = policy_items(events, since, now)
            extra = [*_significance_sections(events, [i for i in items if _material(i)], policy_today, req.load_pirs(), now, since,
                                             morning.report_ids if morning else frozenset(), history=_history(edition_rows, now)),
                     *extra]
        except Exception as exc:  # noqa: BLE001 - additive; the evening is still produced without it
            log.warning("[evening-revisit] unavailable: %s", type(exc).__name__)

    return [
        ("1. EXECUTIVE BOTTOM LINE", _bottom_line(material, morning, since_count, len(carried_forward), confidence, decisions)),
        ("2. MATERIAL CHANGES SINCE THE MORNING BRIEF", changes),
        ("3. NATIONAL AND SYSTEMIC RESILIENCE (Australia)", _area_section(material, "national", "No material national development identified.")),
        ("4. PROFESSIONAL AND SECTOR DEVELOPMENTS (banking, telecommunications, regulation)", professional),
        ("5. INTERNATIONAL LEADING INDICATORS", _area_section(material, "international", "No material international development identified in collected reporting.")),
        ("6. INCIDENT CONTINUITY AND SYSTEMIC EXPOSURE", (lifecycle or ["- No material incident to track."]) + ["Systemic exposure:", *dependency_lines(material)]),
        ("7. OVERNIGHT WATCH", watch_lines(material, events, now)),
        ("8. OUTSTANDING UNCERTAINTY AND INTELLIGENCE GAPS", gaps),
        *extra,
    ]


REVISIT_FLAG = "BRIEF_EVENING_REVISIT_V1"


def revisit_enabled() -> bool:
    """The evening revisits the morning across world, strategic and intellectual developments (needs EDITION_SIGNIFICANCE_V1)."""
    return os.environ.get(REVISIT_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def _history(edition_rows: list[dict] | None, now: datetime) -> list | None:
    """Items earlier editions printed, when related history is on and rows were loaded; None otherwise (no change to the edition)."""
    from intelligence import related_history as rh
    if not edition_rows or not rh.enabled():
        return None
    return rh.published(edition_rows, se.today_of(now))


# ── morning product (flag BRIEF_MORNING_PDB_V1, default OFF) ──────────────────
# The same evidence, rules and wording as the evening assessment, ordered for strategic orientation. Incident lines keep the
# form ``_entries`` reads, so the evening assessment can compare itself against this product.

MORNING_FLAG = "BRIEF_MORNING_PDB_V1"
MORNING_SECTION_LIMIT = 5


def morning_enabled() -> bool:
    return os.getenv(MORNING_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def _requirement(view, pirs: list) -> str:
    """Standing requirement the item matches (strong matches only). An annotation: it never selects or removes an item."""
    if not pirs:
        return ""
    originals = [r for r in view.reports if r.get("role") == "original"] or view.reports
    item = {"id": view.incident_id, "title": " . ".join([view.headline] + [str(r.get("title") or "") for r in originals[:4]]),
            "summary": str(originals[0].get("summary") or "")[:600] if originals else "", "materiality": view.materiality}
    ids = sorted({m.pir_id for m in req.tag_item(item, pirs).strong_matches})
    return f" Requirement: {', '.join(ids[:3])}." if ids else ""


def _morning_pool(items: list[Item], now: datetime) -> list[Item]:
    """Material items still current for this morning: recent reporting, or an open or announced disruption already carried."""
    cutoff = now - fr.brief_window()
    return [i for i in items if _material(i) and ((i.view.last_seen and i.view.last_seen >= cutoff) or (i.carried and (i.unresolved or i.planned)))]


def _morning_entry(i: Item, pirs: list) -> list[str]:
    v = i.view
    change = "" if i.state == NOT_COMPARED else "no new reporting since the previous brief; " if i.state == UNCHANGED else f"{i.state}; "
    extra = ("; emerging exposure" if v.event_type == "vulnerability" else "") + ("; retrospective" if v.impact_status == "retrospective" else "")
    if i.state == UNCHANGED and i.status_words == "restored":
        change = "restored earlier; no new reporting since the previous brief; "
    if i.note:                                   # a later report is named in the entry: never say there was none
        change = ""
    return [f"- {_short_headline(v.headline, 150)} ({i.status_words}; {len(v.report_ids)} reports; {v.incident_id})", *_supersedes_lines(i),
            f"    {change}{_claim(i)}{extra} {be._cite(v)}",
            f"    ASSESSMENT: {_why(i)}. Decision: {_decision(i)}.{_requirement(v, pirs)}"]


def _morning_area(pool: list[Item], area: str, pirs: list, empty: str) -> list[str]:
    found = [i for i in pool if i.area == area]
    lines = [x for i in found[:MORNING_SECTION_LIMIT] for x in _morning_entry(i, pirs)]
    if len(found) > MORNING_SECTION_LIMIT:
        lines.append(f"- {len(found) - MORNING_SECTION_LIMIT} further item(s) in this area not shown.")
    return lines or [f"- {empty}"]


def _patterns(pool: list[Item]) -> list[str]:
    """Counts of items sharing a service sector. A count is not a trend or a common cause, and is worded that way."""
    lines = []
    for sector, name in _SECTOR_NAMES.items():
        group = [i for i in pool if sector in i.sectors]
        if sector == "transport_water" and group:
            names = {_sector_words(sector, i.view.headline)[0] for i in group}
            name = names.pop() if len(names) == 1 else name
        if len(group) >= 2:
            ids = ", ".join(i.view.incident_id for i in group[:4])
            lines.append(f"- {len(group)} current items involve {name} [{ids}]. A common cause or trend is not established.")
    return lines or ["- No sector has more than one current material item."]


_INCIDENT_DOMAINS = {"cyber_incident": ("strategic", "cyber"), "vulnerability": ("strategic", "cyber"), "hazard": ("world", "hazards abroad")}


def _significance_sections(events: list[dict], pool: list[Item], policy: list[PolicyItem], pirs: list,
                           now: datetime, since: datetime, previous_refs: frozenset = frozenset(),
                           history: list | None = None) -> list[tuple[str, list[str]]]:
    """The significance-led sections (flag EDITION_SIGNIFICANCE_V1). Regulator releases and material incidents abroad compete with the
    other stored domains on stated criteria. Australian incidents and hazards keep their own sections: official warnings are never
    ranked away. Fails soft: [] and the edition is as without the flag."""
    try:
        by_prefix = {str(e.get("id"))[:8]: str(e.get("id")) for e in events if e.get("id")}
        urls = {str(e.get("id")): str(e.get("url") or "") for e in events if e.get("id")}
        source_of = {str(e.get("id")): str(e.get("source") or "") for e in events if e.get("id")}
        used = {str(r) for i in pool for r in i.view.report_ids}
        regulation = []
        for p in policy:
            prefix = p.ref.rsplit("#", 1)[1]
            ids = [r.id for r in p.story.reports] if p.story else [by_prefix.get(prefix, prefix)]
            used |= set(ids)
            used |= {i for i in by_prefix.values() if i[:8] == prefix}
            regulation.append(se.Candidate(ref=ids[-1], title=p.title, summary="", source=p.actor, layer="strategic", domain="regulation",
                                           kind="official" if p.official else "news", origin="regulation", consequence=p.rank == 0,
                                           independent=max(1, len(p.outlets)), lines=[p.line()],
                                           urls={urls[x] for x in ids if urls.get(x)},
                                           sources=tuple(sorted({source_of.get(x, "") for x in ids} - {""}))))
        incidents = []
        for i in pool:
            if i.area != "international":
                continue
            layer, domain = _INCIDENT_DOMAINS.get(i.view.event_type, ("strategic", "service disruption abroad"))
            names = sorted({str(r.get("source_name") or "") for r in i.view.reports} - {""})
            incidents.append(se.Candidate(ref=str(i.view.report_ids[0]), title=i.view.headline, summary="", source=", ".join(names),
                                          layer=layer, domain=domain, urls={urls[str(x)] for x in i.view.report_ids if urls.get(str(x))},
                                          kind="official" if i.view.evidence_status == "officially_confirmed" else "news", origin="incident",
                                          consequence=i.view.priority in ("ESCALATE", "WATCH"), reports=len(i.view.report_ids),
                                          independent=max(1, len({r.get("source_name") for r in i.view.reports})), sources=tuple(n for n in names if n),
                                          lines=_morning_entry(i, [])))
        today = se.today_of(now)
        # breadth: new since the previous edition. A source collected for the first time returns its back catalogue with today's
        # collection time (5 Dec 2026: 564 rows from 25 sources); what it says it published before the previous edition is not new.
        new = [e for e in events if (t := _when(e.get("collected_at"))) and t > since]
        # the same rule in every domain: stated as published before the window -> not listed (counted); time or date not stated -> listed,
        # labelled as newly collected and not confirmed as newly published. The label never changes the ranking.
        fresh = []
        earlier = 0
        for e in new:
            status = publication_status(e, since)
            if status == PUB_EARLIER:
                earlier += 1
            else:
                fresh.append({**e, "_dating": dating_label(e, status)})
        return se.build(fresh, used, regulation=regulation, incidents=incidents, pirs=pirs, records=se.load_records(today), today=today,
                        previous_refs=previous_refs, backlog=earlier, history=history)
    except Exception as exc:  # noqa: BLE001 - an added view must never cost the reader the edition
        log.warning("[significance-edition] unavailable: %s", type(exc).__name__)
        return []


def assess_morning(events: list[dict], previous_row: dict | None, *, now: datetime | None = None, caveat: str | None = None,
                   coverage: list[str] | None = None, limitations: list[str] | None = None,
                   retained: list[str] | None = None, judgements: list[str] | None = None,
                   evening_row: dict | None = None, edition_rows: list[dict] | None = None) -> list[tuple[str, list[str]]]:
    """Return [(heading, lines)] for the morning product. ``previous_row``: the last stored morning brief before today, or None.
    Deterministic: no model call, no capacity input.
    ``evening_row``: the last stored evening brief; used only when it is later than ``previous_row``.
    ``judgements``: ready-made section 2 lines (intelligence.judgement_brief); None keeps the "not available" statement."""
    now = now or datetime.now(timezone.utc)
    evening = parse_morning(evening_row)
    previous = parse_morning(previous_row) or evening
    items = build_items(events, previous, now, latest=evening)
    pool = _morning_pool(items, now)
    pirs = req.load_pirs()
    shown = [i for area in ("national", "professional", "international") for i in [x for x in pool if x.area == area][:MORNING_SECTION_LIMIT]]
    since = previous.generated_at if previous else now - timedelta(hours=24)
    policy = policy_items(events, since, now)
    if previous:
        earlier = policy_items([e for e in events if (t := _when(e.get("collected_at"))) and t <= since], datetime.min.replace(tzinfo=timezone.utc), now)
        for p in policy:
            p.seen_before = p.ref.rsplit("#", 1)[1] in previous.report_ids or any(q.actor == p.actor and q.words & p.words for q in earlier)
    decisions = [p for p in policy if p.rank == 0 and not p.seen_before]

    firm = sum(1 for i in shown if i.view.evidence_status in _FIRM)
    if caveat:
        confidence = "LOW (collection was degraded)"
    elif not shown:
        confidence = "LOW (no material item identified; this describes collected sources only and is not an all-clear)"
    elif firm == len(shown):
        confidence = f"MODERATE TO HIGH (all {firm} item(s) shown officially confirmed or corroborated)"
    elif firm:
        confidence = f"MODERATE ({firm} of {len(shown)} item(s) shown officially confirmed or corroborated)"
    else:
        confidence = "LOW TO MODERATE (no item shown is officially confirmed or corroborated)"

    local = [i for i in pool if i.area in ("national", "professional")]
    open_au = [i for i in local if i.unresolved]
    unconfirmed = sum(1 for i in open_au if i.view.evidence_status not in _FIRM)
    planned = sum(1 for i in local if i.planned)
    unverified = sum(1 for i in local if i.currency_unverified)
    forecasts = sum(1 for i in local if i.is_forecast)
    hazards = sum(1 for i in local if i.hazard == "current")
    abroad = sum(1 for i in pool if i.area == "international")
    counts = (f"- Material items: {len(local) - forecasts} Australian incident(s) or development(s), {forecasts} Australian forecast(s), "
              f"{abroad} international item(s).")
    bluf = [counts,
            f"- Australian service disruptions open: {len(open_au)}" + (f" ({unconfirmed} not yet confirmed)" if unconfirmed else "")
            + f"; current hazards: {hazards}"
            + (f"; {planned} announced and not yet started" if planned else "") + (f"; {unverified} reported but not verified as current" if unverified else "") + "."]
    lead = min([i for i in local if not i.is_forecast], key=lambda i: (_lead_order(i), _rank(i)), default=None)
    if lead:
        bluf.append(f"- Most decision-relevant: {_short_headline(lead.view.headline, 100)} ({_claim(lead).lower()}). {_decision(lead).capitalize()}.")
    elif local:                                        # every material Australian item is a forecast: say so, do not report none
        first = min(local, key=_rank)
        bluf.append(f"- No Australian incident, current hazard or service disruption met the materiality bar; material Australian reporting is forecast only: "
                    f"{_short_headline(first.view.headline, 100)} (forecast, not an incident). This is not an all-clear.")
    else:
        bluf.append("- No Australian development met the materiality bar in collected reporting. This is not an all-clear.")
    if decisions:
        bluf.append(f"- Regulatory: {_short_headline(decisions[0].title, 100)}" + (f" (+{len(decisions) - 1} more, section 4)." if len(decisions) > 1 else "."))
    bluf.append(f"- Confidence: {confidence}.")

    professional = _morning_area(pool, "professional", pirs, "No material banking or telecommunications development identified.")
    professional += ["Regulation and policy since " + ("the previous brief:" if previous else "24 hours ago:")]
    professional += policy_lines(policy) or ["- No regulatory development identified in collected reporting."]

    if not previous:
        changes = ["- Change cannot be assessed: there is no previous morning brief to compare against."]
    else:
        changed = sorted((i for i in pool if i.state in CHANGE_STATES), key=lambda i: _CHANGE_ORDER.index(i.state))
        changes = [f"- {i.state}: {_short_headline(i.view.headline, 100)} [{i.view.incident_id}]" for i in changed[:CHANGE_LIMIT]]
        if len(changed) > CHANGE_LIMIT:
            changes.append(f"- {len(changed) - CHANGE_LIMIT} further change(s) not shown.")
        changes = changes or ["- No material change identified since the previous brief."]
    changes += ["Patterns:", *_patterns(pool), "Dependencies and concentration:", *dependency_lines(pool)]
    if retained:
        changes += ["From the standing intelligence products and theme watch:", *retained]

    gaps = [f"- Confidence: {confidence}."]
    if caveat:
        gaps.append(f"- Collection: {caveat}.")
    gaps.append(f"- {len(shown) - firm} of {len(shown)} item(s) shown rest on a single or unverified source.")
    gaps += [f"- {x}" for x in limitations or []]
    scope = "Assessment lines are" if judgements is None else "Outside section 2, assessment lines are"
    gaps.append(f"- {scope} rule-based from headline and summary evidence; they are not analyst or model judgement and can miss "
                "connections or misread wording.")
    if judgements is None:
        judgements = [("- NOT AVAILABLE. No analytical judgement capability is operating yet (planned: Milestone 3). "
                       "Nothing in this brief is an analyst or model judgement.")]
    supporting = [f"- {len(items)} incident(s) formed from {len(events)} report(s) in {WINDOW_HOURS} h; {len(items) - len(pool)} not material or not current."]
    supporting += list(coverage or [])

    # overnight: first reported since the previous evening brief (or within 18 hours), and not printed there
    overnight = evening.generated_at if evening else now - timedelta(hours=18)
    selected = _selection_section(items, events, overnight, evening)

    significance = _significance_sections(events, pool, policy, pirs, now, since,
                                          previous.report_ids if previous else frozenset(),
                                          history=_history(edition_rows, now)) if se.enabled() else []

    return [
        ("1. EXECUTIVE BOTTOM LINE", bluf),
        ("2. KEY INTELLIGENCE JUDGEMENTS", judgements),
        *significance,
        ("3. NATIONAL AND SYSTEMIC RESILIENCE", _morning_area(pool, "national", pirs, "No material national development identified.")),
        ("4. PROFESSIONAL AND SECTOR INTELLIGENCE", professional),
        ("5. INTERNATIONAL LEADING INDICATORS",
         _morning_area(pool, "international", pirs, "No material international development identified in collected reporting.")),
        ("6. MATERIAL CHANGES AND EMERGING PATTERNS", changes),
        ("7. FORWARD WATCH AND MONITORING PRIORITIES", watch_lines(pool, events, now)),
        ("8. INTELLIGENCE GAPS, EVIDENCE LIMITATIONS AND CONFIDENCE", gaps),
        ("SUPPORTING DETAIL: collection", supporting),
        *selected,
    ]
