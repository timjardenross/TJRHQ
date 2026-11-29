"""ABS and AIHW release listings on made-up pages; no network."""

from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from intelligence.ingestion import forward_dates, scrape_adapter
from intelligence.models import SourceRecord

ABS = """<main><div class="views-row"><div class="views-field-field-rs-release-date"><span><time datetime="2026-11-26T00:30:00Z">x</time></span></div>
<div><h3><a href="/statistics/made-up">Made-up index</a></h3></div><div class="release__subtitle">October 2026</div></div>
<div class="views-row"><h3><a href="/statistics/undated">Undated</a></h3></div></main>"""
AIHW = """<main><div class="s-news-listing__item"><div class="s-news-listing__inner">
<a class="s-news-listing__header" href="/news-media/news/made-up"><h3 class="s-news-listing__title">Made-up health notice</h3></a>
<div class="s-news-listing__body"><time class="s-news-listing__date" datetime="2026-11-20">x</time></div></div></div>
<div class="s-news-listing__item"><a class="s-news-listing__header" href="/n/bad"><h3 class="s-news-listing__title">Bad date</h3></a>
<time datetime="soon">x</time></div></main>"""
CASES = [("ABS Latest Releases", ABS, "Made-up index (October 2026)", "https://www.abs.gov.au/statistics/made-up", "2026-11-26"),
         ("AIHW News", AIHW, "Made-up health notice", "https://www.aihw.gov.au/news-media/news/made-up", "2026-11-20")]


@pytest.mark.parametrize("name,page,title,link,day", CASES, ids=["abs", "aihw"])
def test_the_page_collector_reads_dated_rows_only(name, page, title, link, day, monkeypatch):
    source = SourceRecord(source_id="made-up", source_name=name, category="regulatory", priority_rank=4, url="https://example.invalid/list",
                          source_type="scrape", jurisdiction="AU", confidence_weight=0.7, active=False)
    adapter = scrape_adapter.ScrapeAdapter(source)
    asked = []
    monkeypatch.setattr(adapter, "_fetch_html", lambda url: asked.append(url) or page)
    items = adapter.collect()
    assert [(i.raw_title, i.canonical_url, i.published_at.date().isoformat()) for i in items] == [(title, link, day)]
    assert items[0].published_at.tzinfo is not None and not items[0].raw_summary
    assert asked == ["https://example.invalid/list"]                     # no detail page is opened


def test_a_redesigned_page_yields_no_dated_rows():
    soup = BeautifulSoup("<main><ul><li><a href='/a'>x</a></li></ul></main>", "html.parser")
    assert forward_dates.abs_latest_releases(soup) == [] and forward_dates.aihw_news(soup) == []


def test_entries_are_disabled_and_rollback_is_marked():
    sql = (Path(__file__).parents[1] / "scripts" / "source_recovery_listings_20261129.sql").read_text()
    body, rollback = sql.split("-- Rollback:")
    assert body.count("[source_recovery_listings_20261129]") == 3 and body.count(", false, '") == 3 and "true" not in body.split("begin;")[1]
    assert "r.active = false" in rollback and "not exists (select 1 from intelligence_events" in rollback
