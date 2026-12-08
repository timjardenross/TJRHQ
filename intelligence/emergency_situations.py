"""Emergency situations: alerts -> incidents -> regional situations -> deliveries.

Design: docs/emergency-alerts/SITUATION-PRODUCT-REDESIGN.md (Captain direction, 9 Dec 2026).

Pure, deterministic functions over rows of the `alerts` table. No AI, no I/O, no network. Nothing here is wired
into the live alert path; tools/emergency_alerts/situation_replay.py replays recent alerts through it so the
existing per-alert emails can be compared with what the redesigned product would have sent.

Model
  alert      one `alerts` row (one per source_key + event_key; updates overwrite it).
  incident   one real-world event: the alert's own chain (source_key + event_key), with BOM products listed by
             several state feeds merged on product id.
  situation  related incidents in one place and hazard family: same jurisdiction and family, and (for incidents
             with a location) within LINK_KM of another incident in the situation. BOM warnings carry no point, so
             a jurisdiction's BOM warnings of one family form one weather situation.

Severity is kept on its own axes and never blended:
  warning level   the agency's tier (Emergency Warning / Watch and Act / Advice), or BOM attention (high/standard).
  extent          jurisdictions, incident count, distinct locations, spatial span.
  exposure        POTENTIAL only (named places, registered sites inside a radius). Never presented as disruption.
  impact          CONFIRMED only when an operator or agency reports it (passed in by the caller); otherwise
                  "none confirmed".

Delivery
  IMMEDIATE  (deterministic, never waits for AI)
    I1  an incident is new at Emergency Warning, or escalates to Emergency Warning.
    I2  a BOM critical product is newly listed: tropical cyclone warning, tsunami threat, major flood warning.
    I3  a situation escalates materially: its level rises to critical, or it newly holds >= WA_GROWTH concurrent
        Watch and Act incidents. At most one I3 per situation per I3_COOLDOWN.
  SITREP     everything else (new Watch and Act / Advice, BOM high and standard, updates, downgrades, lifts,
             feed health) is consolidated into scheduled situation reports.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

LINK_KM = 40.0
WA_GROWTH = 3
I3_COOLDOWN = timedelta(hours=3)

CRITICAL, SERIOUS, MONITOR = "critical", "serious", "monitor"
_LEVEL_RANK = {MONITOR: 0, SERIOUS: 1, CRITICAL: 2}

TIER_RANK = {"unknown": 0, "advice": 1, "watch_and_act": 2, "emergency_warning": 3}

_FAMILY = {
    "bushfire": "fire", "structure_fire": "fire", "hazard_reduction": "fire",
    "flood": "flood", "storm": "storm", "severe_weather": "storm", "thunderstorm_asthma": "storm",
    "cyclone": "cyclone", "heatwave": "heat", "tsunami": "tsunami",
}
_BOM_FAMILY = (
    ("TROPICAL CYCLONE", "cyclone"), ("TSUNAMI", "tsunami"), ("FLOOD", "flood"), ("FIRE WEATHER", "fire_weather"),
    ("THUNDERSTORM", "storm"), ("SEVERE WEATHER", "storm"), ("HEATWAVE", "heat"), ("GALE", "wind"),
    ("STORM FORCE", "wind"), ("HURRICANE FORCE", "wind"), ("WIND", "wind"), ("SURF", "coastal"), ("SHEEP", "weather"),
    ("FROST", "weather"), ("ROAD WEATHER", "weather"), ("MARINE", "wind"),
)
_BOM_PRODUCT_ID = re.compile(r"\bID[A-Z]\d{5}\b")


def is_bom(row: dict) -> bool:
    return str(row.get("source_key") or "").startswith("bom_")


def family(row: dict) -> str:
    """Hazard family. BOM rows are classed from the product name; agency rows from alert_type."""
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


def bom_critical(row: dict) -> bool:
    """BOM products that justify an immediate message on their own (I2)."""
    if not is_bom(row):
        return False
    text = str(row.get("headline") or "").upper()
    if "TROPICAL CYCLONE WARNING" in text:
        return True
    if "TSUNAMI" in text and "NO THREAT" not in text and "WATCH" not in text:
        return True
    return "MAJOR FLOOD" in text


def warning_level(row: dict) -> str:
    """critical / serious / monitor for one alert."""
    if is_bom(row):
        if bom_critical(row):
            return CRITICAL
        return SERIOUS if bom_attention(row) == "high" else MONITOR
    sev = row.get("severity") or "unknown"
    if sev == "emergency_warning":
        return CRITICAL
    if sev == "watch_and_act":
        return SERIOUS
    return MONITOR


def incident_key(row: dict) -> str:
    """One real-world event. BOM products are listed by several state feeds: merge on product id."""
    if is_bom(row):
        text = f"{row.get('description') or ''} {row.get('raw_text') or ''}"
        m = _BOM_PRODUCT_ID.search(text)
        if m:
            return f"bom:{m.group(0)}"
    return f"{row.get('source_key')}:{row.get('event_key') or row.get('id')}"


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _point(row: dict) -> tuple[float, float] | None:
    try:
        lat, lon = float(row["latitude"]), float(row["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    if lat == 0 and lon == 0:
        return None
    return (lat, lon)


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
        return str(self.lead.get("jurisdiction") or "?").upper()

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


@dataclass
class Situation:
    key: str
    jurisdiction: str
    family: str
    incidents: list[Incident] = field(default_factory=list)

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

    @property
    def wa_or_higher(self) -> int:
        return sum(1 for i in self.incidents if i.level in (SERIOUS, CRITICAL))


def incidents(rows: list[dict]) -> list[Incident]:
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(incident_key(r), []).append(r)
    return [Incident(k, v) for k, v in sorted(grouped.items())]


def situations(rows: list[dict]) -> list[Situation]:
    """Group incidents into regional situations (single-linkage within LINK_KM, per jurisdiction and family)."""
    out: list[Situation] = []
    buckets: dict[tuple[str, str], list[Incident]] = {}
    for inc in incidents(rows):
        buckets.setdefault((inc.jurisdiction, inc.family), []).append(inc)
    for (jur, fam), incs in sorted(buckets.items()):
        located = [i for i in incs if i.point]
        unlocated = [i for i in incs if not i.point]
        parent = list(range(len(located)))

        def find(x: int, parent: list[int] = parent) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a in range(len(located)):
            for b in range(a + 1, len(located)):
                if haversine_km(located[a].point, located[b].point) <= LINK_KM:  # type: ignore[arg-type]
                    parent[find(a)] = find(b)
        groups: dict[int, list[Incident]] = {}
        for idx, inc in enumerate(located):
            groups.setdefault(find(idx), []).append(inc)
        clusters = sorted(groups.values(), key=lambda g: min(i.key for i in g))
        if unlocated:
            clusters.append(unlocated)
        for g in clusters:
            anchor = min(i.key for i in g)
            out.append(Situation(f"{jur}:{fam}:{anchor}", jur, fam, g))
    return sorted(out, key=lambda s: (-_LEVEL_RANK[s.level], -len(s.incidents), s.key))


@dataclass
class Delivery:
    at: datetime
    kind: str  # "immediate" | "sitrep"
    rule: str  # I1 / I2 / I3 / SITREP
    situation: str | None = None
    incident: str | None = None


class ImmediatePolicy:
    """Decides immediate messages as the active alert set changes. State is keyed by stable ids, so the same policy
    can run on the live 15-minute loop or in replay."""

    def __init__(self) -> None:
        self.seen_tier: dict[str, int] = {}
        self.seen_bom_critical: set[str] = set()
        self.sit_level: dict[str, int] = {}
        self.sit_wa: dict[str, int] = {}
        self.last_i3: dict[str, datetime] = {}

    def step(self, now: datetime, rows: list[dict]) -> list[Delivery]:
        out: list[Delivery] = []
        sits = situations(rows)
        for sit in sits:
            sit_id = _stable_situation_id(sit, self.sit_level)
            for inc in sit.incidents:
                rank = TIER_RANK.get(inc.tier, 0)
                before = self.seen_tier.get(inc.key)
                if inc.tier == "emergency_warning" and (before is None or before < TIER_RANK["emergency_warning"]):
                    out.append(Delivery(now, "immediate", "I1", sit_id, inc.key))
                self.seen_tier[inc.key] = max(rank, before or 0)
                if bom_critical(inc.lead) and inc.key not in self.seen_bom_critical:
                    self.seen_bom_critical.add(inc.key)
                    out.append(Delivery(now, "immediate", "I2", sit_id, inc.key))
            level = _LEVEL_RANK[sit.level]
            wa = sit.wa_or_higher
            prev_level = self.sit_level.get(sit_id, -1)
            prev_wa = self.sit_wa.get(sit_id, 0)
            escalated = (level == _LEVEL_RANK[CRITICAL] and prev_level < level) or (wa >= WA_GROWTH > prev_wa)
            already = any(d.situation == sit_id for d in out)
            cooled = now - self.last_i3.get(sit_id, datetime.min.replace(tzinfo=now.tzinfo)) >= I3_COOLDOWN
            if escalated and not already and cooled:
                out.append(Delivery(now, "immediate", "I3", sit_id))
                self.last_i3[sit_id] = now
            self.sit_level[sit_id] = max(level, prev_level)
            self.sit_wa[sit_id] = max(wa, prev_wa)
        return out


def _stable_situation_id(sit: Situation, known: dict[str, int]) -> str:
    """Situations re-cluster as incidents come and go; keep the id of a known situation that shares an anchor."""
    if sit.key in known:
        return sit.key
    prefix = f"{sit.jurisdiction}:{sit.family}:"
    for inc in sorted(sit.incidents, key=lambda i: i.key):
        cand = prefix + inc.key
        if cand in known:
            return cand
    return sit.key


def describe(sit: Situation, confirmed_impacts: list[str] | None = None, sites_exposed: int | None = None) -> dict:
    """Structured sitrep entry: every field deterministic, each axis kept separate."""
    return {
        "situation": sit.key,
        "jurisdiction": sit.jurisdiction,
        "hazard": sit.family,
        "level": sit.level,
        "warning_levels": sit.tier_counts(),
        "extent": {
            "incidents": len(sit.incidents),
            "locations": len(sit.locations()),
            "span_km": round(sit.span_km()),
        },
        "potential_exposure": {
            "named_places": len(sit.locations()),
            "registered_sites_in_radius": sites_exposed,
            "population": None,
            "note": "potential exposure, not reported disruption",
        },
        "confirmed_impact": confirmed_impacts or [],
    }
