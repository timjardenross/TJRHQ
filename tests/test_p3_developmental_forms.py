"""Feature worksheet and the developmental forms: each only when its bar is met, otherwise nothing. All fixtures are invented."""
import json
from datetime import date, timedelta

import pytest

from intelligence import agenda, captains_brief, p3_delivery
from intelligence import collection_permissions as permissions
from intelligence import comparative as cp
from intelligence import judgements as jd

TODAY = date(2026, 12, 7)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "cases"))
    monkeypatch.delenv("PDB_P3_COMPARATIVE_DIR", raising=False)
    monkeypatch.setenv(cp.FLAG, "1")
    monkeypatch.setenv(cp.FORMS_FLAG, "1")
    monkeypatch.delenv(permissions.ENV, raising=False)
    monkeypatch.setattr(permissions, "_registry", list)
    permissions.forget_registry()
    yield tmp_path
    permissions.forget_registry()


def judgement(key, publisher="Example Board", **more):
    base = {"type": "judgement", "id": key, "area": "sector", "assessment": f"An invented view about {key}.",
            "competing_explanation": "Routine variation explains it.", "key_assumption": "The report is current.",
            "run_date": "2026-10-01", "indicators": [{"indicator": "Invented hearing", "threshold": "date set", "check_by": "2027-03-01"}],
            "facts": [{"text": f"The invented fallback at {key} did not operate.", "refs": ["E1"]}],
            "evidence": [{"ref": "E1", "source": publisher, "url": f"https://example.org/{key}", "event_id": None}], **more}
    jd.Register().append([base, {"type": "review", "id": key, "facts": "pass", "reasoning": "pass", "by": "second pass"}])


def filled(sheet, **over):
    for record in sheet["records"]:
        record["answers"] = [{"key": "mechanism:fallback_did_not_operate", "state": "present", "result": "failure", "refs": ["E1"],
                              "statement": f"The fallback at {record['subject']} did not operate.", **over}]
    return sheet


def test_worksheet_asks_checkable_questions_and_import_is_all_or_nothing():
    judgement("J-A")
    judgement("J-B", "Example Institute")
    held = cp.held_knowledge()
    sheet = cp.worksheet(held)
    assert [r["subject"] for r in sheet["records"]] == ["J-A", "J-B"] and not any(r["answers"] for r in sheet["records"])
    assert len(sheet["questions"]) == sum(len(v) for v in cp.FEATURES.values()) and all(sheet["questions"].values())
    assert sheet["records"][0]["facts"][0]["refs"] == ["E1"]
    bad = filled(cp.worksheet(held))
    bad["records"][1]["answers"][0]["refs"] = ["E9"]
    with pytest.raises(ValueError, match="J-B answer 1.*nothing was recorded"):
        cp.import_worksheet(bad, author="Reader One", held=held)
    assert cp.features() == []
    assert len(cp.import_worksheet(filled(sheet), author="Reader One", held=held)) == 2
    assert cp.worksheet(held)["records"] == []
    queue = cp.check_queue(held)
    assert queue[0]["question"].startswith("Does a cited fact") and "did not operate" in queue[0]["cited_facts"][0]["text"]


def test_recorded_and_checked_features_make_a_comparative_case_and_unchecked_ones_do_not():
    judgement("J-A")
    judgement("J-B", "Example Institute")
    held = cp.held_knowledge()
    ids = cp.import_worksheet(filled(cp.worksheet(held)), author="Reader One", held=held)
    assert cp.weekly_item(TODAY) is None
    for key in ids:
        cp.check(key, "pass", by="Reader Two")
    offer = cp.weekly_item(TODAY)
    assert offer["kind"] == "comparative_case" and "No lesson is drawn" in " ".join(offer["lines"])
    assert cp.check_queue(held) == []


def test_a_challenge_needs_a_reason_to_look_now():
    judgement("J-OLD")
    assert cp.weekly_item(TODAY) is None and cp.store().records() == []                      # abstains and records nothing
    judgement("J-DUE", indicators=[{"indicator": "Invented finding", "threshold": "published", "check_by": "2026-12-10"}])
    offer = cp.weekly_item(TODAY)
    text = " ".join(offer["lines"])
    assert offer["item"] == "C-J-DUE" and "Why now: an indicator falls due on 2026-12-10" in text
    assert "What would change it: Invented finding (published)" in text


def test_a_revised_judgement_is_a_reason_now_and_one_without_indicators_is_not_offered():
    judgement("J-NONE", indicators=[], run_date="2026-12-05", change_reason="new record read")
    assert cp.weekly_item(TODAY) is None
    judgement("J-REV", run_date="2026-12-05", change_reason="new record read")
    assert "revised on 2026-12-05: new record read" in " ".join(cp.weekly_item(TODAY)["lines"])


def rows(*pairs):
    return [{"title": t, "source": s, "url": f"https://example.org/{n}"} for n, (t, s) in enumerate(pairs)]


TWO = rows(("Invented port limits undersea cable repairs", "Example Maritime"), ("New export controls named on invented chips", "Example Wire"))


def test_strategic_question_needs_two_publishers_and_not_preprints_alone():
    one = rows(("Invented export controls widen", "Example Wire"), ("More invented export controls", "Example Wire"))
    assert cp.weekly_item(TODAY, events=one) is None
    preprints = rows(("Export controls: a model", "arXiv Economics"), ("Export controls and chips", "arXiv Cryptography and Security"))
    assert cp.weekly_item(TODAY, events=preprints) is None
    offer = cp.weekly_item(TODAY, events=TWO)
    text = " ".join(offer["lines"])
    assert offer["kind"] == "question" and offer["item"].startswith("Q-GEO-1@")
    assert "proposed by the AI, not approved" in text and "Why now:" in text and "What would change your mind:" in text


def test_at_most_one_in_seven_days_a_question_not_repeated_soon_and_a_declined_one_never():
    assert cp.weekly_item(TODAY - timedelta(days=1), events=TWO)["kind"] == "question"           # a Sunday
    judgement("J-DUE", indicators=[{"indicator": "x", "check_by": "2026-12-10"}])
    assert cp.weekly_item(TODAY, events=TWO) is None                                             # the Monday after
    assert cp.weekly_item(TODAY + timedelta(days=20), events=TWO) is None
    cp.store().path.unlink()
    agenda.store().append([{"type": "decision", "id": "Q-GEO-1", "status": "declined", "by": "Reader"}])
    assert cp.weekly_item(TODAY + timedelta(days=20), events=TWO) is None


def test_an_exclusion_is_honoured_and_events_are_not_read_when_a_stronger_form_exists():
    cp.add_interest("export controls", source="typed", today=TODAY, exclude=True)
    assert cp.weekly_item(TODAY, events=TWO) is None
    judgement("J-DUE", indicators=[{"indicator": "x", "check_by": "2026-12-10"}])

    def never():
        raise AssertionError("events read though a challenge was available")

    assert cp.weekly_item(TODAY, events=never)["kind"] == "challenge"


def test_delivery_loads_headlines_only_with_the_forms_flag_and_abstains_when_they_cannot_be_read(monkeypatch):
    calls = []

    def fetch(table, query):
        calls.append(query)
        return [{"event_id": str(n), "collected_at": "2026-12-06T00:00:00+00:00", "raw_title": r["title"], "canonical_url": r["url"],
                 "intelligence_source_registry": {"source_name": r["source"]}} for n, r in enumerate(TWO)]

    monkeypatch.setattr(captains_brief, "_sb_request", fetch)
    brief = "<b>BRIEF</b>\n• invented line\n"
    monkeypatch.delenv(cp.FORMS_FLAG)
    assert p3_delivery.morning_additions(brief, TODAY) == brief and calls == []
    monkeypatch.setenv(cp.FORMS_FLAG, "1")
    out = p3_delivery.morning_additions(brief, TODAY)
    assert "ONE OPTIONAL ITEM THIS WEEK" in out and "A strategic question" in out and "suppressed=eq.false" in calls[0]
    assert p3_delivery.morning_additions(brief, TODAY + timedelta(days=1)) == brief               # offered on one day only
    cp.store().path.unlink()

    def broken(table, query):
        raise OSError("unavailable")

    monkeypatch.setattr(captains_brief, "_sb_request", broken)
    assert p3_delivery.morning_additions(brief, TODAY) == brief


def test_with_the_forms_flag_off_the_earlier_behaviour_stands(monkeypatch):
    monkeypatch.delenv(cp.FORMS_FLAG)
    judgement("J-OLD")
    offer = cp.weekly_item(TODAY, events=TWO)
    assert offer["kind"] == "challenge" and offer["lines"][0] == "A view to test: An invented view about J-OLD."
    monkeypatch.delenv(cp.FLAG)
    assert cp.weekly_lines(TODAY) is None


def test_commands_write_a_worksheet_once_and_import_it(home, capsys):
    judgement("J-A")
    sheet = home / "sheet.json"
    assert cp.main(["features", "worksheet", str(sheet)]) == 0
    assert cp.main(["features", "worksheet", str(sheet)]) == 2                                    # never overwritten
    sheet.write_text(json.dumps(filled(json.loads(sheet.read_text()))))
    assert cp.main(["features", "import", str(sheet), "--author", "Reader One"]) == 0
    assert cp.main(["features", "queue"]) == 0 and "J-A" in capsys.readouterr().out
