"""Evidence preservation, presentation deduplication, alerting and corroboration are separate functions. SYNTHETIC; no network."""
from datetime import timedelta

import pytest

from intelligence import event_detection as ed
from intelligence.classification.classifier import classify
from intelligence.persistence import intelligence_store as store
from tests.test_intelligence_evidence_loss import (  # noqa: F401 - db is a fixture
    DAY1,
    _collect,
    _enrich,
    _item,
    db,
)

LISTING = "https://status.publisher.example/"
DAY2 = DAY1 + timedelta(days=1)


def rows(fake):
    return fake.tables.get("intelligence_events", [])


# ── preservation: distinct events, updates, and no developments from polling ──

def test_distinct_incidents_sharing_a_listing_address_are_all_kept(db):  # noqa: F811
    first = _item("Fire - Alpha Road", "Status: Going", LISTING)
    second = _item("Fire - Bravo Road", "Status: Going", LISTING)
    assert len(_collect(first)) == 1
    assert len(_collect(second)) == 1
    assert _collect(first, second) == [] and len(rows(db)) == 2


def test_same_title_and_date_with_different_detail_are_two_records(db):  # noqa: F811
    _collect(_item("Fire - Alpha Road", "Status: Going", LISTING))
    _collect(_item("Fire - Alpha Road", "Status: Safe", LISTING))
    assert sorted(r["raw_summary"] for r in rows(db)) == ["Status: Going", "Status: Safe"]
    assert len({r["dedup_hash"] for r in rows(db)}) == 2


@pytest.mark.parametrize("later", ["Services restored.", "Correction: emergency calls were affected.",
                                   "Escalated to a major outage.", "Resolved. All services normal."])
def test_correction_escalation_and_resolution_are_kept_beside_the_original(db, later):  # noqa: F811
    url = LISTING + "incidents/1"
    _collect(_item("Mobile outage", "We are investigating.", url))
    _collect(_item("Mobile outage", later, url, collected=DAY2))
    assert [r["raw_summary"] for r in rows(db)] == ["We are investigating.", later]
    assert rows(db)[0]["collected_at"] != rows(db)[1]["collected_at"]


def test_repeated_polling_creates_nothing_even_when_relative_times_move(db):  # noqa: F811
    url = LISTING + "incidents/1"
    _collect(_item("Mobile outage", "We are investigating. Updated 5 minutes ago", url))
    for n, age in enumerate(("12 minutes ago", "1 hour ago", "2 days ago")):
        assert _collect(_item("Mobile outage", f"We are investigating. Updated {age}", url,
                              collected=DAY1 + timedelta(days=n), published=None)) == []
    assert len(rows(db)) == 1


def test_text_that_alternates_is_recorded_once_per_version(db):  # noqa: F811
    url = LISTING + "incidents/1"
    for text in ("Investigating.", "Monitoring.", "Investigating.", "Monitoring.", "Investigating."):
        _collect(_item("Mobile outage", text, url))
    assert len(rows(db)) == 2


def test_one_batch_keeps_two_versions_and_drops_the_repeat():
    url = LISTING + "incidents/1"
    batch = [classify(_item("Mobile outage", t, url)) for t in ("Investigating.", "Investigating.", "Resolved.")]
    kept = store.dedup_in_run(batch)
    assert [e.raw_summary for e in kept] == ["Investigating.", "Resolved."]
    assert len({e.dedup_hash for e in kept}) == 2


# ── alerting: nothing newly retained alerts by itself ──

def test_a_retained_change_publishes_no_alert_or_event(db, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(store, "_publish_core_event", lambda *a, **k: sent.append("event"))
    monkeypatch.setattr(store, "_maybe_push_outage_alert", lambda *a, **k: sent.append("alert"))
    url = LISTING + "incidents/1"
    _collect(_item("Harbour Bank outage", "Payments are down.", url))
    first = list(sent)
    _collect(_item("Harbour Bank outage", "Payments are still down for more customers.", url, collected=DAY2))
    assert sent == first and len(rows(db)) == 2


# ── presentation: only an exact repeat from the same source is hidden; related reports stay linked ──

def test_related_but_different_reports_stay_visible_and_linked():
    out = _enrich([("Harbour Bank card payments fail", "Harbour Bank customers could not make card payments on Friday."),
                   ("Harbour Bank card payments fail again", "Harbour Bank customers could not make card payments on Saturday.")])
    assert [r[0]["signal_status"] for r in out] == ["SCORED", "SCORED"]
    assert sum(1 for r in out if r[0].get("canonical_signal_id")) == 1


def test_disjoint_vulnerability_ids_are_not_linked():
    out = _enrich([("Vendor fixes flaw", "The vendor fixed CVE-2026-1111 in its gateway."),
                   ("Vendor fixes flaw", "The vendor fixed CVE-2026-2222 in its gateway.")])
    assert not any(r[0].get("canonical_signal_id") for r in out)


# ── corroboration: shared origin adds nothing ──

def report(n, source, title, summary, url=None):
    when = DAY1.isoformat()
    return {"id": str(n), "title": title, "summary": summary, "source": source, "geography": "Australia",
            "url": url or f"https://p{n}.example/{n}", "published_at": when, "collected_at": when}


def statuses(*reports):
    return [(d.evidence_status, d.group.independent_publishers) for d in ed.run(list(reports), now=DAY1 + timedelta(hours=2))]


TITLE = "Harbour Bank outage stops card payments across Australia"


@pytest.mark.parametrize("a,b", [
    ("Customers could not pay.", "Customers could not pay."),
    ("The bank said in a statement that payments failed.", "Payments failed, the bank said in an ASX filing."),
    ("Payments failed, Reuters reported.", "Card payments were down, according to Reuters."),
])
def test_two_publishers_of_one_origin_do_not_corroborate(a, b):
    got = statuses(report(1, "iTnews", TITLE, a), report(2, "Cyber Daily", TITLE, b))
    assert got and all(status != "corroborated" and count <= 1 for status, count in got)


def test_two_publishers_with_their_own_reporting_corroborate():
    got = statuses(report(1, "iTnews", TITLE, "A merchant told iTnews its terminals stopped at noon."),
                   report(2, "Cyber Daily", "Harbour Bank card payments fail as outage hits stores", "Cyber Daily has seen error logs showing declined card payments."))
    assert ("corroborated", 2) in got   # headlines differ: a near-identical headline is treated as a copy


def test_revisions_of_one_address_never_corroborate():
    url = LISTING + "incidents/1"
    got = statuses(report(1, "iTnews", TITLE, "A merchant told iTnews its terminals stopped.", url),
                   report(2, "Cyber Daily", TITLE, "Cyber Daily has seen the same page.", url))
    assert all(count <= 1 for _, count in got)


# ── rollout: the first run meets a backlog ──

def test_first_run_over_stored_rows_re_stores_nothing_and_presents_no_old_change_as_new(db, monkeypatch):  # noqa: F811
    alerts = []
    monkeypatch.setattr(store, "_maybe_push_outage_alert", lambda *a, **k: alerts.append(1))
    old = [_item(f"Mobile outage {n}", "We are investigating.", LISTING + f"incidents/{n}") for n in range(20)]
    _collect(*old)
    alerts.clear()
    assert _collect(*old) == [] and len(rows(db)) == 20
    later = DAY1 + timedelta(days=30)
    changed = [_item(f"Mobile outage {n}", "Resolved.", LISTING + f"incidents/{n}", collected=later) for n in range(20)]
    _collect(*changed)
    assert len(rows(db)) == 40 and alerts == []
    assert all(r["suppressed"] and r["suppression_reason"] == "retained_history" for r in rows(db)[20:])
    assert _collect(*changed) == [] and len(rows(db)) == 40


def test_a_moved_link_with_the_same_title_date_and_text_is_not_a_revision(db):  # noqa: F811
    _collect(_item("Mobile outage", "We are investigating.", "https://short.example/a1"))
    assert _collect(_item("Mobile outage", "We are investigating.", "https://short.example/b2")) == [] and len(rows(db)) == 1


def test_a_second_version_of_an_address_within_one_batch_never_alerts():
    url = LISTING + "incidents/1"
    batch = [classify(_item("Mobile outage", "Investigating.", url)),
             classify(_item("Mobile outage escalated", "Major outage.", url))]
    kept = store.dedup_in_run(batch)
    assert [e.retained_change for e in kept] == [False, True]
