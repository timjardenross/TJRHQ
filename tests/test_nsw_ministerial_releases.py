"""NSW ministerial releases listing. A made-up page in the observed shape; no network."""
from bs4 import BeautifulSoup

from intelligence.ingestion import forward_dates as fd
from intelligence.ingestion import scrape_adapter


def box(title, date="27 November 2026", href="/ministerial-releases/made-up"):
    return (f'<div class="nsw-list-item__content"><div class="nsw-list-item__info">{date}</div><h3 class="nsw-list-item__title">'
            f'<a href="{href}">{title}</a></h3><div class="nsw-list-item__copy"><p>Not kept.</p></div></div>')


def rows(html):
    return fd.nsw_ministerial_releases(BeautifulSoup(html, "html.parser"))


def test_title_sydney_date_and_link_only():
    (r,) = rows(box("Made-up energy security release"))
    assert r["title"] == "Made-up energy security release" and r["summary"] is None
    assert r["url"] == "https://www.nsw.gov.au/ministerial-releases/made-up"
    assert r["published_at"].isoformat() == "2026-11-27T00:00:00+11:00"


def test_undated_untitled_foreign_or_redesigned_rows_yield_nothing():
    assert rows(box("A", date="Friday")) == [] and rows(box("")) == [] and rows("<p>redesigned</p>") == []
    assert rows(box("A", href="https://elsewhere.example/ministerial-releases/x")) == []


def test_the_source_is_collected_with_the_access_rules_read_first():
    assert "NSW Ministerial Releases" in scrape_adapter._ACCESS_CHECKED_SOURCE_NAMES
    assert scrape_adapter._FORWARD_LISTING_PARSERS["NSW Ministerial Releases"] is fd.nsw_ministerial_releases


def test_the_governments_own_releases_are_australian():
    from datetime import datetime, timezone

    from intelligence.classification.classifier import classify
    from intelligence.models import IntelligenceItem

    item = IntelligenceItem(source_id="x", source_name="NSW Ministerial Releases", source_priority=3, source_confidence_weight=0.9,
                            source_category="regulatory", raw_title="Made-up control order issued", collected_at=datetime.now(timezone.utc))
    assert classify(item).geography == "AU"
