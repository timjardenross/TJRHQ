"""Federal Register of Legislation versions API. Made-up records only; no network."""
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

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


def record(title_id="F2026L00001", name="Synthetic Resilience Rules 2026", start=None, registered=None):
    return {"titleId": title_id, "name": name, "start": start or day(-3), **({"registeredAt": registered} if registered else {})}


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


def test_the_query_asks_for_recent_sector_versions_newest_first_with_no_time_zone(monkeypatch):
    source = src("Federal Register of Legislation", "api")
    source.api_endpoint = ENDPOINT
    adapter, asked = APIAdapter(source), []
    monkeypatch.setattr(adapter, "_fetch_json", lambda url: asked.append(url) or {"value": []})
    adapter.collect()
    (url,) = asked
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith(ENDPOINT + "?") and " " not in url
    assert query["$orderby"] == "start desc" and query["$top"] == "100" and query["$count"] == "true"
    stamp = r"\d{4}-\d\d-\d\dT00:00:00"
    assert re.match(rf"\(registeredAt ge {stamp} or \(start ge {stamp} and start le \d{{4}}-\d\d-\d\dT23:59:59\)\) and \(", query["$filter"])
    for word in ("Prudential", "Critical Infrastructure", "Cyber", "Maritime"):
        assert f"contains(name,'{word}')" in query["$filter"]


@pytest.mark.parametrize("count,complete", [(1, True), (40, False)])
def test_more_matches_than_were_returned_is_reported_as_degraded(monkeypatch, count, complete):
    source = src("Federal Register of Legislation", "api")
    source.api_endpoint = ENDPOINT
    adapter = APIAdapter(source)
    monkeypatch.setattr(adapter, "_fetch_json", lambda _u: {"@odata.count": count, "value": [record()]})
    items = adapter.collect()
    valid, reason = adapter._validate_content(items)
    assert len(items) == 1 and valid is complete and (complete or "1 of 40" in reason)


def test_a_lowered_item_limit_is_reported_not_silent(monkeypatch):
    from intelligence.ingestion import api_adapter

    source = src("Federal Register of Legislation", "api")
    source.api_endpoint = ENDPOINT
    adapter = APIAdapter(source)
    monkeypatch.setattr(api_adapter, "MAX_FEED_ITEMS_PER_SOURCE", 1)
    monkeypatch.setattr(adapter, "_fetch_json", lambda _u: {"@odata.count": 2, "value": [record(), record("F2026L00002")]})
    items = adapter.collect()
    valid, reason = adapter._validate_content(items)
    assert len(items) == 1 and not valid and "1 of 2" in reason


def test_registration_dates_the_item_and_commencement_is_stated_apart(monkeypatch):
    (ahead,) = collect(monkeypatch, [record(start=day(60), registered=day(-1))])
    assert ahead.published_at.date().isoformat() == day(-1)[:10]
    assert ahead.raw_summary == f"Register version registered {day(-1)[:10]}; commencement {day(60)[:10]}."
    (past,) = collect(monkeypatch, [record(start=day(-200), registered=day(-1))])
    assert past.published_at.date().isoformat() == day(-1)[:10] and day(-200)[:10] in past.raw_summary
    assert collect(monkeypatch, [record(start=day(60), registered=day(-45))]) == []


def _brief(summary, collected=NOW, title="Made-up Payment Systems Determination 2026"):
    from intelligence import eod_assessment as ea

    e = {"id": "22222222-aaaa", "title": title, "summary": summary, "source": "Federal Register of Legislation", "geography": "AU",
         "collected_at": collected.isoformat(), "published_at": collected.isoformat(), "url": "https://example.invalid/r"}
    sections = dict(ea.assess_morning([e], None, now=NOW, caveat=None, coverage=[], limitations=[], retained=[], judgements=None,
                                      evening_row=None))
    return [line for line in sections["4. PROFESSIONAL AND SECTOR INTELLIGENCE"] if title[:20] in line]


def test_a_registration_reaches_the_regulation_lines_as_forthcoming_or_not(monkeypatch):
    (line,) = _brief(f"Register version registered {day(0)[:10]}; commencement {day(60)[:10]}.")
    assert "forthcoming, not yet in force" in line and day(60)[:10] in line
    (line,) = _brief(f"Register version registered {day(-1)[:10]}; commencement {day(-200)[:10]}.")
    assert "forthcoming" not in line and f"commencement {day(-200)[:10]}" in line
    assert _brief(f"Register version registered {day(-20)[:10]}; commencement {day(-20)[:10]}.") == []
    assert _brief("No dates stated.") == []


def test_the_register_is_typed_regulatory_and_australian():
    from intelligence.classification.classifier import classify
    from intelligence.classification.filter import apply_filter
    from intelligence.models import IntelligenceItem

    def run(source):
        return apply_filter([classify(IntelligenceItem(source_id="x", source_name=source, source_priority=2, source_confidence_weight=0.8,
                                                       source_category="regulatory", raw_title="Made-up Maritime Rules 2026",
                                                       collected_at=NOW))])[0]

    ours = run("Federal Register of Legislation")
    assert (ours.event_type, ours.geography, ours.suppressed) == ("regulatory", "AU", False)
    other = run("Some Other Register")
    assert (other.event_type, other.geography) == ("other", "GLOBAL")


@pytest.mark.parametrize("now,collected,commences,forthcoming", [
    # collected the day before commencement, reported on the day
    (datetime(2026, 11, 30, 1, tzinfo=timezone.utc), datetime(2026, 11, 29, 20, tzinfo=timezone.utc), "2026-11-30", False),
    # 23:59 in Canberra the day before, then 00:00 on the day (Canberra is UTC+11 in November)
    (datetime(2026, 11, 29, 12, 59, tzinfo=timezone.utc), datetime(2026, 11, 29, 12, tzinfo=timezone.utc), "2026-11-30", True),
    (datetime(2026, 11, 29, 13, 0, tzinfo=timezone.utc), datetime(2026, 11, 29, 12, tzinfo=timezone.utc), "2026-11-30", False),
])
def test_commencement_is_judged_on_the_reporting_date_in_canberra(now, collected, commences, forthcoming):
    from intelligence import eod_assessment as ea

    e = {"id": "r", "source": "Federal Register of Legislation", "title": "Made-up Payment Systems Rules",
         "summary": f"Register version registered 2026-11-29; commencement {commences}."}
    entry = ea._register_item(e, now, e["title"])
    assert ("not yet in force" in entry.kind) is forthcoming
    assert "registered 2026-11-29" in entry.kind and commences in entry.kind
    items = ea.policy_items([{**e, "collected_at": collected.isoformat()}], collected - timedelta(hours=1), now)
    assert [("not yet in force" in i.kind) for i in items] == [forthcoming]


def test_freshness_is_counted_to_the_reporting_date_not_the_collection_date():
    from intelligence import eod_assessment as ea

    e = {"id": "r", "summary": "Register version registered 2026-11-20; commencement 2026-11-20."}
    assert ea._register_item(e, datetime(2026, 11, 27, 1, tzinfo=timezone.utc), "T") is not None
    assert ea._register_item(e, datetime(2026, 11, 28, 1, tzinfo=timezone.utc), "T") is None
