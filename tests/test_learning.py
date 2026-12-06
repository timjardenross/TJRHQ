"""Learning records on made-up assessments. Every store is under tmp_path; no database, network, model or Telegram."""
import json
import uuid
from datetime import date

import pytest

from core.security import public_agent_route, public_judgement_route
from intelligence import agent_brief, brief_editorial, judgement_brief
from intelligence import investigation_brief as ib
from intelligence import judgements as jd
from intelligence import learning as ln
from intelligence import longitudinal_trends as lt

TODAY = date(2026, 11, 30)
LATER = date(2026, 12, 15)                     # after the indicators' check date, before the review date
E1, E2 = (str(uuid.UUID(int=n)) for n in (1, 2))
INV, JDG = "INV-MADE-UP", "jdg-madeup"
ROWS = {E1: {"event_id": E1, "raw_title": "Made-up Regulator downgrades synthetic facility", "raw_summary": None,
             "canonical_url": "https://regulator.example/a", "published_at": "2026-11-20T00:00:00+00:00",
             "intelligence_source_registry": {"source_name": "APRA"}}}
URL = "https://regulator.example/outcome"


def read(table, query):
    return [row for event, row in ROWS.items() if event in query]


def draft(**changes):
    out = {"id": INV, "area": "sector", "assessment": "The made-up weakness at Examplecloud continues.",
           "reasoning": "Two reports describe it.", "key_assumption": "The rating tracks the weakness.",
           "uncertainty": "No incident series.", "competing_explanation": "Documentation lag only.",
           "implications": "Further findings are possible.",
           "evidence": [{"ref": "R1", "source": "APRA", "url": "https://regulator.example/a", "event_id": E1}],
           "facts": [{"text": "A downgrade.", "refs": ["R1"], "check": "paragraph 2", "verified_by": "reader"}],
           "indicators": [{"indicator": "Next rating", "threshold": "any change", "check_by": "2026-12-10"},
                          {"indicator": "Public inquiry", "threshold": "announced", "check_by": "2026-12-10"}],
           "review_by": "2026-12-20", "change": "new"}
    return {**out, **changes}


def judgement():
    return {"type": "judgement", "id": JDG, "run_date": TODAY.isoformat(), "first_issued": TODAY.isoformat(), "area": "sector",
            "assessment": "A made-up dependency on Examplecloud persists.", "reasoning": "Reported twice.",
            "key_assumption": "Reports are current.", "uncertainty": "Scope unknown.", "competing_explanation": "One-off.",
            "implications": "More disruption is possible.", "australian_relevance": "", "confidence": "moderate",
            "confidence_basis": "1 independent origin(s), official source present", "change": "new", "change_reason": "",
            "connection": None, "review_by": "2026-12-20",
            "facts": [{"text": "Examplecloud reported a fault.", "refs": [E2]}],
            "evidence": [{"ref": E2, "event_id": E2, "source": "APRA", "url": "https://regulator.example/b", "title": "t",
                          "summary": "s"}],
            "indicators": [{"indicator": "Repeat fault", "threshold": "a second report", "check_by": "2026-12-05"}]}


@pytest.fixture
def stores(tmp_path, monkeypatch):
    monkeypatch.setenv(jd.DIR_ENV, str(tmp_path / "judgements"))
    monkeypatch.setenv(ib.DIR_ENV, str(tmp_path / "investigations"))
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.delenv(ln.FLAG, raising=False)
    s = ln.Stores()
    ib.open_case(s.cases, INV, "long-term", "Is the made-up weakness being fixed?", actor="intel", reason="opened")
    s.cases.register.add_evidence(INV, [E1], "supports", actor="intel", reason="the downgrade")
    ib.assess(s.cases, draft(), actor="intel", today=TODAY)
    ib.review(s.cases, INV, 1, facts="pass", reasoning="pass", by="codex")
    s.judgements.append([{"type": "run", "run_date": TODAY.isoformat(), "status": "ok", "outcome": "completed", "issued": [JDG]},
                         judgement(), {"type": "review", "id": JDG, "facts": "pass", "reasoning": "pass", "cleared_external": True}])
    return s


def product(finding="Examplecloud: reported incidents running higher than the prior window (3 vs 1)", ids=()):
    title, detail = finding[:-1].split(" (", 1)
    return {"product_key": "recurring_provider", "as_of": "2026-12-01T00:00:00+00:00",
            "sections": {"brief_findings": [finding], "coverage_note": "Some feeds are not scored."},
            "exceptions": [{"title": title, "detail": detail, "evidence_ids": list(ids)}]}


def everything(s, today=LATER):
    """One record of every new type, through the shipped functions."""
    seen = {"coverage": "partial", "coverage_note": "status feed paused"}
    ln.record_result(s, INV, 1, "not_observable", actor="reader", today=today, **seen)
    ln.record_result(s, JDG, "Repeat fault", "met", actor="reader", today=today, evidence=[URL], **seen)
    ln.rate(s, INV, 1, "changed_view")
    ln.rate(s, JDG, 1, "already_knew")
    for subject in ("", INV, JDG):
        made = ln.record_forecast(s, forecast(subject=subject, resolve_by="2026-12-31"), actor="analyst", today=today)
    ln.set_prediction_optin(s, True)
    ln.record_prediction(s, made["id"], "It will not happen.", probability=0.2, today=today)
    ln.resolve_forecast(s, made["id"], "occurred", actor="reader", today=today, evidence=[URL], **seen)
    ln.record_coverage_change(s, "2026-12-01", "sources", "Some made-up sources paused.", actor="intel")
    ln.record_patterns(s, ln.extract_patterns([product()]), actor="intel")


def forecast(**changes):
    return {"statement": "The made-up regulator publishes a further rating.", "resolution_criteria": "A dated rating page.",
            "resolution_source": "The made-up regulator's releases.", "resolve_by": "2026-12-31", "base_rate": "not available",
            "platform_view": {"expectation": "More likely than not.", "probability": 0.6}, "reasoning": "Annual cycle.", **changes}


def products_of_readers(monkeypatch):
    """What every existing reader of either register shows or decides."""
    monkeypatch.setenv(judgement_brief.FLAG, "1")
    monkeypatch.setenv(ib.FLAG, "1")
    cases = ib.Store()
    current, fresh = agent_brief._ranked(jd.Register(), LATER, TODAY.isoformat())
    return json.dumps({
        "judgement_section": judgement_brief.morning_section(TODAY),
        "judgement_section_later": judgement_brief.section_lines(LATER, jd.Register()),
        "investigations": ib.section_lines(TODAY, read, cases),
        "short": ib.morning_section(TODAY, read, cases),
        "changes": brief_editorial.register_changes(),
        "findings": brief_editorial.research_findings_by_investigation(),
        "state": jd.Register().state()[0],
        "router_open": public_judgement_route.register_open(),
        "cleared": sorted(public_judgement_route.cleared_for_external()),
        "accepted": public_agent_route.accepted_investigations(),
        "standing": public_agent_route.standing(),
        "agent_ranked": [current, sorted(fresh)],
        "versions": len(ib._versions(cases.records(), INV)),
    }, sort_keys=True, default=str)


@pytest.mark.parametrize("flag", ["", "1"])
def test_no_new_record_changes_what_any_existing_reader_shows(stores, monkeypatch, flag):
    monkeypatch.setenv(ln.FLAG, flag)
    before = products_of_readers(monkeypatch)
    assert "Assessment (judgement): The made-up weakness" in before and "A made-up dependency" in before
    assert '"changes": {}' not in before and f'"cleared": ["{JDG}"]' in before
    held = [r for r in stores.records() if r["type"] in ("judgement", "review")]
    everything(stores)
    kinds = {r["type"] for r in stores.records()}
    assert {"indicator_result", "rating", "forecast", "user_prediction", "prediction_optin", "forecast_resolution",
            "coverage_change", "pattern"} <= kinds
    assert products_of_readers(monkeypatch) == before
    assert [r for r in stores.records() if r["type"] in ("judgement", "review")] == held      # originals intact


def test_new_records_never_use_an_assessment_id_as_their_own(stores):
    everything(stores)
    new = [r for r in stores.records() if r["type"] not in ("judgement", "review", "run", "case")]
    assert new and not {r["id"] for r in new} & {INV, JDG}


def test_user_predictions_never_reach_a_prompt_input(stores):
    everything(stores)
    sent = json.dumps([public_agent_route.accepted_investigations(), public_agent_route.standing()])
    assert "It will not happen." not in sent


def test_not_met_from_absence_needs_complete_coverage_and_a_passed_date(stores):
    for state in ("partial", "paused", "unknown"):
        with pytest.raises(ValueError, match="record not_observable"):
            ln.record_result(stores, INV, 1, "not_met", coverage=state, coverage_note="x", actor="r", today=LATER)
    with pytest.raises(ValueError, match="not passed"):
        ln.record_result(stores, INV, 1, "not_met", coverage="complete", coverage_note="x", actor="r", today=date(2026, 12, 10))
    with pytest.raises(ValueError, match="cited"):
        ln.record_result(stores, INV, 1, "not_met", coverage="partial", coverage_note="x", actor="r", today=LATER, contrary=True)
    with pytest.raises(ValueError, match="needs evidence"):
        ln.record_result(stores, INV, 1, "met", coverage="complete", coverage_note="x", actor="r", today=LATER)
    assert not stores.records("indicator_result")
    made = ln.record_result(stores, INV, 1, "not_met", coverage="complete", coverage_note="all releases read", actor="r", today=LATER)
    assert made["basis"] == "absence" and made["coverage"]["state"] == "complete" and made["window_closed"]


def test_a_changed_result_needs_a_reason_and_keeps_the_original(stores):
    first = ln.record_result(stores, INV, 1, "not_observable", coverage="paused", coverage_note="x", actor="r", today=LATER)
    with pytest.raises(ValueError, match="reason"):
        ln.record_result(stores, INV, 1, "met", coverage="partial", coverage_note="x", actor="r", today=LATER, evidence=[E2])
    second = ln.record_result(stores, INV, 1, "met", coverage="partial", coverage_note="x", actor="r", today=LATER,
                              evidence=[E2], reason="a later release was held")
    assert second["supersedes"] == first["id"] and len(stores.records("indicator_result")) == 2


def test_evidence_is_a_reference_only_and_text_cannot_split_a_register_line(stores):
    with pytest.raises(ValueError, match="stored report id or a web address"):
        ln.record_result(stores, INV, 1, "met", coverage="partial", coverage_note="x", actor="r", today=LATER,
                         evidence=["a paragraph of copied text"])
    ln.record_result(stores, INV, 1, "not_observable", coverage="partial", coverage_note="a b\u0085c", actor="r", today=LATER)
    assert stores.records("indicator_result")[0]["coverage"]["note"] == "a b c"          # and the register still reads


def test_listing_of_indicators_past_their_date_with_no_settled_result(stores):
    assert ln.overdue(stores, TODAY) == {"due": [], "dropped": []}
    due = ln.overdue(stores, LATER)["due"]
    assert [(r["subject"], r["indicator"]) for r in due] == [(JDG, "Repeat fault"), (INV, "Next rating"), (INV, "Public inquiry")]
    # "not observable" while the window is open is interim; after it closes it settles
    ln.record_result(stores, INV, 1, "not_observable", coverage="partial", coverage_note="x", actor="r", today=TODAY)
    assert [r["interim"] for r in ln.overdue(stores, LATER)["due"] if r["indicator"] == "Next rating"] == ["not_observable"]
    ln.record_result(stores, INV, 1, "not_observable", coverage="partial", coverage_note="x", actor="r", today=LATER, reason="closed")
    ln.record_result(stores, INV, 2, "met", coverage="partial", coverage_note="x", actor="r", today=LATER, evidence=[URL])
    ln.record_result(stores, JDG, 1, "not_met", coverage="partial", coverage_note="x", actor="r", today=LATER, contrary=True,
                     evidence=[URL])
    assert ln.overdue(stores, LATER) == {"due": [], "dropped": []}


def test_an_indicator_a_later_version_dropped_is_still_listed(stores):
    ib.assess(stores.cases, draft(change="unchanged", change_reason="r", indicators=[draft()["indicators"][0]]),
              actor="intel", today=TODAY)
    out = ln.overdue(stores, LATER)
    assert [r["indicator"] for r in out["dropped"]] == ["Public inquiry"] and out["dropped"][0]["version"] == 1
    assert "Public inquiry" not in [r["indicator"] for r in out["due"]]
    ln.record_result(stores, INV, "Public inquiry", "not_observable", coverage="paused", coverage_note="x", actor="r",
                     today=LATER, version=1)
    assert not ln.overdue(stores, LATER)["dropped"]


def test_forecast_needs_criteria_source_base_rate_and_a_platform_view_before_any_prediction(stores):
    for missing in ("resolution_criteria", "resolution_source", "base_rate", "platform_view", "reasoning", "resolve_by"):
        with pytest.raises(ValueError):
            ln.record_forecast(stores, {k: v for k, v in forecast().items() if k != missing}, actor="a", today=TODAY)
    with pytest.raises(ValueError, match="base rate source"):
        ln.record_forecast(stores, forecast(base_rate="2 in 10 years"), actor="a", today=TODAY)
    with pytest.raises(ValueError, match="after today"):
        ln.record_forecast(stores, forecast(resolve_by=TODAY.isoformat()), actor="a", today=TODAY)
    made = ln.record_forecast(stores, forecast(), actor="a", today=TODAY)
    with pytest.raises(ValueError, match="opt-in"):
        ln.record_prediction(stores, made["id"], "yes", today=TODAY)
    ln.set_prediction_optin(stores, True)
    with pytest.raises(ValueError, match="unknown forecast"):                 # no prediction without a platform view on file
        ln.record_prediction(stores, "fct-none", "yes", today=TODAY)
    assert ln.record_prediction(stores, made["id"], "yes", today=TODAY)["forecast_version"] == 1
    with pytest.raises(ValueError, match="change reason"):
        ln.record_forecast(stores, forecast(id=made["id"]), actor="a", today=TODAY)
    second = ln.record_forecast(stores, forecast(id=made["id"], change_reason="new release"), actor="a", today=TODAY)
    assert second["version"] == 2 and second["after_user_prediction"] and len(stores.records("forecast")) == 2
    ln.set_prediction_optin(stores, False)
    with pytest.raises(ValueError, match="opt-in"):
        ln.record_prediction(stores, made["id"], "no", today=TODAY)


def test_resolution_follows_the_absence_rule_and_a_resolved_or_expired_forecast_is_not_revised(stores):
    made = ln.record_forecast(stores, forecast(), actor="a", today=TODAY)
    after = date(2027, 1, 2)
    with pytest.raises(ValueError, match="record not_observable"):
        ln.resolve_forecast(stores, made["id"], "did_not_occur", coverage="paused", coverage_note="x", actor="r", today=after)
    with pytest.raises(ValueError, match="still open"):
        ln.resolve_forecast(stores, made["id"], "not_observable", coverage="paused", coverage_note="x", actor="r", today=TODAY)
    with pytest.raises(ValueError, match="resolved, not revised"):
        ln.record_forecast(stores, forecast(id=made["id"], resolve_by="2027-03-01", change_reason="x"), actor="a", today=after)
    ln.resolve_forecast(stores, made["id"], "not_observable", coverage="paused", coverage_note="x", actor="r", today=after)
    with pytest.raises(ValueError, match="resolved forecast"):
        ln.record_forecast(stores, forecast(id=made["id"], change_reason="x"), actor="a", today=TODAY)


def test_replays_are_never_counted_and_no_calibration_figure_is_given(stores):
    seen = {"coverage": "complete", "coverage_note": "x", "actor": "r", "evidence": [URL]}
    replay = ln.record_forecast(stores, forecast(mode="replay", resolve_by="2026-09-01"), actor="a", today=TODAY)
    ln.resolve_forecast(stores, replay["id"], "occurred", today=TODAY, **seen)
    live = ln.record_forecast(stores, forecast(), actor="a", today=TODAY)
    ln.resolve_forecast(stores, live["id"], "occurred", today=TODAY, **seen)
    with pytest.raises(ValueError, match="never changes"):
        ln.record_forecast(stores, forecast(id=replay["id"], mode="prospective", change_reason="x"), actor="a", today=TODAY)
    ln.set_prediction_optin(stores, True)
    with pytest.raises(ValueError, match="open prospective"):
        ln.record_prediction(stores, replay["id"], "yes", today=TODAY)
    out = ln.forecast_summary(stores)
    assert out["prospective"] == {"open": 0, "occurred": 1, "did_not_occur": 0, "not_observable": 0}
    assert out["replays_not_counted"] == 1 and out["calibration"] is None
    assert not {"brier", "accuracy", "score", "hit_rate"} & set(out)


def test_coverage_changes_are_dated_reusable_by_the_trend_measures_and_not_duplicated(stores):
    ln.record_coverage_change(stores, "2026-12-01", "sources", "Some made-up sources paused.", actor="intel")
    with pytest.raises(ValueError, match="already recorded"):
        ln.record_coverage_change(stores, "2026-12-01", "sources", "Some made-up sources paused.", actor="intel")
    changes = ln.coverage_changes(stores)
    assert [c["date"] for c in changes] == ["2026-12-01"]
    merged = (*lt.COVERAGE_CHANGES, *changes)                         # the shape the offline trend measures take
    assert [c["date"] for c in lt._spans_change("2026-11-30", "2026-12-07", merged)] == ["2026-12-01"]
    made = ln.record_result(stores, INV, 1, "not_observable", coverage="paused", coverage_note="x", actor="r", today=LATER)
    assert made["coverage_changes"] == ["2026-12-01"]


def test_patterns_link_to_earlier_judgements_once_and_skip_confounded_repeats(stores):
    repeats = {"window": ["2026-10-05", "2026-11-23"], "all": {"repeats": [
        {"subject": "Examplecloud", "episodes": 3, "first": "2026-11-01", "last": "2026-11-20", "label": "all-sources-only"},
        {"subject": "Othercloud", "episodes": 3, "first": "2026-11-01", "last": "2026-11-20", "label": "coverage-confounded"}]}}
    found = ln.extract_patterns([product(ids=[E1]), {"product_key": "forward_watch", "sections": {"brief_findings": ["x"]}}], repeats)
    assert [p["product_key"] for p in found] == ["recurring_provider", "weekly_trends"]
    made = ln.record_patterns(stores, found, actor="intel")
    assert {(x["subject"], x["basis"]) for x in made[0]["links"]} == {(INV, "shared evidence"), (JDG, "names Examplecloud")}
    assert {x["basis"] for x in made[1]["links"]} == {"names Examplecloud"}
    assert ln.record_patterns(stores, found, actor="intel") == []
    assert [p["id"] for p in ln.earlier_for(stores, JDG)["patterns"]] == [p["id"] for p in made]
    assert ln.link_pattern(stores, {"term": "Example", "evidence_ids": []}) == []            # whole words only


def reassess(stores, monkeypatch):
    ib.assess(stores.cases, draft(change="strengthened", change_reason="the earlier dependency finding applies",
                                  reuses=[{"subject": JDG, "note": "the dependency finding"}]), actor="intel", today=TODAY)
    ib.review(stores.cases, INV, 2, facts="pass", reasoning="pass", by="codex")


def test_a_new_assessment_visibly_reuses_an_earlier_one_when_the_flag_is_on(stores, monkeypatch):
    monkeypatch.setenv(ln.FLAG, "1")
    reassess(stores, monkeypatch)
    line = f"- Builds on: {JDG} version 1 of {TODAY.isoformat()}: the dependency finding"
    full = ib.section_lines(TODAY, read, stores.cases)
    assert line in full and line in ib.short_form(full)
    assert len(ib._versions(stores.cases.records(), INV)) == 2
    with pytest.raises(ValueError, match="no assessment is recorded"):
        ib.assess(stores.cases, draft(change="unchanged", change_reason="r", reuses=[{"subject": "jdg-none", "note": "n"}]),
                  actor="intel", today=TODAY)
    with pytest.raises(ValueError, match="another assessment"):
        ib.assess(stores.cases, draft(change="unchanged", change_reason="r", reuses=[{"subject": INV, "note": "n"}]),
                  actor="intel", today=TODAY)


def test_with_the_flag_off_a_reuse_field_changes_nothing(stores, monkeypatch):
    reassess(stores, monkeypatch)
    stored = ib._versions(stores.cases.records(), INV)[-1]["reuses"]
    assert stored == [{"subject": JDG, "note": "the dependency finding"}]       # kept as given, as any extra key already was
    assert not [x for x in ib.section_lines(TODAY, read, stores.cases) if "Builds on" in x]
    monkeypatch.setenv(ln.FLAG, "1")                                            # an unstamped entry is not printed
    assert not [x for x in ib.section_lines(TODAY, read, stores.cases) if "Builds on" in x]


def test_cli_writes_are_refused_with_the_flag_off_and_read_back_with_it_on(stores, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ln, "today_local", lambda: LATER)
    monkeypatch.setattr(ln, "_read_products", lambda: [product()])
    path = tmp_path / "f.json"
    path.write_text(json.dumps(forecast()))
    writes = (["forecast", str(path), "--actor", "a"],
              ["coverage", "--date", "2026-12-01", "--kind", "sources", "--note", "paused", "--actor", "a"],
              ["result", INV, "--indicator", "1", "--result", "not_observable", "--coverage", "paused", "--coverage-note", "n",
               "--actor", "a"],
              ["prediction-optin", "on"], ["patterns", "--write", "--actor", "a"])
    before = len(stores.records())
    for argv in writes:
        assert ln.main(argv) == 1
    assert len(stores.records()) == before and "is off" in capsys.readouterr().out
    assert ln.main(["due"]) == 0 and "Next rating" in capsys.readouterr().out
    assert ln.main(["patterns"]) == 0 and len(stores.records()) == before
    monkeypatch.setenv(ln.FLAG, "1")
    for argv in writes:
        assert ln.main(argv) == 0, argv
    capsys.readouterr()
    forecast_id = stores.records("forecast")[0]["id"]
    assert ln.main(["show", forecast_id]) == 0 and "More likely than not." in capsys.readouterr().out
    assert ln.main(["show"]) == 0 and "paused" in capsys.readouterr().out
    assert ln.main(["resolve", forecast_id, "--outcome", "did_not_occur", "--coverage", "partial", "--coverage-note", "n",
                    "--actor", "a"]) == 1


def test_an_unreadable_register_line_stops_learning_writes(stores):
    with stores.judgements.path.open("a") as handle:
        handle.write("{broken\n")
    with pytest.raises(ValueError, match="unreadable"):
        ln.rate(stores, INV, 1, "new")
    assert not [x for x in stores.cases.assessments.records() if x["type"] == "rating"]
