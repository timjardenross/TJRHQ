"""The agent's authority check against the REAL commissioning package and the REAL router handler on an ephemeral port.

Only what leaves the process or is metered is stubbed (model, search, page reads, stored records, guardrail rails). Temporary
configuration, ledger and registers; invented fixtures throughout."""
import importlib.util
import json
import sys
import threading
import urllib.error
from datetime import datetime, timezone
from http.server import HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

import intelligence
from core.security import public_agent_route as route
from intelligence import agent
from intelligence import investigation_brief as ib
from intelligence import judgements as jd
from intelligence.commissioning import config, ledger, records
from tests.test_commissioning import (  # noqa: F401 - isolated registers, ledger, config
    approved,
    draft,
    home,
)

ROOT = Path(__file__).resolve().parents[1]
EVENT = "11111111-1111-1111-1111-111111111111"
TODAY = datetime.now(timezone.utc).date()
SOURCE = "22222222-2222-2222-2222-222222222222"
QUESTION = "invented widget exchange settlement outage findings"
MODEL_USD = (100_000 * 0.75 + 1_000 * 3.75) / 1e6
REPLY = {"research": {"search": [QUESTION]}, "judgements": [], "investigations": [], "results": []}


@pytest.fixture
def world(home, monkeypatch):  # noqa: F811
    """A served router with both gates on and an approved mandate; ``world.sent`` is every metered request that left."""
    for name, value in (("PDB_AGENT_DIR", home / "agent"), ("PDB_JUDGEMENTS_DIR", home / "live"), ("PDB_AGENT_RIGHTS_DIR", home / "rights"),
                        ("PDB_AGENT_SEARCH_ENABLED", "1"), (route.PROVIDER_ENV, "tavily"), (route.TAVILY_KEY_ENV, "invented"),
                        ("PDB_P3_REQUIRE_MANDATE", "1"), ("PDB_P3_ROUTER_REQUIRE_MANDATE", "1"), ("PDB_P3_MANDATE_PURPOSE", "explanatory")):
        monkeypatch.setenv(name, str(value))
    for name in ("PDB_P3_AGENDA", "PDB_AGENT_FORCE", "PDB_AGENT_PROFILE", "MODEL_ROUTER_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    (home / "rights").mkdir()
    (home / "rights" / "a.conf").write_text('[Service]\nEnvironment="INTELLIGENCE_PAUSED_SOURCES=Example Paused"\n'
                                           'Environment="INTELLIGENCE_METADATA_ONLY_SOURCES=Example Feed=metadata+ai"\n')

    spec = importlib.util.spec_from_file_location("router_agent_mandate_under_test", ROOT / "core" / "model-router" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    monkeypatch.setattr(app, "_SPEND_FILE", home / "spend.json")
    monkeypatch.setattr(app, "_LOG_FILE", home / "calls.jsonl")
    monkeypatch.setattr(app, "_AUTH_TOKEN", "")
    monkeypatch.setattr(app, "_emit_router_span", lambda *a: None)
    monkeypatch.setattr(app._judgement_route, "caller_uid", lambda *a: 0)          # CI is not root
    for name in ("check_input_rail", "check_output_rail"):
        monkeypatch.setattr(app, name, lambda *a, **k: None)
    monkeypatch.setattr(app, "redact_pii", lambda text, **k: SimpleNamespace(redacted_text=text, findings=[]))
    monkeypatch.setattr(route, "enabled", lambda *a: True)
    allowed = next(iter(route.base.allowlist()), None) or SOURCE
    monkeypatch.setattr(route.base, "allowlist", lambda *a: {allowed: "Example Regulator"})
    rows = {"intelligence_events": [{"event_id": EVENT, "source_id": allowed, "raw_title": "Invented exchange outage",
                                     "raw_summary": "There were 3 outages in the year.", "published_at": "2026-12-01",
                                     "canonical_url": "https://www.example.org/outage", "suppressed": False}],
            "intelligence_source_registry": [{"source_id": allowed, "source_name": "Example Regulator", "active": True}]}
    monkeypatch.setattr(route.base, "read_rows", lambda table, query: rows.get(table, []))
    monkeypatch.setattr(route.base, "person_spans", lambda text: [])
    monkeypatch.setattr(route, "read_page", lambda *a, **k: None)
    monkeypatch.setattr(route, "resolve_found", lambda url, blocked: url)

    world = SimpleNamespace(app=app, sent=[], model_error=None, search_error=None, reply=REPLY, home=home)

    def model(name, *a, **k):
        world.sent.append("model")
        if world.model_error:
            raise world.model_error
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(world.reply)}]}}], "modelVersion": "flash",
                "usageMetadata": {"promptTokenCount": 100_000, "candidatesTokenCount": 1_000}}

    def search(question, key, opener=None, domains=None):
        world.sent.append("search")
        if world.search_error:
            if isinstance(world.search_error, urllib.error.HTTPError):
                raise route.Rejected("search provider unavailable") from world.search_error
            raise world.search_error
        return ["https://www.example.org/a", "https://www.example.net/b"], 1
    monkeypatch.setattr(app, "_gemini_generate", model)
    monkeypatch.setattr(route, "tavily_links", search)

    # one serving thread: the isolation guard's port check can miss a server while per-request threads are exiting
    server = HTTPServer(("127.0.0.1", 0), app.RouterHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("MODEL_ROUTER_URL", f"http://127.0.0.1:{server.server_address[1]}")
    world.mandate = approved()
    monkeypatch.setenv("PDB_P3_MANDATE_ID", world.mandate)

    from intelligence import brief_evidence as be
    monkeypatch.setattr(be, "load_events", lambda *a, **k: [{"id": EVENT}])
    monkeypatch.setattr(be, "build_evidence", lambda *a, **k: SimpleNamespace(incidents=()))
    monkeypatch.setattr(jd, "current_events", lambda read, now: read)
    monkeypatch.setattr(agent, "select_events", lambda s: [EVENT])
    monkeypatch.setattr(agent, "learn", lambda *a: 0)
    monkeypatch.setattr(ib, "section_lines", lambda *a, **k: [])
    yield world
    server.shutdown()
    server.server_close()


def rows():
    return list(ledger.load()["reservations"].values())


def run():
    return agent.run_live(publish=False)


def call(stage="research", draft_=""):
    return agent.call_router(stage, TODAY, [EVENT] if stage == "research" else [], [], draft_)


# ── an authorised run ──

def test_an_authorised_run_books_every_call_once_in_the_router_and_reconciles(world):
    result = run()
    assert result["status"] == "abstained", result.get("error")
    assert world.sent.count("search") == 2 and world.sent.count("model") >= 2        # the approved question, then the researcher's own
    booked = rows()
    assert len(booked) == len(world.sent) and {r["state"] for r in booked} == {"settled"}          # one booking per metered call
    data = ledger.load()
    assert ledger.used(data, world.mandate, "tavily/primary") == 2
    assert ledger.used(data, world.mandate, "gemini/paid") == pytest.approx(world.sent.count("model") * MODEL_USD)
    assert ledger.reconcile("tavily/primary", 98)["unexplained"] == pytest.approx(0)
    assert ledger.reconcile("gemini/paid", 10 - world.sent.count("model") * MODEL_USD)["unexplained"] == pytest.approx(0)
    assert result["mandate"] == {"id": world.mandate, "purpose": "explanatory", "booked_by": "router", "stopped": ""}


def test_the_check_books_nothing(world):
    agent.Mandate()
    assert not rows() and not world.sent


def test_every_research_stage_is_booked_or_refused_by_the_router(world, monkeypatch):
    for stage in ("learn", "hypothesise"):                      # general work: no approved question can be applied to it
        with pytest.raises(agent.Unavailable, match="HTTP 400"):
            agent.call_router(stage, TODAY, [], [])
    assert not world.sent and not rows()
    prepared = {"queries": [], "records": {}, "dropped": {}, "blocked": set(), "profile": "flash", "draft": "", "parent": ""}
    monkeypatch.setattr(route, "prepare", lambda body, **held_to: {**prepared, "stage": body["stage"]})
    monkeypatch.setattr(route, "evidence_view", lambda *a: {})
    for name in ("build_prompt", "learn_prompt", "synthesis_prompt", "hypothesis_prompt"):
        monkeypatch.setattr(route, name, (lambda p: ("prompt", {})) if name == "build_prompt" else (lambda p: "prompt"))
    for name in ("audit", "record_output", "record_refs", "remember_reply", "remember_found"):
        monkeypatch.setattr(route, name, lambda *a, **k: None)
    monkeypatch.setattr(world.app, "_capture_agent_prompt", lambda p: "")
    stages = [s for s in route.STAGES if s in route.MANDATE_STAGES and s != "search"]
    for stage in stages:
        agent.call_router(stage, TODAY, [], [])
    assert world.sent == ["model"] * len(stages) and len(rows()) == len(stages)
    prepared["queries"] = [QUESTION]
    monkeypatch.setenv(route.PROVIDER_ENV, "gemini")                    # the grounded search has no mandate accounting: nothing is sent
    assert "no accounted search provider" in agent.call_router("search", TODAY, [], [])["capped"]
    assert len(world.sent) == len(stages) == len(rows())


# ── each refusal sends nothing ──

def _expire(world, monkeypatch):
    later = records.datetime.now(records.timezone.utc) + records.timedelta(days=30)
    real = records.live_mandate
    monkeypatch.setattr(records, "live_mandate", lambda m, now=None, records=None: real(m, now=later, records=records))


REFUSALS = {
    "router gate not declared": lambda w, m: m.delenv("PDB_P3_ROUTER_REQUIRE_MANDATE"),
    "commissioning off": lambda w, m: m.delenv(config.FLAG),
    "commissioning missing": lambda w, m: (m.setitem(sys.modules, "intelligence.commissioning", None),
                                           m.delattr(intelligence, "commissioning", raising=False)),
    "no mandate named": lambda w, m: m.delenv("PDB_P3_MANDATE_ID"),
    "unknown mandate": lambda w, m: m.setenv("PDB_P3_MANDATE_ID", "MAN-none"),
    "no purpose": lambda w, m: m.delenv("PDB_P3_MANDATE_PURPOSE"),
    "purpose out of scope": lambda w, m: m.setenv("PDB_P3_MANDATE_PURPOSE", "anticipatory"),
    "mandate expired": _expire,
    "mandate closed": lambda w, m: records.close(w.mandate, reason="stopped", by="principal"),
    "no limits configured": lambda w, m: m.delenv(config.CONFIG_ENV),
    "ledger missing": lambda w, m: (config.directory() / "ledger.json").unlink(),
    "ledger unreadable": lambda w, m: (config.directory() / "ledger.json").write_text("{"),
    "unsettled earlier call": lambda w, m: ledger.authorise(w.mandate, purpose="explanatory", provider="gemini", account="paid", units=0.5),
}


@pytest.mark.parametrize("why", REFUSALS)
def test_each_refusal_sends_and_books_nothing(world, monkeypatch, why):
    REFUSALS[why](world, monkeypatch)
    held = None if "ledger" in why else len(rows())
    result = run()
    assert result["status"] == "refused" and "MandateRefused" in result["error"] and not world.sent
    assert held is None or len(rows()) == held


def test_agenda_alone_also_needs_the_mandate(world, monkeypatch):
    monkeypatch.delenv("PDB_P3_REQUIRE_MANDATE")
    monkeypatch.setenv("PDB_P3_AGENDA", "1")
    monkeypatch.delenv("PDB_P3_MANDATE_ID")
    assert run()["status"] == "refused" and not world.sent
    with pytest.raises(agent.MandateRefused):
        agent.run_compare()


def test_a_router_with_its_gate_off_rejects_a_mandated_request_before_sending(world, monkeypatch):
    """The agent's declaration was wrong: the router's own switch is what it reads, here off."""
    monkeypatch.setattr(world.app, "_mandate_required", lambda: False)
    result = run()
    assert result["status"] == "unavailable" and "HTTP 400" in result["error"] and not world.sent and not rows()


# ── an agent that ignores its own check ──

@pytest.mark.parametrize("why", ["no mandate named", "unknown mandate", "no purpose", "purpose out of scope", "mandate expired",
                                 "mandate closed", "commissioning off", "no limits configured", "ledger missing", "ledger unreadable"])
def test_the_router_refuses_without_the_precheck(world, monkeypatch, why):
    route.record_output(json.dumps(REPLY))                          # so the search request is well formed
    route.bind_reply(json.dumps(REPLY), world.mandate)
    REFUSALS[why](world, monkeypatch)
    with pytest.raises(agent.Unavailable, match="403|500"):
        call()
    try:                                                            # a search is refused outright or answered with nothing sent
        assert "mandate refused" in call("search", json.dumps(REPLY))["capped"]
    except agent.Unavailable as exc:
        assert "403" in str(exc)
    assert not world.sent


# ── ceilings ──

def test_ceilings_are_not_exceeded_by_the_run_or_by_direct_calls(world, monkeypatch):
    small = records.decide(records.propose(draft(question="Which invented ledger stalled the sample depot", existing_knowledge_gap="none",
                                                 ceilings={"gemini/paid": 0.55, "tavily/primary": 1}), by="agent"), "approve", by="principal")
    monkeypatch.setenv("PDB_P3_MANDATE_ID", small)
    result = run()
    data = ledger.load()
    assert result["status"] == "unavailable" and "over ceiling" in result["error"]
    assert ledger.used(data, small, "gemini/paid") <= 0.55 and ledger.used(data, small, "tavily/primary") <= 1
    assert "search" not in world.sent                           # a request can book 2 credits: more than the ceiling of 1
    before = len(world.sent)
    for _ in range(3):
        with pytest.raises(agent.Unavailable, match="over ceiling"):
            call()
    assert len(world.sent) == before == len([r for r in data["reservations"].values() if r["mandate"] == small])


# ── unknown outcome and payment stop ──

@pytest.mark.parametrize("error", [urllib.error.HTTPError("u", 402, "Payment Required", {}, None), OSError("connection reset")])
def test_a_failed_or_payment_stopped_model_call_is_one_request_then_nothing(world, error):
    world.model_error = error
    result = run()
    assert result["status"] == "unavailable" and world.sent == ["model"] and result["mandate"]["stopped"]
    assert ledger.used(ledger.load(), world.mandate, "gemini/paid") == 0.5            # unknown: counted in full
    assert run()["status"] == "refused" and world.sent == ["model"]                    # the next run too


@pytest.mark.parametrize("error", [urllib.error.HTTPError("u", 402, "Payment Required", {}, None), TimeoutError("read"),
                                   RuntimeError("unexpected shape")])
def test_a_failed_search_stops_the_run_with_no_second_request(world, error):
    world.search_error = error
    result = run()
    assert result["status"] == "unavailable" and world.sent == ["model", "search"], result.get("error")
    assert ledger.used(ledger.load(), world.mandate, "tavily/primary") == 2
    assert {r["state"] for r in rows()} == {"settled"}


def test_a_reply_lost_on_the_way_back_is_not_asked_again(world):
    mandate = agent.Mandate()
    asked = []

    def lost(stage, *a):
        asked.append(stage)
        raise agent.Unavailable(f"{stage}: TimeoutError")
    with pytest.raises(agent.Unavailable, match="not sent after"):
        agent._ask(mandate.guard(lost), "research", TODAY, [], [], "")
    assert asked == ["research"]


def test_a_request_the_router_rejects_unsent_does_not_stop_the_run(world):
    mandate = agent.Mandate()
    guarded = mandate.guard(agent.call_router)
    with pytest.raises(agent.Unavailable, match="HTTP 400"):
        guarded("search", TODAY, [], [], json.dumps(REPLY))          # not a reply the route returned
    assert not mandate.stopped and not world.sent


def test_a_call_the_router_cannot_book_stops_the_mandate(world, monkeypatch):
    from intelligence import commissioning

    def broken(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(commissioning, "settle", broken)
    call()
    with pytest.raises(agent.Unavailable, match="could not be booked"):
        call()
    assert world.sent == ["model"] and [r["state"] for r in rows()] == ["held"]


def test_a_mandated_call_never_tries_the_free_key_first(world, monkeypatch):
    seen = []
    monkeypatch.setattr(world.app, "_run_task", lambda task, prompt, extra: seen.append(extra) or {"success": True, "token_info": {}})
    world.app._Mandate(world.mandate, "explanatory").model_task("p", {"prepared": {"stage": "hypothesise"}})
    assert seen[0]["mandated"] is True


@pytest.mark.parametrize("strict", [False, True])
def test_a_paid_reply_blocked_by_the_output_rail_is_booked_under_the_strict_ledger(world, monkeypatch, strict):
    from intelligence.commissioning.__main__ import main
    if strict:
        monkeypatch.setenv("PDB_P3_SPEND_LEDGER_STRICT", "1")
        assert main(["init-spend-ledger", str(world.home / "spend.json"), "--paid-usd", "0"]) == 0

    def blocked(*a, **k):
        raise RuntimeError("output blocked by test")
    monkeypatch.setattr(world.app, "check_output_rail", blocked)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    with pytest.raises(agent.Unavailable, match="500"):
        call()
    spend = world.home / "spend.json"
    paid = json.loads(spend.read_text())["paid_usd"] if spend.exists() else 0
    assert paid == (pytest.approx(MODEL_USD) if strict else 0)


def test_flags_off_the_agent_asks_for_nothing(world, monkeypatch):
    for name in ("PDB_P3_REQUIRE_MANDATE", "PDB_P3_ROUTER_REQUIRE_MANDATE", "PDB_P3_MANDATE_ID", "PDB_P3_MANDATE_PURPOSE"):
        monkeypatch.delenv(name)
    result = run()
    assert result["status"] == "abstained", result.get("error")
    assert "mandate" not in result and world.sent and not rows()
