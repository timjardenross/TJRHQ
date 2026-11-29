"""Priority is separate from corroboration; escalation and reopening alert without floods; readers show the current state. SYNTHETIC."""
from datetime import timedelta

import pytest

from intelligence import brief_evidence as be
from intelligence import delivery_tiers as dt
from intelligence import event_detection as ed
from intelligence import incident_clustering as ic
from intelligence.classification.classifier import classify
from intelligence.persistence import intelligence_store as store
from tests.test_capture_functions import LISTING, TITLE, report, rows
from tests.test_intelligence_evidence_loss import (  # noqa: F401 - db is a fixture
    DAY1,
    _collect,
    _item,
    db,
)

HOUR = timedelta(hours=1)


# ── priority and detection do not depend on corroboration ──

def two_outlets():
    return [report(1, "ABC News", TITLE, "Customers could not pay."),
            report(2, "SMH", "Harbour Bank card payments fail as outage hits stores", "Shoppers were turned away.")]


def test_two_outlets_of_unknown_origin_are_surfaced_as_before_but_read_reported():
    now = DAY1 + timedelta(hours=2)
    (d,) = ed.run(two_outlets(), now=now)
    assert (d.evidence_status, d.group.independent_publishers, d.group.publishers) == ("reported", 1, 2)
    (inc,) = ic.cluster_incidents(two_outlets(), now=now, force=True)
    tier = dt.tier_for_incident(inc, now=now)
    assert tier.tier in (dt.IMMEDIATE_ALERT, dt.SCHEDULED_BRIEF)
    assert not any("corroborat" in r and "not" not in r for r in tier.reasons)


def test_a_material_single_source_report_stays_visible_as_reported():
    es = be.build_evidence([report(1, "ABC News", TITLE, "Customers could not pay.")], now=DAY1 + timedelta(hours=2), window_hours=24)
    (i,) = es.incidents
    assert i.evidence_status == "reported" and i.materiality == "high"
    assert any("Harbour Bank" in line for line in be.morning_view(es))


# ── alerts: escalation and reopening, once, never for history or resolution ──

def alerted(db, monkeypatch, *versions):  # noqa: F811
    sent = []
    monkeypatch.setattr(store, "_maybe_push_outage_alert", lambda event, *_: sent.append(event.raw_summary))
    monkeypatch.setenv(store.ALERTS_FROM_ENV, DAY1.isoformat())
    for n, (summary, impact, extra) in enumerate(versions):
        when = DAY1 + n * HOUR
        item = _item("Harbour Bank outage", summary, LISTING + "incidents/aaaaaa1", published=DAY1 + extra, collected=when)
        events = [classify(item)]
        events = store.filter_unpersisted_events(events)
        for e in events:
            e.customer_impact = impact
            assert store.save_event(__import__("intelligence.ranking.ranker", fromlist=["rank"]).rank([e])[0])
    return sent


def test_escalation_alerts_once(db, monkeypatch):  # noqa: F811
    z = timedelta(0)
    sent = alerted(db, monkeypatch, ("Investigating.", "low", z), ("Major outage.", "high", z), ("Major outage continues.", "high", z))
    assert sent == ["Investigating.", "Major outage."]          # first sight as today, then the escalation, not the next update


def test_reopening_alerts_and_resolution_never_does(db, monkeypatch):  # noqa: F811
    z = timedelta(0)
    sent = alerted(db, monkeypatch, ("Major outage.", "high", z), ("This incident has been resolved.", "high", z),
                   ("The outage has recurred and payments are failing.", "high", z))
    assert sent == ["Major outage.", "The outage has recurred and payments are failing."]


def test_a_backlog_of_old_incidents_cannot_flood(db, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(store, "_maybe_push_outage_alert", lambda event, *_: sent.append(1))
    first = [_item(f"Outage {n}", "Investigating.", LISTING + f"incidents/bbbbbb{n}", published=DAY1, collected=DAY1) for n in range(40)]
    _collect(*first)
    sent.clear()
    for impact_later in (timedelta(days=30), HOUR):          # a stale backlog, then forty escalations inside one run
        events = store.filter_unpersisted_events([classify(_item(
            f"Outage {n}", f"Major outage now {impact_later}.", LISTING + f"incidents/bbbbbb{n}", published=DAY1,
            collected=DAY1 + impact_later)) for n in range(40)])
        assert sum(bool(e.alert_on_change) for e in events) <= (0 if impact_later > timedelta(days=3) else store.MAX_CHANGE_ALERTS)


# ── current state, with history kept ──

def stored(n, title, summary, url, hours):
    when = (DAY1 + hours * HOUR).isoformat()
    return {"event_id": str(n), "raw_title": title, "raw_summary": summary, "canonical_url": url, "collected_at": when,
            "published_at": DAY1.isoformat(), "geography": "Australia",
            "intelligence_source_registry": {"source_name": "Harbour Status", "url": LISTING}}


def test_readers_get_the_latest_version_of_each_item_only():
    url = LISTING + "incidents/cccccc1"
    table = [stored(1, "Outage", "Investigating.", url, 0), stored(2, "Outage", "Resolved.", url, 2),
             stored(3, "Fire - Alpha", "Going", LISTING, 0), stored(4, "Fire - Bravo", "Going", LISTING, 1)]
    got = be.load_events(lambda _t, q: table if "offset" not in q or "offset=0" in q else [], hours=24, now=DAY1 + 3 * HOUR)
    assert sorted(e["summary"] for e in got) == ["Going", "Going", "Resolved."]


def test_a_resolution_of_a_shown_old_incident_is_not_hidden_as_history(db):  # noqa: F811
    url = LISTING + "incidents/dddddd1"
    _collect(_item("Outage", "Investigating.", url, published=DAY1 - timedelta(days=10), collected=DAY1))
    _collect(_item("Outage", "Resolved.", url, published=DAY1 - timedelta(days=10), collected=DAY1 + HOUR))
    assert [r["suppressed"] for r in rows(db)] == [rows(db)[0]["suppressed"]] * 2


# ── distinct incident ids are never one report ──

@pytest.mark.parametrize("same_day", [True, False])
def test_identical_text_under_two_incident_ids_is_two_records(db, same_day):  # noqa: F811
    a = _item("Incident with Pull Requests", "Some users saw errors.", "https://status.example/incidents/1xzmt89vv61l")
    b = _item("Incident with Pull Requests", "Some users saw errors.", "https://status.example/incidents/2zfqmghmg3s3",
              published=DAY1 if same_day else DAY1 + timedelta(days=3))
    assert len(store.dedup_in_run([classify(a), classify(b)])) == 2
    _collect(a)
    assert len(_collect(b)) == 1 and len(rows(db)) == 2
    assert _collect(b) == [] and _collect(a) == []


def test_different_reports_sharing_an_unregistered_address_are_all_shown():
    url = "https://wire.example/live-blog"
    table = [stored(n, f"Report {n}", "Different matter.", url, n) for n in range(5)]
    got = be.load_events(lambda _t, q: table if "offset" not in q or "offset=0" in q else [], hours=24, now=DAY1 + 6 * HOUR)
    assert len(got) == 5


# ── the corroboration limit is disclosed, and independent reporting is kept even when it cannot be shown ──

def test_both_reports_are_kept_and_the_limit_is_stated_where_it_matters():
    from intelligence import alert_dispatcher as ad
    from intelligence import brief_themes as bt
    now = DAY1 + timedelta(hours=2)
    es = be.build_evidence(two_outlets(), now=now, window_hours=24)
    (i,) = es.incidents
    assert i.publishers == 2 and {"ABC News", "SMH"} <= {part.split(" (")[0] for part in i.evidence_basis}
    (inc,) = ic.cluster_incidents(two_outlets(), now=now, force=True)
    text = str(ad.build_payload("alert", inc, dt.tier_for_incident(inc, now=now), now))
    assert "2 publishers; separate origins shown: 1" in text and "independent publishers" not in text
    lane = bt.Lane.__new__(bt.Lane)
    lane.stories = [bt.StoryLine.__new__(bt.StoryLine)]
    for name, value in (("theme", "T"), ("lead_title", "Title"), ("lead_source", "ABC News"), ("publishers", 3), ("ratio", 1.0),
                        ("why", "spike"), ("per_day", 1.0), ("reports", 3), ("names", [])):
        object.__setattr__(lane.stories[0], name, value)
    lane.unverified, lane.running = [], []
    line = bt.format_lane(lane)[1]
    assert "2 other publishers, origins not checked" in line and "independent" not in line


def test_a_material_single_publisher_report_is_still_tiered_for_delivery():
    now = DAY1 + timedelta(hours=2)
    alone = [report(1, "ABC News", TITLE, "Customers could not pay.")]
    (inc,) = ic.cluster_incidents(alone, now=now, force=True)
    tier = dt.tier_for_incident(inc, now=now)
    assert tier.tier in (dt.IMMEDIATE_ALERT, dt.SCHEDULED_BRIEF) and tier.evidence["evidence_status"] == "reported"
