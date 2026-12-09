"""Related history from the editions already delivered (flag BRIEF_RELATED_HISTORY_V1, default off).

The question it answers for each development in today's edition: has the Principal already been told about this development in the
last ``LOOKBACK_DAYS`` days, and if so, does today's reporting add anything? Deterministic, no model call, no new store: the only
history read is the stored edition text (``captains_daily_briefs``) the reader has already received.

Decisions, so history adds analytical value and never resurfaces material for its own sake:
  * a development is matched to an earlier item only on the edition's own same-development rule (``story_consolidation``): most
    distinctive subject words in common, never one shared organisation or sector;
  * today's report is related to the most recent earlier item: new evidence, escalation or contradiction DEVELOPS the earlier item
    and is shown with one line of history; a repeat or a further report of the same thing is CONTINUING and is folded into a count;
  * history never adds an item to the edition. It only annotates an item already selected, or folds one that adds nothing;
  * at most ``MOST_REFS`` earlier references are cited, newest first, so each history line is evidence-linked and bounded.

Pure: callers pass the stored rows in; nothing here reads or writes a store.
"""
from __future__ import annotations

import html
import os
import re
from dataclasses import dataclass
from datetime import date, timedelta

from intelligence.brief import story_consolidation as sc

FLAG = "BRIEF_RELATED_HISTORY_V1"
LOOKBACK_DAYS = 14
MOST_REFS = 3
MIN_WORDS = 3
DEVELOPS = (sc.NEW_EVIDENCE, sc.ESCALATION, sc.CONTRADICTION)
CONTINUING = (sc.DUPLICATE, sc.CORROBORATION)
CRITERION = "develops an earlier-reported development"

_REF = re.compile(r"\[([0-9a-f]{8})\]|#([0-9a-f]{8})\b|\[(inc-[0-9a-f]{10})[;\]]")
_TAG = re.compile(r"<[^>]+>")
_BRACKET = re.compile(r"\[[^\]]*\]")
_PAREN = re.compile(r"\([^)]*\)")
_LEAD = re.compile(r"^\s*(?:[-•*]\s*)+")
_WORDING = {sc.NEW_EVIDENCE: "today's reporting adds facts not in the earlier reporting",
            sc.ESCALATION: "today's reporting describes a wider or more serious development",
            sc.CONTRADICTION: "today's reporting disputes or corrects the earlier account; not reconciled"}


def enabled(env: dict | None = None) -> bool:
    return (env if env is not None else os.environ).get(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Published:
    ref: str            # short event reference or incident id as printed
    day: date           # edition date
    kind: str           # morning | eod
    text: str           # the printed item line, markup, references and source parentheses removed (held in memory only)

    @property
    def words(self) -> set[str]:
        return sc.words(self.text)


@dataclass(frozen=True)
class Link:
    relation: str
    first_day: date
    last_day: date
    editions: int       # distinct earlier editions that carried the development
    refs: tuple[str, ...]

    @property
    def develops(self) -> bool:
        return self.relation in DEVELOPS

    @property
    def continuing(self) -> bool:
        return self.relation in CONTINUING


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _item_text(line: str) -> str:
    text = _TAG.sub("", html.unescape(line))
    text = _PAREN.sub(" ", _BRACKET.sub(" ", text))
    return " ".join(_LEAD.sub("", text).split())


def published(rows: list[dict], today: date, lookback: int = LOOKBACK_DAYS) -> list[Published]:
    """Items the stored editions printed with a reference, from editions dated within ``lookback`` days before ``today`` (or earlier
    today). ``rows``: ``captains_daily_briefs`` records (brief_date, brief_type, brief_text). Lines too short to identify a
    development are skipped: they could only match on one or two words."""
    out: dict[tuple[str, date, str], Published] = {}
    start = today - timedelta(days=lookback)
    for row in rows or []:
        day = _day(row.get("brief_date"))
        if day is None or not (start <= day <= today):
            continue
        kind = str(row.get("brief_type") or "")
        for line in str(row.get("brief_text") or "").splitlines():
            refs = [next(g for g in m.groups() if g) for m in _REF.finditer(line)]
            if not refs:
                continue
            text = _item_text(line)
            if len(sc.words(text)) < MIN_WORDS:
                continue
            for ref in refs:
                out.setdefault((ref, day, kind), Published(ref, day, kind, text))
    return sorted(out.values(), key=lambda p: (p.day, p.kind, p.ref))


def link(ref: str, title: str, summary: str, source: str, history: list[Published], today: date) -> Link | None:
    """How today's development relates to the latest earlier edition item about the same development, or None when no earlier
    edition carried it. Items printed earlier today count as earlier (the evening revisits the morning)."""
    short = ref[:8]
    now_words = sc.words(title)
    matches = [p for p in history if p.ref == short or p.ref == ref or sc.same_development(now_words, p.words)]
    if not matches:
        return None
    latest = max(matches, key=lambda p: (p.day, p.kind == "eod"))
    if any(p.ref in (short, ref) for p in matches):
        relation = sc.DUPLICATE
    else:
        earlier = sc.Report(id=latest.ref, title=latest.text, collected_at=latest.day.isoformat(), source="earlier edition")
        later = sc.Report(id=ref, title=title, summary=summary, source=source or "today", collected_at=today.isoformat())
        relation = sc.within(earlier, later)
    refs = tuple(dict.fromkeys(p.ref for p in sorted(matches, key=lambda p: p.day, reverse=True)))[:MOST_REFS]
    return Link(relation, min(p.day for p in matches), latest.day, len({(p.day, p.kind) for p in matches}), refs)


_STRENGTH = {sc.CONTRADICTION: 4, sc.ESCALATION: 3, sc.NEW_EVIDENCE: 2, sc.CORROBORATION: 1, sc.DUPLICATE: 0}


def link_story(ref: str, reports, source: str, history: list[Published], today: date) -> Link | None:
    """``link`` for an item that joins several reports of one development: the report that most changes the earlier picture decides
    (a contradiction, then an escalation, then new evidence). ``reports``: (title, summary) pairs."""
    found = [lk for title, summary in reports if (lk := link(ref, title, summary, source, history, today))]
    return max(found, key=lambda lk: (_STRENGTH.get(lk.relation, 0), lk.editions), default=None)


def _when(day: date, today: date) -> str:
    if day == today:
        return "this morning"
    if day == today - timedelta(days=1):
        return "yesterday"
    return f"{day.day} {day:%b}"


def history_line(lk: Link, today: date) -> str:
    """One reader line for a development that DEVELOPS an earlier item. Empty for any other relation."""
    if not lk.develops:
        return ""
    since = _when(lk.first_day, today)
    span = f"first reported here {since}" + (f", in {lk.editions} editions since" if lk.editions > 1 else "")
    return f"    Earlier: {span}; {_WORDING[lk.relation]} [{', '.join(lk.refs)}]."


__all__ = ["CRITERION", "DEVELOPS", "FLAG", "LOOKBACK_DAYS", "Link", "Published", "enabled", "history_line", "link", "link_story",
           "published"]
