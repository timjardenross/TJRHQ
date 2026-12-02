"""The 3 Dec 2026 routes: disabled registry rows, a Live Traffic NSW parser, the ACMA listing and the NTPFES feed. Made-up data; no network."""

import io
import json
import re
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from intelligence import collection_permissions as permissions
from intelligence.ingestion import (
    acma_media_releases,
    livetraffic_hazards,
    scrape_adapter,
)
from intelligence.ingestion.api_adapter import APIAdapter
from intelligence.ingestion.rss_adapter import RSSAdapter
from intelligence.models import SourceRecord

NAME = "source_recovery_routes_20261203.sql"
SQL = (Path(__file__).parents[1] / "scripts" / NAME).read_text()
ROW = re.compile(r"\('([^']+)', '(\w+)', (\d), '(https://[^']+)', (null|'https://[^']+'), (null|'https://[^']+'),\s*'(\w+)', '(\w+)', (true|false), '(\w+)'")
ROWS = ROW.findall(SQL)


def feature(fid, *, ended=False, kind="Unplanned", category="CRASH", sub="Car", street="Hume Highway", suburb="Yass", updated=1796246192000, **extra):
    props = {"ended": ended, "incidentKind": kind, "mainCategory": category, "subCategoryA": sub, "headline": "", "isMajor": False,
             "created": updated - 1000, "lastUpdated": updated,
             "roads": [{"mainStreet": street, "suburb": suburb, "region": "South", "impactedLanes": [{"extent": "Closed"}]}], **extra}
    return {"type": "Feature", "id": fid, "geometry": {"type": "Point", "coordinates": [1, 2]}, "properties": props}


def collection(*features):
    return json.dumps({"type": "FeatureCollection", "lastPublished": 1, "layerName": "Incident",
                       "rights": {"copyright": "Transport for NSW"}, "features": list(features)}).encode()


def test_five_entries_all_disabled_marked_and_not_in_the_restricted_list_when_licence_is_open():
    assert len(ROWS) == 5 and all(r[8] == "false" for r in ROWS)
    assert [r[6] for r in ROWS] == ["api", "api", "api", "scrape", "rss"]
    assert "NOT EXECUTED" in SQL and "active = true" not in SQL.split("-- Enable one")[0]
    body, rollback = SQL.split("-- Rollback:")
    assert body.count(f"[{NAME.removesuffix('.sql')}]") == 5
    assert f"position('[{NAME.removesuffix('.sql')}]' in r.notes) > 0" in rollback and "source_name" not in rollback
    assert "not exists (select 1 from intelligence_events e where e.source_id = r.source_id)" in rollback


def test_the_live_traffic_parser_keeps_current_unplanned_hazards_newest_first():
    raw = collection(feature(1, updated=1796246000000), feature(2, ended=True), feature(3, kind="Planned"),
                     feature(4, updated=1796246192000, isMajor=True, street="Barton Highway", suburb="Yass", category="FLOODING", sub="null"))
    found = livetraffic_hazards.records(raw)
    assert [r["id"] for r in found] == [4, 1]
    assert found[0]["title"] == "Flooding: Barton Highway, Yass"
    assert found[0]["summary"].startswith("Road closed, major incident, Source: Transport for NSW")
    assert found[0]["url"].endswith("#hazard-4") and found[0]["published_at"].tzinfo is not None


@pytest.mark.parametrize("bad", [b"", b"not json", b"[]", b'{"type": "FeatureCollection"}', b'{"type": "Other", "features": []}'])
def test_an_unreadable_feed_raises_never_looks_quiet(bad):
    with pytest.raises(ValueError):
        livetraffic_hazards.records(bad)


def _source(row, kind):
    name, category, rank, url, rss, endpoint, *_ = row
    return SourceRecord(source_id="made-up", source_name=name, category=category, priority_rank=int(rank), url=url, source_type=kind, jurisdiction="AU",
                        confidence_weight=0.8, active=False, rss_url=rss.strip("'") if rss != "null" else None,
                        api_endpoint=endpoint.strip("'") if endpoint != "null" else None)


class Reply(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_the_api_adapter_collects_live_traffic_after_reading_robots(monkeypatch):
    row = ROWS[0]
    asked = []
    monkeypatch.setattr(permissions, "_read_robots", lambda url: (200, "User-agent: *\nDisallow: /private/\n"))
    monkeypatch.setattr(permissions, "open_restricted", lambda request, timeout: asked.append((request.full_url, request.get_header("User-agent"))) or Reply(collection(feature(7))))
    items = APIAdapter(_source(row, "api")).collect()
    assert asked == [(row[5].strip("'"), permissions.USER_AGENT)]
    assert [i.raw_title for i in items] == ["Crash - Car: Hume Highway, Yass"] and items[0].published_at is not None


def test_a_robots_bar_stops_the_live_traffic_collector(monkeypatch):
    monkeypatch.setattr(permissions, "_read_robots", lambda url: (200, "User-agent: *\nDisallow: /\n"))
    monkeypatch.setattr(permissions, "open_restricted", lambda *a, **k: pytest.fail("fetched despite a robots bar"))
    with pytest.raises(RuntimeError, match="robots"):
        APIAdapter(_source(ROWS[0], "api")).collect()


def test_every_live_traffic_row_points_at_a_hazard_feed_on_the_licensed_host():
    for row in ROWS[:3]:
        endpoint = row[5].strip("'")
        assert endpoint.startswith("https://www.livetraffic.com/traffic/hazards/") and endpoint.endswith(".json")


CARD = ('<article class="card"><a class="card-link" href="/articles/2026-11/{slug}"></a><h3 class="card-title">{title}</h3>'
        '<p class="card-body">Body that is not kept.</p><time class="card-date" datetime="{day}">x</time></article>')


def test_the_acma_listing_gives_title_date_link_only_and_is_access_checked():
    html = "<main>" + CARD.format(slug="made-up-outage", title="Made-up telco outage penalty", day="2026-11-27") \
        + CARD.format(slug="undated", title="Undated", day="soon") + "</main>"
    (row,) = acma_media_releases.listing_rows(BeautifulSoup(html, "html.parser"))
    assert row["title"] == "Made-up telco outage penalty" and row["summary"] is None
    assert row["url"] == "https://www.acma.gov.au/articles/2026-11/made-up-outage"
    assert row["published_at"].isoformat() == "2026-11-27T00:00:00+11:00"
    assert "ACMA Media Releases" in scrape_adapter._ACCESS_CHECKED_SOURCE_NAMES
    assert scrape_adapter._FORWARD_LISTING_PARSERS["ACMA Media Releases"] is acma_media_releases.listing_rows
    assert acma_media_releases.listing_rows(BeautifulSoup("<p>redesigned</p>", "html.parser")) == []


def test_the_acma_row_is_a_scrape_row_on_the_listing_page():
    row = ROWS[3]
    assert (row[0], row[3], row[6]) == ("ACMA Media Releases", acma_media_releases.LISTING_URL, "scrape")


def test_the_ntpfes_feed_is_read_by_the_existing_rss_collector(monkeypatch):
    row = ROWS[4]
    feed = (b'<?xml version="1.0"?><rss version="2.0"><channel><title/><link>https://example.invalid/</link><item><title>Made-up bushfire update</title>'
            b"<link>https://example.invalid/a</link><description>Invented.</description><pubDate>Wed, 02 Dec 2026 15:57:37 +0930</pubDate></item></channel></rss>")
    asked = []
    monkeypatch.setattr("urllib.request.urlopen", lambda request, **k: asked.append(request.full_url) or Reply(feed))
    items = RSSAdapter(_source(row, "rss")).collect()
    assert asked == [row[4].strip("'")] and [i.raw_title for i in items] == ["Made-up bushfire update"] and items[0].published_at is not None
    assert "headline mode only" in SQL and "NTPFES Newsroom=metadata+ai" in SQL
