"""Content scoring applies the terms-review gate before any signal is written. Unreviewed sources are not implicitly authorised."""
from intelligence import content_intelligence_service as cis


def test_only_reviewed_sources_survive():
    events = [{"event_id": "a", "source_id": "s-ok"}, {"event_id": "b", "source_id": "s-unreviewed"}, {"event_id": "c"}]
    kept, withheld = cis.filter_reviewed_events(events, {"s-ok"})
    assert [e["event_id"] for e in kept] == ["a"] and withheld == 2


def test_empty_approved_list_withholds_everything():
    kept, withheld = cis.filter_reviewed_events([{"event_id": "a", "source_id": "s1"}], set())
    assert kept == [] and withheld == 1


def test_unreadable_governance_list_raises_not_empty(monkeypatch):
    monkeypatch.setattr(cis, "_SUPABASE_URL", "")
    monkeypatch.setattr(cis, "_SUPABASE_KEY", "")
    try:
        cis._load_approved_source_ids_strict()
    except RuntimeError:
        return
    raise AssertionError("expected fail-closed RuntimeError")


def test_score_and_persist_writes_nothing_when_no_source_is_reviewed(monkeypatch):
    writes = []
    monkeypatch.setattr(cis, "_get", lambda path: [{"event_id": "a", "source_id": "s1", "raw_title": "x"}])
    monkeypatch.setattr(cis, "_load_source_metadata", dict)
    monkeypatch.setattr(cis, "_load_approved_source_ids_strict", lambda: set())
    monkeypatch.setattr(cis, "_post", lambda *a, **k: writes.append(a) or {"ok": True})
    svc = cis.ContentIntelligenceService.__new__(cis.ContentIntelligenceService)
    assert svc.score_and_persist(days=7) == 0
    assert writes == []
