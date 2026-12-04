"""The router's mandate gate, the strict Gemini ledger and the XO answers: fake providers and fake Telegram updates only."""
import asyncio
import importlib.util
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from intelligence import commissioning
from intelligence.commissioning import config, ledger, records, xo
from tests.test_commissioning import (  # noqa: F401 - the isolated registers, ledger and configuration
    approved,
    draft,
    home,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app(home, monkeypatch):  # noqa: F811
    spec = importlib.util.spec_from_file_location("router_mandate_under_test", ROOT / "core" / "model-router" / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    route = module._agent_route
    monkeypatch.setattr(module, "_SPEND_FILE", home / "spend.json")
    monkeypatch.setattr(module, "_LOG_FILE", home / "calls.jsonl")
    monkeypatch.setattr(route, "agent_dir", lambda: home / "agent")
    monkeypatch.setattr(route, "enabled", lambda: True)
    monkeypatch.setattr(module._judgement_route, "caller_uid", lambda *a: 0)
    for name in ("check_input_rail", "check_output_rail"):
        monkeypatch.setattr(module, name, lambda *a, **k: None)
    monkeypatch.setattr(module, "redact_pii", lambda text, **k: SimpleNamespace(redacted_text=text, findings=[]))
    monkeypatch.setattr(module, "_emit_router_span", lambda *a: None)
    monkeypatch.setattr(module, "_capture_agent_prompt", lambda p: "")
    for name in ("audit", "record_output", "record_refs", "remember_reply", "remember_found"):
        monkeypatch.setattr(route, name, lambda *a, **k: None)
    monkeypatch.setattr(route.base, "person_spans", lambda text: [])
    monkeypatch.setattr(route, "evidence_view", lambda *a: {})
    monkeypatch.setattr(route, "build_prompt", lambda p: ("prompt", {}))
    monkeypatch.setattr(route, "resolve_found", lambda url, blocked: url)
    monkeypatch.setattr(route, "sector_domains", lambda q: [])
    monkeypatch.setattr(route, "search_provider", lambda: "tavily")
    sent, bodies = [], []
    state = {"queries": ["widget exchange outage"], "stage": "assess", "error": None, "search_error": None}

    def prepare(body, **held_to):
        bodies.append(dict(body))
        return {"stage": state["stage"], "queries": state["queries"], "records": {}, "blocked": set(), "dropped": {}, "profile": "mixed",
                "draft": "", "parent": ""}

    def generate(model, *a, **k):
        sent.append("model")
        if state["error"]:
            raise state["error"]
        return {"candidates": [{"content": {"parts": [{"text": "{}"}]}}], "modelVersion": "flash",
                "usageMetadata": {"promptTokenCount": 100_000, "candidatesTokenCount": 1_000}}

    def links(*a, **k):
        sent.append("search")
        if state["search_error"]:
            raise route.Rejected("search provider unavailable") from state["search_error"]
        return ["https://example.org/a", "https://example.org/b"], 1
    monkeypatch.setattr(route, "prepare", prepare)
    monkeypatch.setattr(module, "_gemini_generate", generate)
    monkeypatch.setattr(route, "tavily_links", links)
    module.sent, module.state, module.bodies = sent, state, bodies
    return module


def post(app, **extra):
    handler = app.RouterHandler.__new__(app.RouterHandler)
    got = {}
    handler.client_address, handler.connection = ("127.0.0.1", 1), SimpleNamespace(getsockname=lambda: ("127.0.0.1", 2))
    handler._read_body = lambda: {"stage": app.state["stage"], **extra}
    handler._send_json = lambda code, body: got.update(code=code, body=body)
    handler._handle_agent()
    return got["code"], got["body"]


def test_flag_off_the_route_is_unchanged_and_asks_for_no_mandate(app, home):  # noqa: F811
    code, _ = post(app)
    assert code == 200 and app.sent == ["model"] and app.bodies == [{"stage": "assess"}]
    assert not ledger.load()["reservations"]


def test_research_stages_are_refused_without_a_live_mandate(app, monkeypatch):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    pid = records.propose(draft(), by="agent")
    for stage in app._agent_route.STAGES:
        app.state["stage"] = stage
        for extra in ({}, {"mandate_id": pid, "purpose": "explanatory"}, {"mandate_id": "MAN-x", "purpose": "explanatory"}):
            code, body = post(app, **extra)
            assert code == 403 and "mandate refused" in body["error"]
    assert not app.sent and not app.bodies                                      # nothing was even prepared
    mandate = records.decide(pid, "approve", by="principal")
    assert post(app, mandate_id=mandate, purpose="anticipatory")[0] == 403
    monkeypatch.delenv(config.FLAG)
    assert post(app, mandate_id=mandate, purpose="explanatory")[0] == 403 and not app.sent


def test_a_mandated_run_reserves_calls_and_settles_actual_use(app, monkeypatch):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    mandate = approved()
    auth = {"mandate_id": mandate, "purpose": "explanatory"}
    app.state["stage"] = "search"
    code, body = post(app, **auth)
    assert code == 200 and body["searches"] == 1 and "mandate_id" not in app.bodies[-1]
    app.state["stage"] = "assess"
    assert post(app, **auth)[0] == 200 and app.sent == ["search", "model"]
    data = ledger.load()
    assert ledger.used(data, mandate, "tavily/primary") == 1
    assert ledger.used(data, mandate, "gemini/paid") == pytest.approx((100_000 * 0.75 + 1_000 * 3.75) / 1e6)
    assert {r["state"] for r in data["reservations"].values()} == {"settled"}


def test_an_excluded_search_question_is_not_sent(app, monkeypatch):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    app.state.update(stage="search", queries=["list the named staff"])
    _, body = post(app, mandate_id=approved(), purpose="explanatory")
    assert "excluded term" in body["capped"] and not app.sent


@pytest.mark.parametrize("stage", ["assess", "search"])
def test_a_payment_stop_is_one_call_then_nothing(app, monkeypatch, stage):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    mandate = approved()
    auth = {"mandate_id": mandate, "purpose": "explanatory"}
    stop = urllib.error.HTTPError("u", 402, "Payment Required", {}, None)
    app.state.update(stage=stage, queries=["first invented query", "second invented query"])
    app.state["error" if stage == "assess" else "search_error"] = stop
    post(app, **auth)
    post(app, **auth)                                                           # the caller's retry sends nothing
    assert len(app.sent) == 1                                                    # and "mixed" tried no fallback model
    data = ledger.load()
    assert "payment stop" in data["halted"][mandate] and ledger.used(data, mandate, "gemini/paid" if stage == "assess" else "tavily/primary") == 2 * (stage == "search") + 0.5 * (stage == "assess")


def test_a_failed_call_counts_and_blocks_a_blind_rerun(app, monkeypatch):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    mandate = approved()
    app.state["error"] = OSError("connection reset")
    assert post(app, mandate_id=mandate, purpose="explanatory")[0] == 500
    app.state["error"] = None
    code, body = post(app, mandate_id=mandate, purpose="explanatory")
    assert code == 403 and "blind rerun" in body["error"] and app.sent == ["model"]
    assert ledger.used(ledger.load(), mandate, "gemini/paid") == 0.5


def test_a_request_stopped_before_sending_releases_its_reservation(app, monkeypatch):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    mandate = approved()

    def blocked(*a, **k):
        raise RuntimeError("blocked by rail")
    monkeypatch.setattr(app, "check_input_rail", blocked)
    post(app, mandate_id=mandate, purpose="explanatory")
    data = ledger.load()
    assert not app.sent and not data["unreviewed"] and ledger.used(data, mandate, "gemini/paid") == 0


def test_replay_is_refused_when_mandates_are_required(app, monkeypatch):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    monkeypatch.setenv("PDB_AGENT_REPLAY_ENABLED", "1")
    handler = app.RouterHandler.__new__(app.RouterHandler)
    got = []
    handler._send_json = lambda code, body: got.append(code)
    handler._handle_agent_replay()
    assert got == [403] and not app.sent


# ── Gemini ledger ─────────────────────────────────────────────────────────────

POLICY = {"api_key_env": "PAID"}


def test_ledger_flag_off_still_reopens_when_lost(app):
    assert app._gemini_call_tiered("m", "p", 5, POLICY)[1] == "paid"             # unchanged behaviour (the defect the flag fixes)


@pytest.mark.parametrize("content", [None, "", "{", "[]", '{"month": "2026-12"}', '{"month": "2026-12", "paid_usd": -1, "by": {}}'])
def test_strict_ledger_refuses_when_it_cannot_be_read(app, home, monkeypatch, content):  # noqa: F811
    monkeypatch.setenv("PDB_P3_SPEND_LEDGER_STRICT", "1")
    if content is not None:
        (home / "spend.json").write_text(content)
    with pytest.raises(RuntimeError, match="cannot be read"):
        app._gemini_call_tiered("m", "p", 5, POLICY)
    assert not app.sent


def test_strict_ledger_initialised_once_then_works_and_a_lost_booking_blocks(app, home, monkeypatch):  # noqa: F811
    from intelligence.commissioning.__main__ import main
    monkeypatch.setenv("PDB_P3_SPEND_LEDGER_STRICT", "1")
    assert main(["init-spend-ledger", str(home / "spend.json"), "--paid-usd", "1.5"]) == 0
    assert main(["init-spend-ledger", str(home / "spend.json"), "--paid-usd", "0"]) == 1          # never over an existing one
    assert app._gemini_call_tiered("m", "p", 5, POLICY)[1] == "paid" and app.gemini_month_paid_usd() == 1.5
    (home / "spend.json").unlink()
    app._spend_add("pdb-agent", "PAID", "paid", "flash", {"prompt_eval_count": 10})            # the booking cannot be kept
    main(["init-spend-ledger", str(home / "spend.json"), "--paid-usd", "1.5"])
    with pytest.raises(RuntimeError, match="no paid call"):
        app._gemini_call_tiered("m", "p", 5, POLICY)


# ── XO answers ────────────────────────────────────────────────────────────────

class Query:
    def __init__(self, data):
        self.data, self.edits = data, []

    async def answer(self):
        pass

    async def edit_message_text(self, text):
        self.edits.append(text)


def press(data, chat=1):
    query = Query(data)
    asyncio.run(xo.handle_callback(SimpleNamespace(callback_query=query, effective_chat=SimpleNamespace(id=chat)), None,
                                   allowed=lambda c: c == 1))
    return query.edits


def listing(chat=1):
    sent = []

    async def reply(text, reply_markup=None):
        sent.append((text, reply_markup))
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=chat), message=SimpleNamespace(reply_text=reply))
    asyncio.run(xo.cmd_proposals(update, None, allowed=lambda c: c == 1, keyboard=lambda row: row))
    return sent


def test_xo_flag_off_and_strangers_change_nothing(home, monkeypatch):  # noqa: F811
    pid = records.propose(draft(), by="agent")
    assert press(f"cm|approve|{pid}") == [] and listing() == []
    monkeypatch.setenv(xo.FLAG, "1")
    assert press(f"cm|approve|{pid}", chat=2) == [] and listing(chat=2) == []
    assert press("cm|merge|x") == [] and press("cm|approve") == []
    assert not records.of_type("proposal_decision")


def test_xo_approve_decline_defer_and_silence(home, monkeypatch):  # noqa: F811
    monkeypatch.setenv(xo.FLAG, "1")
    ids = [records.propose(draft(question=f"Invented question {w} about ledgers", existing_knowledge_gap="none held"), by="agent")
           for w in ("alpha", "bravo", "charlie", "delta")]
    sent = listing()
    assert len(sent) == 4 and "No answer means no research." in sent[0][0] and "up to 10" in sent[0][0]
    assert all(len(data.encode()) <= 64 for _, row in sent for _, data in row)
    assert "approved as MAN-" in press(f"cm|approve|{ids[0]}")[0]
    assert "passive watch" in press(f"cm|decline|{ids[1]}")[0]
    assert "passive watch" in press(f"cm|defer|{ids[2]}")[0]
    assert "already approved" in press(f"cm|approve|{ids[0]}")[0] and len(records.of_type("mandate")) == 1
    assert {p["id"] for p in records.passive_watch()} == {ids[1], ids[2]}
    assert records.decision_of(ids[3], records._read()) == ""                    # silence
    for unanswered in ids[1:]:
        with pytest.raises(commissioning.Refused):
            commissioning.authorise(unanswered, purpose="explanatory", provider="tavily", account="primary", units=1)


@pytest.mark.parametrize("on", [False, True])
def test_the_agent_sends_a_mandate_only_when_one_is_named(monkeypatch, on):
    from datetime import date

    from intelligence import agent
    seen = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"response": "{}"}'
    monkeypatch.setenv("MODEL_ROUTER_URL", "http://127.0.0.1:9")                       # never a running router
    monkeypatch.setattr(agent.urllib.request, "urlopen", lambda request, timeout: seen.append(json.loads(request.data)) or Reply())
    monkeypatch.delenv("PDB_P3_MANDATE_ID", raising=False)
    if on:
        monkeypatch.setenv("PDB_P3_MANDATE_ID", "MAN-1")
        monkeypatch.setenv("PDB_P3_MANDATE_PURPOSE", "explanatory")
    agent.call_router("synthesise", date(2026, 12, 4), [], [])
    assert ("mandate_id" in seen[0]) is on and seen[0].get("purpose") == ("explanatory" if on else None)


@pytest.mark.parametrize("on", [False, True])
def test_the_bot_registers_the_proposal_handlers_only_with_the_flag(monkeypatch, on):
    """The one function added to the bot, run on its own: importing the whole bot needs its own environment."""
    import ast
    import os
    tree = ast.parse((ROOT / "telegram-bots" / "xo" / "app.py").read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_register_commissioning")
    added = []
    space = {"os": os, "TELEGRAM_CHAT_ID": 1, "_chat_is_allowed": lambda a, b: a == b, "InlineKeyboardMarkup": list,
             "InlineKeyboardButton": lambda *a, **k: a, "CommandHandler": lambda name, fn: name,
             "CallbackQueryHandler": lambda fn, pattern: pattern}
    exec(compile(ast.Module([node], []), "app.py", "exec"), space)  # noqa: S102  # nosec B102 - the repository's own function, parsed from this checkout
    monkeypatch.delenv(xo.FLAG, raising=False)
    if on:
        monkeypatch.setenv(xo.FLAG, "1")
    space["_register_commissioning"](SimpleNamespace(add_handler=added.append))
    assert added == (["proposals", r"^cm\|"] if on else [])
