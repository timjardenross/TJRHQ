"""Delivery-side selection of what the brief would otherwise never show (Priority 3, Increment 1 items 4 and 5). Pure: no I/O.

Two optional sections, each capped at two items, each behind its own flag (default OFF):

  PDB_P3_WATCH_ITEMS  high-consequence reports resting on ONE source, labelled "reported, not verified". They are listed apart and
                      never change an incident's evidence status, priority or publisher count, so they are never counted as corroborated.
  PDB_P3_VALUE_ITEMS  developments worth knowing without any immediate consequence, drawn from the existing "worth knowing" builder
                      (``brief_evidence.worth_knowing``). The line makes no consequence claim.

Integrator's call (one place, for the morning and evening brief, after ``brief_compact.compose``)::

    text = discovery_selection.add_to_brief(text, lambda: be.load_events(_sb_request, hours=24), previous=_last_stored_brief_text())

With both flags off ``text`` is returned unchanged and the loader is never called.

One item appears once: a report already in the delivered text (including one chosen on stated consequence, PDB_P3_CONSEQUENCE_SELECTION)
is not repeated. The consequence selection (at most 2) and these two sections share one cap of ``COMBINED_LIMIT`` additions per brief.
Excluded publishers (``collection_permissions``) are dropped before anything is built.

Neither heading contains "WORTH KNOWING" and no line carries an incident id: the evening assessment splits the stored morning text on
those words and reads ids from it.
"""
from __future__ import annotations

import html
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from intelligence import brief_compact, p3_delivery
from intelligence import brief_evidence as be
from intelligence import collection_permissions as permissions
from intelligence import event_detection as ed
from intelligence import weekly_evidence as we
from intelligence.ranking.ranker import is_research_source

log = logging.getLogger("discovery_selection")

WATCH_FLAG = "PDB_P3_WATCH_ITEMS"
VALUE_FLAG = "PDB_P3_VALUE_ITEMS"
LIMIT = 2                      # per section per brief; a cap, never a quota
WINDOW_HOURS = 24
WATCH_HEADING = "WATCH: REPORTED, NOT VERIFIED"
VALUE_HEADING = "WORTH NOTING (no consequence claimed)"
COMBINED_LIMIT = 4             # consequence-selected + watch + value additions in one brief
_SELECTED_HEADINGS = ("ALSO REPORTED, WITH A STATED CONSEQUENCE", "SELECTED ON STATED CONSEQUENCE")
_HEADLINE_MAX = 160

# an event the headline itself states. Required of every watch item: classifier materiality alone also picks up court, licensing and
# travel stories (seen in replay)
_SEVERE_RX = re.compile(r"\b(?:major (?:incident|outage|failure)|cyber[ -]?attack|ransomware|data breach|hack(?:ed|ers)|outage|blackout|"
                        r"disrupt(?:s|ed|ion)|(?:systems?|network) fail(?:s|ed|ure)|exposes? .{0,30}\bdata)\b", re.IGNORECASE)
_NOT_A_CURRENT_EVENT = ("warning", "forecast", "retrospective", "potential")
# the headline reports something that might happen, or the aftermath of something past
_NOT_NOW_RX = re.compile(r"\b(?:could|may|might|would|to be|resigns?|inquiry|inquest|sues?|lawsuit|fined|sentenced)\b", re.IGNORECASE)
# a provider status entry is operational record-keeping, covered by the incident sections; it is not an idea to keep
_STATUS_ENTRY_RX = re.compile(r"\bstatus:|\(resolved\)", re.IGNORECASE)
# ideas that stay useful without a consequence today: preferred among the "worth knowing" candidates, never required
_IDEA_RX = re.compile(r"\b(?:research|study|systemic|concentration|dependenc\w+|interdependenc\w+|resilience|architecture|post[- ]?mortem|"
                      r"root cause|lessons?|experiences?|first time|new (?:technique|method|approach))\b", re.IGNORECASE)


# a report of harm is not "worth noting without consequence", whatever materiality the classifier gave it
_HARM_RX = re.compile(r"\b(?:hack(?:s|ed|ers?|ing)?|steals?|stole|stolen|theft|breach(?:es|ed)?|ransom\w*|fraud\w*|scam\w*|cyber[ -]?attacks?|"
                      r"outage|blackout|disrupt(?:s|ed|ion))\b", re.IGNORECASE)
_FIGURE_RX = re.compile(r"\b\d{1,3}(?:,\d{3})+\b")


def _on(flag: str, env: dict | None) -> bool:
    return str((env if env is not None else os.environ).get(flag, "")).strip().lower() in ("1", "true", "yes", "on")


def _plain(text: str | None) -> str:
    return " ".join(html.unescape(text or "").casefold().split())


def _same_figure(headline: str, line: str) -> bool:
    """The same story told in other words: a line quoting the headline's grouped figure and at least two of its words."""
    if not set(_FIGURE_RX.findall(headline)) & set(_FIGURE_RX.findall(line)):
        return False
    return len(set(re.findall(r"[a-z]{4,}", _plain(headline))) & set(re.findall(r"[a-z]{4,}", _plain(line)))) >= 2


def _already_shown(i: be.IncidentView, shown: str) -> bool:
    text = _plain(shown)
    return (any(_plain(ed.core_title(t))[:60] in text for t in [i.headline] + [r.get("title") or "" for r in i.reports] if t)
            or any(_same_figure(i.headline, line) for line in shown.split("\n")))


_EVENT_KINDS = (re.compile(r"breach|hack|ransom|cyber[ -]?attack|expos|stolen|theft", re.IGNORECASE),
                re.compile(r"outage|blackout|disrupt|offline|major incident|fail", re.IGNORECASE))
_NOT_NAMES = frozenset(["the", "new", "australia", "australian", "data", "cyber", "major", "bank", "personal", "significant", "nsw", "victoria", "victorian", "queensland", "sydney", "melbourne", "brisbane", "perth", "adelaide", "canberra", "tasmania"])


def _recurs(i: be.IncidentView, shown: str) -> bool:
    """A single-source item already given as one, back under another headline: it shares a name, the kind of event and at least
    three words with an earlier watch line."""
    words = lambda text: set(re.findall(r"[a-z]{4,}", _plain(text)))
    names = lambda text: {w.lower() for w in re.findall(r"\b[A-Z][A-Za-z0-9]{2,}\b", ed.core_title(text))} - _NOT_NAMES
    titles = [i.headline] + [r.get("title") or "" for r in i.reports]
    inside = False
    for line in shown.split("\n"):
        if line.startswith("<b>"):
            inside = WATCH_HEADING in line
        elif inside and line.startswith("• "):
            head = html.unescape(line[2:]).rsplit(". Single source", 1)[0].rsplit(" (", 1)[0]
            if any(names(head) & names(t) and len(words(head) & words(t)) >= 3
                   and any(k.search(head) and k.search(t) for k in _EVENT_KINDS) for t in titles):
                return True
    return False


def _same(a: be.IncidentView, b: be.IncidentView) -> bool:
    """One thing must not take two slots: similar wording, or the same publisher naming the same entity."""
    ea, eb = be._wk_entities(a), be._wk_entities(b)
    if be._wk_same_development(be._wk_tokens(a), be._wk_tokens(b), ea, eb):
        return True
    return bool(ea & eb) and bool({r["publisher"] for r in a.reports} & {r["publisher"] for r in b.reports})


def _originals(i: be.IncidentView) -> list[dict]:
    return [r for r in i.reports if r["role"] == "original"]


def _high_consequence(i: be.IncidentView) -> str | None:
    """Why this counts as high consequence, from what the report states; None when it does not."""
    if not _SEVERE_RX.search(i.headline):
        return None
    if i.materiality == "high" and i.impact_status == "stated":
        return "high materiality, impact stated"
    if i.sector_tier == 1:
        return "severe event stated at an essential service"
    return None


def watch_items(ev: be.EvidenceSet, *, shown: str = "", limit: int = LIMIT) -> list[be.IncidentView]:
    """High-consequence incidents resting on one source that the brief does not already carry. Australian first, then newest."""
    cutoff = ev.generated_at - timedelta(hours=WINDOW_HOURS)
    picks = []
    for i in ev.incidents:
        originals = _originals(i)
        if (not originals or i.publishers > 1 or i.independent_publishers > 1 or i.evidence_status not in ("reported", "unverified")
                or not i.last_seen or i.last_seen < cutoff or i.impact_status in _NOT_A_CURRENT_EVENT
                or i.event_type in ("hazard", "vulnerability") or i.headline.startswith("CVE-")):
            continue
        if all(r["source_kind"] in (we.AGGREGATOR, we.REGISTRY, we.CONTENT) for r in originals):
            continue
        if any(is_research_source(r.get("source_name"), r.get("url")) or be.is_retrospective_source(r.get("source_name") or "") for r in originals):
            continue
        if be._WK_LOW_QUALITY_RX.search(i.headline) or _NOT_NOW_RX.search(i.headline) or not _high_consequence(i) or _already_shown(i, shown) or _recurs(i, shown):
            continue
        picks.append(i)
    picks.sort(key=lambda i: (not be._wk_au(i), i.materiality != "high", -i.last_seen.timestamp(), i.headline))
    out: list[be.IncidentView] = []
    for i in picks:
        if len(out) < limit and not any(_same(i, o) for o in out):
            out.append(i)
    return out


# register metadata (dates of registration or commencement) says nothing about what an instrument does
_REGISTER_META_RX = re.compile(r"register version in force from \S+|registered \d{4}-\d{2}-\d{2}; commencement \d{4}-\d{2}-\d{2}", re.IGNORECASE)
_SUBSTANCE_WORDS = 1                # new words a summary must add; a headline-only item adds none


def _has_substance(i: be.IncidentView) -> bool:
    """A report states something beyond its title."""
    words = lambda text: set(re.findall(r"[a-z]{4,}", _plain(text)))
    return any(len(words(_REGISTER_META_RX.sub(" ", r.get("summary") or "")) - words(r.get("title") or "")) >= _SUBSTANCE_WORDS
               for r in _originals(i))


def value_items(ev: be.EvidenceSet, *, shown: str = "", exclude: list[be.IncidentView] | None = None, limit: int = LIMIT) -> list[be.IncidentView]:
    """The existing "worth knowing" candidates (all its quality and evidence gates apply), idea-bearing ones first."""
    taken = list(exclude or [])
    pool = [i for i, _category, _score in be.worth_knowing(ev, limit=20)]
    pool.sort(key=lambda i: not _IDEA_RX.search(i.headline + " " + " ".join(r.get("summary") or "" for r in _originals(i))))   # stable
    out: list[be.IncidentView] = []
    for i in pool:
        if len(out) >= limit:
            break
        if i.event_type == "cyber_incident" or (_HARM_RX.search(i.headline) and not _IDEA_RX.search(i.headline)):
            continue
        if not _has_substance(i):
            continue
        if _STATUS_ENTRY_RX.search(i.headline) or _already_shown(i, shown) or any(_same(i, o) for o in taken) or any(is_research_source(r.get("source_name"), r.get("url")) for r in i.reports):
            continue
        taken.append(i)
        out.append(i)
    return out


def _source(i: be.IncidentView) -> str:
    originals = _originals(i) or i.reports
    return originals[0].get("source_name") or originals[0].get("publisher") or "source not named"


def _headline(i: be.IncidentView) -> str:
    text = " ".join(i.headline.split())
    return text if len(text) <= _HEADLINE_MAX else text[:_HEADLINE_MAX].rsplit(" ", 1)[0] + "…"


def selected_count(delivered: str) -> int:
    """Items already added to ``delivered`` on stated consequence."""
    count, inside = 0, False
    for line in delivered.split("\n"):
        if line.startswith("<b>"):
            inside = any(h in line for h in _SELECTED_HEADINGS)
        elif inside and line.startswith(("• ", "- ")):
            count += 1
    return count


def section_lines(ev: be.EvidenceSet, *, shown: str = "", env: dict | None = None, room: int = COMBINED_LIMIT) -> list[str]:
    """Telegram-HTML lines for the sections that are switched on and have something. [] otherwise: an empty section is not announced."""
    lines: list[str] = []
    watch = watch_items(ev, shown=shown, limit=min(LIMIT, room)) if _on(WATCH_FLAG, env) else []
    if watch:
        lines += ["", f"<b>{WATCH_HEADING}</b>"]
        lines += [html.escape(f"• {_headline(i)} ({_source(i)}). Single source; not confirmed or corroborated.", quote=False) for i in watch]
    value = value_items(ev, shown=shown, exclude=watch, limit=max(0, min(LIMIT, room - len(watch)))) if _on(VALUE_FLAG, env) else []
    if value:
        lines += ["", f"<b>{VALUE_HEADING}</b>"]
        lines += [html.escape(f"• {_headline(i)} ({_source(i)})" + ("; via an aggregator feed, not verified." if i.evidence_status == "unverified" else "."),
                              quote=False) for i in value]
    return lines


def add_to_brief(text: str, events, *, previous: str | None = None, now: datetime | None = None, env: dict | None = None) -> str:
    """``text`` with the sections placed in the delivered part. ``events``: ``brief_evidence.load_events`` rows, or a function returning them.
    ``previous``: the last stored brief, so an item already given is not repeated. Never raises: on any problem ``text`` is unchanged."""
    if not (_on(WATCH_FLAG, env) or _on(VALUE_FLAG, env)):
        return text
    try:
        rows = events() if callable(events) else events
        rows = [r for r in rows or [] if not permissions.excluded_publisher(r.get("source"), r.get("source_id"), r.get("url"))]
        if not rows:
            return text
        ev = be.build_evidence(rows, now=now or datetime.now(timezone.utc), window_hours=WINDOW_HOURS)
        delivered = brief_compact.delivered_part(text)
        lines = section_lines(ev, shown=delivered + "\n" + brief_compact.delivered_part(previous or ""), env=env,
                              room=max(0, COMBINED_LIMIT - selected_count(delivered)))
        if not lines:
            return text
        return p3_delivery.place(text, "\n".join(lines).strip())
    except Exception as exc:  # noqa: BLE001 - an optional section must never stop or empty a brief
        log.warning("discovery sections unavailable: %s", type(exc).__name__)
        return text
