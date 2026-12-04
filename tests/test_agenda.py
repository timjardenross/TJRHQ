"""The agenda keeps what a cycle raised; nothing is scored; no research without a mandate. All fixtures are invented."""
import json
import sys
import types
from datetime import date, timedelta

import pytest

from core.security import public_agent_route as route
from intelligence import agenda, agent
from intelligence import investigation_brief as ib
from intelligence import judgements as jd

TODAY = date(2026, 12, 4)
EVENT = "11111111-1111-1111-1111-111111111111"
QUESTION = "Has the regulator published findings on the invented switching centre fault?"
VIEW = {"src-aaaa": {"kind": "report", "event_id": EVENT, "publisher": "Example Regulator", "published": "2026-12-01",
                     "title": "Outages", "text": "Outages. There were 3 outages in the year. Settlement contingency is a priority."}}
P3 = ("PDB_P3_AGENDA", "PDB_P3_REQUIRE_MANDATE", "PDB_P3_MANDATE_ID", "PDB_P3_MANDATE_PURPOSE", "PDB_P3_GEMINI_ACCOUNT",
      "PDB_P3_RUN_GEMINI_USD", "PDB_P3_TAVILY_ACCOUNT", "PDB_P3_RUN_TAVILY_CREDITS")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path / "live"))
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "cases"))
    for name in P3:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(sys.modules, "intelligence.commissioning", None)        # unavailable unless a test supplies a fake
    monkeypatch.setenv("MODEL_ROUTER_URL", "http://127.0.0.1:9")                # a closed port: never the real router
    return tmp_path


def _call(draft, plan=None, seen=None):
    def call(stage, today, ids, urls, text):
        if seen is not None:
            seen.append(stage)
        reply = {"results": []} if stage == "verify" else (plan or {"research": {}}) if stage == "research" else draft
        return {"response": json.dumps(reply), "evidence": VIEW, "model": "flash", "searches": 2 if stage == "search" else 0,
                "token_info": {"prompt_eval_count": 1000, "eval_count": 100}}
    return call


def _cycle(home, call, **kw):
    class Set:
        incidents = ()
    return agent.cycle([{"id": EVENT}], Set(), register=jd.Register(home / "r"), today=TODAY, sb_request=lambda *a: [], call=call, **kw)


DRAFT = {"judgements": [], "investigations": [], "research": {"search": [QUESTION, "short"]}}
PLAN = {"leads": [{"what": "Settlement contingency is a priority.", "why_it_matters": "It is unresolved.", "refs": ["src-aaaa"],
                   "learning": "How recovery priorities are set across sectors", "novelty": 9},
                  {"what": "Acme Telecom lost 900 towers.", "refs": ["src-aaaa"]},
                  {"what": "A lead with no evidence at all.", "refs": []}], "research": {}}


def test_with_the_flag_off_a_cycle_keeps_nothing_new_and_its_result_is_as_before(home):
    result = _cycle(home, _call(DRAFT, PLAN))
    assert "agenda" not in result and not agenda.questions_path().exists() and not agenda.store().records()
    assert agenda.lines(TODAY) is None


def test_questions_the_model_asked_but_did_not_record_persist_to_the_next_run(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    first = _cycle(home, _call(DRAFT, PLAN))
    assert first["investigations"] == 0 and first["agenda"] == {"questions": 1, "opportunities": 1, "leads_refused": 2}
    # the existing standing-question store, which the route already shows the next run
    assert [q["question"] for q in route.investigations()] == [QUESTION]
    second = _cycle(home, _call(DRAFT, PLAN))
    assert second["agenda"]["questions"] == 0 and second["agenda"]["opportunities"] == 0
    assert len(route.investigation_history()) == 1
    shown = "\n".join(agenda.lines(TODAY))
    assert QUESTION in shown and "unapproved" in shown and "authorises research" in shown


def test_carried_questions_are_capped_per_cycle_and_in_total(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    names = [a + b for a in ("harbour", "signal", "reservoir", "pipeline", "turbine", "satellite") for b in ("alpha", "bravo", "delta")]
    for run in range(6):
        asked = [f"Does {name} depend on an invented {name}vendor {name}contract?" for name in names[run * 3:run * 3 + 3]]
        _cycle(home, _call({"research": {"search": asked}}))
    assert len(route.investigations()) == agenda.MAX_OPEN_QUESTIONS


def test_a_cycle_that_warrants_nothing_is_a_valid_result(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    result = _cycle(home, _call({"judgements": []}))
    assert result["status"] == "abstained" and result["agenda"] == {"questions": 0, "opportunities": 0, "leads_refused": 0}


def test_a_lead_is_described_in_words_never_scored_and_needs_no_consequence(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    _cycle(home, _call(DRAFT, PLAN))
    entry = next(r for r in agenda.store().records() if r["type"] == "entry")
    value = entry["value"]
    assert set(value) == set(agenda.ASPECTS) and all(isinstance(v, str) for v in value.values())
    assert "word comparison only" in value["novelty"] or "overlaps" in value["novelty"]
    assert value["learning"] == "analyst: How recovery priorities are set across sectors" and value["challenge"] == "not assessed"
    assert entry["sources"] == [EVENT] and "Unchecked" in entry["notes"]


def test_one_agenda_holds_requirements_cases_and_unapproved_proposals(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    ib.open_case(ib.Store(), "INV-TEST", "emerging", "Is the invented clearing arrangement fragile?", actor="owner", reason="test")
    _cycle(home, _call(DRAFT, PLAN))
    items = agenda.entries(TODAY)
    assert sum(x["kind"] == "requirement" for x in items) == 15
    assert [x["id"] for x in items if x["kind"] == "case"] == ["INV-TEST"]
    proposed = [x for x in items if x["kind"] in ("question", "opportunity")]
    assert proposed and all(x["status"] == "unapproved" and x["origin"] == "ai" for x in proposed)


def test_the_principal_decides_and_a_declined_question_stops_being_carried(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    _cycle(home, _call(DRAFT))
    key = next(iter(route.investigation_history()))
    agenda.decide(key, "decline", by="owner", today=TODAY)
    assert route.investigations() == [] and key not in [x["id"] for x in agenda.entries(TODAY)]
    _cycle(home, _call(DRAFT))                                      # asked again: stays declined
    assert route.investigations() == []
    mine = agenda.add("What would an invented fuel interruption teach us?", by="owner", today=TODAY)
    held = next(x for x in agenda.entries(TODAY) if x["id"] == mine)
    assert (held["origin"], held["status"]) == ("principal", "approved") and route.investigations()[0]["id"] == mine
    with pytest.raises(ValueError):
        agenda.decide("A1", "approve", by="owner", today=TODAY)


def test_an_unadopted_proposal_goes_stale(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    _cycle(home, _call(DRAFT))
    later = TODAY + timedelta(days=agenda.STALE_DAYS + 1)
    assert not [x for x in agenda.entries(later) if x["kind"] == "question"] and agenda.lines(later) is None


def test_a_hypothesis_survives_the_next_shadow_run(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    found = {"statement": "A shortened window may compound a dependency.", "alternative": "Routine variation.", "indicators": []}
    monkeypatch.setattr(agent, "hypothesise", lambda *a: (found, "", []))
    register = agent._target(False)
    result = {}
    agent._add_hypothesis(result, register, TODAY, [], "flash")
    assert result["hypothesis_step"]["kept"]
    agent._target(False)                                            # the shadow register is replaced
    kept = [x for x in agenda.entries(TODAY) if x["kind"] == "hypothesis"]
    assert [x["text"] for x in kept] == [found["statement"]] and kept[0]["status"] == "unapproved"
    assert "competing explanation" in kept[0]["value"]["challenge"]


# ── authority to spend ──

class Fake:
    def __init__(self, refuse=()):
        self.calls, self.refuse = [], refuse

    def authorise(self, mandate_id, *, purpose, provider, account, units):
        self.calls.append(("authorise", mandate_id, provider, account, units))
        if provider in self.refuse:
            raise PermissionError("over ceiling")
        return {"reservation_id": f"R-{provider}"}

    def settle(self, rid, actual_units, outcome):
        self.calls.append(("settle", rid, actual_units, outcome))

    def release(self, rid):
        self.calls.append(("release", rid))


def _configure(monkeypatch, fake):
    import intelligence
    module = types.ModuleType("intelligence.commissioning")
    module.authorise, module.settle, module.release = fake.authorise, fake.settle, fake.release
    monkeypatch.setitem(sys.modules, "intelligence.commissioning", module)
    monkeypatch.setattr(intelligence, "commissioning", module, raising=False)
    for name, value in (("PDB_P3_MANDATE_ID", "M-1"), ("PDB_P3_GEMINI_ACCOUNT", "acct-a"), ("PDB_P3_RUN_GEMINI_USD", "0.5"),
                        ("PDB_P3_TAVILY_ACCOUNT", "acct-b"), ("PDB_P3_RUN_TAVILY_CREDITS", "28")):
        monkeypatch.setenv(name, value)


def _live(monkeypatch, call):
    from intelligence import brief_evidence as be
    monkeypatch.setattr(be, "load_events", lambda *a, **k: [{"id": EVENT}])
    monkeypatch.setattr(be, "build_evidence", lambda *a, **k: types.SimpleNamespace(incidents=()))
    monkeypatch.setattr(jd, "current_events", lambda read, now: read)
    monkeypatch.setattr(agent, "call_router", call)
    monkeypatch.setattr(agent, "learn", lambda *a: 0)
    monkeypatch.setattr(ib, "section_lines", lambda *a, **k: [])
    return agent.run_live(publish=False)


@pytest.mark.parametrize("flag", ["PDB_P3_AGENDA", "PDB_P3_REQUIRE_MANDATE"])
def test_without_commissioning_nothing_is_sent(home, monkeypatch, flag):
    monkeypatch.setenv(flag, "1")
    sent = []
    result = _live(monkeypatch, lambda *a, **k: sent.append(a))
    assert result["status"] == "refused" and "commissioning is not available" in result["error"] and sent == []
    with pytest.raises(agent.MandateRefused):
        agent.run_compare()


def test_no_mandate_or_a_refused_provider_sends_nothing_and_releases_what_was_held(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_REQUIRE_MANDATE", "1")
    fake, sent = Fake(refuse=("tavily",)), []
    _configure(monkeypatch, fake)
    result = _live(monkeypatch, lambda *a, **k: sent.append(a))
    assert result["status"] == "refused" and sent == [] and fake.calls[-1] == ("release", "R-gemini")
    monkeypatch.delenv("PDB_P3_MANDATE_ID")
    assert "no mandate named" in _live(monkeypatch, lambda *a, **k: sent.append(a))["error"] and sent == []
    monkeypatch.setenv("PDB_P3_MANDATE_ID", "M-1")
    monkeypatch.delenv("PDB_P3_RUN_GEMINI_USD")
    assert _live(monkeypatch, lambda *a, **k: sent.append(a))["status"] == "refused" and sent == []


def test_an_authorised_run_settles_actual_use_and_releases_the_unused(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_REQUIRE_MANDATE", "1")
    fake = Fake()
    _configure(monkeypatch, fake)
    reply = _call(DRAFT)
    result = _live(monkeypatch, lambda stage, today, ids, urls, draft="", profile="flash": reply(stage, today, ids, urls, draft))
    assert result["status"] == "abstained", result.get("error")
    assert ("release", "R-tavily") in fake.calls                  # nothing was searched
    settled = next(c for c in fake.calls if c[0] == "settle")
    assert settled[1] == "R-gemini" and 0 < settled[2] < 0.5 and settled[3] == "completed"
    assert result["mandate"]["tavily"] == "released"


def test_a_failed_call_holds_the_whole_reservation(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_REQUIRE_MANDATE", "1")
    fake = Fake()
    _configure(monkeypatch, fake)

    def broken(*a, **k):
        raise agent.Unavailable("assess: ConnectionResetError")
    result = _live(monkeypatch, broken)
    assert result["status"] == "unavailable"
    assert ("settle", "R-gemini", 0.5, "unknown") in fake.calls and ("release", "R-tavily") in fake.calls


def test_calls_stop_at_the_reservation(home, monkeypatch):
    fake, sent = Fake(), []
    _configure(monkeypatch, fake)
    monkeypatch.setenv("PDB_P3_RUN_GEMINI_USD", "0.000001")
    monkeypatch.setenv("PDB_P3_RUN_TAVILY_CREDITS", "14")
    mandate = agent.Mandate()
    call = mandate.guard(_call(DRAFT, seen=sent))
    call("research", TODAY, [], [], "")
    with pytest.raises(agent.Unavailable, match="mandate ceiling"):
        call("assess", TODAY, [], [], "")
    call("search", TODAY, [], [], "x")                             # 2 of 14 used: another call could book 14 more
    with pytest.raises(agent.Unavailable, match="mandate ceiling"):
        call("search", TODAY, [], [], "x")
    assert sent == ["research", "search"]
    mandate.close(failed=False)
    assert ("settle", "R-tavily", 2.0, "completed") in fake.calls


def test_without_a_search_reservation_the_run_does_not_search(home, monkeypatch):
    fake, sent = Fake(), []
    _configure(monkeypatch, fake)
    monkeypatch.delenv("PDB_P3_RUN_TAVILY_CREDITS")
    call = agent.Mandate().guard(_call(DRAFT, seen=sent))
    assert agent.search_web(call, TODAY, "{}") == [] and sent == []


def test_a_reworded_question_is_not_added_twice_and_unadopted_ones_expire(home, monkeypatch):
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    first = "Has the invented communications regulator published findings on the Examplecom switching outage?"
    again = "What findings has the invented communications regulator published about the Examplecom outage?"
    _cycle(home, _call({"research": {"search": [first]}}))
    _cycle(home, _call({"research": {"search": [again]}}))
    assert [q["question"] for q in route.investigations()] == [first]
    mine = agenda.add("What would an invented fuel interruption teach us?", by="owner", today=TODAY)
    assert agenda.expire_questions(TODAY + timedelta(days=agenda.STALE_DAYS + 1), agenda.questions_path(), agenda.store()) == 1
    assert [q["id"] for q in route.investigations()] == [mine]
    _cycle(home, _call({"research": {"search": [first]}}))          # an expired question is not re-raised in the same words
    assert [q["id"] for q in route.investigations()] == [mine]


def test_a_flags_off_live_run_reserves_nothing_and_records_no_new_fields(home, monkeypatch):
    reply = _call(DRAFT, PLAN)
    result = _live(monkeypatch, lambda stage, today, ids, urls, draft="", profile="flash": reply(stage, today, ids, urls, draft))
    assert result["status"] == "abstained", result.get("error")
    assert "mandate" not in result and "agenda" not in result and not agenda.store().records()
