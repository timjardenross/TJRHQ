"""Citation continuity: brief event ids are stored keys, and historical citations resolve without rewriting."""
import copy

from intelligence.brief import citation_resolution as cr
from intelligence.brief.brief_generator import persist_ranked_events


class _Ev:
    def __init__(self, event_id, suppressed=False, source_name="S"):
        self.event_id = event_id
        self.suppressed = suppressed
        self.source_name = source_name


class _Store:
    """Stands in for intelligence_store.save_event: returns the stored key, or None, or raises."""

    def __init__(self, keys, fail=(), refuse=()):
        self.keys, self.fail, self.refuse, self.calls = dict(keys), set(fail), set(refuse), []

    def save_event(self, event):
        self.calls.append(event.event_id)
        if event.event_id in self.fail:
            raise RuntimeError("db down")
        if event.event_id in self.refuse:
            return None
        return self.keys[event.event_id]


def test_persist_replaces_in_memory_id_with_stored_key():
    a, b = _Ev("mem-a"), _Ev("mem-b", suppressed=True)
    persisted = persist_ranked_events([a, b], _Store({"mem-a": "db-a", "mem-b": "db-b"}))
    assert a.event_id == "db-a"
    assert b.event_id == "db-b"           # suppressed events are stored and keyed, but not reported as cited
    assert persisted == ["db-a"]


def test_persist_skips_failed_and_refused_saves_and_keeps_their_ids():
    ok, boom, refused = _Ev("mem-ok"), _Ev("mem-boom"), _Ev("mem-refused")
    persisted = persist_ranked_events([ok, boom, refused],
                                      _Store({"mem-ok": "db-ok"}, fail={"mem-boom"}, refuse={"mem-refused"}))
    assert persisted == ["db-ok"]
    assert boom.event_id == "mem-boom" and refused.event_id == "mem-refused"


def test_resolve_keeps_original_id_and_prefers_exact_stored_key():
    events = [{"event_id": "db-1", "canonical_url": "https://x/1", "brief_id": None}]
    refs = [{"event_id": "db-1", "canonical_url": "https://x/1", "source_name": "S"}]
    [r] = cr.resolve_citations(refs, events)
    assert r == {"ref_event_id": "db-1", "resolved_event_id": "db-1", "method": "event_id",
                 "access_restricted": False, "reason": ""}


def test_resolve_by_url_linked_to_the_same_brief_first():
    events = [
        {"event_id": "db-old", "canonical_url": "https://x/1", "brief_id": "other"},
        {"event_id": "db-new", "canonical_url": "https://x/1", "brief_id": "B1"},
    ]
    [r] = cr.resolve_citations([{"event_id": "mem", "canonical_url": "https://x/1"}], events, brief_id="B1")
    assert r["resolved_event_id"] == "db-new" and r["method"] == "brief_link_url"
    assert r["ref_event_id"] == "mem"


def test_resolve_unique_url_without_brief_link():
    events = [{"event_id": "db-1", "canonical_url": "https://x/1", "brief_id": None}]
    [r] = cr.resolve_citations([{"event_id": "mem", "canonical_url": "https://x/1"}], events, brief_id="B1")
    assert r["method"] == "url" and r["resolved_event_id"] == "db-1"


def test_ambiguous_url_is_not_guessed():
    events = [{"event_id": "a", "canonical_url": "u", "brief_id": None}, {"event_id": "b", "canonical_url": "u", "brief_id": None}]
    [r] = cr.resolve_citations([{"event_id": "mem", "canonical_url": "u"}], events, brief_id="B1")
    assert r["method"] == "unresolved" and r["resolved_event_id"] is None and "ambiguous" in r["reason"]


def test_title_similarity_is_not_a_match_and_reasons_are_explicit():
    events = [{"event_id": "a", "canonical_url": "https://x/other", "raw_title": "Same title", "brief_id": None}]
    refs = [{"event_id": "mem", "canonical_url": "https://x/1", "source_name": "S"},
            {"event_id": "mem2", "canonical_url": None, "source_name": "S"}]
    r1, r2 = cr.resolve_citations(refs, events)
    assert r1["reason"] == "canonical URL not stored" and r1["resolved_event_id"] is None
    assert r2["reason"] == "no canonical URL recorded"


def test_withheld_publisher_citation_is_marked_restricted_not_dropped():
    refs = [{"event_id": "mem", "canonical_url": None, "source_name": "Paywalled"},
            {"event_id": "mem2", "canonical_url": None, "source_name": "Open"}]
    r1, r2 = cr.resolve_citations(refs, [], restricted_sources={"Paywalled"})
    assert r1["access_restricted"] is True and r1["ref_event_id"] == "mem"
    assert r2["access_restricted"] is False
    s = cr.summarise([r1, r2])
    assert s == {"refs": 2, "by_method": {"unresolved": 2}, "resolved": 0, "access_restricted": 1, "unresolved": 2}


def test_inputs_are_not_mutated():
    refs = [{"event_id": "mem", "canonical_url": "u", "source_name": "S"}]
    events = [{"event_id": "db", "canonical_url": "u", "brief_id": None}]
    refs0, events0 = copy.deepcopy(refs), copy.deepcopy(events)
    cr.resolve_citations(refs, events, brief_id="B")
    assert refs == refs0 and events == events0
