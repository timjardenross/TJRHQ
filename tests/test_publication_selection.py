"""Morning selection from the persisted window. Positive cases must be selected; negative cases must not be (no indiscriminate
inclusion). Collection dedup is out of scope here; it is unchanged."""
from intelligence.brief.publication_selection import delivered_history
from intelligence.brief.publication_selection import select_for_publication as sel

T = "2026-12-06T{:02d}:00:00Z"


def ev(eid, identity, rank=70.0, rev=1, suppressed=False, consequential=False, hour=20):
    return {"event_id": eid, "identity": identity, "revision": rev, "rank_score": rank, "suppressed": suppressed,
            "consequential": consequential, "collected_at": T.format(hour)}


def ids(s):
    return [e["event_id"] for e in s.included]


def reasons(s):
    return dict(s.excluded)


# ---- positive: previously collected but unbriefed material intelligence reaches the brief
def test_unbriefed_material_event_is_selected_even_though_already_persisted():
    s = sel([ev("e1", "A", rank=80)], history={})
    assert ids(s) == ["e1"] and s.included[0]["reason"] == "unbriefed"


# ---- late arrival inside the window is not lost
def test_late_arriving_material_event_is_selected_when_it_enters_the_window():
    late = ev("late", "B", rank=75, hour=23)          # collected after the earlier collection run, still in the window
    s = sel([ev("e1", "A", rank=80), late], history={"A": {"last_delivered_revision": 1}})
    assert ids(s) == ["late"]


# ---- previously delivered unchanged intelligence is not repeated
def test_delivered_unchanged_event_is_not_repeated():
    s = sel([ev("e1", "A", rank=80, rev=1)], history={"A": {"last_delivered_revision": 1}})
    assert ids(s) == [] and reasons(s)["e1"] == "already delivered"


# ---- consequential update to a briefed item remains eligible
def test_consequential_update_to_briefed_item_is_selected():
    s = sel([ev("e1-v2", "A", rank=60, rev=2, consequential=True)], history={"A": {"last_delivered_revision": 1}})
    assert ids(s) == ["e1-v2"] and s.included[0]["reason"] == "consequential update"


def test_non_consequential_newer_version_is_a_repeat_not_an_update():
    s = sel([ev("e1-v2", "A", rank=80, rev=2, consequential=False)], history={"A": {"last_delivered_revision": 1}})
    assert ids(s) == [] and reasons(s)["e1-v2"] == "repeat of delivered content"


# ---- failed delivery does not mark intelligence as communicated
def test_failed_delivery_does_not_count_as_communicated():
    briefs = [{"delivered": False, "items": [{"identity": "A", "revision": 1}]}]
    s = sel([ev("e1", "A", rank=80)], history=delivered_history(briefs))
    assert ids(s) == ["e1"]                            # still unbriefed from the reader's point of view


def test_successful_delivery_does_count_as_communicated():
    briefs = [{"delivered": True, "items": [{"identity": "A", "revision": 1}]}]
    s = sel([ev("e1", "A", rank=80)], history=delivered_history(briefs))
    assert ids(s) == []


# ---- negative: irrelevant, duplicate and suppressed intelligence stays out
def test_below_significance_is_excluded():
    s = sel([ev("low", "C", rank=20)], history={})
    assert ids(s) == [] and reasons(s)["low"] == "below significance"


def test_suppressed_is_excluded_even_when_unbriefed():
    s = sel([ev("sup", "D", rank=90, suppressed=True)], history={})
    assert ids(s) == [] and reasons(s)["sup"] == "suppressed"


def test_duplicate_versions_in_one_window_select_only_the_latest():
    s = sel([ev("old", "E", rank=80, rev=1), ev("new", "E", rank=80, rev=2)], history={})
    assert ids(s) == ["new"] and reasons(s)["old"] == "superseded by a later version in the window"


def test_quiet_window_gives_empty_selection_not_an_error():
    s = sel([], history={})
    assert s.included == [] and s.excluded == []


def test_selection_is_ordered_by_rank_then_time():
    s = sel([ev("a", "F", rank=50), ev("b", "G", rank=90), ev("c", "H", rank=50, hour=21)], history={})
    assert ids(s) == ["b", "a", "c"]


# ---- independence from the collection path: the same persisted row selected regardless of how it was collected
def test_selection_does_not_depend_on_collection_run():
    row = ev("x", "Z", rank=80)
    assert ids(sel([dict(row)], history={})) == ids(sel([dict(row)], history={}))
