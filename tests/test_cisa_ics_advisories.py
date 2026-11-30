"""Industrial control advisories are kept as evidence by their own source only. A made-up feed; no network."""
import io
from datetime import datetime, timezone

import pytest

from intelligence import eod_assessment as ea
from intelligence.classification.classifier import classify
from intelligence.classification.filter import apply_filter
from intelligence.ingestion import rss_adapter
from intelligence.ingestion.rss_adapter import RSSAdapter
from tests.test_forward_dates_sources import src

NOW = datetime.now(timezone.utc)
BODY = ("&lt;p&gt;Background Critical Infrastructure Sectors: Energy, Water and Wastewater Systems Countries/Areas Deployed: Worldwide&lt;/p&gt;"
        "&lt;p&gt;Made-up product detail about Sydney and banks. No known public exploitation specifically targeting this vulnerability "
        "has been reported to CISA at this time.&lt;/p&gt;")
FEED = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title><item><title>Made-up Controller 900</title>
<link>https://www.cisa.gov/news-events/ics-advisories/icsa-26-000-01</link><description>{BODY}</description>
<pubDate>{NOW.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate></item></channel></rss>""".encode()


def collect(monkeypatch, name, url):
    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda *_a, **_k: Reply(FEED))
    source = src(name, "rss")
    source.rss_url = url
    return RSSAdapter(source).collect()


def test_the_industrial_source_keeps_the_sectors_and_exploitation_statement_only(monkeypatch):
    (item,) = collect(monkeypatch, rss_adapter._ICS_SOURCE, rss_adapter._ICS_FEED)
    assert item.raw_summary.startswith("Sectors CISA lists: Energy, Water and Wastewater Systems.")
    assert "No known public exploitation" in item.raw_summary and "product detail" not in item.raw_summary
    event = apply_filter([classify(item)])[0]
    assert event.geography != "AU"
    row = {"id": "77777777-aaaa", "title": item.raw_title, "summary": item.raw_summary, "source": item.source_name,
           "geography": event.geography, "collected_at": NOW.isoformat(), "published_at": NOW.isoformat(), "url": item.canonical_url}
    sections = ea.assess_morning([row], None, now=NOW, caveat=None, coverage=[], limitations=[], retained=[], judgements=None,
                                 evening_row=None)
    assert not any("Made-up Controller" in line for _, lines in sections for line in lines)


@pytest.mark.parametrize("name,url", [("CISA Alerts", "https://www.cisa.gov/cybersecurity-advisories/all.xml"),
                                      (rss_adapter._ICS_SOURCE, "https://example.test/feed"),
                                      ("Another Feed", rss_adapter._ICS_FEED)])
def test_every_other_source_still_drops_them(monkeypatch, name, url):
    assert collect(monkeypatch, name, url) == []


def _entry(words, countries="Worldwide"):
    return {"summary": (f"Critical Infrastructure Sectors: Energy Countries/Areas Deployed: {countries} Company Headquarters Location: "
                        f"United States. {words}")}


@pytest.mark.parametrize("words", ["No known public exploitation specifically targeting this vulnerability has been reported to CISA.",
                                   "Successful exploitation could allow an attacker to cause a crash.",
                                   "This vulnerability is not being exploited."])
def test_the_usual_wording_is_not_reported_exploitation(words):
    assert not rss_adapter._ics_exploitation_reported(_entry(words))


def test_reported_exploitation_and_australia_are_carried(monkeypatch):
    assert rss_adapter._ics_exploitation_reported(_entry("CISA is aware of active public exploitation of this vulnerability."))
    assert rss_adapter._ics_names_australia(_entry("x.", "Australia, New Zealand"))
    assert not rss_adapter._ics_names_australia(_entry("x."))


def test_an_advisory_with_reported_exploitation_reaches_the_morning_assessment(monkeypatch):
    body = FEED.replace(b"No known public exploitation specifically targeting this vulnerability has been reported to CISA at this time.",
                        b"CISA is aware this vulnerability is being actively exploited.")
    monkeypatch.setitem(globals(), "FEED", body)
    (item,) = collect(monkeypatch, rss_adapter._ICS_SOURCE, rss_adapter._ICS_FEED)
    assert item.raw_title == "Made-up Controller 900: CISA reports an exploited vulnerability"
    event = apply_filter([classify(item)])[0]
    assert not event.suppressed
    row = {"id": "99999999-aaaa", "title": item.raw_title, "summary": item.raw_summary, "source": item.source_name,
           "geography": event.geography, "collected_at": NOW.isoformat(), "published_at": NOW.isoformat(), "url": item.canonical_url}
    sections = ea.assess_morning([row], None, now=NOW, caveat=None, coverage=[], limitations=[], retained=[], judgements=None,
                                 evening_row=None)
    assert any("Made-up Controller" in line for _, lines in sections for line in lines)


@pytest.mark.parametrize("words", ["Public exploitation of this vulnerability has been ruled out.",
                                   "Public exploitation of this vulnerability remains unconfirmed.",
                                   "CISA is investigating whether this is being actively exploited.", "Exploitation was discussed publicly."])
def test_denied_doubted_or_other_wording_is_not_reported_exploitation(words):
    assert not rss_adapter._ics_exploitation_reported(_entry(words))


@pytest.mark.parametrize("words", ["This vulnerability is being actively exploited.", "Public exploitation of this vulnerability has been reported to CISA.",
                                   "CISA is aware of active exploitation of this vulnerability."])
def test_affirmative_forms_are_reported_exploitation(words):
    assert rss_adapter._ics_exploitation_reported(_entry(words))
