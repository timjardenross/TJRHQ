"""Morning prepares the day, evening closes it: two products from one record, no placeholders, no internal identifiers."""
import pytest

from intelligence import brief_compact as bc
from intelligence import brief_coverage as cov
from intelligence import brief_editorial as ed

J = """Assessment run 2026-12-02: Assessment completed.

Judgement 1 [J-A] Australian national and systemic resilience - NEW 2026-12-03
- Assessment (judgement): Operators now face rebuild-while-compromised rules. However, dates are unconfirmed.
- Confidence: moderate (one origin).
- Uncertainty: Effect is unmeasured. More.
- Implications (forecast, not fact): Plan segregation work. And more.
- Australian relevance: Direct for listed assets. More.
- Watch: Hearing on 9 December in the Federal Court; trigger: judgment published; check by 2026-12-09.
- Watch: Regulator guidance; trigger: new version; check by 2026-12-20.
- Review by 2026-12-20. First issued 2026-12-03.

Judgement 2 [J-B] Professional and sector resilience - STANDING, not reassessed since 2026-11-30
- Assessment (judgement): Payments coordination is ahead of tested capability. Second.
- Confidence: moderate.
- Review by 2026-12-20.

- Information screening note."""
INV = """INV-TRIPLE-ZERO (immediate; open)
- Assessment (judgement): Emergency-call failures persist. Tail.
- Confidence: moderate.
- Watch: ACMA report; trigger: published; check by 2026-12-06.
- Review by 2026-12-06."""


def full(title, counts="- Australian service disruptions open: 2; current hazards: 1.", extra=(), warnings=("- Official warnings are active in VIC. Most serious: Watch and Act.",),
         restoration="- Restoration: Thing [inc-abc]. Next check: status page"):
    parts = ["⚠️ <b>COLLECTION INCOMPLETE. Collecting: regulators. Not collected: energy; water.</b>", "", f"<b>{title}</b>", "<i>time</i>", "",
             "<b>ANALYST JUDGEMENTS (separate)</b>", *J.split("\n"), "- Requirements today's evidence could not serve: Water status; Transport freight.", "",
             "<b>1. EXECUTIVE BOTTOM LINE</b>", counts, "- NO MATERIAL CHANGE since the morning brief.", "",
             "<b>2. MATERIAL CHANGES SINCE THE MORNING BRIEF</b>", "- NEW: Outage at Example Telco (ongoing; 1 reports; inc-0000000001)",
             "- Restored: Example bank payments restored", *extra, "",
             "<b>3. NATIONAL AND SYSTEMIC RESILIENCE (Australia)</b>", "- Fire near Alpha (current hazard; 1 reports; inc-0000000002)", "",
             "<b>7. OVERNIGHT WATCH</b>", restoration, "- Restoration: Example Telco outage [inc-1]. Next check: carrier status page", "",
             "<b>8. OUTSTANDING UNCERTAINTY AND INTELLIGENCE GAPS</b>", *warnings, "",
             "<b>INVESTIGATIONS (short form)</b>", *INV.split("\n"), "", "🤖 <i>TJRHQ</i>"]
    return "\n".join(parts)


MORNING = "☀️ MORNING BRIEF — Thursday 03 December 2026"
EVENING = "🌙 END-OF-DAY ASSESSMENT — Thursday 03 December 2026"


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv(bc.V2_FLAG, "1")


def sent(title, previous="", **kw):
    return bc.delivered_part(bc.compose(full(title, **kw), previous))


def test_a_placeholder_operational_record_is_dropped_and_a_real_one_kept():
    text = sent(MORNING)
    assert "Thing" not in text and "Example Telco outage" in text
    assert not ed.usable_record("- Restoration: Thing [inc-abc]. Next check: status page")
    assert ed.usable_record("- Restoration: Telstra mobile voice outage. Next check: carrier page")
    assert not ed.usable_record("- TBD") and not ed.usable_record("• Restoration: ")


def test_no_internal_identifiers_or_validation_wording_in_the_delivered_part():
    for title in (MORNING, EVENING):
        text = sent(title)
        assert "J-A" not in text and "inc-" not in text and "[J-" not in text and "Judgement 1" not in text
        assert "drafts failed validation" not in text and "Evidence review" not in text


def test_morning_and_evening_serve_different_purposes_from_the_same_record():
    morning, evening = sent(MORNING), sent(EVENING)
    assert "OVERNIGHT DEVELOPMENTS" in morning and "TODAY AND THE WEEK AHEAD" in morning and "SINCE THE MORNING BRIEF" not in morning
    assert "SINCE THE MORNING BRIEF" in evening and "RISK PICTURE" in evening and "OVERNIGHT AND NEXT DAY" in evening and "TODAY AND THE WEEK AHEAD" not in evening
    assert "Standing · Professional and sector resilience</b> (since 2026-11-30; moderate confidence): Payments coordination is ahead of tested capability." in morning
    assert "Payments coordination" not in evening and "remain in force" in evening      # standing is context in the morning, not repeated at close


def test_the_evening_states_whether_the_environment_improved_deteriorated_or_held():
    now = full(EVENING)
    better = bc.delivered_part(bc.compose(now, full(MORNING, counts="- Australian service disruptions open: 5; current hazards: 3.")))
    worse = bc.delivered_part(bc.compose(now, full(MORNING, counts="- Australian service disruptions open: 0; current hazards: 0.")))
    same = bc.delivered_part(bc.compose(now, full(MORNING)))
    assert "has improved" in better and "has deteriorated" in worse and "broadly unchanged" in same
    assert "No basis to compare" in sent(EVENING)


def test_new_changed_and_standing_are_labelled_and_the_lead_carries_its_qualification():
    text = sent(MORNING)
    assert "New · Australian national and systemic resilience</b> (moderate confidence): Operators now face rebuild-while-compromised rules. However, dates are unconfirmed." in text
    assert "Implication: Plan segregation work." in text and "For Australia: Direct for listed assets." in text and "Main uncertainty: Effect is unmeasured." in text
    assert text.index("BOTTOM LINE") < text.index("New ·")


def test_official_warnings_lead_when_active_and_state_their_limit_when_unreported():
    active = sent(MORNING)
    assert active.index("OFFICIAL WARNINGS") < active.index("BOTTOM LINE") and "Watch and Act" in active
    none = sent(MORNING, warnings=("- Official warnings: none active.",))
    assert "OFFICIAL WARNINGS" not in none and "Official warnings: none active." in none
    unreported = sent(MORNING, warnings=())
    assert "none is confirmed or ruled out" in unreported
    assert "Hazards detected in collected reporting (not official warnings): 1" in active and "Fire near Alpha (current hazard)" in active


def test_strategic_watch_separates_dated_events_triggers_and_our_own_review_dates():
    text = sent(MORNING)
    assert "Dated external events" in text and "9 December: Hearing on 9 December in the Federal Court" in text
    assert "What would change the assessment" in text and "Regulator guidance (trigger: new version)" in text
    assert "Assessment review dates are our own schedule, not external events: next 2026-12-06" in text
    assert "Expected developments" in text and "Example Telco outage" in text


def test_coverage_names_every_gap_and_distinguishes_missing_from_insufficient():
    text = sent(MORNING)
    assert "Missing collection: energy; water." in text
    assert "Collecting but not producing enough relevant evidence: Water status; Transport freight." in text
    assert "no detected incident is not the same as no incident" in text


def test_a_brief_where_nothing_changed_says_so_without_restating_everything():
    quiet = full(EVENING).replace("- Assessment (judgement): Operators now face rebuild-while-compromised rules. However, dates are unconfirmed.",
                                  "- Assessment (judgement): Same.").replace("NEW 2026-12-03", "STANDING, not reassessed since 2026-12-01")
    text = bc.delivered_part(bc.compose(quiet, quiet))
    assert "No assessment changed since the morning brief." in text and "No assessment changed." in text


def test_warning_detail_lines_state_unstated_fields_and_rank_by_severity():
    alerts = [{"severity": "advice", "alert_type": "flood", "location": "Town", "jurisdiction": "NSW", "source_key": "nsw", "last_seen_at": "2026-12-03T01:02:03Z"},
              {"severity": "emergency_warning", "alert_type": "", "jurisdiction": "VIC", "source_key": "vic"}]
    lines = cov.warning_detail_lines(alerts)
    assert lines[0].startswith("- Warning: emergency_warning, hazard type unstated, VIC; source vic; last seen time unstated UTC.")
    assert "Town, NSW" in lines[1] and "2026-12-03 01:02 UTC" in lines[1] and "not assessed here" in lines[1]
    assert len(cov.warnings_lines(lambda limit: alerts)) == 3
    assert cov.warnings_line(lambda limit: alerts).startswith("- Official warnings are active")
