"""Omission assurance (AI-13 replacement): synthetic rows only."""
from __future__ import annotations

import json

from intelligence import omission_assurance as oa


def _row(eid, title, *, suppressed=True, source="Synthetic Wire", **extra):
    return {"event_id": eid, "raw_title": title, "raw_summary": "", "source_name": source, "suppressed": suppressed, **extra}


MATERIAL = "Synthetic nationwide outage disrupts payments"        # consequence + scope: two edition criteria
MINOR = "Synthetic local fete announced"


def test_only_suppressed_reports_meeting_the_editions_own_bar_qualify():
    r = oa.suppressed_relevant([_row("E1", MATERIAL), _row("E2", MINOR), _row("E3", MATERIAL, suppressed=False)], considered=set())
    assert r.suppressed == 2
    assert [i.event_id for i in r.items] == ["E1"]
    assert r.items[0].grounds == ("criteria",)


def test_output_carries_no_publisher_wording():
    r = oa.suppressed_relevant([_row("E1", MATERIAL)], considered=set())
    dumped = json.dumps([i.__dict__ for i in r.items]) + json.dumps(r.summary())
    for word in ("nationwide", "outage", "payments", "Synthetic nationwide"):
        assert word not in dumped
    assert all("(" not in c for c in r.items[0].criteria)


def test_considered_items_are_counted_but_not_offered_to_the_challenge():
    rows = [_row("E1", MATERIAL), _row("E2", MATERIAL, source="Other")]
    r = oa.suppressed_relevant(rows, considered={"E1"})
    assert r.summary()["already_considered"] == 1 and r.summary()["not_considered"] == 1
    assert oa.challenge_refs(r) == ["E2"]


def test_relevance_basis_only_where_columns_exist_and_absence_is_not_clean():
    with_cols = oa.suppressed_relevant([_row("E1", MINOR, operational_relevance=0.7, suppression_reason="media_no_or_signal")], considered=set())
    assert with_cols.items[0].grounds == ("relevance",) and with_cols.relevance_assessed
    without = oa.suppressed_relevant([_row("E1", MINOR)], considered=set())
    assert without.items == [] and without.relevance_assessed is False          # reported as not assessed, never as nothing missed
    other_reason = oa.suppressed_relevant([_row("E1", MINOR, operational_relevance=0.9, suppression_reason="duplicate")], considered=set())
    assert other_reason.items == []


def test_summary_groups_not_considered_by_source():
    rows = [_row("E1", MATERIAL, source="B"), _row("E2", MATERIAL, source="A"), _row("E3", MATERIAL, source="A")]
    s = oa.suppressed_relevant(rows, considered=set()).summary()
    assert s["not_considered_by_source"] == {"A": 2, "B": 1}
