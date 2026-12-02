"""The delivered brief is short; the full brief is stored beneath it and no delivered assessment loses any of its qualification."""
import pytest

from intelligence import brief_compact as bc
from intelligence import eod_assessment as ea


@pytest.fixture(autouse=True)
def _v2(monkeypatch, request):
    if "legacy" not in request.node.name:
        monkeypatch.setenv(bc.V2_FLAG, "1")


JUDGEMENT = """Assessment run 2026-12-01: Assessment completed.
Model-drafted from public sources.

Judgement 1 [J-A] Australian national and systemic resilience - NEW 2026-12-01
- Assessment (judgement): First new thing. It has a second sentence.
- Confidence: moderate (one origin).
- Uncertainty: Effect is unmeasured. More detail here.
- Implications (forecast, not fact): Check the thing. And more.
- Watch: Filing; trigger: published; check by 2026-12-20.
- Review by 2026-12-20. First issued 2026-12-01. Evidence review: passed.
- Evidence: Someone: https://example.org/a

Judgement 2 [J-B] Professional and sector resilience - NEW 2026-11-30
- Assessment (judgement): Old thing already briefed. Second.
- Confidence: limited.

- 1 judgement(s) awaiting evidence review are not shown."""

INVESTIGATIONS = """Preamble.

INV-ONE (immediate; open)
- Assessment (judgement): Changed wording. Tail.
- Confidence: moderate (basis).
- Uncertainty: Allegation only. Rest.
- Review by 2026-12-06. First issued 2026-11-30.

INV-TWO (emerging; open)
- Assessment (judgement): Same wording.
- Confidence: moderate.
- Review by 2026-12-20. First issued 2026-11-29."""


def full() -> str:
    parts = ["⚠️ <b>COLLECTION INCOMPLETE. Collecting: regulators and others. Not collected: energy.</b>", "",
             "<b>🌙 END-OF-DAY ASSESSMENT — Tuesday</b>", "<i>18:00 AEDT</i>", "",
             "<b>ANALYST JUDGEMENTS (separate)</b>", *JUDGEMENT.split("\n"), "",
             "<b>1. EXECUTIVE BOTTOM LINE</b>", "- NO MATERIAL CHANGE since the morning brief across 5 report(s) collected since then.",
             "- Overall confidence: LOW (collection was degraded).", "", "",
             "<b>2. MATERIAL CHANGES SINCE THE MORNING BRIEF</b>", "- No material change identified.", "",
             "<b>3. NATIONAL AND SYSTEMIC RESILIENCE (Australia)</b>",
             *[f"- Fire near town {n} (current hazard; 1 reports; inc-000000000{n})" for n in range(9)], "",
             "<b>7. OVERNIGHT WATCH</b>", "- Restoration: Thing [inc-abc]. Next check: status page", "",
             "<b>8. OUTSTANDING UNCERTAINTY AND INTELLIGENCE GAPS</b>", "- 1 of 2 material item(s) rest on a single or unverified source.",
             "- Official warnings are active in VIC. Most serious: emergency.", "",
             "<b>INVESTIGATIONS (short form)</b>", *INVESTIGATIONS.split("\n"), "",
             "<b>PERSONAL CAPACITY (separate)</b>", "<b>⚡ CAPACITY TODAY</b>", "  ok", "", "🤖 <i>TJRHQ</i>"]
    return "\n".join(parts)


PREVIOUS = "\n".join([JUDGEMENT.split("\n\n")[2], "", INVESTIGATIONS.split("\n\n")[2]])


def test_short_form_keeps_warnings_limits_and_the_full_text():
    text = bc.compose(full(), PREVIOUS)
    sent = bc.delivered_part(text)
    assert text.endswith(full()) and bc.MARKER not in sent
    assert sent.count("First new thing. It has a second sentence.") == 1 and "Confidence: moderate (one origin)." in sent
    assert "Limit: Effect is unmeasured. More detail here." in sent and "So what (forecast): Check the thing. And more." in sent
    assert "Standing assessments" in sent and "Professional and sector resilience</b> (limited confidence): Old thing already briefed." in sent
    assert all(f"Fire near town {n} (current hazard)" in sent for n in range(9))            # warnings are never capped
    assert "Official warnings are active in VIC" in sent and "COLLECTION INCOMPLETE. Not collected: energy." in sent
    assert "<b>ONE</b>: Changed wording. Tail." in sent and "Limit: Allegation only. Rest." in sent
    assert "Confidence: moderate (basis)." in sent and "<b>TWO</b> (standing, unchanged, moderate confidence, review 2026-12-20): Same wording." in sent
    assert "awaiting evidence review" in sent and "No material change in monitored incidents" in sent
    assert "inc-" not in sent and "https://" not in sent and "• \n" not in sent


def test_stored_text_still_reads_back_the_same_incidents():
    text = bc.compose(full(), PREVIOUS)
    assert ea._entries(text) == ea._entries(full())


def test_unrecognised_text_is_sent_unchanged():
    assert bc.compose("<b>Something else</b>\nhello", None) == "<b>Something else</b>\nhello"
    assert bc.delivered_part("legacy text") == "legacy text"


def test_flag_is_off_by_default():
    assert not bc.enabled({}) and bc.enabled({bc.FLAG: "1"})


def test_recognises_what_the_real_generators_build():
    """Headings are matched by name: a renamed section in either product must fail here, not silently send the long brief."""
    from intelligence import investigation_brief as ib

    for title, sections in (("MORNING", ea.assess_morning([], None, judgements=["- NOT AVAILABLE. Sample."])),
                            ("EVENING", ea.assess([], None))):
        lines = [f"<b>{title}</b>", "<i>07:00</i>", ""]
        for heading, body in sections:
            lines += [f"<b>{heading}</b>", *body, ""]
        lines += [f"<b>{ib.HEADING}</b>", "- NOT AVAILABLE. Sample investigations.", ""]
        text = bc.compose("\n".join(lines), None)
        sent = bc.delivered_part(text)
        assert bc.MARKER in text and "EXECUTIVE ASSESSMENT" in sent and "Sample investigations." in sent
        assert ("MORNING" != title) or "NOT AVAILABLE. Sample." in sent
        heads = [h for h, _ in sections]
        assert any("NATIONAL AND SYSTEMIC" in h for h in heads) and any("PROFESSIONAL AND SECTOR" in h for h in heads)
        assert any("MATERIAL CHANGES SINCE" in h or "MATERIAL CHANGES AND EMERGING" in h for h in heads)
        assert any("OVERNIGHT WATCH" in h or "FORWARD WATCH" in h for h in heads)
        assert any("INTELLIGENCE GAPS" in h for h in heads)


def test_a_changed_judgement_keeps_every_sentence_of_its_limit_and_its_confidence_basis():
    text = full().replace("(one origin).", "(single ministry origin, not corroborated).")
    text = text.replace("Effect is unmeasured. More detail here.", "Recovery was announced. This is not evidence service was restored.")
    sent = bc.delivered_part(bc.compose(text, JUDGEMENT))
    assert "not evidence service was restored" in sent and "single ministry origin, not corroborated" in sent
    assert "Updated · Australian national" in sent


def test_an_unchanged_judgement_in_its_short_form_is_still_recognised():
    long = ["Judgement 1 [J-A] Area - NEW 2026-12-01", "- Assessment (judgement): A.", "- Why (analysis): Because. Assumes: K.",
            "- Confidence: limited (b).", "- Uncertainty: U. V. Alternative explanation: other."]
    short = ["Judgement 1 [J-A] Area - STANDING, not reassessed since 2026-12-01", "- Assessment (judgement): A.",
             "- Confidence: limited (b).", "- Uncertainty: U. V. Assumes: K."]
    assert bc._qualification(long) == bc._qualification(short)


def test_a_changed_investigation_limit_is_not_reported_as_no_change():
    previous = full().replace("Allegation only. Rest.", "Confirmed finding.")
    sent = bc.delivered_part(bc.compose(full(), previous))
    assert "<b>ONE</b>" in sent and "Allegation only. Rest." in sent and "<b>TWO</b> (standing, unchanged" in sent and "Same wording." in sent


def test_a_no_change_line_is_scoped_and_new_changes_are_listed_before_continuing_items():
    sent = bc.delivered_part(bc.compose(full(), PREVIOUS))
    assert "• No material change identified in monitored incidents and regulator actions." in sent
    lines = [*(f"- Continuing, no new reporting: item {n}" for n in range(8)), "- NEW: Something happened"]
    shown = bc._developments([("2. MATERIAL CHANGES SINCE THE MORNING BRIEF", lines)])
    assert shown[0] == "• NEW: Something happened" and shown[-1] == "• 3 more change(s) in the full text."


def test_every_judgements_indicators_are_consolidated_into_the_watch_not_only_the_changed_ones():
    both = full().replace("- Confidence: limited.", "- Confidence: limited.\n- Watch: Second filing; trigger: lodged; check by 2026-12-05.")
    previous = "\n".join([JUDGEMENT.split("\n\n")[2].replace("- Confidence: limited.", "- Confidence: limited.\n- Watch: Second filing; trigger: lodged; check by 2026-12-05."), ""])
    sent = bc.delivered_part(bc.compose(both.replace("\n- Watch: Second filing; trigger: lodged; check by 2026-12-05.", "", 0), previous))
    assert "2026-12-05: Second filing (trigger: lodged)" in sent and "2026-12-20: Filing (trigger: published)" in sent
    assert sent.index("2026-12-05: Second filing") < sent.index("2026-12-20: Filing")           # soonest first


def test_official_warnings_are_always_stated_and_hazards_are_not_called_warnings():
    quiet = full().replace("- Official warnings are active in VIC. Most serious: emergency.",
                           "- Official warnings: none held as current. Emergency feeds for NSW are not collected.")
    sent = bc.delivered_part(bc.compose(quiet, PREVIOUS))
    assert "Official warnings: none held as current. Emergency feeds for NSW are not collected." in sent
    none = bc.delivered_part(bc.compose(full().replace("- Official warnings are active in VIC. Most serious: emergency.", "- Official warnings: none active."), PREVIOUS))
    assert "Official warnings: none active." in none
    bluf = ["- Australian service disruptions open: 0; current hazards: 0."]
    assert "current hazards:" not in " ".join(x for x in bc.delivered_part(bc.compose(
        full().replace("- NO MATERIAL CHANGE since", bluf[0] + "\n- NO MATERIAL CHANGE since"), PREVIOUS)).split("\n") if "Australian service disruptions" in x)


def test_a_brief_with_nothing_new_leads_with_the_standing_assessment_not_a_blank_executive():
    sent = bc.delivered_part(bc.compose(full(), JUDGEMENT))
    assert "<b>Analyst:</b> Standing assessment, " in sent.split("KEY JUDGEMENTS")[0]


def test_legacy_form_is_unchanged_while_the_v2_flag_is_off():
    sent = bc.delivered_part(bc.compose(full(), PREVIOUS))
    assert "not restated: Professional and sector resilience (limited confidence)" in sent and "Old thing" not in sent
    assert "No change: TWO (review 2026-12-20)" in sent and "Standing assessments" not in sent
    assert "Official warnings: none active" not in sent and "hazards detected in collected reporting" not in sent


def test_a_standing_assessment_the_executive_already_states_is_not_repeated_beneath_it():
    text = full().replace("Model-drafted from public sources.", "Model-drafted from public sources.\n- Executive (analysis): Old thing already briefed. Second.")
    sent = bc.delivered_part(bc.compose(text, JUDGEMENT))
    assert sent.count("Old thing already briefed") == 1
