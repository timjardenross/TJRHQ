"""Historical publications are not new developments in the normal, fallback, midday and weekly selections; NZ hazard warnings stay
eligible. Made-up rows; no database or network."""
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

from intelligence import brief_evidence as be
from intelligence import captains_brief as cb
from intelligence.classification.classifier import classify
from intelligence.classification.filter import apply_filter
from intelligence.models import IntelligenceItem

NOW = datetime.now(timezone.utc)


def stamp(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def row(n, title, published_hours_ago, source="Made-up Advisories", **extra):
    return {"event_id": f"e{n}", "source_id": f"s{n}", "raw_title": title, "raw_summary": None, "rank_score": 90 - n,
            "canonical_url": f"https://publisher.example/{n}", "collected_at": stamp(1),
            "published_at": None if published_hours_ago is None else stamp(published_hours_ago),
            "osint_confidence_level": "high", "sector": "cyber", "customer_impact": None, "event_type": "cyber",
            "geography": "GLOBAL", "operational_relevance": 0.5, "confidence": 0.5,
            "intelligence_source_registry": {"source_name": source, "url": None, "rss_url": None}, **extra}


ROWS = [row(1, "Old advisory imported today", 24 * 40), row(2, "Recent advisory", 2), row(3, "Undated advisory", None),
        row(4, "Held advisory with a later change", 24 * 40)]
EARLIER = [{"event_id": "e0", "canonical_url": "https://publisher.example/4", "raw_title": "Held advisory with a later change",
            "collected_at": stamp(24 * 20), "customer_impact": None}]


def reader(rows):
    asked = []

    def get(table, query=""):
        asked.append(query)
        if "canonical_url=in." in query:
            wanted = urllib.parse.unquote(query)
            return [dict(e) for e in EARLIER if e["canonical_url"] in wanted]
        return [dict(r) for r in rows]

    return get, asked


def selections(monkeypatch, rows=ROWS):
    get, asked = reader(rows)
    monkeypatch.setattr(cb, "_sb_request", get)
    monkeypatch.setattr(cb.paged_read, "read_all", lambda g, t, q, **k: cb.paged_read.PagedRead(get(t, q)))
    return {"recent": cb._get_recent_signals(hours=72), "midday": cb._get_new_signals_since(stamp(72)),
            "weekly": cb._get_weekly_tech_signals(days=7)}, asked


def test_an_old_publication_collected_now_is_in_no_selection_and_the_others_remain(monkeypatch):
    chosen, asked = selections(monkeypatch)
    for product, rows in chosen.items():
        titles = {r["raw_title"] for r in rows}
        assert "Old advisory imported today" not in titles, product
        assert {"Recent advisory", "Undated advisory"} <= titles, product
    for product in ("recent", "weekly"):
        assert "Held advisory with a later change" in {r["raw_title"] for r in chosen[product]}, product
    assert all("published_at" in q for q in asked if "canonical_url=in." not in q)


def test_each_product_uses_its_own_window(monkeypatch):
    five_days = [row(5, "Five days old", 24 * 5)]
    get, _ = reader(five_days)
    monkeypatch.setattr(cb, "_sb_request", get)
    monkeypatch.setattr(cb.paged_read, "read_all", lambda g, t, q, **k: cb.paged_read.PagedRead(get(t, q)))
    assert cb._get_recent_signals(hours=72) == [] and cb._get_new_signals_since(stamp(6)) == []        # five days is history anywhere
    assert [r["raw_title"] for r in cb._get_weekly_tech_signals(days=7)] == ["Five days old"]


def test_the_rows_themselves_are_not_altered_and_the_read_status_is_kept():
    get, _ = reader(ROWS)
    paged = cb.paged_read.PagedRead([dict(r) for r in ROWS], complete=False, reason="made up")
    kept = be.current_developments(get, paged, 72)
    assert (kept.complete, kept.reason) == (False, "made up") and len(paged) == 4
    assert next(r for r in kept if r["event_id"] == "e4")["published_at"] == ROWS[3]["published_at"]


def test_if_earlier_versions_cannot_be_read_an_old_publication_is_not_shown_as_new():
    def down(*_a):
        raise OSError("down")

    assert [r["event_id"] for r in be.current_developments(down, [dict(r) for r in ROWS], 72)] == ["e2", "e3"]


def hazard(source, title, priority=4, category="emergency_management"):
    item = IntelligenceItem(source_id="x", source_name=source, source_priority=priority, source_confidence_weight=0.8,
                            source_category=category, raw_title=title, collected_at=NOW, published_at=NOW,
                            canonical_url="https://publisher.example/h")
    return apply_filter([classify(item)])[0]


@pytest.mark.parametrize("source,title", [
    ("MetService NZ CAP Warnings", "Red Warning - Severe Gale"), ("MetService NZ CAP Warnings", "Orange Warning - Heavy Rain"),
    ("MetService NZ CAP Warnings", "Orange Warning - transport disruption from snow"), ("MetService NZ CAP Warnings", "Strong Wind Watch"),
    ("GeoNet NZ Quake CAP", "Strong earthquake near Seddon"), ("GeoNet NZ Quake CAP", "Quake CAP alert Fiordland"),
])
def test_named_nz_hazard_sources_are_not_suppressed_by_priority_or_wording(source, title):
    assert hazard(source, title).suppressed is False


@pytest.mark.parametrize("source,title,reason", [
    ("Other Emergency Source", "Orange Warning - Heavy Rain", "media_no_or_signal"),
    ("Other Emergency Source", "Strong earthquake near Seddon", "non_au_earthquake_suppressed"),
    ("MetService NZ CAP Warnings extra", "Orange Warning - Heavy Rain", "media_no_or_signal"),
])
def test_no_change_for_any_other_source(source, title, reason):
    assert hazard(source, title).suppression_reason == reason


def test_the_names_match_the_registry_script():
    from pathlib import Path

    from intelligence.classification import filter as filtering

    sql = (Path(__file__).resolve().parents[1] / "scripts" / "source_recovery_nz_20261129.sql").read_text()
    assert all(f"('{name}'," in sql for name in filtering._REGIONAL_HAZARD_SOURCES)


def test_midday_keeps_an_item_published_shortly_before_the_morning_run(monkeypatch):
    rows = [row(6, "Published two hours before the morning run", 7), row(7, "Published two days ago", 48)]
    get, _ = reader(rows)
    monkeypatch.setattr(cb, "_sb_request", get)
    assert [r["raw_title"] for r in cb._get_new_signals_since(stamp(5))] == ["Published two hours before the morning run"]


def test_midday_still_knows_an_item_held_since_yesterday(monkeypatch):
    changed = row(8, "Held since yesterday, now high impact", 24 * 40, customer_impact="high")
    held = [{"event_id": "e0", "canonical_url": changed["canonical_url"], "raw_title": changed["raw_title"], "collected_at": stamp(10),
             "customer_impact": None}]

    def get(table, query=""):
        return [dict(h) for h in held] if "canonical_url=in." in query else [dict(changed)]

    monkeypatch.setattr(cb, "_sb_request", get)
    assert [r["raw_title"] for r in cb._get_new_signals_since(stamp(5))] == [changed["raw_title"]]
