"""Continuous collection: due selection, change detection, conditional requests, and nothing marked processed before it is saved."""
from datetime import datetime, timezone

from intelligence.ingestion import continuous as c
from intelligence.models import IntelligenceItem, SourceHealth, SourceRecord

NOW = 1_800_000_000.0


def source(name="Feed", category="media", sid="s1", kind="rss"):
    return SourceRecord(source_id=sid, source_name=name, category=category, priority_rank=3, url="https://example.org/feed", source_type=kind,
                        jurisdiction="AU", confidence_weight=0.7, active=True, rss_url="https://example.org/feed", api_endpoint=None,
                        notes=None, content_expectation="continuous")


def item(title="A", summary="x"):
    return IntelligenceItem(source_id="s1", source_name="Feed", source_category="media", source_priority=3, source_confidence_weight=0.7,
                            raw_title=title, raw_summary=summary, canonical_url=f"https://example.org/{title}",
                            published_at=datetime(2026, 12, 4, tzinfo=timezone.utc), collected_at=datetime.now(timezone.utc))


def tick(state, items, now, lost=0, not_modified=False):
    seen = []

    def collect(sources):
        health = SourceHealth(source_id="s1", source_name="Feed", checked_at=datetime.now(timezone.utc), status="ok",
                              items_retrieved=len(items), not_modified=not_modified)
        return ([] if not_modified else list(items)), [health]

    def process(batch, store, since, failed=None):
        seen.extend(batch)
        return batch, batch

    stats = c.run_tick(None, [source()], lambda ranked, store: (len(ranked) - lost, lost), collect=collect, process=process, state=state,
                       now=now)
    return stats, seen


def test_only_changed_content_is_processed_and_first_and_last_seen_persist(tmp_path):
    state = c.State(str(tmp_path))
    stats, processed = tick(state, [item()], NOW)
    assert (stats["new"], len(processed)) == (1, 1)
    stats, processed = tick(state, [item()], NOW + 7200)
    assert (stats["unchanged"], processed) == (1, [])
    stats, processed = tick(state, [item(summary="changed"), item("B")], NOW + 14400)
    assert (stats["new"], stats["updated"], len(processed)) == (1, 1, 2)
    first, last, versions = c.State(str(tmp_path)).db.execute("select first_seen, last_seen, versions from item order by first_seen").fetchone()
    assert (first, last, versions) == (NOW, NOW + 14400, 2)


def test_a_source_is_not_due_again_until_its_interval_has_passed_even_after_a_restart(tmp_path):
    tick(c.State(str(tmp_path)), [item()], NOW)
    assert c.State(str(tmp_path)).due([source()], NOW + 600) == []
    assert c.State(str(tmp_path)).due([source()], NOW + c.NEWS * 60 + 200)


def test_unsaved_items_are_not_remembered(tmp_path):
    state = c.State(str(tmp_path))
    tick(state, [item()], NOW, lost=1)
    stats, processed = tick(state, [item()], NOW + 86400)
    assert (stats["new"], len(processed)) == (1, 1)


def test_not_modified_keeps_items_seen_and_costs_no_processing(tmp_path):
    state = c.State(str(tmp_path))
    tick(state, [item()], NOW)
    stats, processed = tick(state, [item()], NOW + 7200, not_modified=True)
    assert (stats["not_modified"], processed) == (1, [])
    assert state.db.execute("select last_seen from item").fetchone()[0] == NOW + 7200


def test_validators_are_used_only_during_a_tick_and_refusals_wait_a_day(tmp_path):
    assert c.request_headers(source()) == {} and c.is_unchanged(source(), False, None, b"x") is False
    state = c.State(str(tmp_path))
    state.schedule(source(), ok=False, changed=False, count=0, now=NOW, refused=True)
    assert state.due([source()], NOW + c.MAX_BACKOFF - 600) == []


def test_intervals_follow_what_the_source_is():
    assert c.interval_minutes(source(category="cloud_technology")) == c.STATUS
    assert c.interval_minutes(source(category="regulatory")) == c.OFFICIAL
    assert c.interval_minutes(source(category="regulatory", kind="scrape")) == c.PAGE
    assert c.interval_minutes(source("iTnews", category="cybersecurity")) == c.NEWS


def test_one_source_that_cannot_be_saved_neither_holds_back_the_others_nor_is_marked_processed(tmp_path):
    state = c.State(str(tmp_path))
    good, bad = source("Good", sid="g"), source("Bad", sid="b")

    def collect(sources):
        items, health = [], []
        for s in sources:
            one = item(s.source_name)
            one.source_id = s.source_id
            items.append(one)
            health.append(SourceHealth(source_id=s.source_id, source_name=s.source_name, checked_at=datetime.now(timezone.utc), status="ok"))
        return items, health

    def process(batch, store, since, failed=None):
        if any(i.source_id == "b" for i in batch):
            raise ValueError("bad item")
        return batch, batch

    stats = c.run_tick(None, [good, bad], lambda ranked, s: (len(ranked), 0), collect=collect, process=process, state=state, now=NOW)
    assert (stats["unsaved_sources"], stats["stored"]) == (1, 1)
    assert [r[0] for r in state.db.execute("select source_id from item")] == ["g"]
    assert state.due([good, bad], NOW + 600) == []                      # both scheduled: no ten-minute retry loop
    assert len(state.due([good, bad], NOW + c.NEWS * 60 + 200)) == 2


def test_validators_belong_to_the_ticks_own_source_object(tmp_path):
    mine, other = source(), source()
    c._arm(c.State(str(tmp_path)), [(mine, "s1 u")], NOW)
    assert c.is_unchanged(other, False, None, b"newer") is False and id(other) not in c._seen
    c._active.clear()


def test_timeouts_are_retried_and_only_refusals_wait_a_day():
    assert c._REFUSAL.search("HTTP Error 403: Forbidden") and c._REFUSAL.search("robots: disallowed for GPTBot; not fetched")
    assert not c._REFUSAL.search("robots: unreadable (status None); not fetched") and not c._REFUSAL.search("The read operation timed out")


def test_only_a_damaged_state_file_is_moved_aside(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setenv(c.STATE_DIR_ENV, str(tmp_path))
    c.State().commit()
    assert not c.set_aside_if_damaged(sqlite3.OperationalError("database is locked"))
    assert (tmp_path / "state.db").exists()
    assert c.set_aside_if_damaged(sqlite3.DatabaseError("database disk image is malformed"))
    assert not (tmp_path / "state.db").exists()


def test_source_health_records_what_was_retrieved(monkeypatch):
    from intelligence import collection_permissions as permissions
    from intelligence.ingestion.base_adapter import BaseSourceAdapter

    class Two(BaseSourceAdapter):
        def collect(self):
            return [item("A long enough headline"), item("Another long enough headline")]

    monkeypatch.setattr(permissions, "refusal", lambda source: "")
    _, health = Two(source()).run()
    assert health.items_retrieved == 2 and health.latency_ms is not None
