"""Incidents an edition must not lose: single-source or not yet firm cyber and data incidents, and incidents still open from the last
seven days. Flag PDB_OPEN_INCIDENTS, default off. Deterministic, no model call. It adds one labelled block and changes no selection."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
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
    r"\b(?:incident (?:is |has been )?(?:closed|resolved|contained)|investigation (?:is |has been )?(?:closed|concluded))\b", re.IGNORECASE)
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


# Words that are part of many organisations' names, or of no name at all. A name needs at least one word outside this set.
_NOT_A_NAME = frozenset(
    ["a", "an", "and", "at", "bank", "board", "centre", "city", "clinic", "college", "company", "council", "court", "department", "energy", "foods", "group", "health", "holdings", "hospital", "institute", "insurance", "ministry", "network", "office", "police", "port", "power", "rail", "school", "services", "shire", "state", "system", "systems", "telecom", "trust", "university", "water", "authority", "agency", "government", "national", "federal", "australian", "australia", "victorian", "queensland", "sydney", "melbourne", "new", "the", "of", "for", "in", "on", "after", "how", "why", "when", "what", "who", "more", "major", "hackers", "hacker", "attackers", "ransomware", "cyber", "data", "breach", "attack", "customers", "patients", "staff", "students", "residents", "thousands", "millions", "update", "breaking", "exclusive"])
_HARM = frozenset(["ransomware", "cyber", "attack", "attacks", "breach", "breached", "data", "stolen", "hackers", "hacker", "online", "records", "hacked", "leaked"])
_NAME_RX = re.compile(r"\b[A-Z][A-Za-z0-9&]*(?:['’]s)?(?:\s+(?:of\s+|and\s+)?[A-Z][A-Za-z0-9&]*(?:['’]s)?)*")


@lru_cache(maxsize=50000)          # the matching below compares every report with every other: derive each title's text once
def _plain(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9&]+", re.sub(r"['’]s\b", "", text.casefold()))) + " "


@lru_cache(maxsize=50000)
def _capitalised_runs(title: str) -> tuple[tuple[str, ...], ...]:
    runs = []
    for found in _NAME_RX.findall(ed.core_title(title)):
        words = _plain(found).split()
        while words and words[0] in ("the", "a", "an"):
            words = words[1:]
        runs.append(tuple(words))
    return tuple(runs)


@lru_cache(maxsize=50000)
def _lower_words(title: str) -> frozenset[str]:
    return frozenset(re.findall(r"(?<![A-Za-z])[a-z][a-z]+", title))


def names(title: str, ordinary: set[str]) -> set[str]:
    """Organisation names as written in a headline: a run of capitalised words holding at least one word that is neither a
    name part shared by many organisations nor a word the loaded headlines also write in lower case."""
    return {" ".join(words) for words in _capitalised_runs(title)
            if any(len(w) > 2 and w not in _NOT_A_NAME and w not in ordinary for w in words)}


# Words that say a report is about an intrusion or exposure, and words too common to identify what was affected.
_SAME_KIND_RX = re.compile(r"\b(?:cyber\w*|hack\w*|breach\w*|ransom\w*|extortion\w*|malware|intrusion|stolen|leak\w*|exposed|compromised)\b",
                           re.IGNORECASE)
_NOT_A_THING = frozenset(["confirms", "confirmed", "reports", "reported", "reveals", "revealed", "warns", "claims", "claim", "still", "again", "another", "second", "latest", "investigation", "investigating", "could", "more", "than", "following", "officials", "chief", "insists"])


def _things(title: str) -> set[str]:
    return _words(title) - _HARM - _NOT_A_NAME - _NOT_A_THING


_SUFFIXES = frozenset(["group", "holdings", "holding", "ltd", "limited", "inc", "plc", "pty", "corporation", "corp", "co", "company"])


def _short(name: str) -> str:
    """A name without trailing corporate words, so that "X" and "X Group" are one organisation and "X Clinic" stays another."""
    words = name.split()
    while len(words) > 1 and words[-1] in _SUFFIXES:
        words = words[:-1]
    return " ".join(words)


ALIASES_ENV = "PDB_ORG_ALIASES"


def _aliases() -> dict[str, str]:
    """Names a person has verified as one organisation: a JSON list of lists, the first entry of each the canonical name.
    Whole names only, never parts. Unreadable or absent: no aliases."""
    try:
        groups = json.loads(Path(os.environ[ALIASES_ENV]).read_text(encoding="utf-8"))
        return {_short(_plain(n).strip()): _short(_plain(g[0]).strip()) for g in groups for n in g}
    except (KeyError, OSError, ValueError, TypeError, IndexError):
        return {}


def _leading_name(title: str, ordinary: set[str]) -> str:
    text = _plain(ed.core_title(title))
    return min(names(title, ordinary), key=lambda n: text.find(f" {n} "), default="")


def linked(view, events: list[dict]) -> tuple[dict | None, list[dict], list[dict]]:
    """(the incident's first report, later reports established as following it, later reports that may concern it), oldest first.

    Established: the detector grouped it, or it leads with the same organisation AND shows it is the same incident (the same kind
    of event, or the same affected thing). A shared organisation alone, or a shared subject between reports that name nobody, is
    not enough: such a report is shown as possibly related and changes nothing. Reports leading with another organisation are
    never attached. What a report says does not matter here, so nothing unrecognised is hidden."""
    own = {str(r) for r in view.report_ids}
    mine = sorted((e for e in events if str(e.get("id")) in own), key=lambda e: str(e.get("collected_at") or ""))
    if not mine:
        return None, [], []
    first = mine[0]
    ordinary = set().union(*(_lower_words(str(e.get("title") or "")) for e in events))
    wanted = names(str(first.get("title") or ""), ordinary)          # from the first report only: a grouped report adds no name
    known = _aliases()
    cores = {known.get(_short(n), _short(n)) for n in wanted}
    name_words = {w for n in wanted for w in n.split()}
    things = _things(str(first.get("title") or "")) - name_words
    later, maybe = [], []
    for e in events:
        if e is first or str(e.get("collected_at") or "") <= str(first.get("collected_at") or ""):
            continue
        title = str(e.get("title") or "")
        lead = _short(_leading_name(title, ordinary))
        lead = known.get(lead, lead)
        if str(e.get("id")) in own:
            if not (cores and lead and lead not in cores):   # grouped, but leading with another organisation: not this incident
                later.append(e)
            continue
        text = _plain(title)
        if not lead:                                            # a verified alias that the name rule would not pick up, e.g. initials
            lead = next((canon for alias, canon in known.items() if canon in cores and text.startswith(f" {alias} ")), "")
        same_name = lead in cores if lead else any(f" {c} " in text for c in cores)
        mentioned = any(f" {c} " in text for c in cores)
        shared = things & (_things(title) - name_words)
        if same_name and _SAME_KIND_RX.search(title):
            later.append(e)
        elif same_name or mentioned or (not wanted and not names(title, ordinary) and len(shared) >= 2):
            maybe.append(e)
    order = lambda e: str(e.get("collected_at") or "")
    return first, sorted(later, key=order), sorted(maybe, key=order)


def later_state(later: list[dict]) -> str:
    """"disputed", "restored" or "" from the newest later report that says so."""
    for e in reversed(later):
        title = str(e.get("title") or "")
        if _DENIES_RX.search(title):
            return "disputed"
        if _RESTORED_RX.search(title) and not _NOT_YET_RX.search(title):
            return "restored"
        if _CONFIRMS_RX.search(title):
            break
    return ""


def _collected(row: dict) -> datetime:
    at = datetime.fromisoformat(str(row.get("collected_at")).replace("Z", "+00:00"))
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _quoted(e: dict) -> str:
    return f"{ea._short_headline(str(e.get('title') or ''), 100)} ({e.get('source') or 'a source'} #{str(e.get('id'))[:8]})"


def latest_words(later: list[dict], maybe: list[dict] = ()) -> str:
    """The newest reports in their own words: the latest established follow-up, and any newer one whose link is not established."""
    parts = []
    if later:
        label = {"disputed": "disputed; ", "restored": "restoration reported; ", "": ""}[later_state(later)]
        parts.append(f"{label}latest report {_collected(later[-1]).astimezone(MELBOURNE):%-d %b}: {_quoted(later[-1])}")
    newer = [e for e in maybe if not later or str(e.get("collected_at") or "") > str(later[-1].get("collected_at") or "")]
    if newer:
        parts.append(f"may also concern it, link not established, {_collected(newer[-1]).astimezone(MELBOURNE):%-d %b}: {_quoted(newer[-1])}")
    return "; ".join(parts)


def _closed(view) -> bool:
    latest = max(view.reports, key=lambda r: str(r.get("collected_at") or ""), default={})
    title = str(latest.get("title") or "")
    return bool(_CLOSED_RX.search(title)) and not _DENIES_RX.search(title)      # a denial never closes an incident


def _trackable(view, fresh: bool) -> bool:
    if view.priority not in _SHOWN or ea._out_of_scope(view) or view.impact_status == "retrospective" or _closed(view):
        return False
    first = min(view.reports, key=lambda r: str(r.get("collected_at") or ""), default={})
    if _NOT_AN_INCIDENT_RX.search(ed.core_title(str(first.get("title") or view.headline))):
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


def _only(view, kept: list[dict], events: list[dict], now: datetime):
    """The incident rebuilt from the reports that belong to it, so an excluded report is not counted, cited or dated. It keeps
    its identity. Unchanged when nothing was excluded."""
    own = {str(r) for r in view.report_ids}
    ids = {str(e.get("id")) for e in kept} & own
    if ids == own & {str(e.get("id")) for e in events}:
        return view
    rebuilt = be.build_evidence([e for e in events if str(e.get("id")) in ids], now=now, window_hours=WINDOW_HOURS).incidents
    first = str(kept[0].get("id"))
    found = next(v for v in rebuilt if first in {str(r) for r in v.report_ids})
    found.incident_id = view.incident_id
    return found


def lines(events: list[dict], *, now: datetime, already: str = "") -> list[str]:
    """One line per qualifying incident that the edition text ``already`` does not show."""
    evidence = be.build_evidence(events, now=now, window_hours=WINDOW_HOURS)
    identify(evidence.incidents)
    fresh_from, open_from = now - fr.brief_window(), now - timedelta(days=OPEN_DAYS)
    found, taken = [], set()                                    # taken: reports already told as part of an earlier incident
    views = sorted((v for v in evidence.incidents if v.last_seen), key=lambda v: str(min(r.get("collected_at") or "" for r in v.reports)))
    for v in views:
        first, later, maybe = linked(v, events)
        if first is None or str(first.get("id")) in taken:
            continue
        v = _only(v, [first, *later], events, now)
        seen_at = max(_collected(e) for e in [first, *later])
        fresh = seen_at >= fresh_from
        if seen_at < open_from:
            continue
        base = v
        if not _trackable(v, fresh):                            # judged as first reported: a later report cannot make it vanish
            alone = be.build_evidence([first], now=_collected(first) + timedelta(hours=1)).incidents
            if not alone or not _trackable(alone[0], fresh):
                continue
            base = alone[0]
        taken.add(str(first.get("id")))
        taken |= {str(e.get("id")) for e in later}      # only what is told here: an excluded report can still stand on its own
        headline = ea._short_headline(str(first.get("title") or v.headline), 120)
        if v.incident_id in already or headline in already or any(f"#{r['short_id']}" in already for r in be.evidence_refs(v)):
            continue
        found.append((v, base, headline, ("closure reported; " if _closed(v) else "") + latest_words(later, maybe), seen_at))
    found.sort(key=lambda x: (ea._area(x[1]) in ("international", "other"), _SHOWN.index(x[1].priority), -x[4].timestamp()))
    out = []
    for v, base, headline, latest, seen_at in found[:LIMIT]:
        when = latest or ("new reporting" if seen_at >= fresh_from else f"no new reporting since {seen_at.astimezone(MELBOURNE):%-d %b}")
        out.append(f"- {headline} ({_basis(base)}; {when}) {be._cite(v)}")
    if len(found) > LIMIT:
        out.append(f"- {len(found) - LIMIT} further open or unconfirmed incident(s) not shown.")
    return out
