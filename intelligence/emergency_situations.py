"""Emergency situations: alerts -> incidents -> regional situations -> deliveries.

Design: docs/emergency-alerts/SITUATION-PRODUCT-REDESIGN.md (Captain directions, 9 Dec 2026).

Pure, deterministic functions over rows of the `alerts` table. No AI, no I/O, no network. Nothing here is wired
into the live alert path; tools/emergency_alerts/situation_replay.py replays recent alerts through it.

Model
  alert      one `alerts` row (one per source_key + event_key; updates overwrite it).
  incident   one real-world event: the alert's own chain, with BOM products listed by several state feeds merged on
             product id.
  situation  related incidents of one hazard family, grouped by that hazard's own geography (HAZARD_PROFILES):
             fires link at short range and across borders; floods by named river where the warning names one, else
             at catchment scale; storms at storm-cell scale; a named tropical cyclone is one situation wherever it
             goes; BOM area warnings (heat, fire weather, wind, coastal) group per jurisdiction; tsunami is national.

Axes, never blended into one number:
  warning level   agency tier (Emergency Warning / Watch and Act / Advice) or BOM attention.
  extent          jurisdictions, incidents, named places, spatial span.
  exposure        POTENTIAL only, from public reference data (ExposureIndex): population and critical
                  infrastructure within the hazard's reach of an incident point. Never worded as disruption.
  impact          CONFIRMED only when an operator or agency reports it (passed in); otherwise "none reported".

Significance ranks situations by level, then potential exposure, then trend, then extent. Warning COUNTS never
decide significance or trigger a message.

Delivery
  IMMEDIATE  (deterministic, never waits for AI)
    I1  an incident is new at Emergency Warning, or escalates to Emergency Warning.
    I2  a BOM critical product is newly listed: tropical cyclone warning, tsunami threat, major flood warning.
    I3  material escalation of a serious-or-critical situation: its potential exposure band rises to HIGH, or it
        spreads into another jurisdiction. At most one I3 per situation per I3_COOLDOWN.
    I4  an Emergency Warning is lifted (the incident is no longer listed, or is downgraded below Emergency Warning).
  SITREP     everything else: Watch and Act, Advice, BOM high/standard, updates, downgrades, lifts below
             Emergency Warning, feed health.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

I3_COOLDOWN = timedelta(hours=3)

CRITICAL, SERIOUS, MONITOR = "critical", "serious", "monitor"
_LEVEL_RANK = {MONITOR: 0, SERIOUS: 1, CRITICAL: 2}
UNKNOWN_JUR = "?"
# A warning is treated as ended only after it is missing from this many consecutive cycles in which its
# source was collected successfully; a failed or partial collection never ends a warning.
ABSENCE_CONFIRM_CYCLES = 2
TIER_RANK = {"unknown": 0, "advice": 1, "watch_and_act": 2, "emergency_warning": 3}

# Exposure bands (potential). HIGH: a large population or listed critical infrastructure within reach.
EXPOSURE_NONE, EXPOSURE_LOW, EXPOSURE_MODERATE, EXPOSURE_HIGH, EXPOSURE_UNKNOWN = "none", "low", "moderate", "high", "unknown"
_EXPOSURE_RANK = {EXPOSURE_UNKNOWN: -1, EXPOSURE_NONE: 0, EXPOSURE_LOW: 1, EXPOSURE_MODERATE: 2, EXPOSURE_HIGH: 3}
POP_MODERATE, POP_HIGH = 1_000, 10_000


@dataclass(frozen=True)
class HazardProfile:
    link_km: float  # single-linkage distance between incident points
    reach_km: dict  # potential-exposure radius around an incident point, by agency tier
    cross_border: bool  # may a situation span jurisdictions?
    by_area: bool = False  # point-less BOM area warning: group per jurisdiction


_REACH_FIRE = {"emergency_warning": 20.0, "watch_and_act": 15.0, "advice": 8.0, "unknown": 8.0}
HAZARD_PROFILES: dict[str, HazardProfile] = {
    "fire": HazardProfile(25.0, _REACH_FIRE, True),
    "flood": HazardProfile(60.0, {"emergency_warning": 15.0, "watch_and_act": 10.0, "advice": 5.0, "unknown": 10.0}, True),
    "storm": HazardProfile(80.0, {"emergency_warning": 20.0, "watch_and_act": 15.0, "advice": 10.0, "unknown": 25.0}, True),
    "cyclone": HazardProfile(400.0, {"emergency_warning": 100.0, "watch_and_act": 100.0, "advice": 100.0, "unknown": 150.0}, True),
    "tsunami": HazardProfile(5000.0, {"emergency_warning": 5.0, "watch_and_act": 5.0, "advice": 5.0, "unknown": 5.0}, True),
    "heat": HazardProfile(0.0, {}, False, by_area=True),
    "fire_weather": HazardProfile(0.0, {}, False, by_area=True),
    "wind": HazardProfile(0.0, {}, False, by_area=True),
    "coastal": HazardProfile(0.0, {}, False, by_area=True),
    "weather": HazardProfile(0.0, {}, False, by_area=True),
    "other": HazardProfile(15.0, {"emergency_warning": 10.0, "watch_and_act": 5.0, "advice": 3.0, "unknown": 3.0}, False),
}

_FAMILY = {
    "bushfire": "fire", "structure_fire": "fire", "hazard_reduction": "fire",
    "flood": "flood", "storm": "storm", "severe_weather": "storm", "thunderstorm_asthma": "storm",
    "cyclone": "cyclone", "heatwave": "heat", "tsunami": "tsunami",
}
_BOM_FAMILY = (
    ("TROPICAL CYCLONE", "cyclone"), ("TSUNAMI", "tsunami"), ("FLOOD", "flood"), ("FIRE WEATHER", "fire_weather"),
    ("THUNDERSTORM", "storm"), ("SEVERE WEATHER", "storm"), ("HEATWAVE", "heat"), ("GALE", "wind"),
    ("STORM FORCE", "wind"), ("HURRICANE FORCE", "wind"), ("WIND", "wind"), ("MARINE", "wind"), ("SURF", "coastal"),
)
_BOM_PRODUCT_ID = re.compile(r"\bID[A-Z]\d{5}\b")
_CYCLONE_NAME = re.compile(r"TROPICAL CYCLONE\s+([A-Z][A-Z'-]{2,})", re.IGNORECASE)
_RIVER = re.compile(r"\b([A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+)?)\s+River\b")
_CYCLONE_STOP = {"WARNING", "WATCH", "ADVICE", "INFORMATION", "TECHNICAL", "BULLETIN"}


def is_bom(row: dict) -> bool:
    return str(row.get("source_key") or "").startswith("bom_")


def family(row: dict) -> str:
    if is_bom(row):
        text = str(row.get("headline") or "").upper()
        for needle, fam in _BOM_FAMILY:
            if needle in text:
                return fam
        return "weather"
    return _FAMILY.get(str(row.get("alert_type") or "other"), "other")


def bom_attention(row: dict) -> str:
    from core.platform import bom_attention as ba

    return ba.attention_level(row.get("headline"), row.get("alert_type"))


# BoM critical classification. Authoritative signals first, narrative wording never decides on its own:
#   1. Ingest (ingestion/emergency_alert_adapters/bom_ftp.py) drops CAP msgType=Cancel, status other than Actual and
#      expired messages, so a cancelled product is simply no longer listed and ends through confirmed absence.
#   2. CAP urgency "Past" (CAP 1.2: responsive action no longer required) marks an ended notice.
#   3. CAP severity on a Riverine Flood product: Severe/Extreme is major-class; Minor/Moderate is below major
#      (measured 1-8 Dec: every Minor/Moderate flood warning carried the matching CAP severity).
#   4. The product's own class phrase in the headline ("<CLASS> FLOOD WARNING", "TROPICAL CYCLONE WARNING"), and a
#      cancellation only when the headline STARTS with a cancellation or final form. Words anywhere else in the
#      headline ("extended", "final crest", "ended for NSW", "easing", "falling") never cancel or downgrade a warning.
# Fail safe: any major-class signal makes a flood warning critical; easing wording is ignored.
_BOM_ENDED_HEAD = re.compile(
    r"^\W*(?:CANCELLATION|CANCELLED|CANCEL)\b"
    r"|^\W*FINAL\s+(?:[A-Z-]+\s+){0,4}?(?:WARNING|WATCH|ADVICE|BULLETIN|UPDATE)\b")
_FLOOD_CLASS = re.compile(r"\b(MINOR|MODERATE|MAJOR)(?:\s+(?:TO|AND|OR)\s+(MINOR|MODERATE|MAJOR))?\s+FLOOD\s+WARNING\b")
_MAJOR_FLOOD_ANY = re.compile(r"\bMAJOR\s+FLOOD(?:ING|S)?\b")
_TSUNAMI_NO_THREAT = re.compile(r"\bNO\s+(?:TSUNAMI\s+)?THREAT\b")
_CAP_MAJOR, _CAP_BELOW_MAJOR = {"SEVERE", "EXTREME"}, {"MINOR", "MODERATE"}


def _bom_text(row: dict) -> str:
    return " ".join(str(row.get("headline") or "").upper().split())


def _cap(row: dict, key: str) -> str:
    return str(row.get(key) or "").strip().upper()


def bom_ended(row: dict) -> bool:
    """An ended notice (CAP urgency Past, or a headline that starts with a cancellation / final form)."""
    return is_bom(row) and (_cap(row, "cap_urgency") == "PAST" or bool(_BOM_ENDED_HEAD.match(_bom_text(row))))


def flood_major(row: dict) -> bool:
    """Major-class flood warning. Order: CAP severity Severe/Extreme, then the headline's own class phrase (the
    highest class it names), then CAP severity Minor/Moderate; only an unclassed warning falls back to any
    'major flood(ing)' wording (fail safe)."""
    text = _bom_text(row)
    flood_cap = "FLOOD" in _cap(row, "cap_event")
    sev = _cap(row, "cap_severity") if flood_cap else ""
    if sev in _CAP_MAJOR:
        return True
    m = _FLOOD_CLASS.search(text)
    if m and "MAJOR" in m.groups():
        return True
    if sev in _CAP_BELOW_MAJOR or m:
        return False
    return bool(_MAJOR_FLOOD_ANY.search(text))


def _bom_critical_subject(row: dict) -> bool:
    text = _bom_text(row)
    if "TROPICAL CYCLONE WARNING" in text:
        return True
    if "TSUNAMI" in text:
        return "WATCH" not in text and not _TSUNAMI_NO_THREAT.search(text)
    if "FLOOD WATCH" in text and "FLOOD WARNING" not in text:  # a watch alone is an outlook, never major-class;
        return False  # a product that also names a flood warning is classified on that warning
    return family(row) == "flood" and flood_major(row)


def bom_critical(row: dict) -> bool:
    """Active critical BoM product: tropical cyclone warning, tsunami threat, major-class flood warning; never an
    ended notice."""
    return is_bom(row) and _bom_critical_subject(row) and not bom_ended(row)


def warning_level(row: dict) -> str:
    if is_bom(row):
        if bom_critical(row):
            return CRITICAL
        return SERIOUS if bom_attention(row) == "high" else MONITOR
    sev = row.get("severity") or "unknown"
    return {"emergency_warning": CRITICAL, "watch_and_act": SERIOUS}.get(sev, MONITOR)


def incident_key(row: dict) -> str:
    if is_bom(row):
        m = _BOM_PRODUCT_ID.search(f"{row.get('description') or ''} {row.get('raw_text') or ''}")
        if m:
            return f"bom:{m.group(0)}"
    return f"{row.get('source_key')}:{row.get('event_key') or row.get('id')}"


def cyclone_name(row: dict) -> str | None:
    for m in _CYCLONE_NAME.finditer(f"{row.get('headline') or ''} {row.get('description') or ''}"):
        if m.group(1).upper() not in _CYCLONE_STOP:
            return m.group(1).upper()
    return None


def river_name(row: dict) -> str | None:
    m = _RIVER.search(f"{row.get('headline') or ''} {row.get('location') or ''}")
    return m.group(1).lower() if m else None


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _point(row: dict) -> tuple[float, float] | None:
    try:
        lat, lon = float(row["latitude"]), float(row["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    return None if (lat == 0 and lon == 0) else (lat, lon)


@dataclass
class Incident:
    key: str
    rows: list[dict]

    @property
    def lead(self) -> dict:
        return max(self.rows, key=lambda r: (_LEVEL_RANK[warning_level(r)], TIER_RANK.get(r.get("severity") or "unknown", 0)))

    @property
    def level(self) -> str:
        return warning_level(self.lead)

    @property
    def tier(self) -> str:
        return max((r.get("severity") or "unknown" for r in self.rows), key=lambda s: TIER_RANK.get(s, 0))

    @property
    def jurisdiction(self) -> str:
        return str(self.lead.get("jurisdiction") or UNKNOWN_JUR).upper()

    @property
    def family(self) -> str:
        return family(self.lead)

    @property
    def point(self) -> tuple[float, float] | None:
        for r in self.rows:
            p = _point(r)
            if p:
                return p
        return None

    @property
    def reach_km(self) -> float:
        return HAZARD_PROFILES[self.family].reach_km.get(self.tier, 0.0)


@dataclass
class Exposure:
    population: int | None = None  # None = not assessable (no point, or no reference data)
    infrastructure: dict = field(default_factory=dict)  # category -> count within reach
    places: list = field(default_factory=list)  # named localities within reach (reference data names)

    @property
    def band(self) -> str:
        if self.population is None and not self.infrastructure:
            return EXPOSURE_UNKNOWN
        pop = self.population or 0
        if pop >= POP_HIGH or self.infrastructure.get("critical", 0):
            return EXPOSURE_HIGH
        if pop >= POP_MODERATE or sum(self.infrastructure.values()):
            return EXPOSURE_MODERATE
        return EXPOSURE_LOW if pop else EXPOSURE_NONE


ExposureFn = Callable[[tuple[float, float], float], Exposure]


@dataclass
class Situation:
    key: str
    family: str
    incidents: list[Incident] = field(default_factory=list)
    exposure: Exposure = field(default_factory=Exposure)

    @property
    def jurisdictions(self) -> list[str]:
        return sorted({i.jurisdiction for i in self.incidents})

    @property
    def known_jurisdictions(self) -> set[str]:
        """Jurisdictions actually stated by the alerts; a missing location never counts as a spread."""
        return {i.jurisdiction for i in self.incidents if i.jurisdiction != UNKNOWN_JUR}

    @property
    def level(self) -> str:
        return max((i.level for i in self.incidents), key=_LEVEL_RANK.__getitem__, default=MONITOR)

    def tier_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for i in self.incidents:
            name = ("bom_" + bom_attention(i.lead)) if is_bom(i.lead) else i.tier
            out[name] = out.get(name, 0) + 1
        return out

    def span_km(self) -> float:
        pts = [p for p in (i.point for i in self.incidents) if p]
        return max((haversine_km(a, b) for a in pts for b in pts), default=0.0)

    def locations(self) -> list[str]:
        return sorted({str(i.lead.get("location") or "").strip() for i in self.incidents} - {""})

    def significance(self, trend: int = 0) -> tuple:
        """Sort key, highest first: level, potential exposure, trend (+1 escalating), extent. Not warning counts."""
        return (_LEVEL_RANK[self.level], _EXPOSURE_RANK[self.exposure.band], trend, len(self.jurisdictions), self.span_km())


def incidents(rows: list[dict]) -> list[Incident]:
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(incident_key(r), []).append(r)
    return [Incident(k, v) for k, v in sorted(grouped.items())]


def bom_catchment(row: dict) -> str | None:
    """Flood catchment named by a BOM flood warning (core.platform.bom_areas, BOM IDM00017 names)."""
    if not is_bom(row):
        return None
    from core.platform import bom_areas

    for product, name, _state in bom_areas.parse_areas(str(row.get("headline") or ""), row.get("jurisdiction")):
        if product == "flood_catchment":
            return name.lower()
    return None


def _bucket(inc: Incident) -> tuple[str, str, bool]:
    """(family, scope, linkable): incidents sharing a bucket may join one situation; linkable buckets are then split
    by single-linkage at the family's link distance, the others form one situation each."""
    fam = inc.family
    prof = HAZARD_PROFILES[fam]
    if fam == "cyclone" and cyclone_name(inc.lead):
        return (fam, f"TC {cyclone_name(inc.lead)}", False)
    if fam == "tsunami":
        return (fam, "AU", False)
    if fam == "flood":
        catchment = bom_catchment(inc.lead) or river_name(inc.lead)
        if catchment:
            return (fam, f"catchment:{catchment}", False)
    if prof.by_area or not inc.point:
        return (fam, inc.jurisdiction, False)
    return (fam, "AU" if prof.cross_border else inc.jurisdiction, True)


def situations(rows: list[dict], exposure_fn: ExposureFn | None = None) -> list[Situation]:
    """Group incidents per HAZARD_PROFILES, then attach potential exposure. Sorted by significance."""
    buckets: dict[tuple[str, str, bool], list[Incident]] = {}
    for inc in incidents(rows):
        buckets.setdefault(_bucket(inc), []).append(inc)
    clusters: list[tuple[str, list[Incident]]] = []
    for (fam, _scope, linkable), incs in sorted(buckets.items()):
        if not linkable:
            clusters.append((fam, incs))
            continue
        link = HAZARD_PROFILES[fam].link_km
        parent = list(range(len(incs)))

        def find(x: int, parent: list[int] = parent) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a in range(len(incs)):
            for b in range(a + 1, len(incs)):
                if haversine_km(incs[a].point, incs[b].point) <= link:  # type: ignore[arg-type]
                    parent[find(a)] = find(b)
        groups: dict[int, list[Incident]] = {}
        for idx, inc in enumerate(incs):
            groups.setdefault(find(idx), []).append(inc)
        clusters.extend((fam, g) for g in groups.values())
    out: list[Situation] = []
    for fam, g in clusters:
        sit = Situation(f"{fam}:{min(i.key for i in g)}", fam, g)
        if exposure_fn:
            sit.exposure = _merge_exposure([exposure_fn(i.point, i.reach_km) for i in g if i.point and i.reach_km])
        out.append(sit)
    return sorted(out, key=lambda s: (s.significance(), s.key), reverse=True)


def _merge_exposure(parts: list[Exposure]) -> Exposure:
    if not parts:
        return Exposure()
    pops = [p.population for p in parts if p.population is not None]
    infra: dict[str, int] = {}
    places: list[str] = []
    for p in parts:
        for k, v in p.infrastructure.items():
            infra[k] = max(infra.get(k, 0), v)  # overlapping reaches: avoid double counting
        places.extend(x for x in p.places if x not in places)
    return Exposure(max(pops) if pops else None, infra, places)


@dataclass
class Delivery:
    at: datetime
    kind: str  # "immediate" | "sitrep"
    rule: str  # I1..I4 / SITREP
    situation: str | None = None
    incident: str | None = None


class ImmediatePolicy:
    """Decides immediate messages as the active alert set changes; state keyed by stable ids (live loop or replay).

    step() is called once per collection cycle. ``sources_ok`` lists the sources collected successfully in that
    cycle (None = all); an incident missing because its source failed is held, never lifted.
    """

    def __init__(self, exposure_fn: ExposureFn | None = None) -> None:
        self.exposure_fn = exposure_fn
        self.tier: dict[str, int] = {}  # incident -> last seen tier rank (cleared when the incident ends)
        self.ew_sit: dict[str, str] = {}  # incident currently at EW -> situation id
        self.seen_bom_critical: set[str] = set()  # BoM products whose current critical episode was alerted
        self.sit_band: dict[str, int] = {}
        self.sit_jur: dict[str, set] = {}
        self.last_i3: dict[str, datetime] = {}
        self.inc_sit: dict[str, str] = {}
        self.inc_source: dict[str, str] = {}
        self.absent: dict[str, int] = {}  # incident -> consecutive confirmed-absent cycles

    def _end(self, key: str, now: datetime, out: list[Delivery]) -> None:
        """Incident confirmed ended: lift if it was an EW and forget it, so a re-issue alerts again."""
        if key in self.ew_sit:
            out.append(Delivery(now, "immediate", "I4", self.ew_sit.pop(key), key))
        for d in (self.tier, self.inc_sit, self.inc_source, self.absent):
            d.pop(key, None)
        self.seen_bom_critical.discard(key)

    def step(self, now: datetime, rows: list[dict], sources_ok: set[str] | None = None) -> list[Delivery]:
        out: list[Delivery] = []
        sits = situations(rows, self.exposure_fn)
        present: set[str] = set()
        for sit in sits:
            sit_id = next((self.inc_sit[i.key] for i in sorted(sit.incidents, key=lambda i: i.key) if i.key in self.inc_sit), sit.key)
            for inc in sit.incidents:
                present.add(inc.key)
                self.absent.pop(inc.key, None)
                self.inc_sit.setdefault(inc.key, sit_id)
                self.inc_source[inc.key] = str(inc.lead.get("source_key") or "")
                rank = TIER_RANK.get(inc.tier, 0)
                before = self.tier.get(inc.key)
                if inc.tier == "emergency_warning":
                    if before is None or before < TIER_RANK["emergency_warning"]:
                        out.append(Delivery(now, "immediate", "I1", sit_id, inc.key))
                    self.ew_sit[inc.key] = sit_id
                elif inc.key in self.ew_sit:  # explicit downgrade while still published
                    out.append(Delivery(now, "immediate", "I4", self.ew_sit.pop(inc.key), inc.key))
                self.tier[inc.key] = rank
                lead = inc.lead
                if bom_critical(lead):
                    if inc.key not in self.seen_bom_critical:
                        self.seen_bom_critical.add(inc.key)
                        out.append(Delivery(now, "immediate", "I2", sit_id, inc.key))
                elif is_bom(lead):
                    # Ended, or below the critical threshold (e.g. a Moderate warning): the episode closes, so a later
                    # genuine escalation back to Major alerts again. A Major warning that only reports easing stays
                    # critical, so the same episode is not alerted twice.
                    self.seen_bom_critical.discard(inc.key)
            band = _EXPOSURE_RANK[sit.exposure.band]
            jurs = sit.known_jurisdictions
            prev_band = self.sit_band.get(sit_id)
            prev_jurs = self.sit_jur.get(sit_id)
            serious = _LEVEL_RANK[sit.level] >= _LEVEL_RANK[SERIOUS]
            exposure_up = prev_band is not None and band == _EXPOSURE_RANK[EXPOSURE_HIGH] > prev_band
            spread = bool(prev_jurs) and bool(jurs - prev_jurs)  # needs a stated jurisdiction before and after
            cooled = now - self.last_i3.get(sit_id, datetime.min.replace(tzinfo=now.tzinfo)) >= I3_COOLDOWN
            if serious and (exposure_up or spread) and cooled and not any(d.situation == sit_id for d in out):
                out.append(Delivery(now, "immediate", "I3", sit_id))
                self.last_i3[sit_id] = now
            self.sit_band[sit_id] = band if prev_band is None or not serious else max(band, prev_band)
            self.sit_jur[sit_id] = jurs | (prev_jurs or set())
        for key in [k for k in self.tier if k not in present]:
            src = self.inc_source.get(key, "")
            if sources_ok is not None and src not in sources_ok:
                continue  # collection gap: hold state, no lift
            self.absent[key] = self.absent.get(key, 0) + 1
            if self.absent[key] >= ABSENCE_CONFIRM_CYCLES:
                self._end(key, now, out)
        return out


def immediate_messages(items: list[Delivery]) -> list[list[Delivery]]:
    """Email grouping for one cycle. Each critical item (I1 new/escalated EW, I2 BoM critical) is its own message,
    sent at detection; only non-critical immediates (I4 lift, I3 escalation) of the same cycle share one message.
    Nothing is ever held back to wait for other items."""
    critical = [[d] for d in items if d.rule in ("I1", "I2")]
    rest = sorted((d for d in items if d.rule not in ("I1", "I2")), key=lambda d: d.rule != "I4")
    return critical + ([rest] if rest else [])


def describe(sit: Situation, confirmed_impacts: list[str] | None = None) -> dict:
    """Structured situation entry; every field deterministic, each axis kept separate."""
    e = sit.exposure
    return {
        "situation": sit.key,
        "jurisdictions": sit.jurisdictions,
        "hazard": sit.family,
        "level": sit.level,
        "warning_levels": sit.tier_counts(),
        "extent": {"incidents": len(sit.incidents), "named_places": len(sit.locations()), "span_km": round(sit.span_km())},
        "potential_exposure": {
            "band": e.band,
            "population_within_reach": e.population,
            "infrastructure_within_reach": e.infrastructure,
            "note": "potential exposure within the hazard's reach of reported incident points; not reported disruption",
        },
        "confirmed_impact": confirmed_impacts or [],
    }


# Cowork reads the fixed header block of every alert email (core.platform.alert_email.fields_block; an interface,
# names and order fixed). The situation product keeps that block for every alert change, inline in the immediate
# message or in the report's machine-records section, and adds Situation / Incident / Change / Delivery after it.
COWORK_REQUIRED = ("Alert-ID", "Notice", "Tier", "Jurisdiction", "Headline", "Location", "Issued", "Official-Link",
                   "Source", "Sent-At")
COWORK_EXTRA = ("Situation", "Incident", "Change", "Delivery")


def cowork_notice(row: dict, change: str) -> str:
    """The Notice tag today's per-alert email would have carried, so Cowork's existing handling still applies."""
    if change == "lifted":
        return "LIFTED"
    if change in ("escalated", "updated"):
        return "UPDATE"
    if is_bom(row):
        return "BOM-HIGH" if bom_attention(row) == "high" else "BOM"
    return {"emergency_warning": "EW", "watch_and_act": "WA", "advice": "ADVICE"}.get(row.get("severity") or "", "ALERT")


def cowork_extra(situation: str, incident: str, change: str, delivery: str) -> dict:
    return {"Situation": situation, "Incident": incident, "Change": change, "Delivery": delivery}


def parse_header_blocks(text: str) -> list[dict]:
    """Inverse of the header block, as a reader would parse it: 'Key: value' lines, blocks separated by a blank line
    or a new 'Alert-ID:' line. Used to prove Cowork compatibility of rendered emails."""
    import html as _html

    blocks: list[dict] = []
    cur: dict = {}
    for raw in re.sub(r"<[^>]+>", "\n", text).splitlines():
        line = _html.unescape(raw).strip()
        m = re.match(r"^([A-Z][A-Za-z-]+): (.*)$", line)
        if not m:
            if cur and not line:
                continue
            continue
        key, val = m.groups()
        if key == "Alert-ID" and cur:
            blocks.append(cur)
            cur = {}
        cur[key] = val
    if cur:
        blocks.append(cur)
    return [b for b in blocks if "Alert-ID" in b]


@dataclass(frozen=True)
class RefPoint:
    lat: float
    lon: float
    kind: str  # "population" | infrastructure category (e.g. "hospital", "substation", "port", "site")
    value: int = 1  # population count for kind "population", else 1
    name: str = ""
    critical: bool = False


class ExposureIndex:
    """Potential exposure from static public reference points (locality population centroids, infrastructure
    points). A coarse lat/lon grid keeps lookups cheap; no I/O here (the caller loads the files)."""

    CELL = 0.5  # degrees

    def __init__(self, points: list[RefPoint]) -> None:
        self.grid: dict[tuple[int, int], list[RefPoint]] = {}
        for p in points:
            self.grid.setdefault(self._cell(p.lat, p.lon), []).append(p)

    def _cell(self, lat: float, lon: float) -> tuple[int, int]:
        return (math.floor(lat / self.CELL), math.floor(lon / self.CELL))

    def __call__(self, point: tuple[float, float], reach_km: float) -> Exposure:
        span = max(1, math.ceil(reach_km / 111.0 / self.CELL) + 1)
        ci, cj = self._cell(*point)
        pop, infra, places = 0, {}, []
        for di in range(-span, span + 1):
            for dj in range(-span, span + 1):
                for p in self.grid.get((ci + di, cj + dj), ()):
                    if haversine_km(point, (p.lat, p.lon)) > reach_km:
                        continue
                    if p.kind == "population":
                        pop += p.value
                        if p.name:
                            places.append((p.value, p.name))
                    else:
                        infra[p.kind] = infra.get(p.kind, 0) + 1
                        if p.critical:
                            infra["critical"] = infra.get("critical", 0) + 1
        return Exposure(pop, infra, [n for _, n in sorted(places, reverse=True)[:5]])
