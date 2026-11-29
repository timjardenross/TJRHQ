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


@pytest.mark.parametrize("name,rows", [("source_recovery_20261129.sql", 4), ("source_recovery_legislation_20261129.sql", 1),
                                       ("source_recovery_nz_20261129.sql", 2)])
def test_rollback_removes_only_rows_this_script_inserted(name, rows):
    sql = (Path(__file__).parents[1] / "scripts" / name).read_text()
    tag = f"[{name.removesuffix('.sql')}]"
    body, rollback = sql.split("-- Rollback:")
    assert body.count(tag) == rows                                    # every inserted row is marked, and only inserted rows can be
    assert f"position('{tag}' in r.notes) > 0" in rollback and "source_name" not in rollback
    assert "active = false" in rollback and "not exists (select 1 from intelligence_events e where e.source_id = r.source_id)" in rollback


def test_nz_entries_are_disabled_rss_rows():
    rows = ROW.findall((Path(__file__).parents[1] / "scripts" / "source_recovery_nz_20261129.sql").read_text())
    assert [(r[0], r[5], r[7], r[8]) for r in rows] == [("MetService NZ CAP Warnings", "rss", "false", "intermittent"),
                                                        ("GeoNet NZ Quake CAP", "rss", "false", "intermittent")]


def test_headline_ai_mode_needs_the_row_first_and_a_deleted_named_row_stops_everything(monkeypatch):
    from types import SimpleNamespace

    from intelligence import collection_permissions as permissions

    names = [row[0] for row in ROWS]
    registry = [SimpleNamespace(source_id=f"id-{n}", source_name=name, url=None, rss_url=None, api_endpoint=None) for n, name in enumerate(names)]
    monkeypatch.setattr(permissions, "_registry", lambda: registry)
    monkeypatch.setenv(permissions.ENV, ",".join(f"{name}=metadata+ai" for name in names))
    permissions.forget_registry()
    assert permissions.unmatched() == []
    assert all(permissions.is_metadata_only(name) and permissions.ai_permitted(name) for name in names)
    del registry[0]                                                    # the row goes while its entry stays
    permissions.forget_registry()
    assert permissions.unmatched() and permissions.is_metadata_only("any other source") and not permissions.ai_permitted("any other source")
    permissions.forget_registry()
