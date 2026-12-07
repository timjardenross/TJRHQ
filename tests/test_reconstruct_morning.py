from datetime import UTC, datetime

from intelligence.brief import publication_window as pw
from tools.intelligence import reconstruct_morning as rm

D = datetime(2026, 12, 6, 18, tzinfo=UTC)


def row(eid, url, rank, collected="2026-12-06T20:00:00+00:00", suppressed=False):
    return {"event_id": eid, "source_id": "s", "source_name": "S", "raw_title": eid, "canonical_url": url, "rank_score": rank,
            "collected_at": collected, "suppressed": suppressed, "disposition": "WATCH", "event_type": "x", "geography": "AU",
            "sector": "x", "confidence": 0.8, "raw_summary": "", "dedup_hash": eid}


class Store:
    def __init__(self, rows):
        self.rows = rows

    def fetch_window_events(self, start):
        return list(self.rows)


def test_material_item_missing_from_delivered_edition_is_counted():
    rows = [row("a", "https://x/1", 80), row("b", "https://x/2", 75)]
    out = rm.reconstruct_day(Store(rows), D, [], delivered_ids={"a"}, select_top=pw.select_top)
    assert out["material_missed"] == 1 and out["missed_ids"] == ["b"]


def test_fully_delivered_edition_has_no_misses():
    rows = [row("a", "https://x/1", 80)]
    out = rm.reconstruct_day(Store(rows), D, [], delivered_ids={"a"}, select_top=pw.select_top)
    assert out["material_missed"] == 0


def test_suppressed_items_are_never_counted_as_missed():
    rows = [row("s", "https://x/9", 95, suppressed=True)]
    out = rm.reconstruct_day(Store(rows), D, [], delivered_ids=set(), select_top=pw.select_top)
    assert out["material_missed"] == 0


def test_summary_counts_days_and_totals():
    days = [{"material_missed": 2}, {"material_missed": 0}]
    s = rm.summarise(days)
    assert s["material_missed_total"] == 2 and s["days_with_any_missed"] == 1
