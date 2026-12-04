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


def _record(key, assessment="An invented view.", *, area="sector", refs=(("E1", "Example Board", "https://example.org/a"),), **over):
    return [{"type": "judgement", "id": key, "area": area, "assessment": assessment, "run_date": "2026-12-01",
             "facts": [{"text": "Invented fact.", "refs": [r[0] for r in refs]}],
             "evidence": [{"ref": r, "event_id": "", "source": s, "url": u} for r, s, u in refs], **over},
            {"type": "review", "id": key, "facts": "pass", "reasoning": "pass", "by": "second pass"}]


def _two(second=(("E1", "Example Institute", "https://example.org/b"),), **over):
    jd.Register().append([*_record("J-A", uncertainty="One report only."), *_record("J-B", refs=second, **over)])
    return cp.held_knowledge()


def _feature(held, subject, kind="control", key="tested_contingency", state="absent", result="failure", checked="pass", **over):
    number = cp.add_feature(subject, kind, key, state=state, result=result, refs=over.pop("refs", ["E1"]),
                            statement=f"Invented statement for {subject}.", author="analyst", held=held)
    if checked:
        cp.check(number, checked, by="second reader")
    return number


@pytest.mark.parametrize("second", ["A single signalling vendor concentrates failover testing for invented freight lines.",
                                    "A single switching vendor concentrates failover testing for invented payments."])
def test_shared_words_sector_and_organisation_alone_are_rejected(second):
    words = "A single signalling vendor concentrates failover testing for invented freight lines."
    same_org = (("E1", "Example Board", "https://example.org/b"),)
    jd.Register().append([*_record("J-A", words, organisation="Example Freight"),
                          *_record("J-B", second, refs=same_org, organisation="Example Freight")])
    out = cp.candidates(cp.held_knowledge())
    assert out["candidates"] == [] and "0 of 2 held records" in out["why_none"] and out["counts"]["pairs_held"] == 1


def test_a_candidate_rests_on_checked_structure_with_evidence_for_shared_and_differing_features():
    held = _two()
    _feature(held, "J-A")
    _feature(held, "J-B", result="success")
    _feature(held, "J-A", "mechanism", "lessons_not_acted_on", "present")
    _feature(held, "J-A", "dependency", "common_enabling_service", "present", "not_shown")
    _feature(held, "J-B", "dependency", "common_enabling_service", "absent", "not_shown")
    out = cp.candidates(held)
    (found,) = out["candidates"]
    assert found["pair"] == ["J-A", "J-B"] and found["strength"] == "plausible" and out["why_none"] == ""
    assert [x["feature"] for x in found["shared"]] == ["control:tested_contingency"]
    assert [s["evidence"] for s in found["shared"][0]["sides"]] == [["J-A#E1 Example Board https://example.org/a"],
                                                                    ["J-B#E1 Example Institute https://example.org/b"]]
    assert all(side["evidence"] for d in found["differences"] for side in d["sides"])
    assert any("not evidence of absence" in d["note"] for d in found["differences"])
    assert found["contrary_evidence"][0]["note"].startswith("evidenced difference")
    assert found["failures"] and found["successes"] and any("J-A states: One report only." in u for u in found["uncertainty"])
    assert found["model_comparison"].startswith("not commissioned") and "established" not in found["strength"]


@pytest.mark.parametrize("publisher, result", [("Example Board", "failure"), ("Example Institute", "not_shown")])
def test_one_publisher_or_no_outcome_is_only_speculative(publisher, result):
    held = _two((("E1", publisher, "https://example.org/b"),))
    _feature(held, "J-A", result=result)
    _feature(held, "J-B", result=result)
    assert cp.candidates(held)["candidates"][0]["strength"] == "speculative"


def test_the_same_documents_under_another_record_do_not_make_a_second_candidate():
    jd.Register().append([*_record("J-A"), *_record("J-B", refs=(("E1", "Example Institute", "https://example.org/b"),)),
                          *_record("J-C", refs=(("E1", "Example Institute", "https://example.org/b"),))])
    held = cp.held_knowledge()
    for subject in ("J-A", "J-B", "J-C"):
        _feature(held, subject)
    out = cp.candidates(held)
    assert [c["pair"] for c in out["candidates"]] == [["J-A", "J-B"]]
    assert {"repeats J-A and J-B" in r["why"] for r in out["refused"]} == {True, False}


@pytest.mark.parametrize("second, one, two, why", [
    ((("E1", "Example Institute", "https://example.org/a#part"),), {}, {}, "same document"),
    (None, {"kind": "condition", "key": "prolonged_outage"}, {"kind": "condition", "key": "prolonged_outage"}, "only conditions"),
    (None, {}, {"state": "present"}, "no feature is recorded in the same state"),
    (None, {}, {"key": "change_control"}, "no feature is recorded in the same state")])
def test_a_pair_without_independent_shared_mechanism_dependency_or_control_is_refused(second, one, two, why):
    held = _two(second) if second else _two()
    _feature(held, "J-A", **one)
    _feature(held, "J-B", **two)
    out = cp.candidates(held)
    assert out["candidates"] == [] and why in out["refused"][0]["why"] and out["why_none"]


def test_features_must_be_evidenced_checked_by_another_and_still_current():
    held = _two()
    with pytest.raises(ValueError):
        _feature(held, "J-A", refs=["E9"])
    with pytest.raises(ValueError):
        _feature(held, "J-A", "control", "banking_sector")
    with pytest.raises(ValueError):
        _feature(held, "J-NONE")
    number = _feature(held, "J-A", checked=None)
    with pytest.raises(ValueError):
        cp.check(number, "pass", by="Analyst")
    _feature(held, "J-B")
    assert cp.candidates(held)["counts"]["features_unusable"] == {"not yet checked": 1}
    cp.check(number, "pass", by="second reader")
    assert cp.candidates(held)["candidates"]
    jd.Register().append(_record("J-B", refs=(("E1", "Example Institute", "https://example.org/new"),)))
    assert cp.candidates(cp.held_knowledge())["candidates"] == []             # a new version moved the cited evidence


@pytest.mark.parametrize("source, url", [("Guardian Australia", "https://example.org/g"),
                                         ("Example Wire", "https://www.theguardian.com/invented")])
def test_a_record_resting_on_an_excluded_publisher_is_not_read(source, url):
    held = _two((("E1", source, url),))
    assert [x["id"] for x in held] == ["J-A"]
    with pytest.raises(ValueError):
        cp.record(_draft(evidence=[{"ref": "E1", "source": source, "url": url},
                                   {"ref": "E2", "source": "Example Institute", "url": "https://example.org/b"}]),
                  author="analyst", today=TODAY)


def test_one_document_under_two_labels_cannot_establish_a_lesson():
    with pytest.raises(ValueError):
        cp.record(_draft(evidence=[{"ref": "E1", "source": "Example Board", "url": "https://example.org/a"},
                                   {"ref": "E2", "source": "Example Institute", "url": "https://example.org/a#2"}]),
                  author="analyst", today=TODAY)


def test_only_accepted_cases_in_force_are_compared():
    store = cp.ib.Store()
    version = {"type": "judgement", "id": "INV-X", "actor": "author", "assessment": "Invented.", "run_date": "2026-12-01"}
    store.assessments.append([{"type": "case", "id": "INV-X"}, version,
                              {"type": "review", "id": "INV-X", "facts": "pass", "reasoning": "fail", "by": "reader"}])
    assert cp.held_knowledge() == []
    store.assessments.append([{"type": "review", "id": "INV-X", "facts": "pass", "reasoning": "pass", "by": "reader"}])
    assert [x["id"] for x in cp.held_knowledge()] == ["INV-X"]
    store.assessments.append([{"type": "retire", "id": "INV-X"}])
    assert cp.held_knowledge() == []


def test_model_comparison_is_refused(capsys):
    with pytest.raises(cp.NotCommissioned):
        cp.model_comparison({"pair": ["J-A", "J-B"]})
    assert cp.main(["model-compare", "J-A", "J-B"]) == 2 and "not commissioned" in capsys.readouterr().err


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
