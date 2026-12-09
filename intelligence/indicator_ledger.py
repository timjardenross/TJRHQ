"""Indicator ledger: what each judgement said to watch, when it falls due, and what happened (flag ``BRIEF_INDICATOR_LEDGER_V1``, default OFF).

Deterministic. No model call. It reads the existing append-only judgement register and adds one record type to it:
``indicator_outcome``, written only through :func:`outcome_record` (by a person or a later validated step). ``Register.state`` ignores
the type, so open judgements and the judgement-window sequence are unaffected.

Why: judgements carry dated forward indicators, but nothing followed them up. Without an outcome, anticipation cannot be assessed and a
standing judgement cannot learn from its own forecasts. The ledger is the cumulative record the evening edition, the weekly product and
the next reasoning run read instead of re-deriving it.

Status of an indicator on ``today``:
- ``open``      check_by is after today;
- ``due``       check_by is today, or passed within GRACE_DAYS, and no outcome is recorded;
- ``overdue``   check_by passed more than GRACE_DAYS ago and no outcome is recorded;
- ``resolved``  an outcome is recorded (occurred, did_not_occur or unclear).
Only indicators of judgements whose current version passed evidence review are listed in reader output; the ledger itself keeps all.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import date

FLAG = "BRIEF_INDICATOR_LEDGER_V1"
GRACE_DAYS = 3
OUTCOMES = ("occurred", "did_not_occur", "unclear")
_STATUS_ORDER = {"overdue": 0, "due": 1, "open": 2, "resolved": 3}


def enabled(env: dict | None = None) -> bool:
    return str((env if env is not None else os.environ).get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def indicator_key(judgement_id: str, indicator: dict) -> str:
    """Stable across later versions of the same judgement that keep the same indicator text and date."""
    basis = "|".join((str(judgement_id), " ".join(str(indicator.get("indicator") or "").lower().split()), str(indicator.get("check_by"))))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class Entry:
    key: str
    judgement_id: str
    area: str
    indicator: str
    threshold: str
    check_by: str
    status: str
    judgement_open: bool
    outcome: str = ""
    outcome_note: str = ""
    outcome_refs: tuple[str, ...] = ()
    outcome_at: str = ""


def _status(check_by: str, today: date, resolved: bool) -> str:
    if resolved:
        return "resolved"
    try:
        by = date.fromisoformat(check_by)
    except ValueError:
        return "overdue"                                  # an unreadable date is surfaced, never silently dropped
    days = (today - by).days
    return "open" if days < 0 else "due" if days <= GRACE_DAYS else "overdue"


def ledger(records: list[dict], today: date) -> list[Entry]:
    """Every indicator of every judgement version in the register, deduplicated by key, with its status on ``today``.
    A later version of a judgement that drops an indicator does not erase it: it was a forecast and stays accountable."""
    seen: dict[str, dict] = {}
    open_ids: set[str] = set()
    outcomes: dict[str, dict] = {}
    for r in records:
        kind = r.get("type")
        if kind == "judgement":
            open_ids.add(r["id"])
            for ind in r.get("indicators") or []:
                if isinstance(ind, dict) and str(ind.get("indicator") or "").strip():
                    seen[indicator_key(r["id"], ind)] = {"jid": r["id"], "area": str(r.get("area") or ""), **ind}
        elif kind == "retire" or (kind == "adjudication" and r.get("rejected")):
            open_ids.discard(r.get("id"))
        elif kind == "indicator_outcome" and r.get("outcome") in OUTCOMES:
            outcomes[str(r.get("key"))] = r                # the latest outcome for a key stands; earlier ones remain on disk
    out = []
    for key, ind in seen.items():
        o = outcomes.get(key)
        out.append(Entry(key=key, judgement_id=ind["jid"], area=ind["area"], indicator=str(ind.get("indicator")),
                         threshold=str(ind.get("threshold") or ""), check_by=str(ind.get("check_by") or ""),
                         status=_status(str(ind.get("check_by") or ""), today, o is not None), judgement_open=ind["jid"] in open_ids,
                         outcome=(o or {}).get("outcome", ""), outcome_note=str((o or {}).get("note") or ""),
                         outcome_refs=tuple((o or {}).get("refs") or ()), outcome_at=str((o or {}).get("at") or "")))
    return sorted(out, key=lambda e: (_STATUS_ORDER[e.status], e.check_by, e.judgement_id, e.key))


def outcome_record(entries: list[Entry], key: str, outcome: str, note: str, refs: list[str], *, actor: str) -> dict:
    """A validated ``indicator_outcome`` record for ``Register.append``. Raises ValueError rather than writing anything doubtful."""
    match = [e for e in entries if e.key == key]
    if not match:
        raise ValueError(f"no indicator with key {key!r} in the register")
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
    if not str(note or "").strip():
        raise ValueError("an outcome needs a note saying what was observed")
    if outcome == "occurred" and not refs:
        raise ValueError("'occurred' needs at least one evidence reference")
    if not str(actor or "").strip():
        raise ValueError("an outcome needs an actor")
    e = match[0]
    return {"type": "indicator_outcome", "key": key, "id": e.judgement_id, "check_by": e.check_by, "outcome": outcome,
            "note": " ".join(str(note).split())[:500], "refs": [str(r) for r in refs][:10], "actor": str(actor).strip()}


def counts(entries: list[Entry]) -> dict[str, int]:
    out = {s: 0 for s in _STATUS_ORDER}
    for e in entries:
        out[e.status] += 1
    for o in OUTCOMES:
        out[o] = sum(1 for e in entries if e.outcome == o)
    return out


def reader_lines(entries: list[Entry], reviewed_ids: set[str], *, horizon_days: int = 7, today: date) -> list[str]:
    """Edition lines: indicators due or overdue, those falling due within ``horizon_days``, outcomes recorded in the last
    ``horizon_days``, and the forecast record so far. Only indicators of judgements whose current version passed review are named."""
    shown = [e for e in entries if e.judgement_id in reviewed_ids]
    if not shown:
        return []

    def soon(e: Entry) -> bool:
        try:
            return 0 <= (date.fromisoformat(e.check_by) - today).days <= horizon_days
        except ValueError:
            return False

    def recent(e: Entry) -> bool:
        try:
            return (today - date.fromisoformat(e.outcome_at[:10])).days <= horizon_days
        except ValueError:
            return False

    lines = ["Indicators (what earlier judgements said to watch)"]
    for e in shown:
        if e.status in ("due", "overdue"):
            lines.append(f"- {e.status.upper()} {e.check_by}: {e.indicator}; trigger: {e.threshold} [{e.judgement_id}]. Outcome not yet recorded.")
    for e in shown:
        if e.status == "open" and soon(e):
            lines.append(f"- Falls due {e.check_by}: {e.indicator}; trigger: {e.threshold} [{e.judgement_id}].")
    for e in shown:
        if e.status == "resolved" and recent(e):
            word = {"occurred": "OCCURRED", "did_not_occur": "DID NOT OCCUR", "unclear": "UNCLEAR"}[e.outcome]
            lines.append(f"- {word} (due {e.check_by}): {e.indicator} [{e.judgement_id}]. {e.outcome_note}")
    c = counts(shown)
    lines.append(f"- Forecast record: {c['occurred']} occurred, {c['did_not_occur']} did not occur, {c['unclear']} unclear; "
                 f"{c['due'] + c['overdue']} awaiting an outcome; {c['open']} still open.")
    return lines
