"""Independent HOLD on 5bd88b1a9, with variations. SYNTHETIC; no network, alert gate mocked."""
from datetime import timedelta

import pytest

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
A, B = "Harbour Bank outage stops card payments across Australia", "Harbour Bank card payments fail as outage hits stores"
LIST = "https://status.harbour.example/"
PAGE = "https://publisher.example/harbour-payments"


# ── 1. one named origin told to two publishers is one origin ──

@pytest.mark.parametrize("first,second", [
    ("The Harbour Bank spokesperson told iTnews the switch was offline.",
     "The same Harbour Bank spokesperson told Cyber Daily shoppers could not pay."),
    ("A company representative told iTnews payments failed.", "A company representative told Cyber Daily payments failed."),
    ("The regulator said in comments to iTnews it was aware.", "The regulator confirmed to Cyber Daily it was aware."),
    ("iTnews has seen the ASX filing about the outage.", "Cyber Daily has reviewed the company's statement about the outage."),
    ("iTnews understands the switch failed.", "Cyber Daily understands the switch failed."),
])
def test_publisher_contact_is_not_an_independent_observation(first, second):
    got = statuses(report(1, "iTnews", A, first), report(2, "Cyber Daily", B, second))
    assert got and all(status == "reported" and count <= 1 for status, count in got)


@pytest.mark.parametrize("first,second", [
    ("A merchant told iTnews its terminals stopped at noon.", "Cyber Daily has seen error logs showing declined card payments."),
    ("iTnews tested the app and every payment failed.", "A shopper told Cyber Daily her card was declined."),
])
def test_separate_observations_still_corroborate(first, second):
    assert ("corroborated", 2) in statuses(report(1, "iTnews", A, first), report(2, "Cyber Daily", B, second))


# ── alert harness ──

@pytest.fixture
def sent(db, monkeypatch):  # noqa: F811
    out = []
    monkeypatch.setattr(store, "_maybe_push_outage_alert", lambda event, *_: out.append(event.raw_title + " | " + event.raw_summary))
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    return out


def poll(*items, impact=None):
    events = store.filter_unpersisted_events(store.dedup_in_run([classify(i) for i in items]))
    for e in events:
        if impact:
            e.customer_impact = impact
    for e in rank(events):
        assert store.save_event(e)
    return events


def listing(title, summary, hours=0, published=None):
    item = _item(title, summary, LIST, published=published or DAY1, collected=DAY1 + hours * HOUR)
    item.shared_address = True
    return item


def page(title, summary, hours=0, published=None):
    return _item(title, summary, PAGE, published=published or DAY1, collected=DAY1 + hours * HOUR)


# ── 2. reopening across a title change ──

def test_a_return_to_the_earlier_wording_is_recorded_across_title_changes(db, sent):  # noqa: F811
    a = ("Harbour payments disrupted", "Checking the payment switch")
    b = ("Harbour payments restored", "The payment switch is back")
    for hour, (title, text) in enumerate((a, b, a, a)):
        poll(page(title, text, hour), impact="high")
    assert [r["raw_title"] for r in rows(db)] == [a[0], b[0], a[0]]
    assert len(sent) == 2 and sent[-1].startswith(a[0])          # first sight, then the reopening


def test_different_items_on_a_shared_listing_are_never_collapsed(db, sent):  # noqa: F811
    for hour in range(3):
        poll(listing("Fire - Alpha", "Going", hour), listing("Fire - Bravo", "Going", hour))
    assert len(rows(db)) == 2


# ── 3. a live escalation of a days-old report ──

def test_a_live_escalation_of_a_days_old_report_is_shown_and_alerts(db, sent):  # noqa: F811
    early = DAY1 - timedelta(days=4)
    first = page("Harbour emergency lines degraded", "Some calls are slow.", published=early)
    first.collected_at = early
    poll(first, impact="low")
    sent.clear()
    poll(page("Harbour emergency lines degraded", "All emergency communications are down.", 1, published=early), impact="high")
    assert len(sent) == 1 and not rows(db)[-1]["suppressed"]


def test_before_the_start_time_a_change_is_kept_and_silent(db, sent, monkeypatch):  # noqa: F811
    poll(page("Harbour lines degraded", "Some calls are slow."), impact="low")
    sent.clear()
    for value in ((DAY1 + timedelta(days=2)).isoformat(), "", "not a time"):
        monkeypatch.setenv(store.ALERTS_FROM_ENV, value)
        poll(page("Harbour lines degraded", f"All calls are down. {len(value)}", 1), impact="high")
    assert sent == [] and len(rows(db)) >= 2


# ── 4. a new incident on a shared listing is a new item, not a revision ──

@pytest.mark.parametrize("together", [True, False])
def test_a_second_incident_on_a_shared_listing_reaches_the_alert_gate(db, sent, together):  # noqa: F811
    one, two = listing("Harbour card outage", "Cards are failing.", 1), listing("Harbour phone outage", "Calls are failing.", 1)
    if together:
        poll(one, two)
    else:
        poll(one)
        poll(listing("Harbour card outage", "Cards are failing.", 2), listing("Harbour phone outage", "Calls are failing.", 2))
    assert len(sent) == 2
    poll(one, two)
    assert len(sent) == 2 and len(rows(db)) == 2
    stored_events = [{"id": r["event_id"], "title": r["raw_title"], "summary": r["raw_summary"], "source": "Harbour Status",
                      "geography": "Australia", "url": r["canonical_url"], "published_at": r["published_at"],
                      "collected_at": r["collected_at"]} for r in rows(db)]
    assert len(ed.run(stored_events, now=DAY1 + 3 * HOUR)) >= 1       # the post-collection path reads both stored rows


def test_a_first_run_over_a_listing_is_quiet(db, sent, monkeypatch):  # noqa: F811
    poll(listing("Fire - 0", "Going"))
    sent.clear()
    monkeypatch.setenv(store.ALERTS_FROM_ENV, (DAY1 + timedelta(days=1)).isoformat())
    poll(*[listing(f"Fire - {n}", "Going", 1) for n in range(1, 30)])
    assert sent == [] and len(rows(db)) == 30
    assert report is not None
