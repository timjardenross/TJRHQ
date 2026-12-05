"""Tradecraft checks, longitudinal knowledge and evaluation measures, on invented records. Every store is under tmp_path."""
import json
from datetime import date

import pytest

from intelligence import investigation_brief as ib
from intelligence import judgement_checks as checks
from intelligence import judgements as jd
from intelligence import learning as ln
from intelligence import p3_evaluation as pe
from intelligence.commissioning import tradecraft as tc

TODAY = date(2026, 12, 6)


def evidence(n=2, **changes):
    texts = [("Examplecloud storage fault disrupts payments", "Examplecloud said a storage fault delayed card payments."),
             ("Regulator opens review of hosting arrangements", "The regulator will examine how banks host ledgers.")]
    return [{"ref": f"R{i}", "event_id": f"e{i}", "source": f"Source {i}", "publisher": f"pub{i}", "title": texts[i][0],
             "summary": texts[i][1], "url": f"https://s{i}.example/a", "official": i == 1, **changes} for i in range(n)]


def record(**changes):
    out = {"type": "judgement", "id": "jdg-one", "run_date": "2026-12-01", "actor": "author", "confidence": "high",
           "assessment": "Examplecloud storage weakness persists for card payments.",
           "competing_explanation": "A single maintenance error unrelated to underlying design may explain the delays.",
           "key_assumption": "The vendor account is complete, unless a later incident report says otherwise.",
           "uncertainty": "No incident count for earlier months is published.", "implications": "More delays are possible.",
           "evidence": evidence(), "connection": None,
           "challenge": {"by": "challenger", "result": "Argued for a maintenance cause; assessment narrowed to card payments."},
           "indicators": [{"indicator": "Examplecloud incident report", "threshold": "published", "check_by": "2026-12-20"}]}
    return {**out, **changes}


def status(rec, name):
    return next(r for r in tc.assess(rec) if r["check"] == name)["status"]


def test_complete_record_passes_every_check_or_has_none_to_make():
    assert {r["status"] for r in tc.assess(record())} <= {"pass", "not_applicable"}


@pytest.mark.parametrize("changes,check,expected", [
    ({"evidence": evidence(1)}, "evidence_assessment", "fail"),                       # high on one origin
    ({"evidence": evidence(1), "confidence": "low"}, "evidence_assessment", "weak"),
    ({"evidence": []}, "evidence_assessment", "fail"),
    ({"competing_explanation": "Examplecloud storage weakness persists for payments."}, "alternative_explanation", "fail"),
    ({"competing_explanation": ""}, "alternative_explanation", "fail"),
    ({"key_assumption": "Vendors tell the truth."}, "assumption", "weak"),
    ({"challenge": None}, "challenge", "fail"),
    ({"challenge": {"by": "author", "result": "Tried to disprove it and could not do so."}}, "challenge", "weak"),
    ({"challenge": {"by": "x", "result": "looks good"}}, "challenge", "weak"),
    ({"assessment": "Banks share a single point of failure."}, "systemic_connection", "fail"),
    ({"connection": {"statement": "Both are large firms."}}, "systemic_connection", "fail"),
    ({"connection": {"statement": "Both banks depend on one host."}}, "systemic_connection", "fail"),
    ({"connection": {"statement": "Both banks may depend on one host."}}, "systemic_connection", "pass"),
    ({"indicators": [{"indicator": "Things", "threshold": "more concern", "check_by": "2026-12-20"}]}, "indicators", "weak"),
    ({"indicators": [{"indicator": "Report", "threshold": "published"}]}, "indicators", "weak"),
    ({"uncertainty": "Some uncertainty remains."}, "uncertainty", "weak"),
])
def test_each_weakness_is_found(changes, check, expected):
    assert status(record(**changes), check) == expected


def test_syndicated_copy_counts_once():
    same = [{**e, "title": "Fault delays payments", "summary": "Reuters reports a fault delayed payments."} for e in evidence()]
    assert status(record(evidence=same, confidence="low"), "evidence_assessment") == "weak"


def test_evidence_without_text_is_not_a_full_pass():
    bare = [{"ref": "R1", "source": "A", "url": "https://a.example/x"}, {"ref": "R2", "source": "B", "url": "https://b.example/y"}]
    found = tc.assess(record(evidence=bare, confidence="moderate"))[0]
    assert found["status"] == "weak" and "cannot be seen" in found["detail"]


def test_forecast_and_outcome_checks():
    good = {"statement": "Examplecloud will fail again", "resolution_criteria": "An outage notice is published",
            "resolution_source": "status page", "resolve_by": "2027-01-01", "base_rate": "not available"}
    assert [r["status"] for r in tc.assess_forecast(good)] == ["pass", "pass"]
    bad = {**good, "resolution_criteria": "Examplecloud will fail again", "base_rate": "often"}
    assert [r["status"] for r in tc.assess_forecast(bad)] == ["weak", "weak"]
    out = {"findings": [{"label": "established_fact", "evidence": [{"url": "https://a.example/1"}, {"url": "https://www.a.example/2"}]}],
           "challenge": {"by": "c", "result": "passed"}, "limitations": "x"}
    assert [r["check"] for r in tc.assess_outcome(out)] == ["evidence_assessment", "challenge"]


@pytest.fixture
def stores(tmp_path, monkeypatch):
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path / "j"))
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "i"))
    monkeypatch.delenv(tc.FLAG, raising=False)
    s = ln.Stores(jd.Register(tmp_path / "j"), ib.Store(tmp_path / "i"))
    s.judgements.append([record()])
    s.judgements.append([record(id="jdg-two", competing_explanation="", reuses=[{"subject": "jdg-one", "version": 1, "note": "n",
                                                                                 "run_date": "2026-12-01"}])])
    ib.open_case(s.cases, "INV-X", "emerging", "Is hosting concentrated?", actor="a", reason="r", explanations=["Coincidence."])
    ln.record_forecast(s, {"statement": "A notice will appear", "resolution_criteria": "A notice is published",
                           "resolution_source": "status page", "resolve_by": "2026-11-20", "base_rate": "not available",
                           "platform_view": {"expectation": "likely"}, "reasoning": "r"}, actor="a", today=date(2026, 11, 1))
    return s


def test_knowledge_keeps_kinds_apart(stores):
    held = ln.knowledge(stores)
    assert not held["judgement"] and {r["subject"] for r in held["unreviewed_assessment"]} == {"jdg-one", "jdg-two"}
    assert any(r["text"] == "Coincidence." for r in held["hypothesis"])
    assert held["forecast"][0]["status"] == "open" and held["open_question"][0]["subject"] == "INV-X"
    stores.judgements.append([{"type": "review", "id": "jdg-one", "facts": "pass", "reasoning": "pass", "by": "r"}])
    assert [r["subject"] for r in ln.knowledge(stores)["judgement"]] == ["jdg-one"]


def test_overdue_forecast_and_stale_reuse_are_surfaced(stores):
    assert len(ln.overdue_forecasts(stores, TODAY)) == 1
    assert ln.reuse_map(stores)[0]["reread"] is False
    stores.judgements.append([record(assessment="Revised.")])
    assert ln.reuse_map(stores)[0] == {"by": "jdg-two", "by_version": 1, "subject": "jdg-one", "used_version": 1,
                                       "current_version": 2, "status": "standing", "reread": True}
    assert stores.subject("jdg-one")[2][0]["assessment"].startswith("Examplecloud")       # the original is kept


def test_view_is_unchanged_with_the_flag_off(stores, monkeypatch):
    off = ln.view_lines(stores, TODAY)
    assert not any("reused" in x or "to resolve" in x for x in off)
    monkeypatch.setenv(tc.FLAG, "1")
    on = ln.view_lines(stores, TODAY)
    assert on[-len(off):] == off and any("to resolve (1)" in x for x in on)


def test_new_commands_are_off_by_default(stores, tmp_path, capsys):
    for argv in (["knowledge"], ["reuse"], ["export-check", str(tmp_path / "x")]):
        assert ln.main(argv, stores=stores) == 1
    for argv in (["tradecraft"], ["measures"], ["editions", "none"]):
        assert pe.main(argv) == 1
    assert "is off" in capsys.readouterr().out and not (tmp_path / "x").exists()


def test_export_check_round_trips_and_refuses_a_used_directory(stores, tmp_path):
    result = ln.export_check(stores, tmp_path / "copy")
    assert result["identical"] and result["records_by_type"]["forecast"] == 1 and result["event_ids_needing_the_database"] == 2
    with pytest.raises(ValueError):
        ln.export_check(stores, tmp_path / "copy")


def test_measures_are_counts_and_silence_is_nothing(stores, tmp_path):
    stores.judgements.append([{"type": "sample_offer", "week": "w", "items": [{"n": 1, "reason": "x", "event_id": "e"}]},
                              {"type": "miss", "text": "m", "materiality": "material"}])
    out = pe.measures(stores, TODAY, root=tmp_path / "p")
    assert out["discovery"] == {"rejected_items_rated": 0, "rated_wanted": 0}
    assert out["value"]["owner_ratings"] == {} and out["value"]["reused_assessments"] == 1
    assert out["missed_intelligence"]["recorded_misses"] == {"material": 1}
    assert out["forecast_outcomes"]["calibration"] is None and out["forecast_outcomes"]["past_date_unresolved"] == 1
    assert "%" not in json.dumps(out)


def test_weaknesses_become_proposals_once_and_nothing_is_applied(stores, tmp_path):
    found = pe.tradecraft_findings(stores, TODAY)
    assert {"alternative_explanation", "later_evaluation"} <= {f["code"] for f in found}
    before = stores.records()
    made = pe.file_weaknesses(found, root=tmp_path / "p")
    assert made and not pe.file_weaknesses(found, root=tmp_path / "p")
    pe.decide_proposal(made[0], "reject", reason="not wanted", root=tmp_path / "p")
    assert not pe.file_weaknesses(found, root=tmp_path / "p") and stores.records() == before


EDITION = """<b>MORNING BRIEF</b>
<b>EXECUTIVE INTELLIGENCE ASSESSMENT</b>
2 Australian disruption(s) are reported below.
<b>PRIORITY INTELLIGENCE DEVELOPMENTS</b>
• <b>New event</b>: Earthquake M4.0 near Exampletown
<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>
• Emergency Warning: bushfire at NORTH RIDGE (WA).
• Watch and Act: flood at Long River (VIC).
• NEW: Earthquake M4.0 near Exampletown
<b>TODAY'S FORWARD WATCH</b>
• Emergency Warning bushfire warnings at Long River, NORTH RIDGE (WA): escalation to an Emergency Warning would raise the level.
• Hazard: Earthquake M4.0 near Exampletown
<b>INTELLIGENCE LIMITATIONS</b>
Assessments are independently AI-reviewed.
<b>FULL DETAIL (retained)</b>
- Australian service disruptions open: 0; current hazards: 0.
"""


def test_edition_checks_find_each_planted_fault_and_quote_nothing():
    found = checks.edition_problems(EDITION)
    assert [f["code"] for f in found] == ["warning_misstated", "escalation_already_held", "counts_disagree", "counts_disagree",
                                          "undated_indicators", "headline_only_priority", "same_item_across_sections",
                                          "independence_wording"]
    assert found[0]["detail"].startswith("1 place(s)")
    assert not any("Exampletown" in f["detail"] or "RIDGE" in f["detail"] for f in found)


def test_edition_checks_pass_a_consistent_edition_and_count_repetition():
    clean = ("<b>OPERATIONAL DISRUPTIONS AND HAZARDS</b>\n• Watch and Act: flood at Long River (VIC).\n"
             "<b>TODAY'S FORWARD WATCH</b>\n• Watch and Act flood warnings at Long River (VIC): check tonight.\n")
    assert checks.edition_problems(clean) == []
    assert checks.repeated_items(clean, clean) == {"items": 2, "repeated": 2}
    found = pe.edition_findings([("am", clean), ("pm", clean)])
    assert [f["code"] for f in found] == ["repeated_across_editions"]


def test_a_stored_regulator_source_is_read_as_official():
    stored = {"confidence": "moderate", "evidence": [{"source": "Reserve Bank of Australia (RBA)", "url": "https://example.org/a", "title": ""}]}
    said = next(r for r in tc.assess(stored) if r["check"] == "evidence_assessment")
    assert "official source" in said["detail"] and "no official" not in said["detail"]
