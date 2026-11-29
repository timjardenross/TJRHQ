"""The ABS release listing on made-up pages; no network."""

import urllib.error
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from intelligence import collection_permissions as permissions
from intelligence.ingestion import forward_dates, scrape_adapter
from intelligence.models import SourceRecord

ABS = """<main><div class="views-row"><div class="views-field-field-rs-release-date"><span><time datetime="2026-11-26T00:30:00Z">x</time></span></div>
<div><h3><a href="/statistics/made-up">Made-up index</a></h3></div><div class="release__subtitle">October 2026</div></div>
<div class="views-row"><h3><a href="/statistics/undated">Undated</a></h3></div></main>"""
CASES = [("ABS Latest Releases", ABS, "Made-up index (October 2026)", "https://www.abs.gov.au/statistics/made-up", "2026-11-26")]


@pytest.mark.parametrize("name,page,title,link,day", CASES, ids=["abs"])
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
    assert forward_dates.abs_latest_releases(soup) == []


def test_entries_are_disabled_and_rollback_is_marked():
    sql = (Path(__file__).parents[1] / "scripts" / "source_recovery_listings_20261129.sql").read_text()
    body, rollback = sql.split("-- Rollback:")
    assert body.count("[source_recovery_listings_20261129]") == 2 and body.count(", false, '") == 2 and "true" not in body.split("begin;")[1]
    assert "r.active = false" in rollback and "not exists (select 1 from intelligence_events" in rollback


def _abs():
    return scrape_adapter.ScrapeAdapter(SourceRecord(source_id="made-up", source_name="ABS Latest Releases", category="regulatory", priority_rank=4,
                                                     url="https://example.invalid/list", source_type="scrape", jurisdiction="AU",
                                                     confidence_weight=0.7, active=False))


@pytest.mark.parametrize("robots", [(200, "User-agent: *\nDisallow: /\n"), (200, "User-agent: ClaudeBot\nDisallow: /\n"), (403, ""), (None, "")],
                         ids=["all-barred", "ai-agent-barred", "refused", "unreadable"])
def test_abs_is_not_fetched_when_access_rules_bar_it_or_cannot_be_read(robots, monkeypatch):
    monkeypatch.setattr(permissions, "_read_robots", lambda url: robots)
    monkeypatch.setattr(permissions, "open_restricted", lambda *a, **k: pytest.fail("fetched"))
    with pytest.raises(RuntimeError, match="not fetched"):
        _abs().collect()


def test_abs_is_fetched_once_under_our_name_and_a_redirect_is_not_followed(monkeypatch):
    asked = []

    def redirected(request, timeout):
        asked.append(request.get_header("User-agent"))
        raise urllib.error.HTTPError(request.full_url, 302, "redirect", {}, None)

    monkeypatch.setattr(permissions, "_read_robots", lambda url: (404, ""))
    monkeypatch.setattr(permissions, "open_restricted", redirected)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("redirect-following path used"))
    with pytest.raises(RuntimeError, match="302"):
        _abs().collect()
    assert asked == [permissions.USER_AGENT]


def test_a_redesigned_access_checked_page_never_reaches_the_generic_extractor(monkeypatch):
    page = "<main><article><h2><a href='/a'>Made-up headline in a new layout</a></h2><p>Made-up page text.</p></article></main>"
    adapter = _abs()
    monkeypatch.setattr(adapter, "_fetch_html", lambda url: page)
    assert adapter.collect() == []
