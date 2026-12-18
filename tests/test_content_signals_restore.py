"""content_signals restore: insert-only writer, fail-closed terms gate in the read, converter encoding, failed-count alert,
and identity template / identity_roles.sql consistency. Pure: no network, no database."""
import io
import json
import re
from pathlib import Path

import pytest

from core.content import signal_opportunity_converter as conv
from intelligence import content_intelligence_service as cis
from intelligence import (
    scheduler,  # module-level: the import is slow and must not count against a single test
)

OPS = Path(__file__).resolve().parent.parent / "deploy" / "intel-storage" / "operational"


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _capture(monkeypatch, body=b"[]"):
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["method"] = req.get_method()
        seen["url"] = req.full_url
        seen["headers"] = dict(req.header_items())
        return _Resp(body)

    monkeypatch.setattr(cis, "_SUPABASE_URL", "https://example.invalid")
    monkeypatch.setattr(cis, "_SUPABASE_KEY", "k")
    monkeypatch.setattr(cis.urllib.request, "urlopen", fake_urlopen)
    return seen


# ---- insert-only writer ----
def test_insert_only_header_and_verb(monkeypatch):
    seen = _capture(monkeypatch, b'[{"event_id_text":"e1"}]')
    assert cis._post("content_signals", {"event_id_text": "e1"}, on_conflict="event_id_text", insert_only=True) == {"event_id_text": "e1"}
    assert seen["method"] == "POST"
    assert "resolution=ignore-duplicates" in seen["headers"]["Prefer"]
    assert "merge-duplicates" not in seen["headers"]["Prefer"]
    assert "on_conflict=event_id_text" in seen["url"]


def test_default_post_still_merges(monkeypatch):
    seen = _capture(monkeypatch)
    cis._post("other", {"a": 1}, on_conflict="a")
    assert "merge-duplicates" in seen["headers"]["Prefer"]


def test_duplicate_is_distinct_from_failure(monkeypatch):
    _capture(monkeypatch, b"[]")
    assert cis._post("content_signals", {"event_id_text": "e1"}, insert_only=True) == {}


def test_refused_insert_returns_none(monkeypatch):
    def refuse(req, timeout=None):
        raise OSError("HTTP Error 403: Forbidden")
    monkeypatch.setattr(cis, "_SUPABASE_URL", "https://example.invalid")
    monkeypatch.setattr(cis, "_SUPABASE_KEY", "k")
    monkeypatch.setattr(cis.urllib.request, "urlopen", refuse)
    assert cis._post("content_signals", {"event_id_text": "e1"}, insert_only=True) is None


# ---- terms gate ----
def test_unreadable_terms_list_fails_closed(monkeypatch):
    def boom(req, timeout=None):
        raise OSError("down")
    monkeypatch.setattr(cis, "_SUPABASE_URL", "https://example.invalid")
    monkeypatch.setattr(cis, "_SUPABASE_KEY", "k")
    monkeypatch.setattr(cis.urllib.request, "urlopen", boom)
    called = []
    monkeypatch.setattr(cis, "_get", lambda p: called.append(p) or [])
    with pytest.raises(OSError):
        cis.ContentIntelligenceService().score_and_persist()
    assert not called  # no event read happened


def test_no_reviewed_sources_scores_nothing(monkeypatch):
    monkeypatch.setattr(cis, "_load_approved_source_ids_strict", lambda: set())
    monkeypatch.setattr(cis, "_get", lambda p: pytest.fail("events must not be read"))
    assert cis.ContentIntelligenceService().score_and_persist() == 0


def test_gate_is_in_the_event_query(monkeypatch):
    paths = []
    monkeypatch.setattr(cis, "_get", lambda p: paths.append(p) or [])
    cis._fetch_reviewed_events("2026-01-01T00%3A00%3A00%2B00%3A00", {"s2", "s1"})
    assert len(paths) == 1
    assert "source_id=in.(s1,s2)" in paths[0]
    assert "suppressed=eq.false" in paths[0] and "limit=500" in paths[0]


def test_many_sources_are_chunked_and_capped(monkeypatch):
    paths = []

    def fake(p):
        paths.append(p)
        n = len(paths)
        return [{"event_id": f"{n}-{i}", "collected_at": f"2026-12-0{n}T00:00:{i % 60:02d}"} for i in range(400)]

    monkeypatch.setattr(cis, "_get", fake)
    out = cis._fetch_reviewed_events("x", {f"s{i:03d}" for i in range(120)})
    assert len(paths) == 3
    assert len(out) == 500
    assert out[0]["collected_at"] >= out[-1]["collected_at"]


# ---- counts, ERROR on failure ----
def _run_service(monkeypatch, post_results):
    ev = {"event_id": "e1", "source_id": "s1", "raw_title": "t", "collected_at": "2026-12-08T00:00:00+00:00"}
    monkeypatch.setattr(cis, "_load_approved_source_ids_strict", lambda: {"s1"})
    monkeypatch.setattr(cis, "_fetch_reviewed_events", lambda since, ids: [ev, {**ev, "event_id": "e2"}])
    monkeypatch.setattr(cis, "_load_source_metadata", dict)
    monkeypatch.setattr(cis, "_load_active_mission_keywords", list)

    class _CS:
        def __init__(self, eid):
            self.event_id_text = eid
            self.source_name = self.pillar_key = self.pillar_name = self.suggested_angle = "x"
            self.content_relevance = 0.5
            self.captain_focus = False
            self.raw_title = self.raw_summary = self.canonical_url = self.collected_at = ""

    monkeypatch.setattr(cis, "score_for_content", lambda e, *a, **k: _CS(e["event_id"]))
    monkeypatch.setattr(cis, "rank_batch", lambda sc, m: [(c, 1.0) for c in sc])
    it = iter(post_results)
    monkeypatch.setattr(cis, "_post", lambda *a, **k: next(it))
    svc = cis.ContentIntelligenceService()
    return svc, svc.score_and_persist()


def test_counts_written_duplicate_failed_and_error_log(monkeypatch, caplog):
    with caplog.at_level("INFO"):
        svc, written = _run_service(monkeypatch, [{"event_id_text": "e1"}, None])
    assert written == 1 and svc.last_counts == {"written": 1, "already_present": 0, "failed": 1}
    errs = [r for r in caplog.records if r.levelname == "ERROR"]
    assert errs and "1 failed" in errs[-1].getMessage()


def test_duplicate_counts_as_already_present_no_error(monkeypatch, caplog):
    with caplog.at_level("INFO"):
        svc, written = _run_service(monkeypatch, [{}, {}])
    assert written == 0 and svc.last_counts == {"written": 0, "already_present": 2, "failed": 0}
    assert not [r for r in caplog.records if r.levelname == "ERROR"]


def test_dry_run_sends_nothing(monkeypatch):
    monkeypatch.setattr(cis, "_load_approved_source_ids_strict", lambda: {"s1"})
    monkeypatch.setattr(cis, "_fetch_reviewed_events", lambda s, i: [{"event_id": "e1", "source_id": "s1"}])
    monkeypatch.setattr(cis, "_load_source_metadata", dict)
    monkeypatch.setattr(cis, "_load_active_mission_keywords", list)
    monkeypatch.setattr(cis, "_post", lambda *a, **k: pytest.fail("dry run must not post"))
    svc = cis.ContentIntelligenceService()
    monkeypatch.setattr(cis, "score_for_content", lambda *a, **k: None)
    assert svc.score_and_persist(apply=False) == 0


# ---- scheduler alert on failed>0 ----
def _scheduler_job(monkeypatch, counts):
    beats = []

    class _Svc:
        last_counts = counts

        def score_and_persist(self, days=7):
            return counts["written"]

    monkeypatch.setattr(cis, "ContentIntelligenceService", _Svc)
    monkeypatch.setattr(scheduler, "_record_heartbeat", lambda *a, **k: beats.append((a, k)))
    scheduler._content_scoring_job()
    return beats


def test_failed_count_raises_alert_via_heartbeat(monkeypatch, caplog):
    with caplog.at_level("ERROR"):
        beats = _scheduler_job(monkeypatch, {"written": 3, "already_present": 0, "failed": 2})
    assert beats[0][0][:2] == ("content_scoring", "failed")
    assert "2 signal writes failed" in beats[0][1]["error_message"]
    assert any(r.levelname == "ERROR" for r in caplog.records)


def test_no_failures_records_ok(monkeypatch):
    beats = _scheduler_job(monkeypatch, {"written": 3, "already_present": 1, "failed": 0})
    assert beats[0][0][:2] == ("content_scoring", "ok")


def test_strict_governance_read_failure_records_failed_heartbeat_type_only(monkeypatch):
    beats = []

    class _Svc:
        def score_and_persist(self, days=7):
            raise RuntimeError("secret-host:5432 password=hunter2")

    monkeypatch.setattr(cis, "ContentIntelligenceService", _Svc)
    monkeypatch.setattr(scheduler, "_record_heartbeat", lambda *a, **k: beats.append((a, k)))
    scheduler._content_scoring_job()
    assert len(beats) == 1
    assert beats[0][0][:2] == ("content_scoring", "failed")
    assert beats[0][1]["error_message"] == "RuntimeError"
    assert "hunter2" not in repr(beats)


# ---- converter encoding ----
def test_converter_since_is_url_encoded(monkeypatch):
    seen = []
    monkeypatch.setattr(conv, "_get", lambda p: seen.append(p) or [])
    conv.create_opportunities_from_signals()
    assert seen, "converter did not issue a content_signals read"
    q = seen[0]
    assert "scored_at=gte." in q and "%2B" in q and "+00:00" not in q


# ---- identity template and identity_roles.sql consistency ----
def test_scheduler_scope_is_select_insert_only():
    t = json.loads((OPS / "identities.template.json").read_text())
    ops = t["scheduler"]["tables"]["content_signals"]
    assert ops == ["select", "insert"]


def test_identity_roles_sql_matches_template_for_content_signals():
    sql = (OPS / "identity_roles.sql").read_text()
    grants = re.findall(r"grant ([a-z, ]+) on table public\.content_signals to (intel_g_\w+);", sql)
    assert grants == [("select, insert", "intel_g_scheduler")]
    expected = re.findall(r"\('(intel_g_\w+)', 'content_signals', '(\w+)'\)", sql)
    assert expected == [("intel_g_scheduler", "SELECT"), ("intel_g_scheduler", "INSERT")]
    for bad in ("update", "delete", "truncate"):
        assert not re.search(rf"grant[^;]*\b{bad}\b[^;]*content_signals", sql, re.IGNORECASE)
