"""Joins the optional Priority 3 additions to the delivered briefs. Each addition keeps its own flag (all default OFF); with them off
nothing here changes a byte. No model, no research, nothing sent.

The brief comes first: every addition runs under ``bounded``, so one that raises or is slow is left out and the brief goes as composed.
A timed-out addition keeps running on its daemon thread until the process ends; its result is discarded.
"""
from __future__ import annotations

import html
import logging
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


def _developmental(today: date) -> list[str] | None:
    from intelligence import comparative

    if not comparative.enabled():
        return None
    return comparative.weekly_lines(today, judgements=permitted_register(), cases=permitted_cases(),
                                    register=permitted_register(comparative.store()))


def morning_additions(text: str, today: date) -> str:
    """The agenda's unapproved proposals, then the week's developmental item. ``text`` unchanged when neither has anything."""
    def added(current: str, heading: str, work) -> str:
        lines = work(today)
        return place(current, _section(heading, lines)) if lines else current

    for label, heading, work in (("agenda", AGENDA_HEADING, _agenda), ("developmental", DEVELOPMENTAL_HEADING, _developmental)):
        text = bounded(lambda t=text, h=heading, w=work: added(t, h, w), text, label)
    return text
