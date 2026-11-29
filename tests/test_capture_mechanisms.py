"""Consolidated independent HOLD (Codex, Prod Ops) on the capture candidate: the mechanisms behind the examples. SYNTHETIC."""
import itertools
import urllib.parse
from datetime import timedelta

import pytest

from intelligence import brief_evidence as be
from intelligence import event_detection as ed
from intelligence.classification.classifier import classify
from intelligence.persistence import intelligence_store as store
from intelligence.ranking.ranker import rank
from tests.test_capture_functions import report, rows, statuses
from tests.test_intelligence_evidence_loss import (  # noqa: F401 - db is a fixture
    DAY1,
    _item,
    db,
)

HOUR = timedelta(hours=1)
PAGE = "https://publisher.example/blob/notes.md"


def poll(*items, impact=None):
    classified = [classify(i) for i in items]
    for e in classified:
        if impact:
            e.customer_impact = impact          # the collector classifies impact before comparing with what is stored
    events = store.filter_unpersisted_events(store.dedup_in_run(classified))
    for e in rank(events):
        assert store.save_event(e)
    return events


def at(title, text, hours, url=PAGE, **over):
    return _item(title, text, url, collected=DAY1 + hours * HOUR, **over)


# ── 1. an unchanged poll never adds a row, however the items share addresses, titles or timing ──

SHAPES = {
    "bullets_on_one_page": [("A", "a", PAGE), ("B", "b", PAGE), ("C", "c", PAGE), ("D", "d", PAGE)],
    "same_title_different_places": [("Fire - Hill", "Status: Going", PAGE), ("Fire - Hill", "Status: Safe", PAGE)],
    "no_address": [("Harbour outage", "Down.", None)],
    "no_address_two": [("Harbour outage", "Down.", None), ("Coastal outage", "Slow.", None)],
}


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("staggered", [False, True])
def test_unchanged_polls_are_idempotent(db, shape, staggered):  # noqa: F811
    items = SHAPES[shape]
    if staggered:
        for n, (title, text, url) in enumerate(items):
            poll(at(title, text, n, url=url))
    else:
        poll(*[at(t, x, 0, url=u) for t, x, u in items])
    poll(*[at(t, x, 5, url=u) for t, x, u in items])
    settled = len(rows(db))
    assert settled <= len(items)
    for hour in range(6, 10):
        assert poll(*[at(t, x, hour, url=u) for t, x, u in items]) == []
    assert len(rows(db)) == settled


def test_a_changing_item_without_an_address_is_kept_in_order_and_never_overwritten(db):  # noqa: F811
    for hour, text in enumerate(("Down.", "Restored.", "Down.", "Down.")):
        poll(at("Harbour outage", text, hour, url=None, published=DAY1))
    assert [r["raw_summary"] for r in rows(db)] == ["Down.", "Restored.", "Down."]


def test_two_sources_observing_one_address_are_both_kept(db):  # noqa: F811
    first, second = at("Harbour outage", "Down.", 0, source="src-a"), at("Harbour outage", "Down.", 0, source="src-b")
    assert len(store.dedup_in_run([classify(first), classify(second)])) == 2
    poll(first)
    poll(second)
    assert sorted(r["source_id"] for r in rows(db)) == ["src-a", "src-b"]
    for hour in (1, 2):
        assert poll(at("Harbour outage", "Down.", hour, source="src-a"), at("Harbour outage", "Down.", hour, source="src-b")) == []


def test_the_comparison_reads_past_the_first_page(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "_PAGE", 3)
    for n in range(8):
        poll(at(f"Item {n}", f"text {n}", n))
    before = len(rows(db))
    assert poll(at("Item 0", "text 0", 20), at("Item 7", "text 7", 20)) == [] and len(rows(db)) == before


@pytest.mark.parametrize("a,b,changed", [
    ("Updated 5 minutes ago. Down.", "Updated 2 hours ago. Down.", False),
    ("Down. Last updated: 29 Nov 2026 10:00 AEDT", "Down. Last updated: 29 Nov 2026 11:30 AEDT", False),
    ("The fault began 2 weeks ago.", "The fault began 8 weeks ago.", True),
    ("Customers were first told 3 days ago.", "Customers were first told 1 hour ago.", True),
])
def test_only_page_housekeeping_times_are_ignored(a, b, changed):
    from intelligence.classification.deduplicator import content_key
    assert (content_key("T", a) != content_key("T", b)) is changed


# ── 2. readers: distinct items all shown, one stable identity per item, no stale version ──

def stored(n, title, summary, url, hours, listing="https://x.invalid/", suppressed=False, source="Harbour Status"):
    return {"event_id": f"e{n}", "raw_title": title, "raw_summary": summary, "canonical_url": url, "suppressed": suppressed,
            "collected_at": (DAY1 + hours * HOUR).isoformat(), "published_at": DAY1.isoformat(), "geography": "Australia",
            "intelligence_source_registry": {"source_name": source, "url": listing}}


def read(table):
    def get(_t, query):
        shown = [r for r in table if not ("suppressed=eq.false" in query and r["suppressed"])]
        return shown if "offset=0" in query or "offset" not in query else []
    return be.load_events(get, hours=48, now=DAY1 + 12 * HOUR)


def test_same_title_items_on_a_listing_page_are_all_shown():
    listing = "https://emergency.example/"
    got = read([stored(1, "Fire - Hill", "Going, Alpha", listing, 0, listing), stored(2, "Fire - Hill", "Safe, Bravo", listing, 1, listing)])
    assert len(got) == 2


def test_an_items_identity_does_not_change_when_it_is_revised():
    url = "https://publisher.example/incidents/aaaaaa1"
    one = [stored(1, "Outage", "Investigating.", url, 0)]
    three = [*one, stored(2, "Outage", "Identified.", url, 1), stored(3, "Outage now wider", "Monitoring.", url, 2)]
    assert [e["id"] for e in read(one)] == [e["id"] for e in read(three)] == ["e1"]
    assert read(three)[0]["summary"] == "Monitoring."


def test_a_hidden_latest_version_never_leaves_the_older_one_standing():
    url = "https://publisher.example/incidents/aaaaaa2"
    assert read([stored(1, "Outage", "Investigating.", url, 0), stored(2, "Outage", "Resolved.", url, 2, suppressed=True)]) == []


# ── 3. change alerts follow meaning that can be told from the words, never resolutions or reviews ──

@pytest.mark.parametrize("text", [
    "This incident has been resolved.", "Services are back to normal.", "The issue has been mitigated.", "All systems operating normally.",
    "Service has recovered.", "A fix was applied and services resumed.", "Post-incident review: the outage on Monday took payments down.",
    "Root cause analysis for last week's outage.",
])
def test_resolutions_and_reviews_never_alert(db, monkeypatch, text):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    poll(at("Harbour outage", "Payments are down.", 0), impact="low")
    (event,) = poll(at("Harbour outage", text, 1), impact="high")
    assert event.alert_on_change is False


@pytest.mark.parametrize("text", [
    "The previously resolved fault has recurred and payments are down.", "Payments are failing again.", "The outage has returned.",
])
def test_a_recurrence_after_resolution_alerts(db, monkeypatch, text):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    poll(at("Harbour outage", "Resolved.", 0), impact="high")
    (event,) = poll(at("Harbour outage", text, 1), impact="high")
    assert event.alert_on_change is True


def test_an_escalation_during_partial_restoration_alerts(db, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    poll(at("Harbour outage", "Some payments are slow.", 0), impact="low")
    (event,) = poll(at("Harbour outage", "Partially restored, but all card payments are now failing.", 1), impact="high")
    assert event.alert_on_change is True


# ── 4. wording never proves independence ──

A, B = "Harbour Bank outage stops card payments across Australia", "Harbour Bank card payments fail as outage hits stores"
CLAIMS = [
    "iTnews has reviewed the Harbour Bank internal outage report showing the switch failed.",
    "Cyber Daily obtained the same Harbour Bank internal outage report showing card payments failed.",
    "A merchant told iTnews, the owner of the Harbour Lane store, that terminals stopped.",
    "A merchant told Cyber Daily, the owner of the Harbour Lane store, that cards failed.",
    "iTnews tested the app and payments failed.", "Cyber Daily has seen error logs.", "A shopper told Cyber Daily the card was declined.",
]


@pytest.mark.parametrize("first,second", list(itertools.combinations(CLAIMS, 2)))
def test_no_wording_creates_a_second_origin(first, second):
    got = statuses(report(1, "iTnews", A, first), report(2, "Cyber Daily", B, second))
    assert got and all(status == "reported" and count <= 1 for status, count in got)


def test_origins_established_outside_the_text_still_corroborate():
    one, two = report(1, "iTnews", A, "Payments failed."), report(2, "Cyber Daily", B, "Cards were declined.")
    one["origin"], two["origin"] = "terminal-logs", "branch-observation"
    assert ("corroborated", 2) in statuses(one, two)
    two["origin"] = "terminal-logs"
    assert all(status == "reported" for status, _ in statuses(one, two))
    assert ed.detect_candidate(one).origin == "terminal-logs" and urllib.parse


# ── unverified independence is stated on the item itself ──

def test_an_item_reported_by_two_publishers_says_independence_is_not_verified():
    es = be.build_evidence([report(1, "iTnews", A, "Payments failed."), report(2, "Cyber Daily", B, "Cards were declined.")],
                           now=DAY1 + 2 * HOUR, window_hours=24)
    text = "\n".join(be.morning_view(es))
    assert "2 publishers, independence not verified" in text
    alone = be.build_evidence([report(1, "iTnews", A, "Payments failed.")], now=DAY1 + 2 * HOUR, window_hours=24)
    assert "independence not verified" not in "\n".join(be.morning_view(alone))


# ── changes beyond the alert cap stay visible to readers ──

def test_changes_beyond_the_cap_are_kept_unhidden(db, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    urls = [f"https://publisher.example/incidents/cccccc{n}" for n in range(8)]
    poll(*[at(f"Outage {n}", "Slow.", 0, url=u, published=DAY1 - timedelta(days=4)) for n, u in enumerate(urls)], impact="low")
    events = poll(*[at(f"Outage {n}", "All payments failing.", 1, url=u, published=DAY1 - timedelta(days=4)) for n, u in enumerate(urls)],
                  impact="high")
    assert sum(e.alert_on_change for e in events) == store.MAX_CHANGE_ALERTS
    latest = [r for r in rows(db) if r["raw_summary"] == "All payments failing."]
    assert len(latest) == 8 and not any(r["suppressed"] for r in latest)


# ── a new material change to an old incident is never hidden from current reporting ──

OLD = DAY1 - timedelta(days=90)
INCIDENT = "https://publisher.example/incidents/dddddd9"


def old_incident(first="Some payments are slow.", impact="low"):
    item = at("Harbour outage", first, 0, url=INCIDENT, published=OLD)
    item.collected_at = DAY1 - timedelta(days=10)
    poll(item, impact=impact)


@pytest.mark.parametrize("alerts_from", ["", DAY1.isoformat(), (DAY1 + timedelta(days=5)).isoformat()])
@pytest.mark.parametrize("before,before_impact,after", [
    ("Some payments are slow.", "low", "All card payments are failing."),
    ("Resolved.", "high", "The fault has recurred and payments are down."),
    ("Payments are failing.", "high", "Payments and emergency calls are now failing."),
])
def test_a_material_change_to_an_old_incident_is_shown(db, monkeypatch, alerts_from, before, before_impact, after):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, alerts_from)
    old_incident(before, before_impact)
    (event,) = poll(at("Harbour outage", after, 1, url=INCIDENT, published=OLD), impact="high")
    assert not event.suppressed and not rows(db)[-1]["suppressed"]
    assert event.alert_on_change is False                      # shown, but an incident this old raises no alert


@pytest.mark.parametrize("after", ["This incident has been resolved.", "Post-incident review published."])
def test_a_lesser_old_closure_or_review_is_kept_as_history(db, monkeypatch, after):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, "")
    old_incident("Payments are slow.", "low")
    (event,) = poll(at("Harbour outage", after, 1, url=INCIDENT, published=OLD), impact="low")
    assert event.suppressed and event.suppression_reason == "retained_history"


def test_a_plain_closure_met_in_the_backlog_stays_history_even_when_high_impact(db, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, "")
    old_incident("Payments are failing.", "high")
    (event,) = poll(at("Harbour outage", "This incident has been resolved.", 1, url=INCIDENT, published=OLD), impact="high")
    assert event.suppressed


# a high-impact change is never hidden for how it is worded: no phrase list decides that
@pytest.mark.parametrize("alerts_from", ["", DAY1.isoformat()])
@pytest.mark.parametrize("after", [
    "The incident review was released. Emergency calls fail throughout the region today.",
    "Post-incident review published.", "Root cause report: customers cannot reach Triple Zero.",
    "Retrospective notes aside, nobody can make a payment.", "Our review continues while ambulances are not being dispatched.",
])
def test_a_high_impact_change_is_shown_however_it_is_worded(db, monkeypatch, alerts_from, after):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, alerts_from)
    old_incident("This incident has been resolved.", "high")
    (event,) = poll(at("Harbour outage", after, 1, url=INCIDENT, published=OLD), impact="high")
    assert not event.suppressed and not rows(db)[-1]["suppressed"]


def test_a_minor_wording_change_in_the_first_run_backlog_stays_history(db, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, "")
    old_incident("Some pages were slow.", "low")
    (event,) = poll(at("Harbour outage", "Some pages were a little slow.", 1, url=INCIDENT, published=OLD), impact="low")
    assert event.suppression_reason == "retained_history"


def brief_over(db, now):  # noqa: F811
    """The brief's own read over what the collector stored, answering both the window query and the earlier-version lookup."""
    table = [{**r, "geography": "Australia", "intelligence_source_registry": {"source_name": "ABC News"}} for r in rows(db)]

    def get(_t, query=""):
        got = table
        if "collected_at=gte." in query:
            got = [r for r in got if r["collected_at"] >= (now - timedelta(hours=24)).isoformat()]
        if "collected_at=lt." in query:
            got = [r for r in got if r["collected_at"] < (now - timedelta(hours=24)).isoformat()]
        return got if "offset" not in query or "offset=0" in query else []

    return be.build_evidence(be.load_events(get, hours=24, now=now), now=now, window_hours=24)


NEWS = "Harbour Bank outage stops card payments across Australia"


def test_the_brief_itself_carries_a_new_material_change_to_an_old_incident(db, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    first = at(NEWS, "Some payments are slow.", 0, url=INCIDENT, published=OLD)
    first.collected_at = DAY1 - timedelta(days=10)
    poll(first, impact="low")
    poll(at(NEWS, "All card payments are failing.", 1, url=INCIDENT, published=OLD), impact="high")
    es = brief_over(db, DAY1 + 3 * HOUR)
    assert "Harbour Bank outage" in "\n".join(be.morning_view(es))
    assert rows(db)[-1]["published_at"] == OLD.isoformat()          # the stored publication date is not rewritten


def test_an_old_publication_with_no_earlier_version_is_still_a_back_fill(db):  # noqa: F811
    poll(at(NEWS, "All card payments are failing.", 1, url=INCIDENT, published=OLD), impact="high")
    assert "Harbour Bank outage" not in "\n".join(be.morning_view(brief_over(db, DAY1 + 3 * HOUR)))


# ═══ Prod Ops C1-C7 ═══

@pytest.mark.parametrize("text,resolved", [
    ("Fixed line services are down.", False), ("Branches are closed due to the outage.", False), ("Roads closed.", False),
    ("Service has not yet been fully restored.", False), ("Services are not expected to be fully restored today.", False),
    ("Payments are working again.", True), ("Services are back online.", True), ("The fault has been fixed.", True),
    ("The incident is now closed.", True), ("Payments are failing again.", False), ("Services have been restored.", True),
])
def test_resolution_wording(text, resolved):
    assert store._resolved("Harbour outage", text) is resolved


@pytest.mark.parametrize("a,b", [
    ("Payments down. 2 hours ago", "Payments down. 3 hours ago"), ("Payments down. Last updated 2026-11-29 10:00", "Payments down. Last updated 2026-11-29 11:00"),
    ("Payments down. Updated November 29, 2026 10:00 AEDT", "Payments down. Updated November 29, 2026 11:00 AEDT"),
])
def test_more_housekeeping_forms_make_no_new_row(a, b):
    from intelligence.classification.deduplicator import content_key
    assert content_key("T", a) == content_key("T", b)


def test_a_page_that_alternates_cannot_grow_without_end(db):  # noqa: F811
    for hour in range(12):
        poll(at("Consultation", "Closes 1 March. Submissions open." if hour % 2 == 0 else "Closes 1 March.", hour))
    assert len(rows(db)) <= 4


def test_a_first_look_at_an_undated_listing_is_history_not_news(db, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, "")
    listing = "https://listing.example/"

    def entry(n, hour):
        item = at(f"Notice {n}", "Payments are failing.", hour, url=listing, published=None)
        item.shared_address = True
        return item

    poll(entry(0, 0), impact="high")
    poll(*[entry(n, 1) for n in range(20)], impact="high")
    assert sum(not r["suppressed"] for r in rows(db)) == 1


def test_themes_collapse_versions_across_pages(monkeypatch):
    from intelligence import brief_themes as bt
    monkeypatch.setattr(bt, "PAGE_SIZE", 2)
    url = "https://publisher.example/incidents/eeeeee1"
    table = [stored(2, "Outage", "Resolved.", url, 3), stored(3, "Other", "x", "https://publisher.example/o", 2), stored(1, "Outage", "Down.", url, 0)]

    def get(_t, query):
        offset = int(query.split("&offset=")[1].split("&")[0]) if "&offset=" in query else 0
        return table[offset:offset + 2]

    out = bt.load_reports(get, now=DAY1 + 12 * HOUR)
    assert sorted(r["summary"] for r in out) == ["Resolved.", "x"]


def versions_get(table, since_hours):
    def get(_t, query=""):
        got = table
        edge = (DAY1 + since_hours * HOUR).isoformat()
        if "collected_at=gte." in query:
            got = [r for r in got if r["collected_at"] >= edge]
        if "collected_at=lt." in query:
            got = [r for r in got if r["collected_at"] < edge]
        return got if "offset" not in query or "offset=0" in query else []
    return get


def test_an_item_keeps_its_first_identity_when_the_first_version_leaves_the_window():
    url = "https://publisher.example/incidents/ffffff1"
    table = [stored(1, "Outage", "Down.", url, 0), stored(2, "Outage", "Still down.", url, 30), stored(3, "Outage", "Wider.", url, 40)]
    got = be.load_events(versions_get(table, 24), hours=24, now=DAY1 + 48 * HOUR)
    assert [(e["id"], e["summary"]) for e in got] == [("e1", "Wider.")]


@pytest.mark.parametrize("before,after,new", [("low", "low", False), ("high", "high", False), ("low", "high", True)])
def test_the_midday_check_does_not_present_a_revision_as_new(monkeypatch, before, after, new):
    from intelligence import captains_brief as cb
    url = "https://publisher.example/incidents/abcdef1"
    table = [dict(stored(1, "Outage", "Down.", url, 0), customer_impact=before), dict(stored(2, "Outage", "Down for more.", url, 30), customer_impact=after)]
    monkeypatch.setattr(cb, "_sb_request", versions_get(table, 24))
    got = cb._get_new_signals_since((DAY1 + 24 * HOUR).isoformat())
    assert bool(got) is new


# ═══ Codex HOLD on 6905b85c ═══

def test_every_reopening_is_recorded_however_often_the_state_returns(db, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    states = ("Payments are down.", "Payments have been restored.") * 4 + ("Payments are down.",)
    for hour, text in enumerate(states):
        poll(at("Harbour outage", text, hour, url=INCIDENT), impact="high")
    assert [r["raw_summary"] for r in rows(db)] == list(states)


@pytest.mark.parametrize("after", [
    "Incident review completed; emergency calling has failed again across the region.",
    "Post-incident review under way as emergency calling has failed across the region.",
    "Root cause analysis published. Card payments are now down.",
    "The retrospective is postponed: the service is unavailable again.",
])
def test_review_wording_never_hides_a_new_failure(db, monkeypatch, after):  # noqa: F811
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    old_incident("This incident has been resolved.", "high")
    (event,) = poll(at("Harbour outage", after, 1, url=INCIDENT, published=OLD), impact="high")
    assert not event.suppressed
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    db.tables.clear()
    poll(at("Harbour outage", "Resolved.", 0), impact="high")
    (fresh,) = poll(at("Harbour outage", after, 1), impact="high")
    assert fresh.alert_on_change is True
