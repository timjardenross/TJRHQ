"""Offline morning reconstruction: legacy approximation, corrected selection, recovered and repeated material. Synthetic rows only."""
import importlib.util
import os
from datetime import UTC, date, datetime, timedelta

import pytest

_PATH = os.path.join(os.path.dirname(__file__), "..", "tools", "intelligence", "reconstruct_editions.py")
_spec = importlib.util.spec_from_file_location("reconstruct_editions", _PATH)
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

BRIEF = datetime(2026, 12, 5, 19, 2, tzinfo=UTC)          # 06:02 Melbourne, 6 Dec


def row(eid, title, minutes_before, rank=60.0, url=None, source="s1", geo="AU", suppressed=False):
    return {"event_id": eid, "source_id": source, "source_name": source, "raw_title": title, "raw_summary": "",
            "canonical_url": url or f"https://x.example/{eid}", "rank_score": rank, "geography": geo, "suppressed": suppressed,
            "collected_at": (BRIEF - timedelta(minutes=minutes_before)).isoformat()}


def test_legacy_approximation_takes_only_items_first_seen_in_the_briefs_own_sweep():
    rows = [row("old", "Port closure halts container traffic in Melbourne", 300),
            row("sweep", "Regional hospital network reports system outage overnight", 1, rank=30.0),
            row("again", "Port closure halts container traffic in Melbourne", 1, url="https://x.example/old")]
    picked = {r["event_id"] for r in R.legacy_selection(rows, BRIEF)}
    assert picked == {"sweep"}            # the re-collected 'again' was already stored before the sweep


def test_corrected_selection_recovers_persisted_material_the_edition_did_not_carry():
    rows = [row("a", "Major bank payments outage affects card transactions nationally", 300, rank=65.0),
            row("b", "Water utility confirms boil notice across western suburbs", 200, rank=58.0),
            row("low", "Minor road resurfacing scheduled next month", 100, rank=20.0),
            row("sweep", "Regional council website maintenance window", 1, rank=30.0)]
    edition = "<b>EXECUTIVE</b>\nA major bank payments outage affected card transactions nationally overnight."
    report, texts, _corrected = R.reconstruct_day(date(2026, 12, 6), rows, BRIEF, [], edition, None, [])
    assert report["corrected_ori"]["ids"] == ["a", "b"]
    assert report["legacy_ori_approx"]["ids"] == ["sweep"]
    assert report["corrected_already_in_reference_edition_loose"] == 1    # 'a' is carried, paraphrased
    assert report["recovered"]["ids"] == ["b"]                            # only material the reader did not get
    assert "Water utility" in texts["complete-corrected"] and "Not delivered" in texts["complete-corrected"]


def test_material_delivered_earlier_is_not_reselected_but_reported_if_repeated_in_text():
    rows = [row("a", "Major bank payments outage affects card transactions nationally", 300, rank=65.0)]
    history = [{"delivered": True, "rows": [row("a", "Major bank payments outage affects card transactions nationally", 300)]}]
    report, _texts, corrected = R.reconstruct_day(date(2026, 12, 6), rows, BRIEF, history, None, None, [])
    assert corrected == [] and report["excluded_reasons"].get("already delivered") == 1


def test_near_duplicate_titles_from_two_sources_are_counted_as_repetition():
    rows = [row("a", "Telco outage hits emergency calls in three states", 60, source="s1"),
            row("b", "Telco outage hits emergency calls in three states, regulator says", 50, source="s2")]
    report, _t, _c = R.reconstruct_day(date(2026, 12, 6), rows, BRIEF, [], None, None, [])
    assert report["introduced_repetition"]["near_duplicates_within_edition"] == 1


def test_standard_output_never_carries_titles(tmp_path, capsys):
    data = tmp_path / "d"
    data.mkdir()
    import json
    (data / "events.jsonl").write_text(json.dumps(row("a", "Secret headline text about a named company", 60)) + "\n")
    R.main(["--data", str(data), "--dates", "2026-12-06", "--out", str(tmp_path / "o")])
    out = capsys.readouterr().out
    assert "Secret headline" not in out and '"a"' in out
    assert oct(os.stat(tmp_path / "o").st_mode)[-3:] == "700"


@pytest.mark.parametrize("title,carried", [("Major bank payments outage affects card transactions", True),
                                           ("Unrelated volcanic eruption disrupts flights", False)])
def test_loose_carriage(title, carried):
    edition = R.norm("Overnight, a major bank payments outage affected card transactions.")
    assert R.carried_loosely({"raw_title": title}, edition) is carried
