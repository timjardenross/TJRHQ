"""Payment providers' status headlines: material disruptions reach the morning brief; maintenance and foreign-only faults do not.
Made-up or reworded headlines; no database or network."""
from datetime import datetime, timezone

import pytest

from intelligence import eod_assessment as ea
from intelligence import event_detection as ed
from intelligence import weekly_evidence as we
from intelligence.classification.classifier import classify
from intelligence.classification.filter import apply_filter
from intelligence.models import IntelligenceItem

NOW = datetime.now(timezone.utc)


def row(source, title):
    return {"id": "55555555-aaaa", "title": title, "summary": "", "source": source, "geography": "GLOBAL", "collected_at": NOW.isoformat(),
            "published_at": NOW.isoformat(), "url": "https://example.invalid/p"}


def shown(source, title):
    sections = ea.assess_morning([row(source, title)], None, now=NOW, caveat=None, coverage=[], limitations=[], retained=[],
                                 judgements=None, evening_row=None)
    return [heading for heading, lines in sections if any(title[:25] in line for line in lines)]


@pytest.mark.parametrize("source,title", [
    ("Airwallex Status", "Elevated Apple Pay errors"), ("Airwallex Status", "Airwallex service disruption"),
    ("Tyro Status", "Issues with Healthpoint Claims"), ("Tyro Status", "Card transactions failing"),
    ("Wise Status", "Delayed AUD transfers"), ("Azupay Status", "PayID payments delayed"),
    ("Zai Status", "Upstream incident impacting Westpac NPP transactions"), ("Zai Status", "Increase in decline code 72 for card payments"),
])
def test_a_material_payment_disruption_reaches_the_morning_brief(source, title):
    assert shown(source, title)


@pytest.mark.parametrize("source,title", [
    ("Airwallex Status", "Scheduled maintenance for PIX"), ("Zai Status", "Planned upstream maintenance for NPP"),
    ("Tyro Status", "Scheduled Maintenance: Tyro App and Tyro Portal"), ("Airwallex Status", "Elevated PIX payment errors"),
    ("Wise Status", "Delays to some EUR payments"), ("Wise Status", "Delayed transfers to COP"),
    ("Some Other Status", "Card transactions failing"),
])
def test_maintenance_foreign_only_faults_and_other_feeds_stay_out(source, title):
    assert not shown(source, title)


def test_only_the_providers_own_service_is_first_party():
    assert ed.detect_candidate(row("Tyro Status", "Card transactions failing")).kind == we.PRIMARY
    assert ed.detect_candidate(row("Zai Status", "Upstream incident impacting Westpac NPP transactions")).kind == we.SPECIALIST


def test_a_stated_fault_is_not_escalated_as_an_outage_unless_the_provider_says_outage():
    def priority(title):
        return ed.decide(ed.correlate([ed.detect_candidate(row("Azupay Status", title))])[0], now=NOW).priority

    assert priority("Card payments delayed") == "WATCH" and priority("Card payments outage") == "ESCALATE"


def test_planned_maintenance_is_stored_but_suppressed():
    item = IntelligenceItem(source_id="x", source_name="Zai Status", source_priority=3, source_confidence_weight=0.8,
                            source_category="banking_payments", raw_title="Scheduled Zai System Maintenance Notification",
                            collected_at=NOW, published_at=NOW, canonical_url="https://example.invalid/m")
    assert apply_filter([classify(item)])[0].suppression_reason == "status_page_scheduled_maintenance"


@pytest.mark.parametrize("source,title", [
    ("Tyro Status", "EFTPOS machine connectivity"), ("Wise Status", "AUD transfers unavailable"),
])
def test_other_provider_wordings_are_recognised(source, title):
    assert ed.detect_candidate(row(source, title)).types == ("service_disruption",)


@pytest.mark.parametrize("source,title", [
    ("Wise Status", "Delay with Euro payments"), ("Azupay Status", "Atlassian outage impacting service desk availability"),
    ("Airwallex Status", "Degraded performance in Sandbox simulation features"), ("Zai Status", "RESOLVED: Payment processing issues"),
])
def test_foreign_non_service_and_resolved_notices_stay_out(source, title):
    assert not shown(source, title)


def test_a_provider_calling_it_widespread_is_an_outage():
    assert ed.detect_candidate(row("Wise Status", "Widespread unavailability of AUD transfers")).types == ("outage",)


@pytest.mark.parametrize("title", [
    "No issues processing card payments", "Card payment outages ruled out", "Card payments unaffected by errors",
    "Transfers not impacted", "Card payment errors - false alarm", "Payments aren't delayed",
])
def test_a_denied_fault_is_not_reported(title):
    assert not shown("Tyro Status", title)


@pytest.mark.parametrize("title", [
    "Card payments failing after maintenance completed", "Card payment errors following scheduled maintenance",
    "Card payments not processing", "Unable to process card transactions, service issues",
])
def test_a_real_fault_worded_with_a_negative_or_after_planned_work_is_reported(title):
    assert shown("Tyro Status", title)
    item = IntelligenceItem(source_id="x", source_name="Tyro Status", source_priority=2, source_confidence_weight=0.8,
                            source_category="critical_infrastructure", raw_title=title, collected_at=NOW, published_at=NOW,
                            canonical_url="https://example.invalid/f")
    assert apply_filter([classify(item)])[0].suppression_reason != "status_page_scheduled_maintenance"


def test_widespread_delays_are_delays_not_an_outage():
    assert ed.detect_candidate(row("Wise Status", "Widespread delays to AUD transfers")).types == ("service_disruption",)
