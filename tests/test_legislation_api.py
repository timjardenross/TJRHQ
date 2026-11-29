"""Federal Register of Legislation versions API. Made-up records only; no network."""
from datetime import datetime, timedelta, timezone

from intelligence.ingestion.api_adapter import APIAdapter
from tests.test_forward_dates_sources import src

ENDPOINT = "https://api.prod.legislation.gov.au/v1/versions"
NOW = datetime.now(timezone.utc)


def day(offset):
    return (NOW + timedelta(days=offset)).strftime("%Y-%m-%dT00:00:00")


def collect(monkeypatch, records):
    source = src("Federal Register of Legislation", "api")
    source.api_endpoint = ENDPOINT
    adapter = APIAdapter(source)
    monkeypatch.setattr(adapter, "_fetch_json", lambda _url: {"value": records})
    return adapter.collect()


def record(title_id="F2026L00001", name="Synthetic Resilience Rules 2026", start=None):
    return {"titleId": title_id, "name": name, "start": start or day(-3)}


def test_a_recent_version_becomes_an_item_with_its_register_address_and_start_date(monkeypatch):
    (item,) = collect(monkeypatch, [record()])
    assert item.raw_title == "Synthetic Resilience Rules 2026"
    assert item.canonical_url == "https://www.legislation.gov.au/F2026L00001"
    assert item.raw_summary == f"Register version in force from {day(-3)[:10]}."
    assert item.published_at.date().isoformat() == day(-3)[:10] and item.published_at.tzinfo


def test_old_future_incomplete_and_unsafe_records_are_left_out(monkeypatch):
    left_out = [record(start=day(-45)), record(start=day(5)), record(name=""), record(title_id=""), record(title_id="../x"),
                record(start="not a date"), {"titleId": "F2026L00002", "name": "No date"}, "not a record"]
    assert collect(monkeypatch, left_out) == []


def test_newest_first_so_the_item_limit_keeps_the_latest(monkeypatch):
    records = [record(f"F2026L{n:05d}", f"Synthetic rules {n}", day(-29 + n % 29)) for n in range(1, 200)]
    items = collect(monkeypatch, records)
    assert items and [i.published_at for i in items] == sorted((i.published_at for i in items), reverse=True)
    assert items[0].published_at.date().isoformat() == day(-1)[:10]


def test_a_later_version_of_the_same_title_says_something_different(monkeypatch):
    (first,) = collect(monkeypatch, [record(start=day(-9))])
    (later,) = collect(monkeypatch, [record(start=day(-2))])
    assert first.canonical_url == later.canonical_url and first.raw_summary != later.raw_summary
