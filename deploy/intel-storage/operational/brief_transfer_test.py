"""Tests for brief_transfer. Synthetic data only: every name, reference and figure below is invented for the test."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brief_transfer as bt
import redact


class _Raises:
    """Stands in for pytest.raises so the tests run on a bare interpreter."""

    def __init__(self, exc):
        self.exc = exc

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        if kind is None:
            raise AssertionError(f"expected {self.exc.__name__}")
        return issubclass(kind, self.exc)


def raises(exc):
    return _Raises(exc)

MORNING = """MORNING BRIEF synthetic 2026-01-01 06:00
<b>EXECUTIVE ASSESSMENT</b>
• Synthetic sector item alpha. [ref: EV-0001]
<b>DEVELOPMENTS AND CHANGES</b>
• Synthetic development beta. [ref: EV-0002]
• Synthetic wire piece at theguardian.com/example-1 [ref: EV-0003]
<b>⚡ CAPACITY TODAY</b>
  Capacity Red · pain 7/10 · NS Tired
  <i>checked in 07:00</i>
<b>🛰 PLATFORM HEALTH</b>
  • Synthetic queue delay warning
<b>KEY JUDGEMENTS</b>
• Synthetic judgement gamma. [ref: EV-0004]
<b>SOMETHING NEW IN THE FORMAT</b>
• Synthetic unknown-heading line delta."""

EOD = """<b>END-OF-DAY SUMMARY synthetic</b>
<b>EXECUTIVE ASSESSMENT</b>
• Synthetic assessment epsilon. [ref: EV-0005]
<b>PERSONAL CAPACITY (separate; not an input to the assessment)</b>
  Synthetic personal line zeta
<b>WATCH</b>
• Synthetic watch eta. [ref: EV-0006]"""


def _row(**overrides):
    base = {
        "id": 42, "brief_type": "morning", "brief_date": "2026-01-01", "generated_at": "2026-01-01T06:00:00+11:00",
        "signals_count": 3, "evidence_window_hours": 24, "brief_text": MORNING,
        "collection_caveat": None, "health_snapshot": {"latest_capacity_state": "red", "latest_pain_score": 7},
    }
    base.update(overrides)
    return base


def test_capacity_and_platform_sections_are_withheld_with_their_body():
    text, _ = redact.brief_text(MORNING, "morning")
    assert "CAPACITY TODAY" not in text
    assert "Capacity Red" not in text
    assert "pain 7/10" not in text
    assert "PLATFORM HEALTH" not in text
    assert "Synthetic queue delay warning" not in text


def test_public_sections_survive_and_unknown_heading_fails_closed():
    text, stats = redact.brief_text(MORNING, "morning")
    assert "Synthetic sector item alpha. [ref: EV-0001]" in text
    assert "Synthetic judgement gamma. [ref: EV-0004]" in text      # the section after the withheld ones is restored
    assert "Synthetic unknown-heading line delta." not in text     # unknown heading: withheld
    assert "something new in the format" in stats["withheld_headings"]


def test_restricted_publisher_line_is_withheld_inside_a_public_section():
    text, stats = redact.brief_text(MORNING, "morning")
    assert "theguardian.com" not in text
    assert "Synthetic development beta. [ref: EV-0002]" in text
    assert stats["publisher"] >= 1


def test_end_of_day_personal_capacity_heading_is_withheld():
    text, _ = redact.brief_text(EOD, "eod")
    assert "PERSONAL CAPACITY" not in text
    assert "Synthetic personal line zeta" not in text
    assert "Synthetic watch eta. [ref: EV-0006]" in text


def test_non_public_brief_type_is_withheld_whole():
    text, _ = redact.brief_text(MORNING, "knowledge_ops")
    assert "Synthetic sector item alpha" not in text
    assert text == redact.WITHHELD_PERSONAL


def test_sanitise_keeps_identifiers_timestamps_and_evidence_and_drops_health():
    clean, report = bt.sanitise_row(_row())
    assert clean["id"] == 42
    assert clean["generated_at"] == "2026-01-01T06:00:00+11:00"
    assert clean["brief_date"] == "2026-01-01"
    assert clean["evidence_window_hours"] == 24
    assert clean["signals_count"] == 3
    assert "health_snapshot" not in clean
    assert report["dropped_columns"] == ["health_snapshot"]
    assert "Capacity Red" not in clean["brief_text"]
    assert "[ref: EV-0002]" in clean["brief_text"]


def test_sanitised_text_is_stable_under_a_second_pass():
    clean, _ = bt.sanitise_row(_row())
    again, _ = redact.brief_text(clean["brief_text"], "morning")
    assert again == clean["brief_text"]


def test_null_text_stays_null_and_unknown_columns_are_dropped():
    clean, report = bt.sanitise_row(_row(brief_text=None, new_column="x"))
    assert clean["brief_text"] is None
    assert "new_column" in report["dropped_columns"]
    assert "new_column" not in clean


def test_row_without_id_is_refused():
    with raises(bt.Refused):
        bt.sanitise_row(_row(id=None))


def test_non_text_text_column_is_refused():
    with raises(bt.Refused):
        bt.sanitise_row(_row(brief_text=["not", "text"]))


def test_digest_is_of_the_source_row_so_redaction_is_not_change():
    source = _row()
    digest = bt.revision_digest(source)
    _, report = bt.sanitise_row(source)
    assert report["digest"] == digest
    assert bt.revision_digest(dict(source)) == digest


def test_source_change_is_seen_even_when_the_sanitised_text_is_unchanged():
    base = _row()
    changed_capacity_only = _row(health_snapshot={"latest_capacity_state": "green"})
    assert bt.revision_digest(base) != bt.revision_digest(changed_capacity_only)
    plan_result = bt.plan([changed_capacity_only], {42: bt.revision_digest(base)})
    assert [u["row"]["id"] for u in plan_result["upsert"]] == [42]          # carried again, text identical
    assert plan_result["upsert"][0]["row"]["brief_text"] == bt.sanitise_row(base)[0]["brief_text"]


def test_plan_carries_only_changed_rows_and_reports_unchanged():
    rows = [_row(id=1), _row(id=2, brief_text=EOD, brief_type="eod")]
    held = {1: bt.revision_digest(rows[0]), 2: "stale"}
    result = bt.plan(rows, held)
    assert [u["row"]["id"] for u in result["upsert"]] == [2]
    assert result["unchanged"] == 1
    assert result["delete"] == []


def test_plan_refuses_mass_deletion():
    rows = [_row(id=1)]
    held = {i: "x" for i in range(1, 11)}
    with raises(bt.Refused):
        bt.plan(rows, held)


def test_plan_deletes_a_single_vanished_brief():
    rows = [_row(id=1), _row(id=2)]
    held = {1: bt.revision_digest(rows[0]), 2: bt.revision_digest(rows[1]), 3: "gone"}
    result = bt.plan(rows, held)
    assert result["delete"] == [3]


def test_duplicate_source_id_is_refused():
    with raises(bt.Refused):
        bt.plan([_row(id=1), _row(id=1)], {})



def test_unchanged_source_plans_no_upserts():
    rows = [_row(id=1), _row(id=2, brief_text=EOD, brief_type="eod")]
    held = {r["id"]: bt.revision_digest(r) for r in rows}
    result = bt.plan(rows, held)
    assert result["upsert"] == [] and result["unchanged"] == 2


def test_eod_permitted_sections_survive_and_personal_section_does_not():
    clean, _ = bt.sanitise_row(_row(id=2, brief_type="eod", brief_text=EOD))
    text = clean["brief_text"]
    assert "Synthetic assessment epsilon. [ref: EV-0005]" in text
    assert "Synthetic watch eta. [ref: EV-0006]" in text
    assert "PERSONAL CAPACITY" not in text
    assert "Synthetic personal line zeta" not in text


def test_publisher_line_is_withheld_whole_and_other_references_kept():
    clean, _ = bt.sanitise_row(_row())
    assert "theguardian.com" not in clean["brief_text"]
    assert "[ref: EV-0003]" not in clean["brief_text"]      # the publisher's own line goes, reference and all
    assert "[ref: EV-0002]" in clean["brief_text"]
    assert "[ref: EV-0004]" in clean["brief_text"]


def test_export_must_be_a_list_of_objects():
    assert bt.parse_export('[{"id": 1}]') == [{"id": 1}]
    for bad in ('{"id": 1}', '[1, 2]', "not json"):
        with raises(bt.Refused):
            bt.parse_export(bad)


def test_dry_run_reports_counts_and_never_the_text():
    import json as _json
    export = _json.dumps([_row(id=1), _row(id=2, brief_type="eod", brief_text=EOD)])
    held = {1: bt.revision_digest(_row(id=1)), 2: "stale"}
    summary = bt.dry_run(export, held)
    assert summary["source_rows"] == 2 and summary["upsert"] == 1 and summary["unchanged"] == 1 and summary["delete"] == 0
    assert summary["dropped_columns"] == ["health_snapshot"]
    assert summary["removals_by_column"]["brief_text"] >= 1
    assert "Synthetic" not in _json.dumps(summary)


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as exc:  # noqa: BLE001 - report every failure, not the first
                failed += 1
                print("FAIL", name, type(exc).__name__, exc)
    print(f"{failed} failed")
    sys.exit(1 if failed else 0)


# OTHER SIGNALS: the header carries a count, as the brief renders it. One restricted item and two permitted items, plus a personal item.
OTHER_SIGNALS = """MORNING BRIEF synthetic 2026-01-01 06:00
<b>EXECUTIVE ASSESSMENT</b>
• Synthetic sector item alpha. [ref: EV-0001]
<b>📡 OTHER SIGNALS (24h; not evidence-checked)</b> <i>(3 HIGH)</i>
  🔴 Synthetic permitted item one [ref: EV-0101] 09:30
     <i>Synthetic commentary one</i>
  🔴 Synthetic restricted item at theguardian.com/example-9 [ref: EV-0102]
     <i>Synthetic commentary two</i>
  🟡 Synthetic permitted item two [ref: EV-0103]
     <i>Synthetic commentary three</i>
  🟡 Synthetic personal item pain: 7/10 [ref: EV-0104]
<b>KEY JUDGEMENTS</b>
• Synthetic judgement gamma. [ref: EV-0004]"""


def test_other_signals_keeps_permitted_items_and_withholds_only_the_restricted_one():
    text, stats = redact.brief_text(OTHER_SIGNALS, "morning")
    assert "OTHER SIGNALS (24h; not evidence-checked)" in text          # the section is kept
    assert "Synthetic permitted item one" in text
    assert "Synthetic commentary one" in text
    assert "Synthetic permitted item two" in text
    assert "Synthetic commentary three" in text
    assert "Synthetic restricted item" not in text                      # the restricted item is withheld
    assert "Synthetic commentary two" not in text                       # and its commentary with it
    assert "theguardian" not in text
    assert text.count(redact.WITHHELD_PUBLISHER) == 1                   # the withheld item is marked
    assert stats["publisher"] == 1
    assert "Synthetic judgement gamma. [ref: EV-0004]" in text         # the section after it is restored


def test_other_signals_identifiers_are_kept_on_every_item():
    text, _ = redact.brief_text(OTHER_SIGNALS, "morning")
    for ref in ("EV-0101", "EV-0102", "EV-0103", "09:30"):      # the personal item (EV-0104) is removed whole, as before
        assert ref in text, ref
    assert "[withheld: restricted publisher] [ref: EV-0102]" in text


def test_other_signals_personal_item_is_still_removed():
    text, stats = redact.brief_text(OTHER_SIGNALS, "morning")
    assert "Synthetic personal item" not in text
    assert "pain: 7/10" not in text
    assert redact.WITHHELD_PERSONAL in text
    assert stats["personal"] >= 1


def test_other_signals_unknown_heading_still_fails_closed():
    text, stats = redact.brief_text(OTHER_SIGNALS + "\n<b>SOMETHING NEW</b>\n• Synthetic hidden line zeta.", "morning")
    assert "Synthetic hidden line zeta" not in text
    assert "something new" in stats["withheld_headings"]
    other = "<b>OTHER SIGNALS (7d)</b>\n  🔴 Synthetic seven-day item eta."
    assert "Synthetic seven-day item eta" not in redact.brief_text(other, "morning")[0]


def test_heading_with_count_is_recognised_so_it_cannot_inherit_a_public_status():
    # Without the count the heading is not recognised and the previous public section would keep its status (fail open).
    text = "<b>EXECUTIVE ASSESSMENT</b>\n• Synthetic sector item theta.\n<b>UNKNOWN BLOCK</b> <i>(2)</i>\n• Synthetic hidden line iota."
    out, stats = redact.brief_text(text, "morning")
    assert "Synthetic hidden line iota" not in out
    assert "unknown block" in stats["withheld_headings"]


def test_other_signals_output_is_stable_under_a_second_pass():
    clean, _ = bt.sanitise_row(_row(brief_text=OTHER_SIGNALS))
    again, _ = redact.brief_text(clean["brief_text"], "morning")
    assert again == clean["brief_text"]
    assert "Synthetic permitted item two" in clean["brief_text"]
