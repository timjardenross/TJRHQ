"""PDB_P3_CONTINUOUS_UNMETERED: unmetered collection cannot bypass publisher verification.

An item that needs original-publisher verification and does not have it is not saved, so no reader of stored events can see it, and a
later sweep does not mistake it for a duplicate. Fakes only: the event table is a list, collection and the page fetch are stubbed.
"""
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from intelligence import original_publisher as op
from intelligence import scheduler
from intelligence.ingestion import collection_engine, continuous, publisher_verification
from intelligence.models import IntelligenceItem
from intelligence.persistence import intelligence_store as store

FLAG = "PDB_P3_CONTINUOUS_UNMETERED"
TITLE = "Telstra outage cuts mobile and internet services to 20,000 customers across Victoria"
SUMMARY = "Major outage: 20,000 customers without phone, internet and payment services"
PAGE = {"url": "https://www.abc.net.au/news/story", "metadata": {"article:published_time": "2026-01-01T09:00:00+10:00"}}


def item(source="Google News - Telstra", title=TITLE + " - ABC News", url="https://news.google.com/rss/articles/A1"):
    return IntelligenceItem(source_id=source, source_name=source, source_priority=1, source_confidence_weight=0.9, source_category="media",
                            raw_title=title, raw_summary=SUMMARY, canonical_url=url, published_at=datetime.now(UTC),
                            collected_at=datetime.now(UTC))


@pytest.fixture
def world(monkeypatch):
    """The real classify/de-duplicate/filter/rank/enrich/save pipeline over an in-memory event table."""
    rows, alerts, fetched, items = [], [], [], [item()]

    def post(table, row, on_conflict=None):
        rows.append({**row, "event_id": f"id{len(rows)}"})
        return rows[-1]

    def fetch(url, timeout):
        fetched.append(url)
        return PAGE

    monkeypatch.setattr(store, "_post", post)
    monkeypatch.setattr(store, "_existing_rows", lambda column, values: {
        v: [r for r in rows if r.get(column) == v] for v in values if any(r.get(column) == v for r in rows)})
    monkeypatch.setattr(store, "event_title_date_exists", lambda *a: False)
    monkeypatch.setattr(store, "_publish_core_event", lambda *a, **k: alerts.append(a))
    monkeypatch.setattr(store, "_maybe_push_outage_alert", lambda *a, **k: alerts.append(a))
    monkeypatch.setattr(store, "load_source_registry", lambda: [object()])
    monkeypatch.setattr(scheduler, "_SHADOW_MODE_SCORING", False)
    monkeypatch.setattr(scheduler, "_select_intraday_media_sources", lambda sources: sources)
    monkeypatch.setattr(scheduler, "_excluding_firecrawl_fetch_sources", lambda sources: [item()])
    monkeypatch.setattr(scheduler, "_record_heartbeat", lambda *a, **k: None)
    monkeypatch.setattr(collection_engine, "collect_all", lambda sources=None: ([replace(i) for i in items], []))
    monkeypatch.setattr(publisher_verification, "_firecrawl_fetcher", fetch)
    monkeypatch.setattr(publisher_verification, "_db_day_count", lambda day: 0)
    monkeypatch.setattr(publisher_verification, "_budget_pct_used", lambda: 0.0)
    monkeypatch.setattr(publisher_verification.permissions, "independent_fetch_allowed", lambda: True)
    monkeypatch.setenv(op.FLAG, "1")
    monkeypatch.setenv("INTEL_PROVENANCE_COLUMNS", "1")
    monkeypatch.setenv(FLAG, "1")
    publisher_verification.reset_state()
    yield {"rows": rows, "alerts": alerts, "fetched": fetched, "items": items, "monkeypatch": monkeypatch}
    publisher_verification.reset_state()


def tick(world):
    """One run of the real continuous job; the tick's due-source bookkeeping is replaced, its processing and save step are not."""
    out = {}

    def run_tick(target, sources, save, **kwargs):
        _, ranked = collection_engine.process_collected([replace(i) for i in world["items"]], target, datetime(2000, 1, 1, tzinfo=UTC))
        out["saved"], out["lost"] = save(ranked, target)
        return {"due": 0}

    world["monkeypatch"].setattr(continuous, "run_tick", run_tick)
    world["monkeypatch"].setattr(scheduler, "_continuous_paused_until", None)
    scheduler._continuous_collection_job()
    return out


def sweep():
    scheduler._intraday_media_collection_job()


def titles(world):
    return [r["raw_title"] for r in world["rows"]]


def test_tick_does_not_save_an_unverified_item_and_a_later_sweep_verifies_it(world):
    assert tick(world) == {"saved": 0, "lost": 0}              # held, not a failed save: no retry storm, no failed heartbeat
    assert world["rows"] == [] and world["alerts"] == [] and world["fetched"] == []
    sweep()
    assert len(world["fetched"]) == 1 and len(world["rows"]) == 1
    assert world["rows"][0]["score_provenance"]["publisher_verification"]["publisher_url"] == PAGE["url"]


def test_flag_off_is_unchanged(world):
    world["monkeypatch"].delenv(FLAG)
    world["monkeypatch"].setattr(publisher_verification, "_budget_pct_used", lambda: 100.0)      # verification does not run
    sweep()
    assert len(world["rows"]) == 1


def test_items_not_needing_verification_are_saved_by_a_tick(world):
    world["items"][:] = [item("VicEmergency", "Emergency Warning: bushfire, leave now, power outage in Victoria",
                              "https://emergency.vic.gov.au/w/1"),
                         item("Telstra Newsroom", TITLE, "https://www.telstra.com.au/news/1")]
    assert tick(world)["saved"] == 2
    assert len(world["rows"]) == 2


@pytest.mark.parametrize("target, value", [
    ("_budget_pct_used", lambda: 100.0),                                            # budget reserved
    ("_firecrawl_fetcher", lambda url, timeout: None),                              # nothing came back
    ("_firecrawl_fetcher", lambda url, timeout: (_ for _ in ()).throw(OSError())),  # fetch failed
    ("_db_day_count", lambda day: 999),                                             # day cap
])
def test_a_sweep_that_does_not_verify_keeps_it_withheld(world, target, value):
    world["monkeypatch"].setattr(publisher_verification, target, value)
    sweep()
    sweep()
    assert world["rows"] == [] and world["alerts"] == []


def test_verification_unavailable_under_a_restriction_keeps_it_withheld(world):
    world["monkeypatch"].setattr(publisher_verification.permissions, "independent_fetch_allowed", lambda: False)
    sweep()
    assert world["rows"] == []


def test_nothing_is_withheld_when_verification_is_switched_off(world):
    world["monkeypatch"].setenv(op.FLAG, "0")
    tick(world)
    assert len(world["rows"]) == 1


def test_unreadable_state_is_withheld_and_other_sources_are_not(world):
    class Broken:
        source_name, suppressed = "Google News - x", False

        def __getattr__(self, name):
            raise RuntimeError(name)

    class Official(Broken):
        source_name = "VicEmergency"

    official = Official()
    assert publisher_verification.release([Broken(), official]) == [official]


def test_save_event_itself_refuses_a_pending_item(world):
    _, ranked = collection_engine.process_collected(world["items"], store, datetime(2000, 1, 1, tzinfo=UTC))
    assert store.save_event(ranked[0]) is None
    assert world["rows"] == []


def test_the_morning_brief_does_not_use_a_pending_item(world):
    from intelligence.brief import brief_generator

    seen = []

    def stop(ranked, limit):
        seen.extend(ranked)
        raise StopIteration

    world["monkeypatch"].setattr(brief_generator, "collect_all", collection_engine.collect_all)
    world["monkeypatch"].setattr(brief_generator, "top_events", stop)
    world["monkeypatch"].setattr(brief_generator.morning_cycle, "get_status", lambda: None)
    world["monkeypatch"].setattr(brief_generator.external_domains, "fetch_health_signals", lambda: _NoSignals())
    world["monkeypatch"].setattr(brief_generator.external_domains, "fetch_emergency_alerts", lambda: _NoSignals())
    world["items"].append(item("Telstra Newsroom", "Telstra network outage in Victoria", "https://www.telstra.com.au/news/1"))
    with pytest.raises(StopIteration):
        generator = brief_generator.BriefGenerator.__new__(brief_generator.BriefGenerator)
        generator.trigger_type = "test"
        generator.generate()
    assert [e.source_name for e in seen] == ["Telstra Newsroom"]


class _NoSignals:
    signals: tuple = ()
