"""The drafted source entries: disabled, https, existing collector, and parsed by it. Made-up feeds; no network."""

import io
import re
from pathlib import Path

import pytest

from intelligence.ingestion import rss_adapter
from intelligence.models import SourceRecord

SQL = (Path(__file__).parents[1] / "scripts" / "source_recovery_20261129.sql").read_text()
ROW = re.compile(r"\('([^']+)', '(\w+)', (\d), '(https://[^']+)', '(https://[^']+)',\s*'(\w+)', '(\w+)', (true|false), '(\w+)'")
ROWS = ROW.findall(SQL)
FEED = (b'<?xml version="1.0"?><rss version="2.0"><channel><title>made up</title><link>https://example.invalid/</link>'
        b"<item><title>Made-up payments notice</title><link>https://example.invalid/a</link><description>Invented.</description>"
        b"<pubDate>Mon, 23 Nov 2026 01:00:00 GMT</pubDate></item></channel></rss>")


def test_four_entries_all_disabled_and_on_the_existing_collector():
    assert len(ROWS) == 4
    assert all(row[5] == "rss" and row[7] == "false" and row[8] == "intermittent" for row in ROWS)
    assert "NOT EXECUTED" in SQL and "active = true" not in SQL.split("-- Enable one")[0]


@pytest.mark.parametrize("row", ROWS, ids=[row[0] for row in ROWS])
def test_the_existing_collector_reads_each_entry(row, monkeypatch):
    name, category, rank, url, feed, kind, jurisdiction, *_ = row

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    asked = []
    monkeypatch.setattr("urllib.request.urlopen", lambda request, **k: asked.append(request.full_url) or Reply(FEED))
    source = SourceRecord(source_id="made-up", source_name=name, category=category, priority_rank=int(rank), url=url, source_type=kind,
                          jurisdiction=jurisdiction, confidence_weight=0.8, active=False, rss_url=feed)
    items = rss_adapter.RSSAdapter(source).collect()
    assert asked == [feed]
    assert [(i.raw_title, i.canonical_url) for i in items] == [("Made-up payments notice", "https://example.invalid/a")]
    assert items[0].published_at is not None
