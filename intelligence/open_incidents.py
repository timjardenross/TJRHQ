"""Incidents an edition must not lose: single-source or not yet firm cyber and data incidents, and incidents still open from the last
seven days. Flag PDB_OPEN_INCIDENTS, default off. Deterministic, no model call. It adds one labelled block and changes no selection."""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from intelligence import brief_evidence as be
from intelligence import eod_assessment as ea
from intelligence import event_detection as ed
from intelligence import freshness as fr

FLAG = "PDB_OPEN_INCIDENTS"
HEADING = "STILL OPEN AND UNCONFIRMED INCIDENTS"
MELBOURNE = ZoneInfo("Australia/Melbourne")
OPEN_DAYS = 7
WINDOW_HOURS = (OPEN_DAYS + 1) * 24
LIMIT = 8
_SHOWN = ("ESCALATE", "VERIFY", "WATCH")           # REFERENCE is where non-events and unrelated reports sit
_CLOSED_RX = re.compile(
    r"\b(?:incident (?:is |has been )?(?:closed|resolved|contained)|investigation (?:is |has been )?(?:closed|concluded)|false alarm|ruled out|"
    r"no (?:customer |personal )?(?:data|records|information) (?:was|were|has been|have been) (?:taken|accessed|compromised|stolen))\b", re.IGNORECASE)


def enabled() -> bool:
    return os.getenv(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def _closed(view) -> bool:
    latest = max(view.reports, key=lambda r: str(r.get("collected_at") or ""), default={})
    return bool(_CLOSED_RX.search(str(latest.get("title") or "")))


def _trackable(view, fresh: bool) -> bool:
    if view.priority not in _SHOWN or ea._out_of_scope(view) or view.impact_status == "retrospective" or _closed(view):
        return False
    if view.event_type == "cyber_incident":
        return view.impact_status in ("stated", "unconfirmed")
    return view.event_type == "vulnerability" and fresh and ed.we.exploited(view.headline)     # exploitation is news, not a seven-day item


def _basis(view) -> str:
    if view.evidence_status == "officially_confirmed":
        return "officially confirmed"
    if view.independent_publishers >= 2:
        return f"{view.independent_publishers} publishers, not officially confirmed"
    return "single source, unverified"


def lines(events: list[dict], *, now: datetime, already: str = "") -> list[str]:
    """One line per qualifying incident that the edition text ``already`` does not show."""
    evidence = be.build_evidence(events, now=now, window_hours=WINDOW_HOURS)
    fresh_from, open_from = now - fr.brief_window(), now - timedelta(days=OPEN_DAYS)
    found = []
    for v in evidence.incidents:
        if not v.last_seen or v.last_seen < open_from or not _trackable(v, v.last_seen >= fresh_from):
            continue
        headline = ea._short_headline(v.headline, 120)
        if v.incident_id in already or headline in already:
            continue
        found.append((v, headline))
    found.sort(key=lambda x: (ea._area(x[0]) in ("international", "other"), _SHOWN.index(x[0].priority), -x[0].last_seen.timestamp()))
    out = []
    for v, headline in found[:LIMIT]:
        when = "new reporting" if v.last_seen >= fresh_from else f"no new reporting since {v.last_seen.astimezone(MELBOURNE):%-d %b}"
        out.append(f"- {headline} ({_basis(v)}; {when}) {be._cite(v)}")
    if len(found) > LIMIT:
        out.append(f"- {len(found) - LIMIT} further open or unconfirmed incident(s) not shown.")
    return out
