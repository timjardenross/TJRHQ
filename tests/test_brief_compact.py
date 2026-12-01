"""The delivered brief is short; the full brief is stored beneath it and nothing sent is cut mid-sentence."""
from intelligence import brief_compact as bc
from intelligence import eod_assessment as ea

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


PREVIOUS = "- Assessment (judgement): Old thing already briefed. Second.\n- Assessment (judgement): Same wording."


def test_short_form_keeps_warnings_limits_and_the_full_text():
    text = bc.compose(full(), PREVIOUS)
    sent = bc.delivered_part(text)
    assert text.endswith(full()) and bc.MARKER not in sent
    assert "First new thing. It has a second sentence." in sent and "(moderate confidence)" in sent
    assert "Limit: Effect is unmeasured." in sent and "So what (forecast): Check the thing." in sent
    assert "Old thing already briefed. (limited; unchanged since last brief)" in sent
    assert all(f"Fire near town {n} (current hazard)" in sent for n in range(9))            # warnings are never capped
    assert "Official warnings are active in VIC" in sent and "COLLECTION INCOMPLETE. Not collected: energy." in sent
    assert "<b>ONE</b> (moderate confidence): Changed wording. Tail." in sent and "No change: TWO (review 2026-12-20)" in sent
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
