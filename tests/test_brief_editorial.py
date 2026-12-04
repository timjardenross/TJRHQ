"""Morning prepares the day, evening closes it: one record, intelligence ordered by consequence, no placeholders, no internal identifiers."""
import pytest

from intelligence import brief_compact as bc
from intelligence import brief_coverage as cov
from intelligence import brief_editorial as ed

J = """Assessment run 2026-12-03: Assessment completed.

Judgement 1 [J-A] Australian national and systemic resilience - STANDING, not reassessed since 2026-12-01
- Assessment (judgement): Regulators now treat a shared provider failure as a route to system-wide stress. However, no rule change is confirmed.
- Confidence: moderate (one origin).
- Uncertainty: Effect is unmeasured. More.
- Implications (forecast, not fact): Firms should map providers. And more.
- Australian relevance: Direct: APRA-regulated banks and market infrastructures. More.
- Watch: Hearing on 9 December in the Federal Court; trigger: judgment published; check by 2026-12-09.
- Watch: ASX milestones by 30 June 2027; trigger: met or missed; check by 2026-12-20.
- Watch: Regulator guidance; trigger: new version; check by 2026-12-20.
- Review by 2026-12-20.
- Evidence: Reg: https://example.gov.au/a (dated 2026-12-01)

Judgement 2 [J-B] Material emerging and cascading risks - NEW 2026-12-03
- Assessment (judgement): A critical Java vulnerability (CVE-2026-114938) allows remote code execution.
- Confidence: moderate.
- Implications (forecast, not fact): Restrict input. And more.
- Australian relevance: Australian entities regulated under SOCI face uninventoried dependencies.
- Evidence: Cisa: https://example.gov/b (dated 2026-11-17)

Judgement 3 [J-C] Australian national and systemic resilience - NEW 2026-12-03
- Assessment (judgement): Agentic tools shorten the time between exposure and exploitation in finance.
- Confidence: moderate.
- Uncertainty: Australian outcomes are unmeasured.
- Implications (forecast, not fact): Remediation windows compress.
- Australian relevance: Australian entities under CPS 234 face faster probing.
- Watch: Council statement; trigger: new step on providers; check by 2026-12-20.
- Review by 2026-12-20.
- Evidence: Reg: https://example.gov.au/c (dated 2026-12-02)

- Information screening note."""
INV = """INV-AI-CYBER-FINANCE (emerging; open)
- Last assessed 2026-11-30.
- Assessment (judgement): Regulators agree AI raises attack speed. Tail.
- Confidence: moderate.
- Watch: Court report; trigger: published; check by 2026-12-06.
- Review by 2026-12-06."""


def full(title, clock="07:00", counts="- Australian service disruptions open: 2; current hazards: 1.", judgements=J, inv=INV,
         warnings=("- Official warnings are active in VIC. Most serious: Watch and Act.",), restoration="- Restoration: Thing [inc-abc]. Next check: status page",
         notice="COLLECTION INCOMPLETE. Collecting: regulators. Not collected: energy; water.", counts_lines=True,
         changes=("- NEW: Outage at Example Telco (ongoing; 1 reports; inc-0000000001)", "- Restored: Example bank payments restored")):
    parts = [f"⚠️ <b>{notice}</b>", "", f"<b>{title}</b>", f"<i>{clock} AEDT</i>", "", "<b>ANALYST JUDGEMENTS (separate)</b>", *judgements.split("\n"),
             "- Requirements today's evidence could not serve: Water supply status; Transport freight.", "",
             "<b>1. EXECUTIVE BOTTOM LINE</b>", *([counts] if counts_lines else []), "- NO MATERIAL CHANGE since the morning brief.", "",
             "<b>2. MATERIAL CHANGES SINCE THE MORNING BRIEF</b>", *(changes or ("- No material change identified.",)), "",
             "<b>3. NATIONAL AND SYSTEMIC RESILIENCE (Australia)</b>", "- Fire near Alpha (current hazard; 1 reports; inc-0000000002)", "",
             "<b>7. OVERNIGHT WATCH</b>", restoration, "- Restoration: Example Telco outage [inc-1]. Next check: carrier status page", "",
             "<b>8. OUTSTANDING UNCERTAINTY AND INTELLIGENCE GAPS</b>", *warnings, "",
             "<b>INVESTIGATIONS (short form)</b>", *inv.split("\n"), "", "🤖 <i>TJRHQ</i>"]
    return "\n".join(parts)


MORNING = "☀️ MORNING BRIEF — Thursday 03 December 2026"
EVENING = "🌙 END-OF-DAY ASSESSMENT — Thursday 03 December 2026"


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv(bc.V2_FLAG, "1")


def sent(title, previous="", **kw):
    return bc.delivered_part(bc.compose(full(title, **kw), previous))


def test_a_placeholder_operational_record_is_dropped_and_a_real_one_kept():
    text = sent(MORNING, changes=("- NEW: Outage at Telstra mobile voice (ongoing; 1 reports; inc-0000000001)",))
    assert "Thing" not in text and "Telstra mobile voice" in text
    assert not ed.usable_record("- Restoration: Thing [inc-abc]. Next check: status page")
    assert ed.usable_record("- Restoration: Telstra mobile voice outage. Next check: carrier page")
    assert not ed.usable_record("- TBD") and not ed.usable_record("• Restoration: ")


def test_no_internal_identifiers_validation_wording_or_cve_text_in_the_delivered_part():
    for title in (MORNING, EVENING):
        text = sent(title)
        assert "J-A" not in text and "inc-" not in text and "[J-" not in text and "Judgement 1" not in text
        assert "drafts failed validation" not in text and "Evidence review" not in text
        assert "CVE-" not in text and "MITRE" not in text          # technical advisories stay in the daily layer, so no licence notice is needed here


def test_the_period_and_baseline_match_the_edition_and_its_clock():
    morning, evening = sent(MORNING), sent(EVENING, clock="18:00")
    assert "Covering 18:00 yesterday to 07:00 AEDT" in morning and "Covering 07:00 to 18:00 AEDT" in evening
    assert "compared with" not in morning and "compared with" not in evening


def test_morning_and_evening_serve_different_purposes_from_the_same_record():
    morning, evening = sent(MORNING), sent(EVENING, clock="18:00", previous=full(MORNING))
    for head in ("EXECUTIVE INTELLIGENCE ASSESSMENT", "PRIORITY INTELLIGENCE DEVELOPMENTS", "OPERATIONAL DISRUPTIONS AND HAZARDS", "STRATEGIC RISK OUTLOOK",
                 "TODAY'S FORWARD WATCH", "INTELLIGENCE LIMITATIONS"):
        assert head in morning
    assert [morning.index(h) for h in ("EXECUTIVE INTELLIGENCE", "PRIORITY INTELLIGENCE", "OPERATIONAL DISRUPTIONS", "STRATEGIC RISK", "TODAY'S FORWARD", "INTELLIGENCE LIMITATIONS")] == sorted(
        morning.index(h) for h in ("EXECUTIVE INTELLIGENCE", "PRIORITY INTELLIGENCE", "OPERATIONAL DISRUPTIONS", "STRATEGIC RISK", "TODAY'S FORWARD", "INTELLIGENCE LIMITATIONS"))
    assert "HOW THE POSITION HAS CHANGED SINCE THE MORNING BRIEF" in evening and "STRATEGIC RISK OUTLOOK" not in evening and "EXECUTIVE INTELLIGENCE" not in evening
    assert "Regulators now treat a shared provider failure" not in evening      # a standing assessment is not repeated at close


def test_nothing_personal_or_operational_housekeeping_reaches_the_reader():
    for title in (MORNING, EVENING):
        text = sent(title, previous=full(MORNING))
        for banned in ("CAPACITY", "capacitybot", "PERSONAL", "check-in", "cutoff", "review schedules", "daily layer", "Collection coverage is", "Sector coverage"):
            assert banned not in text, banned


def test_change_is_reported_by_kind_without_contradiction():
    quiet = sent(EVENING, clock="18:00", counts_lines=False, previous=full(MORNING, counts_lines=False))
    assert "Operational resilience outlook since 07:00:" in quiet and "Insufficient coverage to assess change" in quiet
    assert "No basis to compare" not in quiet and "cannot be told apart" not in quiet
    fell = sent(EVENING, clock="18:00", changes=(), previous=full(MORNING, counts="- Australian service disruptions open: 5; current hazards: 3.", changes=()))
    assert "Operational resilience outlook since 07:00: improved" in fell and "went from 8 to 3" in fell and "does not show severity" in fell
    assert "has improved" not in fell and "has deteriorated" not in fell and "fell" not in fell


def test_intelligence_is_ordered_by_consequence_not_novelty_and_technical_advisories_are_demoted():
    text = sent(MORNING, judgements=J.replace("NEW 2026-12-03", "STANDING, not reassessed since 2026-12-01"))
    first = text.index("Regulators now treat a shared provider failure")                  # standing, national, direct exposure
    second = text.index("Agentic tools shorten the time")                                  # new, applicability only
    assert first < second
    assert "Java" not in text


def test_freshness_separates_new_assessment_of_old_reporting_from_new_reporting():
    assert ed.freshness(["2026-11-17"], ed.parse_when("2026-12-03", ed.parse_when("2026-12-03", None) or __import__("datetime").date(2026, 12, 3)), "new") \
        == "New assessment of earlier reporting (published 17 November, 16 days ago)"
    today = __import__("datetime").date(2026, 12, 3)
    assert ed.freshness(["2026-12-02"], today, "new") == "New assessment, reporting published 2 December"
    assert ed.freshness(["2026-12-02"], today, "standing") == "Standing assessment"
    assert ed._event_label(["2026-12-02"], today, "new") == "Newly published"
    assert ed._event_label(["2026-11-17"], today, "new") == "Newly discovered historical information (published 17 November)"
    assert ed._event_label([], today, "changed") == "New assessment of an existing development" and ed._event_label([], today, "new") == "New assessment"


def test_regulatory_applicability_is_not_presented_as_demonstrated_exposure():
    text = sent(MORNING)
    dev = text.split("PRIORITY INTELLIGENCE DEVELOPMENTS</b>")[1].split("<b>OPERATIONAL")[0]
    assert "Regulatory coverage only" not in dev                                                  # the caveat belongs to the standing outlook, where exposure is stated
    standing = J.replace("NEW 2026-12-03", "STANDING, not reassessed since 2026-12-01")
    outlook = sent(MORNING, judgements=standing).split("STRATEGIC RISK OUTLOOK")[1].split("TODAY'S FORWARD WATCH")[0]
    assert "Agentic tools shorten the time between exposure and exploitation in finance.</b> (moderate confidence) Regulatory coverage only." in outlook
    assert "Regulators now treat a shared provider failure as a route to system-wide stress. However, no rule change is confirmed.</b> (moderate confidence) Regulatory coverage only." not in outlook
    assert ed.relevance_kind("Australian entities regulated under SOCI face risk.") == "applicability"
    assert ed.relevance_kind("Direct: banks.") == "exposure" and ed.relevance_kind("") == ""


def test_only_events_inside_the_horizon_are_dated_and_review_dates_are_not_events():
    morning = sent(MORNING)
    assert "9 December: Hearing on 9 December in the Federal Court" in morning and "30 June" not in morning and "2027" not in morning
    evening = sent(EVENING, clock="18:00", previous=full(MORNING))
    assert "Federal Court" not in evening                                                    # 6 days away: outside the 3-day evening horizon
    assert "check by" not in morning and "review dates" not in morning.lower()
    assert "Regulator guidance: if new version" in morning and "(no date set)" not in morning


def test_coverage_is_one_line_per_sector_and_says_which_condition_applies():
    rows = " | ".join(ed._sector_status("COLLECTION INCOMPLETE. Collecting: regulators. Not collected: energy; water.", ["Water supply status", "Transport freight"]))
    assert "water: no permitted collection, so today's requirement is unserved" in rows
    assert "energy: no permitted collection" in rows and "transport: collecting, but not enough relevant evidence today" in rows
    text = sent(MORNING)
    assert "Collection is absent for energy and water" in text and "water: no permitted collection" not in text    # the sector detail stays in the portal


def test_the_evening_never_says_no_unresolved_risk_while_investigations_stand():
    text = sent(EVENING, clock="18:00", previous=full(MORNING))
    assert "This applies to the areas collected only" in text


def test_an_investigation_is_changed_only_when_its_assessment_confidence_or_assessed_date_changed():
    base = full(MORNING)
    other_lines = full(MORNING, inv=INV.replace("Court report; trigger: published", "Other; trigger: x"))
    assert ed._investigations(bc._find(bc._sections(base)[1], "INVESTIGATIONS"), other_lines)[0]["changed"] is False
    moved = full(MORNING, inv=INV.replace("Last assessed 2026-11-30", "Last assessed 2026-12-02").replace("raises attack speed", "raises speed and scale"))
    assert ed._investigations(bc._find(bc._sections(base)[1], "INVESTIGATIONS"), moved)[0]["changed"] is True
    assert ed._investigations(bc._find(bc._sections(base)[1], "INVESTIGATIONS"), "")[0]["new"] is True


def test_a_quiet_evening_is_short_and_does_not_repeat_the_morning():
    standing = J.replace("NEW 2026-12-03", "STANDING, not reassessed since 2026-12-01")
    morning_text = full(MORNING, judgements=standing, restoration="", changes=())
    quiet = sent(EVENING, clock="18:00", previous=morning_text, judgements=standing, restoration="", changes=(), warnings=("- Official warnings: none active.",)).replace("<b>", "")
    long_morning = sent(MORNING, judgements=standing)
    assert len(quiet.split()) < len(long_morning.split())
    assert "CHANGES TO ASSESSMENTS" not in quiet and "What would strengthen" not in quiet and "MOST CONSEQUENTIAL" not in quiet


def test_a_strategic_hypothesis_is_shown_labelled_when_the_record_carries_one():
    with_h = J.replace("- Information screening note.", "- Strategic hypothesis (analytical, to be tested): Faster attacks and shared providers may compound.\n- Information screening note.")
    text = sent(MORNING, judgements=with_h)
    assert "Analytical hypothesis (unverified, not a judgement): Faster attacks and shared providers may compound." in text
    assert "Analytical hypothesis (unverified, not a judgement)" in text


def test_warning_detail_lines_state_unstated_fields_and_rank_by_severity():
    alerts = [{"severity": "advice", "alert_type": "flood", "location": "Town", "jurisdiction": "NSW", "source_key": "nsw", "last_seen_at": "2026-12-03T01:02:03Z"},
              {"severity": "emergency_warning", "alert_type": "", "jurisdiction": "VIC", "source_key": "vic"}]
    lines = cov.warning_detail_lines(alerts)
    assert lines[0].startswith("- Warning: Emergency Warning, hazard type unstated, VIC; source vic; last seen time unstated.")
    assert "Advice, flood, Town, NSW" in lines[1] and "03 Dec 12:02 AEDT" in lines[1] and "not assessed here" in lines[1]
    assert "severity unstated" in cov.warning_detail_lines([{"severity": "unknown", "alert_type": "flood", "jurisdiction": "WA"}])[0]
    assert len(cov.warnings_lines(lambda limit: alerts)) == 3
    assert cov.warnings_line(lambda limit: alerts).startswith("- Official warnings are active")


def test_official_warnings_sit_with_disruptions_and_state_their_limit_when_unreported():
    active = sent(MORNING, warnings=("- Official warnings are active in VIC. Most serious: Watch and Act.",
                                     "- Warning: Watch and Act, bushfire, Pine Scrub, TAS; source tas_fire; last seen 03 Dec 05:00 AEDT. Effects not assessed here."))
    assert "Watch and Act: bushfire at Pine Scrub (TAS)" in active and "Typical consequences of this hazard type" in active
    assert active.index("OPERATIONAL DISRUPTIONS AND HAZARDS") < active.index("Watch and Act: bushfire")
    assert "none is confirmed or ruled out" in sent(MORNING, warnings=())
    assert "No Australian service disruption or hazard" in sent(MORNING, warnings=("- Official warnings: none active.",))


NEW_NOTICE = ("COLLECTION INCOMPLETE, as at 3 Dec. 68 registered intelligence sources remain paused. Collecting: regulators, cyber advisories. "
              "Partial collection: telecommunications (small carriers and TPG messaging only; no Telstra, Optus, NBN or Vodafone outage data); "
              "transport (South East Queensland and NSW roads only; no rail, ports or aviation elsewhere); cloud (main status pages, not AWS or Azure); "
              "physical hazards (official warnings for most states; NT from the Bureau of Meteorology only). Not collected: media, energy, water utilities. "
              "A quiet or empty section is NOT evidence of stability.")


def test_partial_collection_is_not_described_as_no_permitted_collection():
    rows = " | ".join(ed._sector_status(NEW_NOTICE, ["Water supply status", "Transport freight"]))
    assert "telecommunications: partial collection (small carriers and TPG messaging only; no Telstra, Optus, NBN or Vodafone outage data)" in rows
    assert "transport: partial collection (South East Queensland and NSW roads only; no rail, ports or aviation elsewhere); today's evidence did not serve the requirement" in rows
    assert "cloud: partial collection (main status pages, not AWS or Azure)" in rows and "physical hazards: partial collection (official warnings for most states" in rows
    assert "energy: no permitted collection" in rows and "water: no permitted collection, so today's requirement is unserved" in rows
    assert "telecommunications: no permitted" not in rows and "cloud: no permitted" not in rows and "transport: no permitted" not in rows
    text = sent(MORNING, notice=NEW_NOTICE)
    assert "Collection is absent for energy and water and partial for transport, telecommunications, cloud" in text


def test_a_warning_last_seen_after_the_briefs_own_cutoff_is_not_shown_as_available_evidence():
    early = ("- Official warnings are active in TAS. Most serious: Watch and Act (TAS).",
             "- Warning: Watch and Act, bushfire, Early Place, TAS; source tas_fire; last seen 03 Dec 06:30 AEDT. Effects not assessed here.",
             "- Warning: Watch and Act, bushfire, Late Place, TAS; source tas_fire; last seen 03 Dec 08:27 AEDT. Effects not assessed here.")
    morning = sent(MORNING, warnings=early)
    assert "Early Place" in morning and "Late Place" not in morning and "cutoff" not in morning
    evening = sent(EVENING, clock="18:00", previous=full(MORNING), warnings=early)
    assert "Late Place" in evening and "cutoff are not shown" not in evening


def test_assessment_counts_reconcile_and_status_is_independent_of_technical_classification():
    prior = full(MORNING, judgements=J.split("Judgement 3")[0].replace("NEW 2026-12-03", "NEW 2026-12-02").replace("- Information screening note.", "") )
    text = sent(EVENING, clock="18:00", previous=prior)
    assert "Assessments: 1 new, 0 changed, 2 standing (3 in force); 1 of the new or changed are technical advisories" not in text   # J-B was already in the morning
    assert "New assessment:" in text
    none = sent(EVENING, clock="18:00", previous=full(MORNING, judgements="- Information screening note."))
    assert "morning brief carried no assessments to compare with" in none
    technical_new = sent(EVENING, clock="18:00", previous=full(MORNING, judgements=J.split("Judgement 2")[0]))
    assert "technical advisory item(s) without demonstrated Australian exposure" in technical_new


def test_the_executive_is_prose_that_states_the_collective_position_and_does_not_repeat_the_outlook_text():
    text = ed.compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026", notice="COLLECTION INCOMPLETE. Collecting: regulators and ACSC. Not collected: energy; water."), "")
    top = text.split("EXECUTIVE INTELLIGENCE ASSESSMENT")[1].split("PRIORITY INTELLIGENCE DEVELOPMENTS")[0]
    outlook = text.split("STRATEGIC RISK OUTLOOK")[1].split("TODAY'S FORWARD WATCH")[0]
    assert "regulatory direction rather than operational failure" in top and "no Australian service disruption met the reporting threshold" in top
    assert "no collection for energy" not in top and "Collection is absent for energy and water" in text
    assert "<b>Overall position" not in top and "Themes:" not in top and "What remains uncertain" not in top        # prose, not a list of labels
    assert "assessment(s) are in force" not in top and "Material items:" not in top and "assessment 1" not in text.lower()
    assert "Regulators now treat a shared provider failure as a route to system-wide stress" in outlook and "However, no rule change" not in top
    assert text.index("INTELLIGENCE LIMITATIONS") > text.index("TODAY'S FORWARD WATCH")


def test_a_synthesis_judgement_leads_the_executive_and_is_not_repeated_in_the_outlook(monkeypatch):
    monkeypatch.setattr(ed, "register_changes", lambda: {"J-A": {"kind": "synthesis", "new_facts": [], "reason": ""}})
    text = ed.compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026"), "")
    top = text.split("EXECUTIVE INTELLIGENCE ASSESSMENT")[1].split("PRIORITY INTELLIGENCE DEVELOPMENTS")[0]
    outlook = text.split("STRATEGIC RISK OUTLOOK")[1].split("TODAY'S FORWARD WATCH")[0]
    assert top.replace("</b>", "").strip().startswith("Regulators now treat a shared provider failure")
    assert "Regulators now treat a shared provider failure" not in outlook and "AI Cyber Finance" in outlook


def test_developments_are_typed_say_what_happened_and_explain_significance(monkeypatch):
    monkeypatch.setattr(ed, "register_changes", lambda: {"J-C": {"kind": "", "new_facts": ["The Council issued a statement on 2 December. More detail follows."], "first_date": "2026-12-02", "reason": "x"}})
    text = ed.compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026"), "")
    dev = text.split("PRIORITY INTELLIGENCE DEVELOPMENTS</b>")[1].split("<b>OPERATIONAL")[0]
    assert "Newly published</b> (moderate confidence): The Council issued a statement on 2 December. Why it matters: Remediation windows compress." in dev
    assert "Agentic tools shorten the time between exposure and exploitation in finance." not in dev      # the assessment's own sentence is the outlook's, not the developments'
    assert "Regulatory action" not in dev                                                                  # a bare regulatory announcement without explained significance is left to the portal


def test_the_forward_watch_says_what_a_development_would_mean_for_australia(monkeypatch):
    monkeypatch.setattr(ed, "register_changes", lambda: {"J-A": {"kind": "", "new_facts": []}, "__meanings__": {"J-A": [("Regulator guidance", "New guidance would tell operators how much segregation work is expected, and by when.")]}})
    text = ed.compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026"), "")
    watch = text.split("TODAY'S FORWARD WATCH")[1].split("INTELLIGENCE LIMITATIONS")[0]
    assert "Regulator guidance: New guidance would tell operators how much segregation work is expected, and by when." in watch
    assert "assessment 1" not in watch.lower() and "assessment strengthened" not in watch


def test_official_warnings_are_summarised_by_severity_and_place_with_effects_stated_once():
    warnings = ("- Official warnings are active in TAS, VIC. Most serious: Watch and Act (TAS).",
                "- Warning: Watch and Act, bushfire, Pine Scrub, Leeka &amp; Mount Tanner, TAS; source tas_fire; last seen 03 Dec 05:00 AEDT. Effects on communities, services and infrastructure are not assessed here.",
                "- Warning: Watch and Act, bushfire, Wingaroo, TAS; source tas_fire; last seen 03 Dec 05:00 AEDT. Effects on communities, services and infrastructure are not assessed here.",
                "- Warning: Advice, flood, Avoca River, VIC; source vic_emergency; last seen 03 Dec 05:00 AEDT. Effects on communities, services and infrastructure are not assessed here.")
    text = ed.compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026", warnings=warnings), "")
    block = text.split("OPERATIONAL DISRUPTIONS AND HAZARDS</b>")[1].split("<b>STRATEGIC")[0]
    assert "Watch and Act: bushfires at Pine Scrub, Wingaroo (TAS)" in block and "Lower-level advice" not in block
    assert "Typical consequences of this hazard type, not assessed for these events" in block and block.count("not assessed") == 1
    assert "&amp;amp;" not in text and "jurisdictions" not in block


def test_investigations_show_what_changed_and_research_findings_and_never_restate_a_corrected_claim(monkeypatch):
    findings = {"INV-AI-CYBER-FINANCE": [
        {"claim": "Card theft figure", "status": "reported_unverified", "finding": "One source only. More.", "limits": "No corroboration. More.", "as_of": "2026-12-03"},
        {"claim": "Regulatory status", "status": "corrected", "finding": "CPS 230 is binding; CRS 230.0 is a draft. More.", "limits": "", "as_of": "2026-12-03"}]}
    monkeypatch.setattr(ed, "research_findings_by_investigation", lambda: findings)
    text = ed.compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026"), "")
    block = text.split("PRIORITY INTELLIGENCE DEVELOPMENTS</b>")[1].split("<b>OPERATIONAL")[0]
    assert "Reported, unverified</b>: Card theft figure. One source only. More." in block and "Limit: No corroboration" not in block
    assert "Regulatory status" not in block and "CPS 230 is binding" not in block            # a corrected claim stays in the investigation record until its status changes
    assert ed._clip("word " * 100, 40).endswith("…") and not ed._clip("A full sentence here. Then a much longer second sentence that runs on", 40).endswith("on")


def test_a_failing_v2_renderer_falls_back_to_the_previous_compact_form(monkeypatch):
    monkeypatch.setenv(bc.V2_FLAG, "1")
    monkeypatch.setattr(ed, "compose", lambda full, previous: (_ for _ in ()).throw(RuntimeError("boom")))
    text = bc._compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026"), "")
    assert "KEY JUDGEMENTS" in text or "EXECUTIVE ASSESSMENT" in text         # the legacy compact form, not an empty or full-length text


def test_reviewed_wording_from_the_register_replaces_trimmed_text_and_keeps_both_designations(monkeypatch):
    findings = [("Card theft", "Reported, not verified: card theft. Overseas processors; no confirmed Australian bank breach.")]
    monkeypatch.setattr(ed, "register_changes", lambda: {"J-A": {"kind": "synthesis", "new_facts": [], "new_dates": []}, "J-C": {"kind": "", "new_facts": ["fact."], "new_dates": ["2026-09-03", "2026-11-06"]},
                                                         "__texts__": {"parts": {("J-C", "development"): "The RBA has designated both Armaguard (3 September) and Prosegur (6 November) under the Act.",
                                                                                 ("J-A", "executive"): "Several regulators address supplier dependence."}, "findings": findings}})
    monkeypatch.setattr(ed, "research_findings_by_investigation", lambda: {"INV-X": [{"claim": "Card theft figure", "status": "reported_unverified", "finding": "long. trail.", "limits": "x.", "as_of": "2026-12-03"}]})
    text = ed.compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026"), "")
    assert "Several regulators address supplier dependence." in text
    assert "Armaguard (3 September) and Prosegur (6 November)" in text and "published 3 September and 6 November" in text
    assert "Reported, not verified</b>: card theft. Overseas processors; no confirmed Australian bank breach." in text and "long. trail." not in text


def test_forward_watch_leads_with_hazards_payments_and_cyber_and_separates_escalation_from_disruption(monkeypatch):
    items = [{"rank": 1, "theme": "payments resilience", "until": "2026-12-18", "text": "A bank or scheme statement on the reported card theft", "meaning": "Confirmation would make it a payments-security event."},
             {"rank": 3, "theme": "cyber", "until": "2026-12-18", "text": "ACSC or CISA advisories attributing attacks to AI tooling", "meaning": "That would test the regulators' concern."},
             {"rank": 3, "theme": "old", "until": "2026-11-01", "text": "Expired item", "meaning": "x"}]
    monkeypatch.setattr(ed, "register_changes", lambda: {"__watch__": items})
    warnings = ("- Official warnings are active in TAS. Most serious: Watch and Act (TAS).",
                "- Warning: Watch and Act, bushfire, Pine Scrub, TAS; source tas_fire; last seen 03 Dec 05:00 AEDT. Effects not assessed here.")
    watch = ed.compose(full("☀️ MORNING BRIEF — Thursday 03 December 2026", warnings=warnings), "").split("TODAY'S FORWARD WATCH</b>")[1].split("<b>INTELLIGENCE LIMITATIONS")[0].strip().split("\n")
    assert watch[0].startswith("• Watch and Act bushfire warnings at Pine Scrub (TAS): escalation to an Emergency Warning would raise the hazard level but is not itself evidence of disruption")
    assert watch[1].startswith("• A bank or scheme statement on the reported card theft:") and "ACSC or CISA advisories" in watch[2] and "Expired item" not in "\n".join(watch)


def test_energy_news_is_not_reported_as_energy_operational_coverage():
    notice = ("COLLECTION INCOMPLETE. Collecting: regulators. Partial collection: energy (Australian and UK news and policy only; no AEMO notices "
              "or outage data); transport (roads only). Not collected: water utilities. A quiet section is not evidence.")
    rows = ed._sector_status(notice, [])
    assert ed.ENERGY_NEWS_ONLY in rows and not any(r.startswith("energy: partial") for r in rows)
    text = " ".join(ed._limitations(rows, []))
    assert "absent for energy operational data and water" in text and "partial for transport" in text
    assert "not authoritative operational data" in text


def test_warnings_that_differ_are_never_merged_into_one_level_hazard_or_state():
    major = [("Emergency Warning", "bushfire", "METRO SOUTH COASTAL, Perth", "WA"), ("Watch and Act", "flood", "Avoca River downstream of Charlton Town", "VIC"),
             ("Watch and Act", "bushfire", "North of Triabunna", "TAS")]
    expected = ("Emergency Warning bushfire at METRO SOUTH COASTAL (WA); Watch and Act flood at Avoca River downstream of Charlton Town (VIC); "
                "Watch and Act bushfire at North of Triabunna (TAS)")
    assert ed._warning_phrase(ed._warning_groups(major)) == expected
    watch = ed._forward_watch([], [], [], None, 1, major=major)
    assert watch[0].startswith(f"• Active warnings, {expected}: escalation of a lower-level warning")
    opening = " ".join(ed._executive([], {"assessment": "A.", "implication": "", "relevance": "", "id": "x", "theme": ""}, major, [], [], False))
    assert expected in opening and "bushfire warnings at Avoca" not in opening


def test_an_emergency_warning_is_not_said_to_be_able_to_escalate_to_itself():
    watch = ed._forward_watch([], [], [], None, 1, major=[("Emergency Warning", "bushfire", "Pine Scrub", "TAS")])
    assert watch[0].startswith("• Emergency Warning bushfire warnings at Pine Scrub (TAS):") and "escalation" not in watch[0]


def test_warnings_beyond_those_named_are_counted():
    many = [("Watch and Act", "bushfire", name, "TAS") for name in ("V", "W", "X", "Y", "Z")]
    watch = ed._forward_watch([], [], [], None, 1, major=many)
    assert watch[0].startswith("• Watch and Act bushfire warnings at V, W, X and 2 more (TAS):")
    mixed = [("Watch and Act", hazard, hazard, state) for hazard, state in (("flood", "VIC"), ("bushfire", "TAS"), ("storm", "NSW"), ("heat", "SA"))]
    assert "and 1 further warning group(s)" in ed._warning_phrase(ed._warning_groups(mixed))
