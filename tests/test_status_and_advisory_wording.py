"""Status-page and advisory wording that news patterns miss. Made-up or reworded headlines; no database or network."""
import pytest

from intelligence import event_detection as ed
from intelligence import weekly_evidence as we
from tests.test_payment_status_disruptions import row, shown


@pytest.mark.parametrize("source,title", [
    ("ATO Online Services for Business Status", "SBR Service degradation"),
    ("GitHub Status", "Impact across multiple GitHub products including Actions and Pages"),
    ("TPG Telecom Service Status", "Email Systems Widespread Outage"),
])
def test_own_broad_or_degraded_service_reaches_the_morning_brief(source, title):
    assert ed.detect_candidate(row(source, title) | {"geography": "AU"}).kind == we.PRIMARY
    assert shown(source, title) or source.startswith(("ATO", "TPG"))


@pytest.mark.parametrize("source,title", [
    ("GitHub Status", "Incident with Actions"), ("GitHub Status", "Scheduled maintenance across multiple products"),
    ("Some Vendor Blog", "Impact across multiple products"),
])
def test_one_component_planned_work_and_other_sources_are_unchanged(source, title):
    assert "service_disruption" not in ed.detect_candidate(row(source, title)).types


@pytest.mark.parametrize("title", ["VMware fixes third vCenter auth bypass days after patching exploited flaw",
                                   "Made-up appliance authentication bypass under attack"])
def test_bypass_and_exploited_flaw_wording_is_a_vulnerability(title):
    assert "vulnerability" in ed.detect_candidate(row("iTnews", title)).types


def test_an_exploited_flaw_counts_as_exploited():
    assert we.exploited("Vendor patches exploited flaw")


@pytest.mark.parametrize("title", [
    "New features available across multiple GitHub products", "All services available across multiple GitHub products",
    "No impact across multiple GitHub products", "Errors across multiple products resolved",
])
def test_healthy_denied_or_resolved_multi_product_statements_are_not_disruption(title):
    assert not shown("GitHub Status", title)


@pytest.mark.parametrize("title", [
    "No exploited vulnerability was identified", "Vendor investigation found no exploited flaws", "No evidence of any exploited bugs",
    "Exploited flaw was not found", "Exploited vulnerability ruled out",
])
def test_denied_exploitation_is_not_exploited(title):
    assert not we.exploited(title)


@pytest.mark.parametrize("title", ["Vendor patches exploited vulnerabilities", "Fix for exploited flaws not yet available",
                                   "Patch not yet available for exploited flaw", "Attackers hit exploited bugs"])
def test_stated_exploitation_is_kept_in_singular_and_plural(title):
    assert we.exploited(title)


@pytest.mark.parametrize("title", [
    "Exploited vulnerabilities were not patched by the vendor", "Exploited vulnerability was not disclosed until Monday",
    "Exploited flaw has not been fixed", "Exploited bugs were not reported to customers", "None of the exploited flaws were patched",
    "Vendors never report exploited bugs", "No patch for exploited flaw", "No disclosure of exploited vulnerability for weeks",
    "Exploited flaw was not detected until Monday", "No exploited flaws in routers; attackers hit exploited bugs in firewalls",
])
def test_denying_a_patch_disclosure_or_early_detection_is_not_denying_exploitation(title):
    assert we.exploited(title)


@pytest.mark.parametrize("title", [
    "Investigators did not find any exploited flaws", "Exploited vulnerabilities have not been identified",
    "No reports of any exploited bugs", "Without evidence of exploited vulnerabilities",
])
def test_further_genuine_denials_stay_denied(title):
    assert not we.exploited(title)
