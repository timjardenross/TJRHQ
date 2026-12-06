"""Joins the optional Priority 3 additions to the delivered briefs. Each addition keeps its own flag (all default OFF); with them off
nothing here changes a byte. No model, no research, nothing sent.

The brief comes first: every addition runs under ``bounded``, so one that raises or is slow is left out and the brief goes as composed.
A timed-out addition keeps running on its daemon thread until the process ends; its result is discarded.
"""
from __future__ import annotations

import html
import logging
import re
import threading
from datetime import date

from intelligence import brief_compact

log = logging.getLogger("p3_delivery")

TIMEOUT_SECONDS = 20.0
_BEFORE = "<b>INTELLIGENCE LIMITATIONS</b>"
AGENDA_HEADING = "AGENDA: PROPOSED BY THE AI, UNAPPROVED"
DEVELOPMENTAL_HEADING = "ONE OPTIONAL ITEM THIS WEEK"


def bounded(work, fallback, label: str, seconds: float | None = None):
    """``work()``, or ``fallback`` when it raises or takes longer than ``seconds``. Never raises."""
    done: list = []

    def run() -> None:
        try:
            done.append(work())
        except BaseException as exc:  # noqa: BLE001 - an optional addition must never take the brief with it
            log.warning("[p3] %s unavailable: %s", label, type(exc).__name__)

    try:
        thread = threading.Thread(target=run, daemon=True, name=f"p3-{label}")
        thread.start()
        thread.join(TIMEOUT_SECONDS if seconds is None else seconds)
    except Exception as exc:  # noqa: BLE001
        log.warning("[p3] %s not run: %s", label, type(exc).__name__)
        return fallback
    if thread.is_alive():
        log.warning("[p3] %s timed out; left out", label)
        return fallback
    return done[0] if done else fallback


def place(text: str, block: str) -> str:
    """``block`` in the delivered part of ``text``: before the limitations when there are any, else at its end."""
    marker = f"\n{brief_compact.MARKER}"
    rest = text[len(text.split(marker, 1)[0]):] if marker in text else ""
    head = text[: len(text) - len(rest)]
    if _BEFORE in head:
        before, after = head.split(_BEFORE, 1)
        head = f"{before.rstrip()}\n\n{block}\n\n{_BEFORE}{after}"
    else:
        head = f"{head.rstrip()}\n\n{block}\n"
    return head + rest


def _section(heading: str, lines) -> str:
    body = [html.escape("• " + str(x).removeprefix("- "), quote=False) for x in lines]
    return "\n".join([f"<b>{heading}</b>", *body])


# ── one consistent edition (PDB_P3_BRIEF_FIXES) ───────────────────────────────

_HEADING_RX = re.compile(r"^<b>(.*)</b>$")
_NEWS_SECTIONS = ("HOW THE POSITION", "PRIORITY INTELLIGENCE", "OPERATIONAL DISRUPTIONS", "ALSO REPORTED", "WATCH: REPORTED",
                  "WORTH NOTING", "DEVELOPMENTS AND CHANGES", "MATERIAL CHANGES", "SELECTED ON STATED CONSEQUENCE")
_EVENT_SECTIONS = ("HOW THE POSITION", "OPERATIONAL DISRUPTIONS", "ALSO REPORTED", "WATCH: REPORTED", "DEVELOPMENTS AND CHANGES",
                   "MATERIAL CHANGES", "SELECTED ON STATED CONSEQUENCE")
_INCIDENT_RX = re.compile(r"major incident|\boutage|blackout|disrupt|\boffline\b|cyber[ -]?attack|ransomware|data breach|"
                          r"(?:system|network)s? fail", re.IGNORECASE)
_NOT_AN_INCIDENT_RX = re.compile(r"^\W*(?:no |official warnings|investigation|new assessment|changed assessment|operational resilience outlook|"
                                 r"regulat\w+)|forecast|international|abroad|\brestored\b|announced|\(resolved\)", re.IGNORECASE)
_STATED_AU = "essential service is stated"            # the selection gives this reason for Australian reports only
_INCIDENT_NOTE = ("An Australian incident has been reported today; its effect on services is not established. "
                  "This is not an all-clear.")
_ALL_CLEAR_RX = re.compile(
    r"(?:This is regulatory direction rather than operational failure(?: \([^)\n]*\))?: |On operational conditions, )"
    r"no Australian service disruption met the reporting threshold\."
    r"|No Australian service disruption or hazard in the collected reporting met the reporting threshold\."
    r"|No Australian (?:development|operational incident or development|incident, current hazard or service disruption) met the materiality bar"
    r"(?:[^\n]*?not an all-clear\.|[^.\n]*\.)"
    r"|No material (?:national|banking or telecommunications) development identified\.", re.IGNORECASE)
_NONE_OPEN_RX = re.compile(r"(Australian service disruptions (?:still )?open: 0)\b")
_QUIET_START = "No material change in monitored events or regulator actions since 07:00."


def _plain(line: str) -> str:
    return " ".join(html.unescape(re.sub(r"</?[bi]>", "", line)).split()).casefold()


def _headed(lines: list[str]):
    heading = ""
    for line in lines:
        if found := _HEADING_RX.match(line):
            heading = found.group(1).upper()
        yield heading, line


def australian_incident_keys(events: list[dict]) -> set[str]:
    """Headline keys of reports stored as Australian whose headline states an incident now."""
    from intelligence import eod_assessment as ea

    return {key for e in events if str(e.get("geography") or "").upper() == "AU" and _INCIDENT_RX.search(e.get("title") or "")
            and not ea._NOT_STATED_NOW_RX.search(e.get("title") or "") and len(key := ea.headline_key(e.get("title"))) >= 15}


def australian_incident(text: str, midday: bool = False, keys: set | frozenset = frozenset()) -> bool:
    """The text lists an Australian incident as an event (not a forecast, an assessment or something abroad). ``keys``:
    ``australian_incident_keys``, for headlines that do not name the country or a known organisation."""
    from intelligence import brief_editorial

    for heading, line in _headed(text.split("\n")):
        if _STATED_AU in line:
            return True
        listed = (line.lstrip().startswith(("•", "-", "🔴", "🟡", "🟢")) if midday
                  else line.startswith(("• ", "- ")) and any(s in heading for s in _EVENT_SECTIONS))
        plain = _plain(line)
        if (listed and _INCIDENT_RX.search(plain) and not _NOT_AN_INCIDENT_RX.search(plain)
                and (brief_editorial._australian(plain) or any(k in plain for k in keys))):
            return True
    return False


def _without_repeats(lines: list[str], given: dict, earlier: str) -> tuple[list[str], set, int]:
    """(lines, incidents given at midday and left out, watch items already given and left out). Warnings and open disruptions
    are always kept."""
    before = {_plain(x) for x in earlier.split("\n") if x.startswith("• ")}
    out, dropped, standing, noted = [], set(), 0, set()
    for heading, line in _headed(lines):
        if not line.startswith(("• ", "- ")):
            out.append(line)
            continue
        plain = _plain(line)
        warning = plain[2:].startswith(("official warning", "warning:", "emergency warning", "watch and act", "advice",
                                        "operational resilience outlook"))
        if ("OVERNIGHT" in heading or heading == "WATCH") and plain in before and "warning" not in plain \
                and not plain[2:].startswith("restoration:"):
            standing += 1
            continue
        found = None if warning or not any(s in heading for s in _NEWS_SECTIONS) else next((v for k, v in given.items() if k in plain), None)
        if not found:
            out.append(line)
            continue
        incident, change = found
        if change:
            if incident not in noted:
                noted.add(incident)
                line += html.escape(f" Changed since midday: {change}.", quote=False)
        elif any(x in plain for x in ("(current hazard", "(ongoing", "(partially restored")):
            line += " Given at midday; unchanged."
        else:
            dropped.add(incident)
            continue
        out.append(line)
    return out, dropped, standing


def _empty_headings(lines: list[str]) -> set[str]:
    following = lambda n: next((x for x in lines[n + 1:] if x.strip()), "")
    return {x for n, x in enumerate(lines) if _HEADING_RX.match(x) and (not following(n) or following(n).startswith("<b>"))}


def consistent_edition(text: str, *, given: dict | None = None, midday_text: str = "", earlier: str = "",
                       keys: set | frozenset = frozenset()) -> str:
    """The delivered part made consistent with itself and with what the reader already has; the full detail is untouched.
    ``given``: ``eod_assessment.given_at_midday``. ``earlier``: recent delivered briefs, for watch items already given."""
    marker = f"\n{brief_compact.MARKER}"
    head = text.split(marker, 1)[0]
    rest = text[len(head):]
    incident = australian_incident(head, keys=keys) or australian_incident(midday_text, midday=True, keys=keys)
    lines, dropped, standing = _without_repeats(head.split("\n"), given or {}, earlier)
    notes = []
    if dropped:
        notes.append(f"• Given in the midday update and unchanged since, not repeated: {len(dropped)} item(s).")
    if standing:
        notes.append(f"• Watch items already given and unchanged, not repeated: {standing}.")
    if notes:
        for words, note in (("HOW THE POSITION", notes[0] if dropped else ""), ("OVERNIGHT", notes[-1] if standing else "")):
            if not note:
                continue
            start = next((n for n, x in enumerate(lines) if _HEADING_RX.match(x) and words in x.upper()), None)
            if start is None:
                lines += ["", note]
                continue
            end = next((n for n in range(start + 1, len(lines)) if not lines[n].strip() or _HEADING_RX.match(lines[n])), len(lines))
            lines.insert(end, note)
    emptied = _empty_headings(lines) - _empty_headings(head.split("\n"))        # only what this pass emptied
    head = "\n".join(x for x in lines if x not in emptied)
    if dropped:
        head = head.replace(_QUIET_START, "Apart from what the midday update gave, no material change in monitored events or "
                                          "regulator actions since 07:00.")
        head = head.replace("reports first collected since then are listed separately for their stated consequence.",
                            "items already given at midday are not repeated.")
        head = head.replace("• Changes since 07:00 are listed above.", "• Changes since 07:00 are listed above or were given at midday.")
    if incident:
        head = _NONE_OPEN_RX.sub(r"\1 (not counting the Australian incident reported today)", _ALL_CLEAR_RX.sub(_INCIDENT_NOTE, head))
    return re.sub(r"\n{3,}", "\n\n", head) + rest


# ── registers as a delivered addition may see them ────────────────────────────

def permitted_rows(rows: list[dict]) -> list[dict]:
    """Register records without any that name or link an excluded publisher. Every record sharing such a record's id goes with it, so
    an earlier version never stands in for the current one."""
    from intelligence.collection_permissions import excluded_record

    barred = {r["id"] for r in rows if r.get("id") and excluded_record(r)}
    return [r for r in rows if r.get("id") not in barred and not excluded_record(r)]


def permitted_register(register=None):
    from intelligence import judgements as jd

    class Permitted(jd.Register):
        def records(self) -> list[dict]:
            return permitted_rows(super().records())

    return Permitted((register or jd.Register()).dir)


def permitted_cases(cases=None):
    from intelligence import investigation_brief as ib

    class Permitted(ib.Store):
        def records(self) -> list[dict]:
            return permitted_rows(super().records())

    return Permitted((cases or ib.Store()).dir)


# ── morning only ──────────────────────────────────────────────────────────────

def _agenda(today: date) -> list[str] | None:
    from intelligence import agenda

    return agenda.lines(today)                       # excluded publishers are left out by the agenda itself


WEEK_ITEM_LIMIT = 8000


def _week_items() -> list[dict]:
    """Seven days of stored headlines, for the strategic-question form only. [] when they cannot be read: that form then abstains."""
    from datetime import datetime, timedelta, timezone

    from intelligence import captains_brief, paged_read

    since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return list(paged_read.read_all(
        captains_brief._sb_request, "intelligence_events",
        f"collected_at=gte.{since}&signal_status=neq.DUPLICATE&suppressed=eq.false"
        "&select=event_id,raw_title,raw_summary,canonical_url,collected_at,intelligence_source_registry(source_name)",
        id_col="event_id", max_rows=WEEK_ITEM_LIMIT))


def _developmental(today: date) -> list[str] | None:
    from intelligence import comparative

    if not comparative.enabled():
        return None
    return comparative.weekly_lines(today, judgements=permitted_register(), cases=permitted_cases(),
                                    register=permitted_register(comparative.store()),
                                    events=_week_items if comparative.forms_enabled() else None)


def morning_additions(text: str, today: date) -> str:
    """The agenda's unapproved proposals, then the week's developmental item. ``text`` unchanged when neither has anything."""
    def added(current: str, heading: str, work) -> str:
        lines = work(today)
        return place(current, _section(heading, lines)) if lines else current

    for label, heading, work in (("agenda", AGENDA_HEADING, _agenda), ("developmental", DEVELOPMENTAL_HEADING, _developmental)):
        text = bounded(lambda t=text, h=heading, w=work: added(t, h, w), text, label)
    return text
