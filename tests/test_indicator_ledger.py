"""Indicator ledger: synthetic fixtures only (no publisher text, no register on disk outside tmp)."""
from __future__ import annotations

from datetime import date

import pytest

from intelligence import indicator_ledger as il
from intelligence import judgements as jd


def _j(jid: str, *indicators: tuple[str, str], area: str = "cyber") -> dict:
    return {"type": "judgement", "id": jid, "area": area,
            "indicators": [{"indicator": text, "threshold": "synthetic trigger", "check_by": by} for text, by in indicators]}


TODAY = date(2026, 12, 9)


def test_status_follows_dates_and_outcomes():
    recs = [_j("J1", ("alpha watch", "2026-12-20"), ("beta watch", "2026-12-08"), ("gamma watch", "2026-12-01"))]
    by_text = {e.indicator: e for e in il.ledger(recs, TODAY)}
    assert by_text["alpha watch"].status == "open"
    assert by_text["beta watch"].status == "due"          # passed yesterday, within grace
    assert by_text["gamma watch"].status == "overdue"     # passed 8 days ago, no outcome


def test_outcome_resolves_and_latest_outcome_stands():
    recs = [_j("J1", ("beta watch", "2026-12-08"))]
    key = il.ledger(recs, TODAY)[0].key
    recs += [{"type": "indicator_outcome", "key": key, "outcome": "unclear", "note": "n1", "at": "2026-12-09T00:00:00+00:00"},
             {"type": "indicator_outcome", "key": key, "outcome": "occurred", "note": "n2", "refs": ["E1"], "at": "2026-12-09T01:00:00+00:00"}]
    e = il.ledger(recs, TODAY)[0]
    assert (e.status, e.outcome, e.outcome_note) == ("resolved", "occurred", "n2")


def test_dropped_indicator_stays_accountable_and_key_is_stable_across_versions():
    v1 = _j("J1", ("alpha watch", "2026-12-20"), ("beta watch", "2026-12-08"))
    v2 = _j("J1", ("Alpha   WATCH", "2026-12-20"))     # same indicator, reworded spacing/case; beta dropped
    entries = il.ledger([v1, v2], TODAY)
    assert len(entries) == 2                             # alpha deduplicated, beta kept although the new version dropped it
    assert {e.status for e in entries} == {"open", "due"}


def test_retired_judgement_keeps_its_indicators_but_is_marked_closed():
    recs = [_j("J1", ("beta watch", "2026-12-08")), {"type": "retire", "id": "J1"}]
    e = il.ledger(recs, TODAY)[0]
    assert e.judgement_open is False and e.status == "due"


def test_unreadable_date_is_surfaced_not_dropped():
    e = il.ledger([_j("J1", ("odd watch", "soon"))], TODAY)[0]
    assert e.status == "overdue"


@pytest.mark.parametrize("outcome,note,refs,actor,message", [
    ("maybe", "n", ["E1"], "tjr", "outcome must be"),
    ("occurred", " ", ["E1"], "tjr", "needs a note"),
    ("occurred", "n", [], "tjr", "evidence reference"),
    ("unclear", "n", [], "", "actor"),
])
def test_outcome_record_refuses_doubtful_input(outcome, note, refs, actor, message):
    entries = il.ledger([_j("J1", ("beta watch", "2026-12-08"))], TODAY)
    with pytest.raises(ValueError, match=message):
        il.outcome_record(entries, entries[0].key, outcome, note, refs, actor=actor)


def test_outcome_record_unknown_key_refused():
    with pytest.raises(ValueError, match="no indicator"):
        il.outcome_record([], "nope", "unclear", "n", [], actor="tjr")


def test_register_round_trip_and_state_unaffected(tmp_path):
    reg = jd.Register(tmp_path)
    reg.append([_j("J1", ("beta watch", "2026-12-08"))])
    open_before, _ = reg.state()
    entries = il.ledger(reg.records(), TODAY)
    reg.append([il.outcome_record(entries, entries[0].key, "did_not_occur", "nothing observed by the date", [], actor="tjr")])
    open_after, _ = reg.state()
    assert open_before.keys() == open_after.keys() == {"J1"}          # an outcome record never changes the open judgements
    assert il.ledger(reg.records(), TODAY)[0].outcome == "did_not_occur"


def test_reader_lines_name_only_reviewed_judgements_and_give_the_record():
    recs = [_j("J1", ("beta watch", "2026-12-08"), ("alpha watch", "2026-12-12")), _j("J2", ("hidden watch", "2026-12-08"))]
    entries = il.ledger(recs, TODAY)
    lines = il.reader_lines(entries, {"J1"}, today=TODAY)
    text = "\n".join(lines)
    assert "DUE 2026-12-08: beta watch" in text and "Falls due 2026-12-12: alpha watch" in text
    assert "hidden watch" not in text
    assert lines[-1].startswith("- Forecast record: 0 occurred, 0 did not occur, 0 unclear; 1 awaiting an outcome; 1 still open.")
    assert il.reader_lines(entries, set(), today=TODAY) == []


def test_flag_default_off():
    assert il.enabled({}) is False and il.enabled({il.FLAG: "1"}) is True
