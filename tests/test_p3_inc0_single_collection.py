"""PDB_P3_SINGLE_MORNING_COLLECTION: the morning brief reuses the 06:00 sweep instead of collecting again, retries only what failed,
and still collects for itself when there is no completed sweep. Offline; the store, collector and model are all replaced.
"""
import urllib.request
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from intelligence import scheduler
from intelligence.brief import brief_generator as bg
from intelligence.brief import collection_handoff as handoff
from intelligence.brief import morning_cycle
from intelligence.brief.external_domains import DomainFetchResult
from intelligence.models import RankedEvent, SourceHealth, SourceRecord
from intelligence.persistence import intelligence_store

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def event(n, score=0.5):
    return RankedEvent(event_id=f"e{n}", source_id="s1", source_name="Invented Source", source_priority=2, source_confidence_weight=1.0,
                       source_category="regulatory", raw_title=f"Invented item {n}", raw_summary="Invented summary.",
                       canonical_url=f"https://example.org/{n}", published_at=NOW, collected_at=NOW, dedup_hash=f"h{n}",
                       event_type="cyber", geography="AU", sector="banking", operational_relevance=0.7, customer_impact="low",
                       banking_relevance="low", cps230_relevance=False, dependency_risk=False, confidence=0.8, rank_score=score)


def health(sid, status="ok", message=None):
    return SourceHealth(source_id=sid, source_name=sid, checked_at=NOW, status=status, error_message=message)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def refuse(*a, **k):
        raise OSError("offline test")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(handoff, "_last", None)
    monkeypatch.setattr(handoff, "_running", None)
    monkeypatch.delenv(handoff.FLAG, raising=False)


def run_sweep(monkeypatch, events, records, unsaved=()):
    """The real daily job with collection, processing and storage replaced."""
    store = {name: MagicMock() for name in ("save_event",)}
    store["save_event"].side_effect = lambda e, **k: None if e in unsaved else f"db-{e.event_id}"
    monkeypatch.setattr(intelligence_store, "save_event", store["save_event"])
    monkeypatch.setattr("intelligence.ingestion.collection_engine.collect_all", lambda *a, **k: ([], records))
    monkeypatch.setattr("intelligence.ingestion.collection_engine.process_collected", lambda *a, **k: (events, events))

    def enrich(ranked, target, **kwargs):
        saved = [target.save_event(e) for e in ranked]
        return {"canonical": len([s for s in saved if s]), "duplicate": 0, "failed": saved.count(None)}

    monkeypatch.setattr("intelligence.ingestion.phase_a_enrichment.enrich_and_save", enrich)
    monkeypatch.setattr(scheduler, "_record_heartbeat", lambda *a, **k: None)
    monkeypatch.setattr(scheduler, "_annotate_publisher_verification", lambda ranked: None)
    monkeypatch.setattr(scheduler, "_run_incident_alerts", lambda source: None)
    scheduler._daily_collection_job()


def generate(monkeypatch, collected, collect, registry=()):
    store = MagicMock()
    store.filter_unpersisted_events.side_effect = lambda events: events
    store.save_event.return_value = "db-new"
    store.save_brief.return_value = "brief-1"
    store.load_latest_brief.return_value = None
    store.load_source_registry.return_value = list(registry)
    llm = MagicMock()
    llm.return_value.generate.return_value = (None, None)
    monkeypatch.setattr(bg, "store", store)
    monkeypatch.setattr(bg, "LLMProvider", llm)
    monkeypatch.setattr(bg, "collect_all", collect)
    monkeypatch.setattr(bg, "process_collected", lambda items, *a, **k: ([event(9, 0.9)], [event(9, 0.9)]) if items else ([], []))
    monkeypatch.setattr(bg.morning_cycle, "get_status", lambda: None)
    for name, domain in (("fetch_health_signals", "health"), ("fetch_emergency_alerts", "emergency")):
        monkeypatch.setattr(bg.external_domains, name, lambda d=domain: DomainFetchResult(domain=d, available=True, signals=[]))
    return bg.BriefGenerator().generate(collected=collected), store


def test_flag_off_the_sweep_hands_over_nothing(monkeypatch):
    run_sweep(monkeypatch, [event(1)], [health("s1")])
    assert handoff.get(morning_cycle.cycle_id_for()) is None and handoff._running is None


def test_brief_reuses_the_sweep_and_does_not_collect_or_resave(monkeypatch):
    monkeypatch.setenv(handoff.FLAG, "1")
    events = [event(1), event(2)]
    run_sweep(monkeypatch, events, [health("s1")])
    held = handoff.get(morning_cycle.cycle_id_for())
    collect = MagicMock(side_effect=AssertionError("collected twice"))
    brief, store = generate(monkeypatch, held, collect)
    collect.assert_not_called()
    store.save_event.assert_not_called()
    assert (brief.sources_checked, brief.events_evaluated, brief.events_included) == (1, 2, 2)
    store.link_events_to_brief.assert_called_once_with(["db-e1", "db-e2"], "brief-1")
    assert brief.coverage["sources_retried"] == 0 and brief.coverage["collection_reused_from"]


def test_only_failed_sources_are_asked_again_and_never_refused_or_exhausted_ones(monkeypatch):
    monkeypatch.setenv(handoff.FLAG, "1")
    records = [health("s1"), health("slow", "failed", "The read operation timed out"), health("shut", "failed", "HTTP Error 403: x"),
               health("spent", "failed", "firecrawl has reached its safe ceiling"),
               health("paid", "failed", "firecrawl is exhausted (HTTP 402 payment required)")]
    unsaved = [event(2)]
    run_sweep(monkeypatch, [event(1), *unsaved], records, unsaved=unsaved)
    registry = [SourceRecord(source_id=r.source_id, source_name=r.source_id, category="media", priority_rank=3, url="https://example.org",
                             source_type="rss", jurisdiction="AU", confidence_weight=0.7, active=True) for r in records]
    collect = MagicMock(return_value=([object.__new__(type("Item", (), {"collected_at": NOW}))], [health("slow")]))
    brief, store = generate(monkeypatch, handoff.get(morning_cycle.cycle_id_for()), collect, registry)
    assert [s.source_id for s in collect.call_args.kwargs["sources"]] == ["slow"]
    assert (brief.sources_checked, brief.sources_failed, brief.coverage["sources_retried"]) == (5, 3, 1)
    # the retried source's new item and the one the sweep could not save are saved by the brief; the saved one is not
    assert [c.args[0].event_id for c in store.save_event.call_args_list] == ["db-new", "db-new"]     # each now carries its stored key


def test_no_handover_after_a_failed_sweep_another_day_or_when_old(monkeypatch):
    monkeypatch.setenv(handoff.FLAG, "1")
    run_sweep(monkeypatch, [event(1)], [health("s1")])
    today = morning_cycle.cycle_id_for()
    assert handoff.get("2000-01-01") is None
    assert handoff.get(today, datetime.now(UTC) + handoff.MAX_AGE + timedelta(minutes=1)) is None
    monkeypatch.setattr("intelligence.ingestion.collection_engine.collect_all", MagicMock(side_effect=RuntimeError("down")))
    scheduler._daily_collection_job()
    assert handoff.get(today) is None and not handoff.in_progress(today)


def readiness_job(monkeypatch):
    jobs = {}

    class FakeScheduler:
        def add_job(self, func, *args, id=None, **kwargs):
            jobs[id] = func

        def start(self):
            pass

    monkeypatch.setattr("apscheduler.schedulers.blocking.BlockingScheduler", FakeScheduler)
    monkeypatch.setattr(scheduler, "_seed_operational_patterns", lambda: None)
    scheduler._start_scheduler()
    return jobs["or_intelligence_brief"]


@pytest.mark.parametrize("flag, running, cutoff, held, expected", [
    (None, True, False, True, [{}]),                # off: as before
    ("1", False, False, True, [{"reuse": True}]),
    ("1", True, False, False, []),                  # sweep still saving: wait
    ("1", True, True, False, [{}]),                 # cutoff reached: collect (recovery)
    ("1", False, False, False, [{}]),               # restart or failed sweep: collect (recovery)
])
def test_readiness_job(monkeypatch, flag, running, cutoff, held, expected):
    if flag:
        monkeypatch.setenv(handoff.FLAG, flag)
    today = morning_cycle.cycle_id_for()
    calls = []
    status = morning_cycle.MorningCycleStatus(today, "ok", None, True, cutoff, False, None)
    monkeypatch.setattr(morning_cycle, "in_morning_window", lambda: True)
    monkeypatch.setattr(morning_cycle, "get_status", lambda: status)
    monkeypatch.setattr(intelligence_store, "brief_exists_for_cycle", lambda cycle: False)
    monkeypatch.setattr(handoff, "_running", today if running else None)
    if held:
        monkeypatch.setattr(handoff, "_last", handoff.Collected(today, datetime.now(UTC), [], [], [], [], {}))

    def run_once(period_days=None, trigger="on_demand", **kwargs):
        calls.append({"reuse": True} if kwargs.get("collected") else {})
        return MagicMock(brief_id="b" * 12, overall_risk="GREEN")

    monkeypatch.setattr(scheduler, "run_once", run_once)
    readiness_job(monkeypatch)()
    assert calls == expected
