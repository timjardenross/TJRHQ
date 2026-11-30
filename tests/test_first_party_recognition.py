"""A publisher's own feed is primary for its own service or area only. Made-up reports; no database or network."""
from datetime import datetime, timezone

import pytest

from intelligence import brief_evidence as be
from intelligence import eod_assessment as ea
from intelligence import event_detection as ed
from intelligence import weekly_evidence as we

NOW = datetime.now(timezone.utc)


def event(source, title, geography="AU", summary=""):
    return {"id": "11111111-aaaa", "title": title, "summary": summary, "source": source, "geography": geography,
            "collected_at": NOW.isoformat(), "published_at": NOW.isoformat(), "url": "https://example.invalid/a"}


def shown(e):
    sections = ea.assess_morning([e], None, now=NOW, caveat=None, coverage=[], limitations=[], retained=[], judgements=None,
                                 evening_row=None)
    return any(e["id"][:8] in line or be.build_evidence([e], now=NOW, window_hours=72).incidents[0].incident_id in line
               for _heading, body in sections for line in body)


@pytest.mark.parametrize("source,title", [
    ("Cloudflare Status", "Cloudflare Status: Network outage in Sydney (investigating)"),
    ("Supabase Status", "Supabase Status: outage in Sydney region (investigating)"),
    ("Geoscience Australia Earthquakes", "Earthquake M5.2 — near Newcastle, NSW"),
    ("TPG Telecom Service Status", "TPG mobile network outage in Sydney (investigating)"),
])
def test_own_feed_reaches_the_morning_assessment(source, title):
    assert ed.detect_candidate(event(source, title)).kind == we.PRIMARY
    assert shown(event(source, title))


@pytest.mark.parametrize("source,title,geography", [
    ("Cloudflare Status", "Cloudflare Status: Telstra network outage in Sydney", "AU"),     # speaks about another organisation
    ("Geoscience Australia Earthquakes", "Earthquake M2.1 — near Newcastle, NSW", "AU"),    # below the magnitude floor
    ("Geoscience Australia Earthquakes", "Earthquake M6.0 — Banda Sea", "GLOBAL"),          # outside its jurisdiction
    ("Geoscience Australia Earthquakes", "Cyber attack on Sydney water supply", "AU"),      # outside its area
    ("Some Cloudflare Status Mirror", "Cloudflare network outage in Sydney", "AU"),         # not the publisher's own feed
])
def test_nothing_else_is_promoted(source, title, geography):
    assert ed.detect_candidate(event(source, title, geography)).kind == we.source_kind(source)


def test_other_readers_of_the_name_are_unchanged():
    assert we.source_kind("Cloudflare Status") == we.UNKNOWN


def test_the_register_is_primary_for_its_own_entries_only():
    assert ed.detect_candidate(event("Federal Register of Legislation", "Made-up Payments Determination 2026")).kind == we.PRIMARY
    assert ed.detect_candidate(event("Federal Register of Legislation news", "Made-up Payments Determination 2026")).kind == we.UNKNOWN


@pytest.mark.parametrize("title", [
    "Cloudflare Status: Network outage in Sydney (resolved)",
    "Cloudflare Status: Scheduled maintenance completed in Sydney",
])
def test_resolved_and_maintenance_notices_stay_out(title):
    assert not shown(event("Cloudflare Status", title))


def test_a_status_feed_alone_is_not_corroboration():
    view = be.build_evidence([event("Cloudflare Status", "Cloudflare Status: Network outage in Sydney (investigating)")], now=NOW,
                             window_hours=72).incidents[0]
    assert (view.evidence_status, view.independent_publishers) == ("officially_confirmed", 1)
