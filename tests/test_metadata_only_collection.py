"""Metadata-only permission: title, link, dates and source identity. No summary or body may reach storage or AI processing.
SYNTHETIC; no network."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from intelligence import brief_evidence as be
from intelligence import brief_themes as bt
from intelligence import captains_brief as cb
from intelligence import collection_permissions as perm
from intelligence.classification.classifier import classify
from intelligence.ingestion import collection_engine, publisher_verification
from intelligence.ingestion.base_adapter import BaseSourceAdapter
from intelligence.models import IntelligenceItem, SourceRecord
from intelligence.persistence import intelligence_store as store
from intelligence.ranking.ranker import rank
from intelligence.watchlist import webhook_queue

SECRET = "RESTRICTED-BODY-TEXT customers lost access to CVE-2026-0001"
NOW = datetime(2026, 11, 29, 1, tzinfo=timezone.utc)
ENV = perm.ENV


def source(name="Example Wire", **over):
    base = {"source_id": "src-1", "source_name": name, "source_type": "rss", "category": "media", "priority_rank": 2,
            "confidence_weight": 0.8, "url": "https://wire.example/", "rss_url": "https://wire.example/rss", "api_endpoint": None, "jurisdiction": "AU", "active": True}
    base.update(over)
    fields = SourceRecord.__dataclass_fields__
    return SourceRecord(**{k: v for k, v in base.items() if k in fields})


class Adapter(BaseSourceAdapter):
    def collect(self):
        return [self._make_item("Harbour Bank outage", SECRET, "https://wire.example/a", NOW,
                                provenance={"published_at_basis": "feed", "excerpt": SECRET})]


def direct_item(name="Example Wire"):
    return IntelligenceItem(source_id="src-1", source_name=name, source_priority=2, source_confidence_weight=0.8, source_category="media",
                            raw_title="Harbour Bank outage", raw_summary=SECRET, canonical_url="https://wire.example/a",
                            published_at=NOW, collected_at=NOW, provenance={"published_at_basis": "feed", "excerpt": SECRET})


def leaks(value) -> bool:
    return "RESTRICTED" in json.dumps(value, default=str)


@pytest.fixture
def restricted(monkeypatch):
    monkeypatch.setenv(ENV, "Example Wire")


@pytest.mark.parametrize("setting", ["Example Wire", " example wire ,Other", "src-1"])
def test_the_adapter_never_produces_restricted_text(monkeypatch, setting):
    monkeypatch.setenv(ENV, setting)
    (item,) = Adapter(source()).collect()
    assert item.raw_summary is None and not leaks(item.__dict__)
    assert (item.raw_title, item.canonical_url, item.published_at) == ("Harbour Bank outage", "https://wire.example/a", NOW)
    assert item.provenance == {"published_at_basis": "feed"}
    event = classify(item)
    assert not leaks(event.__dict__) and event.affected_cves == []


def test_permitted_sources_are_unchanged(monkeypatch):
    for setting in ("", "Other Source"):
        monkeypatch.setenv(ENV, setting)
        (item,) = Adapter(source()).collect()
        assert item.raw_summary == SECRET


def test_collection_strips_an_adapter_that_builds_items_itself(restricted, monkeypatch):
    class Own(BaseSourceAdapter):
        def collect(self):
            return [direct_item()]
    monkeypatch.setitem(collection_engine._ADAPTER_MAP, "rss", Own)
    monkeypatch.setattr(store, "save_source_health_batch", lambda *_: None)
    monkeypatch.setenv("INTELLIGENCE_PAUSED_SOURCES", "none")
    items, _ = collection_engine.collect_all([source()])
    assert items and not leaks([i.__dict__ for i in items])


def test_storage_refuses_restricted_text_from_any_caller(restricted, monkeypatch):
    posted = []
    monkeypatch.setattr(store, "_post", lambda table, row, **_: posted.append(row) or None)
    (event,) = rank([classify(direct_item())])
    store.save_event(event, ori={"organisation": "x", "executive_relevance": SECRET, "regulatory_topic": SECRET},
                     phase_a={"score_provenance": {"method": "heuristic"}})
    assert posted and posted[0]["raw_summary"] is None and not leaks(posted)


def test_the_original_page_is_never_fetched_for_a_restricted_source(restricted):
    (event,) = rank([classify(direct_item())])
    assert publisher_verification._candidates([event], NOW, set()) == []


def test_a_watch_notification_is_not_written_to_disk(restricted, monkeypatch, tmp_path):
    monkeypatch.setattr(webhook_queue, "QUEUE_DIR", tmp_path)
    monkeypatch.setattr(perm, "restricted_urls", lambda: frozenset({"https://wire.example/"}))
    webhook_queue.append_signal("changedetection", {"url": "https://wire.example/", "title": "Change", "summary": SECRET,
                                                    "message": SECRET})
    (line,) = (tmp_path / "changedetection.jsonl").read_text().splitlines()
    assert "RESTRICTED" not in line and json.loads(line)["title"] == "Change"


# ── text stored before the permission changed never reaches products or AI ──

def stored(name, source_id="src-1"):
    return {"event_id": "e1", "source_id": source_id, "raw_title": "Harbour Bank outage", "raw_summary": SECRET,
            "enriched_summary": SECRET, "canonical_url": "https://wire.example/a", "collected_at": NOW.isoformat(),
            "published_at": NOW.isoformat(), "geography": "Australia", "intelligence_source_registry": {"source_name": name}}


def test_every_reader_masks_earlier_text(restricted, monkeypatch):
    table = [stored("Example Wire")]
    get = lambda _t, q="": table if "offset" not in q or "offset=0" in q else []
    assert not leaks(be.load_events(get, hours=24, now=NOW))
    assert not leaks(bt.load_reports(get, now=NOW))
    monkeypatch.setattr(cb, "_sb_request", lambda *a, **k: [dict(r) for r in table])
    assert not leaks(cb._get_recent_signals())
    monkeypatch.setattr(store, "_get", lambda *a, **k: [dict(r) for r in table])
    assert not leaks(store.load_recent_events(days=7))


def test_a_row_whose_source_cannot_be_identified_is_masked(restricted, monkeypatch):
    monkeypatch.setattr(perm, "_source_names", dict)
    row = {"event_id": "e1", "raw_summary": SECRET}
    assert not leaks(perm.mask_rows([row]))
    named = stored("Open Source", "src-2")
    assert perm.mask_rows([named])[0]["raw_summary"] == SECRET


def test_nothing_is_masked_when_no_source_is_restricted(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    assert perm.mask_rows([{"raw_summary": SECRET}])[0]["raw_summary"] == SECRET


def test_an_unmatched_setting_is_reported(restricted, caplog):
    perm.check_configured([SimpleNamespace(source_id="src-9", source_name="Something Else")])
    assert "Example Wire".casefold() in caplog.text.casefold()


def test_stored_text_is_withheld_from_analysis_and_exports(restricted, monkeypatch):
    from intelligence import intel_products_job as job
    from intelligence.workflow import service
    monkeypatch.setattr(perm, "_source_names", lambda: {"src-1": "Example Wire"})
    row = {"event_id": "e1", "source_id": "src-1", "raw_title": "Harbour Bank outage", "raw_summary": SECRET, "published_at": None}
    assert not leaks(service._signal_from_event(dict(row)))

    def getter(table, query):
        if table == "intelligence_source_registry":
            return [{"source_id": "src-1", "source_name": "Example Wire"}]
        return [dict(row)] if "published_at=is.null" in query and "offset" not in query else []
    out = job.fetch_rows(NOW, getter=getter)
    assert out and not leaks(out)
