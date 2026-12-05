"""Round 3 defects of the delivered briefs (flag PDB_P3_BRIEF_FIXES). All data invented; no store, network or model."""
import pytest

from intelligence import brief_compact as bc
from intelligence import brief_editorial as ed
from intelligence import eod_assessment as ea
from tests.test_p3_round2_editorial import (
    EVENING,
    MORNING,
    NEW,
    QUIET_EVENING,
    STANDING,
    full,
)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv(bc.V2_FLAG, "1")
    monkeypatch.setenv("PDB_P3_BRIEF_FIXES", "1")
    monkeypatch.setenv("INTEL_JUDGEMENTS_DIR", "/nonexistent-test")
    monkeypatch.setattr(ed, "register_changes", dict)
    monkeypatch.setattr(ed, "research_findings_by_investigation", dict)
    monkeypatch.setattr(ed, "finding_changes", lambda *a, **k: {})


def sent(previous="", **kw):
    return bc.delivered_part(bc.compose(full(**kw), previous))


# 1. an item with no recorded service or effect does not lead
def national(headline, ident, assessment):
    return [f"- {headline} (no restoration status; 1 reports; {ident})", "    NEW; FACT, officially confirmed [x]", f"    ASSESSMENT: {assessment}"]


QUAKE = "Earthquake M4.9 near Exampletown, Australia"
OUTAGE = "Example Bank payments outage across Australia"
NONE_STATED = "no recognised essential service; hazard or emergency; effect on services not established. Decision: monitor."
SERVICE = "banking; actual service disruption. Decision: prepare: check own exposure and follow restoration."


def ranked(quake=NONE_STATED):
    return sent(title=MORNING, judgements=(NEW,),
                changes=(f"- NEW: {QUAKE} [inc-0000000001]", f"- NEW: {OUTAGE} [inc-0000000002]"),
                extra=["<b>3. NATIONAL AND SYSTEMIC RESILIENCE</b>", *national(QUAKE, "inc-0000000001", quake),
                       *national(OUTAGE, "inc-0000000002", SERVICE), ""])


def developments(text):
    return text.split("PRIORITY INTELLIGENCE DEVELOPMENTS</b>")[1].split("\n\n")[0]


def test_an_item_with_no_recorded_service_or_effect_is_ranked_last_and_still_named():
    text = ranked()
    assert QUAKE not in developments(text) and OUTAGE in developments(text)
    assert f"• Lower priority, no essential service or effect on services recorded (monitor): {QUAKE}." in text
    assert text.count(QUAKE) == 1


@pytest.mark.parametrize("assessment", [
    "energy; hazard or emergency; effect on services not established. Decision: monitor.",
    "no recognised essential service; current hazard; no service disruption established. Decision: monitor.",
    "no recognised essential service; cyber compromise; service disruption not established. Decision: monitor.",
    "no recognised essential service; impact not established. Decision: investigate: confirm with a second source."])
def test_a_service_a_current_hazard_a_compromise_or_an_action_keeps_the_item_in_priority(assessment):
    assert QUAKE in developments(ranked(assessment))


# 2. a publication stored as a decision is delivered as a publication
TITLE = "APRA and ASIC release notes on Example CEO Roundtables"


def test_a_stored_publication_is_not_delivered_as_a_decision(monkeypatch):
    kw = {"title": EVENING, "judgements": (STANDING,), "changes": (f"- NEW regulatory decision or enforcement action: {TITLE}",)}
    text = sent(**kw)
    assert "Regulator publication, not a decision" in text and "enforcement" not in text.lower()
    assert "incident or hazard report" not in text and text.count(TITLE) == 1
    monkeypatch.delenv("PDB_P3_BRIEF_FIXES")
    assert "decision or enforcement action" in sent(**kw)


@pytest.mark.parametrize("title", ["ASIC bans former adviser after report", "APRA releases new prudential standard",
                                   "ASIC sues Example Insurer"])
def test_a_real_decision_is_never_relabelled(title):
    line = f"- DECISION or enforcement action: {title} (FACT, from the body's own publication) [X #00000000]"
    assert ea.relabel_publications(line) == line


# 3. shorter, without losing what changed or limits
def test_development_wording_keeps_changes_and_limits():
    text = ("The regulator released a draft standard. It says it aims to be clearer. The court dismissed the case. "
            "It is designed to start on 3 March. Nothing in it is binding.")
    assert ed._core_of_development(text) == ("The regulator released a draft standard. The court dismissed the case. "
                                             "It is designed to start on 3 March. Nothing in it is binding.")


def test_the_synthesis_drops_only_what_a_development_below_already_says():
    entry = "• New: Example Bank has identified a need for stronger settlement contingency arrangements during a prolonged outage."
    synthesis = ("Both address supplier dependency. Example Bank has identified a need for stronger settlement contingency arrangements. "
                 "No source says any provider is failing. A ministry separately requires supplier mapping.")
    assert ed._without_restated(synthesis, [entry]) == ("Both address supplier dependency. No source says any provider is failing. "
                                                        "A ministry separately requires supplier mapping.")


# 4. warnings against the previous edition
def warning(level, hazard, place, state="VIC", seen="03 Dec 06:50"):
    return f"- Warning: {level}, {hazard}, {place}, {state}; source x; last seen {seen} AEDT. Effects not assessed here."


ACTIVE = "- Official warnings are active in VIC."
CUT = "- 40 further active warning(s) are in the full text."
UP = warning("Watch and Act", "flood", "Upville")
DOWN = warning("Emergency Warning", "bushfire", "Downville")
GONE = warning("Watch and Act", "storm", "Goneville")


def editions(then, now, previous_title=MORNING):
    return sent(previous=full(title=previous_title, warnings=then), title=EVENING, warnings=now, **{k: v for k, v in QUIET_EVENING.items() if k != "title"})


def test_new_upgraded_downgraded_and_no_longer_listed_are_told_apart():
    text = editions((ACTIVE, UP, DOWN, GONE), (ACTIVE, warning("Emergency Warning", "flood", "Upville"),
                                              warning("Advice", "bushfire", "Downville"), warning("Watch and Act", "flood", "Newville")))
    assert "Upville [upgraded from Watch and Act]" in text and "Newville [new]" in text
    assert "Warning downgraded: Advice bushfire at Downville (VIC), previously Emergency Warning." in text
    assert "no longer listed: Watch and Act storm at Goneville (VIC)" in text
    assert "not an all-clear" in text and "resolved" not in text.lower() and "not compared between" not in text
    assert "New, newly listed or upgraded official warnings are marked" in text


def test_a_cut_list_never_shows_absence_as_a_downgrade_or_a_new_warning_as_certain():
    text = editions((ACTIVE, DOWN, CUT), (ACTIVE, warning("Emergency Warning", "flood", "Newville"), CUT))
    assert "Newville [newly listed]" in text and "may already have been active" in text
    assert "not among those now listed: Emergency Warning bushfire at Downville (VIC)" in text and "may still be current" in text
    assert "downgraded" not in text and "no longer listed" not in text


def test_no_current_list_is_said_and_nothing_is_called_gone():
    text = editions((ACTIVE, UP), ("- Official warnings: could not be read from the Emergency Alert Hub; absence here is not an all-clear.",))
    assert "cannot be told" in text and "no longer listed" not in text


@pytest.mark.parametrize("previous_title", [MORNING.replace("03 December", "01 December"), "no edition"])
def test_an_older_or_missing_edition_is_not_compared(previous_title):
    assert "Warning changes: not compared" in editions((ACTIVE, UP), (ACTIVE, UP), previous_title)


def test_the_day_before_is_compared_and_an_unchanged_list_says_so():
    text = editions((ACTIVE, warning("Watch and Act", "flood", "Upville", seen="02 Dec 06:50")), (ACTIVE, UP), "🌙 END-OF-DAY ASSESSMENT — Wednesday 02 December 2026")
    assert "since the 2 December evening assessment: 1 unchanged." in text


def test_flags_off_adds_no_warning_comparison(monkeypatch):
    monkeypatch.delenv("PDB_P3_BRIEF_FIXES")
    assert "Warning changes" not in editions((ACTIVE, UP), (ACTIVE, GONE))




def test_a_demoted_item_is_not_repeated_by_the_final_pass():
    watch = f"<b>TODAY'S FORWARD WATCH</b>\n• Hazard: {QUAKE}"
    line = ed._lower_priority([f"• NEW: {QUAKE}"])
    text = ed.finish_edition(f"<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>\n{line}\n\n{watch}\n\n{bc.MARKER}\n\nfull")
    assert text.split(bc.MARKER)[0].count(QUAKE) == 1


def test_warnings_after_a_list_that_said_none_are_new():
    assert "Newville [new]" in editions(("- Official warnings: none active.",), (ACTIVE, warning("Watch and Act", "flood", "Newville")))
