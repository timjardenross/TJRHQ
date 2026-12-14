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
# Advice, research, product, legal-outcome, proposal and denial headlines are never listed here as incidents. This only narrows what
# this block adds: detection, alerts and the other sections are unchanged. A real incident worded this way is not added by the block.
_NOT_AN_INCIDENT_RX = re.compile(
    r"^how (?:[\w'-]+ ){0,4}(?:can|could|should|to) |\b(?:tips (?:to|for|on)|ways to|guidance (?:on|for))\b|"
    r"\b(?:report|survey|study|research) (?:finds|shows|reveals|says)\b|"
    r"\b(?:launch(?:es|ed)?|unveils?|introduces?) (?:[\w'-]+ ){0,5}(?:insurance|cover|product|tool|service)\b|"
    r"\b(?:class action|settlement|settles|sentenced|pleaded|jailed|compensation|fined|lawsuit)\b|"
    r"\b(?:propos(?:es|ed|al)|consults? on|consultation|draft (?:law|rules|code|bill))\b|"
    r"\b(?:den(?:y|ies|ied)|no evidence|rejects? claims?|says? no|payouts?|victims of)\b|\b(?:was|were) not (?:taken|accessed|stolen|breached|compromised)\b", re.IGNORECASE)


def enabled() -> bool:
    return os.getenv(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


# What a later report says about an incident already reported. A denial is shown beside the incident; it does not remove it.
_DENIES_RX = re.compile(r"\b(?:den(?:y|ies|ied)|disput(?:es|ed)|rejects? claims?|no evidence|says? no\b|not (?:breached|compromised|true))|"
                        r"\bno (?:[\w'-]+ ){0,4}(?:was|were|has been|have been) (?:taken|stolen|accessed|exposed|compromised)\b", re.IGNORECASE)
_RESTORED_RX = re.compile(r"\b(?:restored|resolved|back online|recovered|resum(?:es|ed))\b", re.IGNORECASE)
_NOT_YET_RX = re.compile(r"\b(?:not|yet to be|still not|partially|partly|some)\b", re.IGNORECASE)
_CONFIRMS_RX = re.compile(r"\bconfirm(?:s|ed)\b", re.IGNORECASE)
_WORDS_IN_COMMON = 3          # to tie a later report that grouped apart: that many shared distinctive words
_ORDINARY = frozenset(["after", "over", "with", "from", "that", "this", "says", "said", "have", "been", "were", "will", "into", "about", "amid", "cyber", "attack", "data", "breach", "incident"])
_ID_RX = re.compile(r"inc-[0-9a-f]{10}")
_SHORT_RX = re.compile(r"#([0-9a-f]{8})")


def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", title.casefold()) if w not in _ORDINARY}


def identify(views: list, printed: str = "") -> None:
    """One identity per incident: the earliest report names it, and an identity already printed against any of its reports is kept."""
    known: dict[str, str] = {}
    for line in printed.split("\n"):
        if found := _ID_RX.search(line):
            for short in _SHORT_RX.findall(line):
                known.setdefault(short, found.group(0))
    for v in views:
        if v.event_type != "cyber_incident":           # outages and hazards keep the identity and follow-up rules they already have
            continue
        first = min(v.reports, key=lambda r: (str(r.get("collected_at") or ""), str(r.get("report_id") or "")))
        kept = next((known[str(r)[:8]] for r in v.report_ids if str(r)[:8] in known), None)
        v.incident_id = kept or be._incident_id([str(first.get("report_id"))])


def later_state(view, events: list[dict]) -> tuple[str, dict | None]:
    """("disputed" | "restored" | "", the report that says so), from the newest later report tied to this incident."""
    own = {str(r) for r in view.report_ids}
    mine = sorted((e for e in events if str(e.get("id")) in own), key=lambda e: str(e.get("collected_at") or ""))
    if not mine:
        return "", None
    first, words = mine[0], _words(str(mine[0].get("title") or ""))
    later = [e for e in events if e is not first and str(e.get("collected_at") or "") > str(first.get("collected_at") or "")
             and (str(e.get("id")) in own or len(words & _words(str(e.get("title") or ""))) >= _WORDS_IN_COMMON)]
    for e in sorted(later, key=lambda e: str(e.get("collected_at") or ""), reverse=True):
        title = str(e.get("title") or "")
        if _DENIES_RX.search(title):
            return "disputed", e
        if _RESTORED_RX.search(title) and not _NOT_YET_RX.search(title):
            return "restored", e
        if _CONFIRMS_RX.search(title):
            break
    return "", None


def state_words(state: str, report: dict) -> str:
    who = f"{report.get('source') or 'a source'} #{str(report.get('id'))[:8]}"
    return f"disputed: {who} denies it" if state == "disputed" else f"reported restored: {who}"


def _closed(view) -> bool:
    latest = max(view.reports, key=lambda r: str(r.get("collected_at") or ""), default={})
    return bool(_CLOSED_RX.search(str(latest.get("title") or "")))


def _trackable(view, fresh: bool) -> bool:
    if view.priority not in _SHOWN or ea._out_of_scope(view) or view.impact_status == "retrospective" or _closed(view):
        return False
    if _NOT_AN_INCIDENT_RX.search(ed.core_title(view.headline)):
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
    identify(evidence.incidents)
    fresh_from, open_from = now - fr.brief_window(), now - timedelta(days=OPEN_DAYS)
    found = []
    for v in evidence.incidents:
        if not v.last_seen or v.last_seen < open_from or not _trackable(v, v.last_seen >= fresh_from):
            continue
        headline = ea._short_headline(v.headline, 120)
        if v.incident_id in already or headline in already or any(f"#{r['short_id']}" in already for r in be.evidence_refs(v)):
            continue
        state, report = later_state(v, events)
        if state == "restored":
            continue
        found.append((v, headline, state_words(state, report) if state else "", report))
    found.sort(key=lambda x: (ea._area(x[0]) in ("international", "other"), _SHOWN.index(x[0].priority), -x[0].last_seen.timestamp()))
    out = []
    for v, headline, disputed, report in found[:LIMIT]:
        when = "new reporting" if v.last_seen >= fresh_from else f"no new reporting since {v.last_seen.astimezone(MELBOURNE):%-d %b}"
        if disputed:
            when = disputed
        out.append(f"- {headline} ({_basis(v)}; {when}) {be._cite(v)}")
    if len(found) > LIMIT:
        out.append(f"- {len(found) - LIMIT} further open or unconfirmed incident(s) not shown.")
    return out
