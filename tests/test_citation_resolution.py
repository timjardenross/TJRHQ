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
    assert r == {"ref_event_id": "db-1", "canonical_url": "https://x/1", "resolved_event_id": "db-1", "method": "event_id",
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


GUARDIAN_URL = "https://www.theguardian.com/australia-news/2026/dec/01/synthetic-story"


def test_guardian_australia_citation_is_restricted_with_provenance_and_no_content():
    stored = [{"event_id": "db-g", "canonical_url": GUARDIAN_URL, "brief_id": "B1", "title": "SECRET BODY", "summary": "SECRET"}]
    refs = [{"event_id": "mem-g", "canonical_url": GUARDIAN_URL, "source_name": "Guardian Australia", "title": "SECRET", "summary": "S"}]
    [r] = cr.resolve_citations(refs, stored, brief_id="B1")
    assert r == {"ref_event_id": "mem-g", "canonical_url": GUARDIAN_URL, "resolved_event_id": None, "method": "restricted",
                 "access_restricted": True, "reason": "restricted publisher (content withheld)"}
    assert "SECRET" not in repr(r)          # never linked to the stored row, and no text copied out


def test_guardian_name_variants_and_domains_are_restricted():
    refs = [{"event_id": "m1", "canonical_url": None, "source_name": "The Guardian"},
            {"event_id": "m2", "canonical_url": None, "source_name": "guardian australia"},
            {"event_id": "m3", "canonical_url": "https://www.guardian.co.uk/x", "source_name": "Other"},
            {"event_id": "m4", "canonical_url": "https://theguardian.com/y", "source_name": None},
            {"event_id": "m5", "canonical_url": None, "source_name": "Guardian Hosting Ltd Blog"}]
    rows = cr.resolve_citations(refs, [])
    assert [r["method"] for r in rows] == ["restricted", "restricted", "restricted", "restricted", "unresolved"]


def test_registered_publisher_source_id_is_restricted():
    refs = [{"event_id": "m1", "canonical_url": "https://news.example/a", "source_name": "Renamed", "source_id": "42"}]
    [r] = cr.resolve_citations(refs, [], publisher_source_ids=["42"])
    assert r["method"] == "restricted" and r["canonical_url"] == "https://news.example/a"


def test_publisher_restriction_takes_precedence_over_a_matching_stored_event():
    events = [{"event_id": "db-x", "canonical_url": "https://news.example/a", "brief_id": None}]
    [r] = cr.resolve_citations([{"event_id": "db-x", "canonical_url": "https://news.example/a", "source_name": "Guardian Australia"}],
                               events)
    assert r["method"] == "restricted" and r["resolved_event_id"] is None


def test_other_publishers_and_unknown_citations_are_not_restricted_and_are_reported():
    refs = [{"event_id": "mem", "canonical_url": None, "source_name": "Open"},
            {"event_id": "mem2", "canonical_url": "https://news.example/z", "source_name": "Open"}]
    rows = cr.resolve_citations(refs, [])
    assert [r["access_restricted"] for r in rows] == [False, False]
    assert [r["reason"] for r in rows] == ["no canonical URL recorded", "canonical URL not stored"]
    s = cr.summarise(rows)
    assert s == {"refs": 2, "by_method": {"unresolved": 2}, "resolved": 0, "access_restricted": 0, "unresolved": 2}


def test_summary_separates_resolved_restricted_and_unresolved():
    events = [{"event_id": "db-1", "canonical_url": "https://x/1", "brief_id": None}]
    refs = [{"event_id": "db-1", "canonical_url": "https://x/1", "source_name": "S"},
            {"event_id": "mem-g", "canonical_url": GUARDIAN_URL, "source_name": "Guardian Australia"},
            {"event_id": "mem-u", "canonical_url": None, "source_name": "S"}]
    s = cr.summarise(cr.resolve_citations(refs, events))
    assert s == {"refs": 3, "by_method": {"event_id": 1, "restricted": 1, "unresolved": 1},
                 "resolved": 1, "access_restricted": 1, "unresolved": 1}


def test_inputs_are_not_mutated():
    refs = [{"event_id": "mem", "canonical_url": "u", "source_name": "S"}]
    events = [{"event_id": "db", "canonical_url": "u", "brief_id": None}]
    refs0, events0 = copy.deepcopy(refs), copy.deepcopy(events)
    cr.resolve_citations(refs, events, brief_id="B")
    assert refs == refs0 and events == events0
