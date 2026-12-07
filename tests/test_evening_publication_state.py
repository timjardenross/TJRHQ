"""Evening publication state: repetition removed; consequential change and analytical reassessment kept."""
from intelligence.brief.publication_window import evening_filter

MORNING = [{"canonical_url": "https://a.example/1", "raw_title": "Outage A", "rank_score": 70, "disposition": "WATCH"},
           {"canonical_url": "https://a.example/2", "raw_title": "Breach B", "rank_score": 60, "disposition": "WATCH"}]


def sig(url, title, rank, disposition="WATCH"):
    return {"canonical_url": url, "raw_title": title, "rank_score": rank, "disposition": disposition}


def test_unchanged_morning_item_is_not_repeated():
    kept, dropped = evening_filter([sig("https://a.example/1", "Outage A", 70)], MORNING)
    assert kept == [] and dropped[0][1] == "in morning edition, unchanged"


def test_item_not_in_morning_is_kept_as_new():
    kept, _ = evening_filter([sig("https://a.example/9", "New C", 40)], MORNING)
    assert kept[0]["evening_reason"] == "new since morning"


def test_material_reassessment_is_kept():
    kept, _ = evening_filter([sig("https://a.example/2", "Breach B", 75)], MORNING)     # +15 since morning
    assert kept and kept[0]["evening_reason"] == "reassessed since morning"


def test_small_score_drift_is_not_a_reassessment():
    kept, dropped = evening_filter([sig("https://a.example/2", "Breach B", 65)], MORNING)  # +5
    assert kept == [] and dropped


def test_new_escalation_is_kept():
    kept, _ = evening_filter([sig("https://a.example/1", "Outage A", 70, disposition="ESCALATE")], MORNING)
    assert kept and kept[0]["evening_reason"] == "escalated since morning"


def test_no_morning_state_keeps_everything_as_new():
    kept, dropped = evening_filter([sig("https://a.example/1", "Outage A", 70)], [])
    assert kept and not dropped


def test_title_identity_when_no_address():
    morning = [{"canonical_url": None, "raw_title": "Plain Report", "rank_score": 50}]
    kept, dropped = evening_filter([{"canonical_url": None, "raw_title": "plain  report", "rank_score": 50}], morning)
    assert dropped and not kept
