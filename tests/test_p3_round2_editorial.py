"""Round 2 editorial defects of the delivered briefs (flag PDB_P3_BRIEF_FIXES). All data invented; no store, network or model."""
import pytest

from intelligence import brief_compact as bc
from intelligence import brief_editorial as ed
from intelligence import captains_brief as cb

MORNING = "☀️ MORNING BRIEF — Thursday 03 December 2026"
EVENING = "🌙 END-OF-DAY ASSESSMENT — Thursday 03 December 2026"
NOTICE = "COLLECTION INCOMPLETE. Collecting: regulators. Not collected: energy; water."


def judgement(n, key, label, change, assessment, confidence="moderate", area="Australian national and systemic resilience"):
    return [f"Judgement {n} [{key}] {area} - {label}",
            f"- Assessment (judgement): {assessment}",
            f"- Reported: An invented regulator stated point {key}. [Example Authority]",
            f"- Confidence: {confidence} (one origin; AI drafted and reviewed by an independent AI, not human verified).",
            "- Uncertainty: The effect is unmeasured.",
            "- Implications (forecast, not fact): Firms may need to map providers.",
            "- Australian relevance: Direct: invented regulated entities.",
            *([f"- Change: {change}."] if change else []),
            "- Watch: Invented statement on contingency; trigger: a dated plan; check by 2027-03-31.",
            "- Review by 2026-12-20. First issued 2026-12-01. Evidence review: passed.", ""]


STANDING = judgement(1, "J-A", "STANDING, not reassessed since 2026-12-01", "", "Invented standing view about a shared provider.")
SAME = judgement(2, "J-B", "REASSESSED 2026-12-03", "unchanged", "Invented unchanged view about settlement contingency.")
NEW = judgement(3, "J-C", "NEW 2026-12-03", "new", "Invented new view about cash distribution designations.")
MOVED = judgement(4, "J-D", "REASSESSED 2026-12-03", "strengthened: the consultation was released",
                  "Invented revised view about reporting standards.")
INV = ["INV-EXAMPLE-ACCESS (immediate; open)",
       "- Assessment (judgement): Invented access failures have not stopped.",
       "- Confidence: moderate.",
       "- Change at this version: unchanged: nothing found since 1 December that changes the assessment.",
       "- Review by 2026-12-06."]
WARNINGS = ["- Official warnings are active in TAS, VIC, WA. Most serious: Emergency Warning (WA).",
            "- Warning: Emergency Warning, bushfire, Example Coastal, WA; source wa; last seen 03 Dec 06:50 AEDT. Effects not assessed here.",
            "- Warning: Watch and Act, flood, Sample River downstream of Demo Town, VIC; source vic; last seen 03 Dec 06:50 AEDT. x",
            "- Warning: Watch and Act, bushfire, North of Demoville, TAS; source tas; last seen 03 Dec 06:50 AEDT. x"]


def full(title=MORNING, judgements=(STANDING, SAME), inv=INV, warnings=(), changes=("- No material change identified.",),
         assessed=(), extra=()):
    return "\n".join([
        f"⚠️ <b>{NOTICE}</b>", "", f"<b>{title}</b>", "<i>07:00 AEDT</i>", "", "<b>ANALYST JUDGEMENTS (separate)</b>",
        "Drafted by an AI analyst from public sources and checked by a second AI pass; not human verified, for your adjudication.", "",
        *[x for j in judgements for x in j],
        "<b>1. EXECUTIVE BOTTOM LINE</b>", "- Australian service disruptions open: 0; current hazards: 0.", "",
        "<b>2. MATERIAL CHANGES SINCE THE MORNING BRIEF</b>", *changes, "",
        "<b>8. OUTSTANDING UNCERTAINTY AND INTELLIGENCE GAPS</b>", *warnings, "",
        *(["<b>CHANGE SINCE 07:00 (assessed)</b>", *assessed, ""] if assessed else []), *extra,
        "<b>INVESTIGATIONS (short form)</b>", *inv, "", "🤖 <i>TJRHQ</i>"])


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv(bc.V2_FLAG, "1")
    monkeypatch.setenv("PDB_P3_BRIEF_FIXES", "1")
    monkeypatch.setenv("INTEL_JUDGEMENTS_DIR", "/nonexistent-test")
    monkeypatch.setattr(ed, "register_changes", dict)
    monkeypatch.setattr(ed, "research_findings_by_investigation", dict)
    monkeypatch.setattr(ed, "finding_changes", lambda *a, **k: {})


def sent(previous=None, **kw):
    previous = full(judgements=(STANDING, SAME)) if previous is None else previous
    return bc.delivered_part(bc.compose(full(**kw), previous))


QUIET_EVENING = {"title": EVENING, "assessed": ("- Direction: cannot be assessed: no change in severity is established.",
                                               "- No material change in monitored events or regulator actions since 07:00. x")}


# 1. unchanged standing assessments are not restated
@pytest.mark.parametrize("title", [MORNING, EVENING])
def test_standing_and_unchanged_judgements_and_investigations_are_not_restated(title):
    kw = QUIET_EVENING if title == EVENING else {}
    text = sent(previous=full(judgements=()), judgements=(STANDING, SAME, NEW), **{**kw, "title": title})
    for restated in ("Invented standing view", "Invented unchanged view", "Invented access failures"):
        assert restated not in text, text
    assert "Invented new view" in text and "No change, not restated" in text and "Example Access" in text


def test_a_changed_confidence_level_is_a_change_even_where_the_record_says_unchanged():
    lower = judgement(2, "J-B", "REASSESSED 2026-12-03", "unchanged", "Invented unchanged view about settlement contingency.", "limited")
    text = sent(judgements=(STANDING, lower))
    assert "Revised assessment" in text and "What changed: confidence moved from moderate to limited." in text


def test_the_compact_v1_telegram_form_does_not_restate_them_either(monkeypatch):
    monkeypatch.delenv(bc.V2_FLAG)
    text = bc.delivered_part(bc.compose(full(judgements=(STANDING, SAME)), full(judgements=())))
    assert "Invented standing view" not in text and "Invented unchanged view" not in text and "Invented access failures" not in text
    assert "Unchanged since the last brief, not restated" in text and "portal" not in text.lower()
    monkeypatch.delenv("PDB_P3_BRIEF_FIXES")
    assert "Invented unchanged view" in bc.delivered_part(bc.compose(full(judgements=(STANDING, SAME)), full(judgements=())))


# 2. new is told apart from known
def test_new_and_revised_are_labelled_and_known_matter_is_named_once():
    text = sent(judgements=(STANDING, NEW, MOVED))
    developments = text.split("PRIORITY INTELLIGENCE DEVELOPMENTS</b>")[1].split("<b>OPERATIONAL")[0]
    assert "<b>New assessment" in developments and "<b>Revised assessment" in developments
    assert "Invented standing view" not in text and text.count("not restated") == 1
    assert "Since the last brief: 1 new assessment(s), 1 revised" in text
    assert developments.count("Invented new view") == 1 and text.count("Invented new view") == 1


def test_a_hazard_report_is_not_called_a_disruption():
    text = sent(judgements=(NEW,), changes=("- NEW: Earthquake M4.9 near Exampletown, Australia [inc-0000000001]",))
    assert "disruption(s) are reported" not in text and "1 Australian incident or hazard report(s)" in text


def test_an_old_fact_is_never_presented_as_new():
    text = sent(previous=full(judgements=(MOVED,)), judgements=(judgement(4, "J-D", "REASSESSED 2026-12-03", "weakened: a date slipped",
                                                                          "Invented revised view, now narrower."),))
    assert "New fact: " not in text and "What changed: a date slipped." in text


def test_a_development_already_delivered_is_counted_not_repeated():
    first = sent(judgements=(STANDING, NEW))
    again = ed.finish_edition(bc.compose(full(judgements=(STANDING, NEW)), full(judgements=())), first)
    assert "Developments already given and unchanged, not repeated: 1." in again.split(bc.MARKER)[0]
    assert "Invented new view" not in again.split(bc.MARKER)[0]


# 3. quiet days
@pytest.mark.parametrize("title", [MORNING, EVENING])
def test_a_quiet_edition_is_short_says_so_and_carries_the_coverage_warning_once(title, monkeypatch):
    kw = QUIET_EVENING if title == EVENING else {"title": MORNING}
    text = sent(**kw)
    assert "a quiet edition" in text and "not an all-clear" in text
    assert text.count("Collection is ") == 1 and "Insufficient coverage" not in text
    assert "STRATEGIC RISK" not in text and "EXECUTIVE" not in text and len(text) < 1100, len(text)
    assert "no warning status was available" in text
    monkeypatch.delenv("PDB_P3_BRIEF_FIXES")
    assert len(sent(**kw)) > len(text)


def test_no_quiet_claim_when_change_cannot_be_assessed_or_there_is_no_judgement_record():
    cannot = sent(title=EVENING, assessed=("- Direction: cannot be assessed: nothing was collected after the morning brief.",
                                           "- Change since 07:00 cannot be assessed: nothing was collected after the morning brief."))
    assert "quiet edition" not in cannot and "cannot be assessed" in cannot
    assert "quiet edition" not in sent(judgements=()) and "No current assessment is available" in sent(judgements=())
    assert "quiet edition" not in sent(previous="")


def test_a_new_australian_incident_stops_the_quiet_claim_and_other_items_are_counted():
    assert "quiet edition" not in sent(changes=("- NEW: Outage at Example Telco in Sydney (ongoing; 1 reports; inc-0000000001)",))
    text = sent(changes=("- NEW: Outage at Example Foreign Cloud (ongoing; 1 reports; inc-0000000001)",
                         "- DECISION or enforcement action: APRA letter to industry (FACT)"))
    assert "a quiet edition" in text and "Not listed: 1 monitored item(s)" in text and "Example Foreign Cloud" not in text
    assert "Regulatory or legislative, effect not assessed:" in text and "APRA letter to industry" in text     # named, not counted
    assert "no new Australian development" not in text


def test_a_quiet_edition_still_lists_warnings():
    text = sent(warnings=WARNINGS)
    assert "a quiet edition" in text and "Emergency Warning: bushfire at Example Coastal (WA)." in text


# 4. hazards and thresholds
def test_each_warning_place_appears_once_under_its_own_hazard():
    text = sent(judgements=(STANDING, NEW), warnings=WARNINGS)
    for place in ("Example Coastal", "Sample River downstream of Demo Town", "North of Demoville"):
        assert text.count(place) == 1, text
    assert not [x for x in text.split("\n") if "bushfire" in x and "Sample River" in x]
    assert "Watch and Act: flood at Sample River downstream of Demo Town (VIC)." in text
    assert "Typical consequences" not in text


def test_nothing_met_the_threshold_is_not_said_beside_a_listed_warning():
    text = ed.finish_edition(bc.compose(full(judgements=(STANDING, NEW), warnings=WARNINGS), full(judgements=())))
    head = text.split(bc.MARKER)[0]
    assert "Emergency Warning" in head and "reporting threshold" not in head and "materiality bar" not in head
    assert "hazard warnings, not reported disruptions" in head
    v1 = ed.finish_edition("• Official warnings are active in WA. Most serious: Emergency Warning (WA).\n"
                           "• No Australian incident, current hazard or service disruption met the materiality bar.\n"
                           "• Australian service disruptions open: 0; current hazards: 0.")
    assert "materiality bar" not in v1 and "current hazard" not in v1.replace("current hazards: 0", "X") and "current hazards: 0" not in v1


def test_new_reporting_alone_never_reads_as_deteriorated():
    text = sent(title=EVENING, judgements=(STANDING, NEW), changes=("- NEW: Outage at Example Telco (ongoing; 1 reports; inc-0000000001)",))
    assert "deteriorated" not in text and "cannot be assessed" in text


def test_one_item_appears_once_across_sections():
    title = "Earthquake M4.9 — 48 km NNE of Exampletown, Australia"
    text = (f"<b>{MORNING}</b>\n\n<b>PRIORITY INTELLIGENCE DEVELOPMENTS</b>\n• <b>New event</b>: {title} Consequence: cannot be assessed.\n\n"
            f"<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>\n• NEW: {title}\n\n<b>TODAY'S FORWARD WATCH</b>\n• Hazard: {title}\n\n"
            f"<b>INTELLIGENCE LIMITATIONS</b>\nNarrow.\n\n{bc.MARKER}\n\n• Hazard: {title}")
    out = ed.finish_edition(text)
    head, rest = out.split(bc.MARKER)
    assert head.count("Exampletown") == 1 and "TODAY'S FORWARD WATCH" not in head and rest.count("Exampletown") == 1


def test_a_watch_item_given_before_is_counted_not_repeated():
    watch = "• Invented authority statement on contingency: a dated plan would show whether settlement keeps running."
    text = f"<b>{MORNING}</b>\n\n<b>TODAY'S FORWARD WATCH</b>\n{watch}\n\n{bc.MARKER}\n\nfull"
    out = ed.finish_edition(text, f"<b>x</b>\n{watch}")
    assert watch not in out and "Watch items already given and unchanged, not repeated: 1." in out


# 5 and 6. portal and independence wording, every path
@pytest.mark.parametrize("claim", [
    "Assessments are AI-drafted and independently AI-reviewed, not human-verified; detail is in the portal.",
    "- Confidence: limited (one origin; AI drafted and reviewed by an independent AI, not human verified).",
    "Reviewed by an independent AI reviewer (reason in the portal).",
    "An independent AI review passed it. Wording and limits are in the portal.",
    "Short form. Facts, publications, register rows and history are in the portal at /intelligence-workbench/investigations.",
    "- In the portal: 3 reported fact(s).",
    "• Evidence, reasoning, alternatives and history: portal brief panel (full detail) and /intelligence-workbench/investigations.",
    "  ⚠️ Platform health is unconfirmed; the generated explanation was withheld. See the portal.",
])
def test_no_portal_pointer_or_independence_claim_survives(claim):
    out = ed.finish_edition(claim)
    low = out.lower()
    assert "portal" not in low and "intelligence-workbench" not in low and "independent" not in low, out


def test_headlines_about_other_portals_and_independent_reviews_are_untouched():
    line = "• Flaw in a supplier portal exposed records; an independent review of the outage was announced"
    assert ed.finish_edition(line) == line


@pytest.mark.parametrize("brief_type", ["morning", "eod", "midday", "weekly"])
def test_every_brief_type_takes_the_final_pass_and_flags_off_is_unchanged(brief_type, monkeypatch):
    monkeypatch.setattr(cb, "_recent_delivered", lambda: "")
    text = "• Stored view, reviewed by an independent AI. See the portal."
    assert cb._finished_edition(brief_type, text) == "• Stored view, checked by a second AI pass."
    monkeypatch.delenv("PDB_P3_BRIEF_FIXES")
    assert cb._finished_edition(brief_type, text) == text


def test_the_review_statement_says_second_pass_and_not_human_verified():
    text = sent(judgements=(STANDING, NEW))
    assert "checked by a second AI pass; not human verified" in text and "independent" not in text.lower() and "portal" not in text.lower()


# 7. what changed and why it matters
def test_each_changed_item_states_the_change_and_the_consequence_or_that_it_cannot_be_assessed():
    bare = [x for x in MOVED if not x.startswith("- Implications")]
    with_consequence = sent(judgements=(MOVED,))
    assert "What changed: the consultation was released." in with_consequence
    assert "Why it matters (forecast): Firms may need to map providers." in with_consequence
    assert "Why it matters: cannot be assessed from the record." in sent(judgements=(bare,))
    event = sent(judgements=(STANDING, NEW), changes=("- NEW: Outage at Example Telco in Sydney (ongoing; 1 reports; inc-0000000001)",))
    assert "Consequence: cannot be assessed from the reporting held." in event


def test_an_evening_change_line_states_its_effect_only_where_the_rules_show_one():
    from types import SimpleNamespace

    from intelligence import eod_assessment as ea

    item = SimpleNamespace(state=ea.RESOLVED)
    assert ea._effect(item, *ea._movement(item, None, {})) == " Why it matters: the position is better on duration."
    assert ea._effect(item, "", "") == " Effect: cannot be assessed from the reporting held."


def test_official_entries_come_from_the_policy_block_and_marked_lines_only():
    sections = [("PROFESSIONAL AND SECTOR DEVELOPMENTS", ["- Example bank item", "Regulation and policy since the previous brief:",
                 "- legislation version in force from 2026-12-05: Example Regulation 2016 (FACT) [Example Register #2e7432af]"])]
    found = ed._official_entries(sections, ["- DECISION or enforcement action: Example Regulator letter (FACT)", "- NEW: other"])
    assert len(found) == 2 and "Example Regulation 2016" in found[0] and "2e7432af" not in found[0] and "bank item" not in " ".join(found)


@pytest.mark.parametrize("outcome", ["unknown", "failed"])
def test_undelivered_brief_alert_has_no_portal_pointer_when_fixes_are_on(monkeypatch, outcome):
    from intelligence import brief_reliability as br

    monkeypatch.setattr(br, "brief_row_exists", lambda *a: True)
    monkeypatch.setattr(br, "_skip_dates", lambda: set())
    sent = {}
    for flag in ("0", "1"):
        monkeypatch.setenv("PDB_P3_BRIEF_FIXES", flag)
        br.check_missed_brief(None, lambda m, flag=flag: sent.__setitem__(flag, m) or True, "2026-12-06", "morning", set(),
                               delivery={("morning", "2026-12-06"): False},
                               outcomes={("morning", "2026-12-06"): outcome})
    assert "portal" in sent["0"].lower()
    assert "portal" not in sent["1"].lower() and "Telegram" in sent["1"]
