"""Comparisons carry their limits; interests are only what was typed; the weekly item is optional. All fixtures are invented."""
import json
from datetime import date, timedelta

import pytest

from intelligence import comparative as cp
from intelligence import judgements as jd

TODAY = date(2026, 12, 7)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "cases"))
    monkeypatch.delenv("PDB_P3_COMPARATIVE_DIR", raising=False)
    monkeypatch.setenv("PDB_P3_DEVELOPMENTAL", "1")
    return tmp_path


def _judgement(key, area, assessment, alternative="Routine variation explains it."):
    return [{"type": "judgement", "id": key, "area": area, "assessment": assessment, "competing_explanation": alternative,
             "key_assumption": "The report is current.", "run_date": "2026-12-01"},
            {"type": "review", "id": key, "facts": "pass", "reasoning": "pass", "by": "second pass"}]


def _held():
    jd.Register().append([
        *_judgement("J-RAIL", "sector", "A single signalling vendor concentrates failover testing for invented freight lines."),
        *_judgement("J-PAY", "national_systemic", "A single switching vendor concentrates failover testing for invented payments."),
        *_judgement("J-WATER", "sector", "Pumping chemicals arrive weekly.")])


def _draft(**over):
    return {"question": "Does fleet grounding practice teach anything about failover testing?", "purpose": "Test an analogy.",
            "existing_knowledge": "Two held judgements.", "context": "Invented aviation maintenance.",
            "conditions": "Mandatory reporting.", "limits": "One case.", "uncertainty": "Transfer is untested.",
            "similarities": ["Single supplier."], "differences": ["No safety regulator mandates it."],
            "contrary_evidence": ["None found in the held records searched."], "failures": ["One programme lapsed."],
            "successes": ["One programme found a fault early."],
            "evidence": [{"ref": "E1", "source": "Example Board", "url": "https://example.org/a"},
                         {"ref": "E2", "source": "Example Institute", "url": "https://example.org/b"}],
            "lessons": [{"text": "Rehearsal finds hidden coupling.", "strength": "established", "refs": ["E1", "E2"]},
                        {"text": "Shared reporting may help.", "strength": "plausible", "refs": ["E1"]},
                        {"text": "Payments might benefit.", "strength": "speculative"}], **over}


@pytest.mark.parametrize("over", [{"failures": []}, {"differences": None}, {"limits": " "}, {"lessons": []},
                                  {"lessons": [{"text": "x", "strength": "established", "refs": ["E1"]}]},
                                  {"lessons": [{"text": "x", "strength": "plausible"}]},
                                  {"lessons": [{"text": "x", "strength": "certain", "refs": ["E1"]}]},
                                  {"lessons": [{"text": "x", "strength": "speculative", "refs": ["E9"]}]},
                                  {"evidence": [{"ref": "E1", "source": "Example Board"}]}])
def test_an_incomplete_or_overstated_transferability_record_is_refused(over):
    with pytest.raises(ValueError):
        cp.record(_draft(**over), author="analyst", today=TODAY)


def test_a_record_is_checked_by_someone_else_and_only_then_offered():
    key = cp.record(_draft(), author="analyst", today=TODAY)
    with pytest.raises(ValueError):
        cp.check(key, "pass", by="Analyst")
    assert cp.records()[0]["check"] == "" and cp.weekly_item(TODAY) is None        # nothing warranted: nothing invented
    cp.check(key, "pass", by="second reader")
    text = "\n".join(cp.weekly_lines(TODAY))
    for expected in ("Comparison to consider", "Established lesson", "Speculative lesson", "Important differences", "Contrary evidence",
                     "Limits:", "checked by second reader", "Optional"):
        assert expected in text


def test_candidates_come_from_held_knowledge_and_are_labelled_speculative():
    _held()
    found = cp.candidates(cp.held_knowledge())
    assert [c["pair"] for c in found] == [["J-PAY", "J-RAIL"]]
    assert found[0]["strength"] == "speculative" and "not a finding" in found[0]["basis"]


def test_interests_are_only_what_was_typed_visible_editable_expiring_and_removable(home):
    key = cp.add_interest("history of canal engineering", source="typed by the principal", today=TODAY)
    item = cp.interests(TODAY)[0]
    assert (item["source"], item["added"], item["expires"], item["expired"]) == ("typed by the principal", "2026-12-07", "2027-03-07", False)
    cp.edit_interest(key, today=TODAY, text="history of rail signalling", days=10)
    assert cp.interests(TODAY + timedelta(days=11))[0]["expired"] and cp.interests(TODAY)[0]["text"] == "history of rail signalling"
    assert oct((home / "agent" / "comparative" / "interests.json").stat().st_mode)[-3:] == "600"
    cp.remove_interest(key)
    assert cp.interests(TODAY) == [] and "signalling" not in (home / "agent" / "comparative" / "interests.json").read_text()
    with pytest.raises(ValueError):
        cp.add_interest("x", source="", today=TODAY)
    (home / "agent" / "comparative" / "interests.json").write_text("{damaged")
    with pytest.raises(json.JSONDecodeError):                      # never silently replaced by an empty list
        cp.add_interest("y", source="typed", today=TODAY)


def test_one_optional_item_a_week_and_skipping_changes_nothing_else(home, monkeypatch):
    _held()
    cp.add_interest("switching vendors", source="typed", today=TODAY)
    first = cp.weekly_item(TODAY)
    assert first["item"] == "C-J-PAY" and "stated interest 'switching vendors'" in "\n".join(first["lines"])
    assert cp.weekly_item(TODAY + timedelta(days=3))["item"] == first["item"]
    assert cp.weekly_lines(TODAY + timedelta(days=3)) is None      # shown once: no repeat, no reminder
    cp.skip(first["item"])
    assert cp.weekly_item(TODAY) is None
    after_skip = cp.weekly_item(TODAY + timedelta(days=7))
    # the same history without the skip chooses the same next item: skipping and silence are not read
    monkeypatch.setenv("PDB_P3_COMPARATIVE_DIR", str(home / "other"))
    cp.add_interest("switching vendors", source="typed", today=TODAY)
    cp.weekly_item(TODAY)
    assert cp.weekly_item(TODAY + timedelta(days=7))["lines"] == after_skip["lines"]


def test_an_exclusion_is_honoured_and_an_expired_interest_is_not_used():
    _held()
    cp.add_interest("switching payments", source="typed", today=TODAY, exclude=True)
    cp.add_interest("pumping chemicals", source="typed", today=TODAY - timedelta(days=200))
    item = cp.weekly_item(TODAY)
    assert item["item"] != "C-J-PAY" and "not linked to any stated interest" in item["lines"][-1]


def test_with_the_flag_off_there_is_no_developmental_output(home, monkeypatch):
    monkeypatch.delenv("PDB_P3_DEVELOPMENTAL")
    _held()
    assert cp.weekly_lines(TODAY) is None and not (home / "agent" / "comparative").exists()
