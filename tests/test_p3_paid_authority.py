"""Paid authority, free-provider eligibility and stage routing: stubbed providers only, nothing leaves the process."""
import importlib.util
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.llm import paid_policy, provider_chain
from core.security import personal_data_policy
from intelligence.commissioning import ledger, records
from tests.test_commissioning import (  # noqa: F401 - isolated registers, ledger and configuration
    approved,
    draft,
    home,
)
from tests.test_commissioning_router import (
    app as router_app,  # noqa: F401 - the router with stubbed providers
)
from tests.test_commissioning_router import post

DIGEST_FREE = "EMERGENCY_ALERTS_GEMINI_FREE_API_KEY"
DIGEST_PAID = "EMERGENCY_ALERTS_GEMINI_API_KEY"
LIMIT_429 = urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)


def configure(home, reserve=10.0, per_call=0.05, **paid):  # noqa: F811
    path = home / "config.json"
    data = json.loads(path.read_text())
    data["accounts"]["gemini/paid"].update(balance=15, reserve_floor=reserve, per_call=per_call)
    data["paid_authority"] = paid
    path.write_text(json.dumps(data))


def spend(app, paid_usd, by=None):
    app._SPEND_FILE.write_text(json.dumps({"month": app._spend_month(), "paid_usd": paid_usd, "free_usd": 0.0, "calls": 0, "by": by or {}}))


@pytest.fixture
def app(router_app, home, monkeypatch):  # noqa: F811
    module = router_app
    monkeypatch.setenv(paid_policy.FLAG, "1")
    monkeypatch.delenv("GEMINI_MONTHLY_CEILING_USD", raising=False)
    monkeypatch.delenv(DIGEST_FREE, raising=False)
    monkeypatch.setattr(module, "_FREE_BLOCK", {})
    monkeypatch.setattr(module, "_PAID_IN_FLIGHT", {})
    monkeypatch.setattr(module, "_LEDGER_BLOCKED", [""])
    monkeypatch.setattr(module, "secure_outbound_prompt", lambda p: (p, None))
    for key in ("GEMINI_API_KEY", "GEMINI_BILLING_API_KEY", DIGEST_PAID, module._agent_route.KEY_ENV):
        monkeypatch.setenv(key, "stub")
    calls, ollama = [], []
    state = module.state

    def generate(model, prompt, timeout, key_env, thinking=None, **kw):
        calls.append((key_env, kw.get("max_output_tokens")))
        if state["error"]:
            raise state["error"]
        return {"candidates": [{"content": {"parts": [{"text": "{}"}]}}], "modelVersion": "gemini-flash",
                "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100}}

    def local(model, prompt, *a, **k):
        ollama.append(model)
        return {"response": "local reply"}
    monkeypatch.setattr(module, "_gemini_generate", generate)
    monkeypatch.setattr(module, "_ollama_generate", local)
    monkeypatch.setattr(module, "_available_model_names", lambda: {module.MODEL_CLOUD, module.MODEL_CODE})
    module.calls, module.ollama = calls, ollama
    configure(home)
    spend(module, 0.0)
    return module


def digest(app):
    return app._run_task("emergency-alert-digest", "public alert list", {})


def refused(result, text):
    assert result["success"] is False and result["deferred"] is True and result["outcome"] == "not_sent"
    assert result["error"].startswith("paid authority:") and text in result["error"], result["error"]


# ── default: no authority ─────────────────────────────────────────────────────

def test_every_paid_task_is_refused_by_default_even_with_a_forged_body(app):
    tasks = [name for name, p in app.TASK_POLICY.items() if p.get("provider") == "gemini"]
    for task in tasks:
        refused(app._run_task(task, "prompt", {"mandated": True, "mandate_units": 5, "free_ok": True, "search": False}),
                "no mandate or operator allowance")
    assert len(tasks) > 10 and not app.calls


def test_a_429_on_the_free_key_defers_and_never_pays_even_with_an_allowance(app, home, monkeypatch):  # noqa: F811
    configure(home, task_allowance_usd={"emergency-alert-digest": 1.0})
    monkeypatch.setenv(DIGEST_FREE, "stub")
    app.state["error"] = LIMIT_429
    refused(digest(app), "free-tier limit")
    app.state["error"] = None
    refused(digest(app), "free-tier limit")                      # the hour's block: nothing is sent at all
    assert [key for key, _ in app.calls] == [DIGEST_FREE]
    app._FREE_BLOCK.clear()
    assert digest(app)["success"] and app.calls[-1] == (DIGEST_FREE, None)


def test_a_missing_free_key_is_not_a_reason_to_pay(app):
    refused(digest(app), "no mandate or operator allowance")
    assert not app.calls


# ── operator allowance, ceiling, reserve, per call ────────────────────────────

def test_an_operator_allowance_is_bounded_per_call_and_per_month(app, home):  # noqa: F811
    configure(home, task_allowance_usd={"emergency-alert-digest": 0.05})
    assert digest(app)["success"]
    key, cap = app.calls[0]
    assert key == DIGEST_PAID and 512 <= cap <= 0.05 / 3.75 * 1e6
    refused(digest(app), "allowance for emergency-alert-digest is used up")
    refused(app._run_task("intelligence-brief", "prompt", {}), "no mandate or operator allowance")     # one task's allowance is its own
    assert len(app.calls) == 1


@pytest.mark.parametrize("paid_usd,text", [(4.96, "protected reserve"), (15.0, "monthly ceiling reached")])
def test_the_monthly_ceiling_and_the_protected_reserve_hold_against_an_allowance(app, home, paid_usd, text):  # noqa: F811
    configure(home, task_allowance_usd={"emergency-alert-digest": 100})
    spend(app, paid_usd)
    refused(digest(app), text)
    assert not app.calls


def test_a_call_that_cannot_fit_the_per_call_limit_is_not_sent(app, home):  # noqa: F811
    configure(home, task_allowance_usd={"emergency-alert-digest": 1})
    refused(app._run_task("emergency-alert-digest", "x" * 200_000, {}), "per-call limit")
    assert not app.calls


def test_unset_limits_or_an_unreadable_ledger_refuse(app, home, monkeypatch):  # noqa: F811
    configure(home, per_call=None, task_allowance_usd={"emergency-alert-digest": 1})
    refused(digest(app), "per_call")
    configure(home, task_allowance_usd={"emergency-alert-digest": 1})
    app._SPEND_FILE.unlink()
    refused(digest(app), "ledger cannot be read")
    monkeypatch.delenv("PDB_P3_COMMISSIONING_CONFIG")
    refused(digest(app), "no commissioning configuration")
    assert not app.calls


def test_a_failed_call_counts_against_the_allowance(app, home):  # noqa: F811
    configure(home, task_allowance_usd={"emergency-alert-digest": 0.05})
    app.state["error"] = OSError("connection reset")
    assert digest(app)["success"] is False
    app.state["error"] = None
    refused(digest(app), "used up")
    assert len(app.calls) == 1


def test_search_grounding_and_replay_are_paid_paths_too(app, home, monkeypatch):  # noqa: F811
    configure(home, task_allowance_usd={"pdb-agent": 1})
    refused(app._run_task("pdb-agent", "q", {"search": True, "prepared": {"stage": "search"}}), "grounded search")
    (home / "agent" / "prompts").mkdir(parents=True)
    sha = "a" * 64
    (home / "agent" / "prompts" / f"{sha}.txt").write_text("kept prompt")
    monkeypatch.setenv("PDB_AGENT_REPLAY_ENABLED", "1")
    handler = app.RouterHandler.__new__(app.RouterHandler)
    got = {}
    handler.client_address, handler.connection = ("127.0.0.1", 1), SimpleNamespace(getsockname=lambda: ("127.0.0.1", 2))
    handler._read_body = lambda: {"sha": sha, "thinking_level": "low"}
    handler._send_json = lambda code, body: got.update(code=code, body=body)
    handler._handle_agent_replay()
    assert got["code"] == 500 and "pdb-agent-replay" in got["body"]["error"] and not app.calls


def test_the_agent_does_not_retry_a_refusal():
    from intelligence import agent
    assert agent.payment_stopped(RuntimeError(f"assess: HTTP 500 {paid_policy.PaidRefused('refused, no allowance')}"))


# ── mandates ──────────────────────────────────────────────────────────────────

def test_a_mandate_that_grants_a_paid_ceiling_is_authority_and_one_that_does_not_is_not(app, monkeypatch):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    without = approved(ceilings={"tavily/primary": 10}, question="Invented question about queue depth")
    code, body = post(app, mandate_id=without, purpose="explanatory")
    assert code == 403 and "out of scope" in body["error"] and not app.calls
    with_paid = approved(ceilings={"gemini/paid": 0.5})
    code, _ = post(app, mandate_id=with_paid, purpose="explanatory")
    assert code == 200 and len(app.calls) == 1 and app.calls[0][1] > 512
    assert 0 < ledger.used(ledger.load(), with_paid, "gemini/paid") < 0.05


def test_a_mandated_call_still_stops_at_the_reserve_and_releases_its_reservation(app, monkeypatch):
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    mandate = approved(ceilings={"gemini/paid": 0.5})
    spend(app, 4.99)
    code, body = post(app, mandate_id=mandate, purpose="explanatory")
    assert code == 500 and body["deferred"] and "protected reserve" in body["error"] and not app.calls
    assert ledger.used(ledger.load(), mandate, "gemini/paid") == 0 and not ledger.load()["halted"]


def test_one_investigation_cannot_exceed_its_limit(app, home):  # noqa: F811
    path = home / "config.json"
    data = json.loads(path.read_text())
    data["accounts"]["gemini/paid"]["per_investigation_units"] = 0.15
    path.write_text(json.dumps(data))
    with pytest.raises(records.Refused, match="one investigation"):
        records.propose(draft(ceilings={"gemini/paid": 0.5}), by="agent")
    mandate = approved(kind="standing", ceilings={"gemini/paid": 0.5}, question="Invented standing watch on ledgers")
    take = lambda: ledger.authorise(mandate, purpose="explanatory", provider="gemini", account="paid", units=0.1)
    ledger.settle(take().id, 0.1)
    with pytest.raises(records.Refused, match="investigation limit"):
        take()


# ── eligibility and routing ───────────────────────────────────────────────────

def test_a_free_key_does_not_make_internal_data_eligible(app, home, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FREE", "stub")
    policy = {"api_key_env": "GEMINI_API_KEY", "free_ok": True, "free_api_key_env": "FREE", "task": "intelligence-brief"}
    with pytest.raises(paid_policy.PaidRefused, match="no mandate"):
        app._gemini_call_tiered("gemini-flash", "internal record", 5, policy)
    assert not app.calls
    configure(home, approved_for_internal=["gemini-free"])                   # none is approved today: only an explicit entry opens it
    assert app._gemini_call_tiered("gemini-flash", "internal record", 5, policy)[1] == "free"


@pytest.mark.parametrize("task", ["escalate", "fallback-complex"])
def test_internal_data_stays_local_instead_of_going_to_a_cloud_model(app, task):
    result = app._run_task(task, "internal note", {})
    assert result["success"] and result["model"] == app.MODEL_ESCALATION_SAFE_LOCAL and result["route_tier"] == "local_safe_degraded"
    assert app.ollama == [app.MODEL_ESCALATION_SAFE_LOCAL] and not app.calls


def test_search_questions_are_not_sent_without_a_mandate(app):
    app.state["stage"] = "search"
    code, body = post(app)
    assert code == 200 and "no mandate approves" in body["capped"] and body["searches"] == 0 and not app.sent and not app.calls


@pytest.mark.parametrize("route,ok,text", [({"route": "local"}, True, ""), ({"route": "deterministic"}, False, "no model"),
                                           ({"route": "free"}, False, "no eligible free route"),
                                           ({"route": "local", "max_chars": 2}, False, "cannot run"),
                                           ({"route": "local", "model": "invented:cloud"}, False, "cannot run"),
                                           ({"route": "elsewhere"}, False, "no usable route"),
                                           ({"route": "paid"}, False, "no mandate or operator allowance")])
def test_a_research_stage_runs_where_its_configuration_says(app, home, route, ok, text):  # noqa: F811
    configure(home, stage_routes={"assess": route})
    code, body = post(app)
    assert (code == 200) is ok and not app.calls
    assert app.ollama == (["qwen3:8b"] if ok else [])   # paid_policy.LOCAL_MODEL (8 Dec 2026)
    if not ok:
        assert body["deferred"] and text in body["error"]


# ── paths outside the router ──────────────────────────────────────────────────

def test_direct_provider_paths_are_closed_even_if_the_workload_were_authorised(monkeypatch):
    monkeypatch.setenv(paid_policy.FLAG, "1")
    monkeypatch.setattr(personal_data_policy, "AUTHORISED_HOSTED_WORKLOADS", frozenset({provider_chain.SHARED_WORKLOAD}))
    monkeypatch.setattr(provider_chain.urllib.request, "urlopen", lambda *a, **k: pytest.fail("sent"))
    for call in (provider_chain.call_gemini, provider_chain.call_mistral):
        with pytest.raises(paid_policy.PaidRefused):
            call("system", "prompt", api_key="stub")
    spec = importlib.util.spec_from_file_location("runtime_llm_under_test", Path(__file__).resolve().parents[1] / "platform-runtime" / "llm.py")
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    monkeypatch.setenv("GEMINI_API_KEY", "stub")
    monkeypatch.setattr(runtime.urllib.request, "urlopen", lambda *a, **k: pytest.fail("sent"))
    with pytest.raises(runtime.LLMUnavailableError, match="paid authority"):
        runtime.generate_with_gemini("prompt")


def test_flag_off_nothing_changes(app, monkeypatch):
    monkeypatch.delenv(paid_policy.FLAG)
    app._SPEND_FILE.unlink()
    assert digest(app)["success"] and app.calls == [(DIGEST_PAID, None)]
    monkeypatch.setattr(app, "check_output_rail", lambda *a: None)
    assert app._run_task("escalate", "note", {})["model"] == app.MODEL_CLOUD and app.ollama == [app.MODEL_CLOUD]
