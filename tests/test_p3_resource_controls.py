"""Priority 3 resource controls (flags PDB_P3_SPEND_CAPS, _APPROVAL_PROVENANCE, _STANDING_LIMITS, _CLOSE_BYPASSES, _FETCH_FLOORS):
refusals, with simulated expenditure only. Fake providers, temporary ledgers, invented fixtures."""
import asyncio
import json
import multiprocessing
import os
import urllib.error
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from core.llm import paid_policy, provider_chain
from intelligence import commissioning
from intelligence.commissioning import Refused, config, ledger, provenance, records, xo
from intelligence.ingestion import external_fetch_budget as budget
from intelligence.ingestion import firecrawl_accounting as accounting
from intelligence.ingestion import firecrawl_client
from tests.test_commissioning import (  # noqa: F401 - isolated registers, ledger and configuration
    approved,
    draft,
    home,
    outcome,
    take,
)
from tests.test_commissioning_router import (
    app as router_app,  # noqa: F401 - the router with stubbed providers
)
from tests.test_commissioning_router import post
from tests.test_p3_paid_authority import (  # noqa: F401
    app,
    configure,
    digest,
    refused,
    spend,
)

NEW_FLAGS = (config.CAPS_FLAG, config.STANDING_FLAG, provenance.FLAG, paid_policy.CLOSE_FLAG, accounting.FLOORS_FLAG)
CAPS = {"per_run_units": 6, "monthly_units": 12}
KEY = "invented-test-key-" + "0" * 32


@pytest.fixture(autouse=True)
def flags_off(monkeypatch):
    for name in (*NEW_FLAGS, paid_policy.FLAG, accounting.NO_FAILOVER_FLAG, accounting.ACCOUNTING_FLAG, provenance.KEY_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(accounting, "_exhausted", set())


def edit(home, change):  # noqa: F811
    path = home / "config.json"
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def with_caps(home, monkeypatch, **changes):  # noqa: F811
    edit(home, lambda d: [a.update({**CAPS, **changes}) for a in d["accounts"].values()])
    monkeypatch.setenv(config.CAPS_FLAG, "1")


def with_key(home, monkeypatch, mode=0o600, key=KEY):  # noqa: F811
    path = home / "approval.key"
    path.write_text(key)
    path.chmod(mode)
    monkeypatch.setenv(provenance.KEY_ENV, str(path))
    monkeypatch.setenv(provenance.FLAG, "1")
    return path


def through_xo(**over):
    pid = records.propose(draft(**over), by="agent")
    shown = records.terms_digest(records.of_type("proposal")[-1])
    return records.decide(pid, "approve", by=xo.BY, via={"channel": "xo-telegram", "chat": "abc", "update": 1}, shown=shown)


def standing_limits(home, monkeypatch, days=30):  # noqa: F811
    edit(home, lambda d: d.update(max_mandate_days=days))
    monkeypatch.setenv(config.STANDING_FLAG, "1")


# ── flags off ─────────────────────────────────────────────────────────────────

def test_with_the_new_flags_off_records_and_limits_are_as_before(home):  # noqa: F811
    mandate = approved()
    record = records.of_type("mandate")[-1]
    assert not {"proof", "via", "limits"} & set(record) and not paid_policy.required() and not accounting.no_failover()
    assert take(mandate, 8).units == 8                          # above per_call: unchanged without the flag
    assert xo.buttons("PRO-x") == [("Approve", "cm|approve|PRO-x"), ("Decline", "cm|decline|PRO-x"), ("Defer", "cm|defer|PRO-x")]
    assert xo.control_reply(["revoke", mandate, "no"], {}) is None


# ── (a) one call cannot overshoot ─────────────────────────────────────────────

def test_caps_refuse_before_booking_over_per_call_investigation_mandate_month_and_balance(home, monkeypatch):  # noqa: F811
    with_caps(home, monkeypatch, per_run_units=50)
    mandate = approved(kind="standing", ceilings={"tavily/primary": 10})
    with pytest.raises(Refused, match="per-call limit of 2"):
        take(mandate, 3)
    assert not ledger.load()["reservations"]
    edit(home, lambda d: d["accounts"]["tavily/primary"].update(per_investigation_units=3))
    take(mandate)
    with pytest.raises(Refused, match="investigation limit of 3"):
        take(mandate)
    edit(home, lambda d: d["accounts"]["tavily/primary"].update(per_investigation_units=50, monthly_units=3))
    with pytest.raises(Refused, match="monthly limit of 3"):
        take(mandate)
    edit(home, lambda d: d["accounts"]["tavily/primary"].update(monthly_units=50, balance=43))
    with pytest.raises(Refused, match="reserve floor"):
        take(mandate)
    edit(home, lambda d: d["accounts"]["tavily/primary"].update(balance=100))
    for _ in range(4):
        take(mandate)
    with pytest.raises(Refused, match="over ceiling"):
        take(mandate)


@pytest.mark.parametrize("field", ["per_run_units", "monthly_units"])
def test_caps_with_a_limit_unset_refuse(home, monkeypatch, field):  # noqa: F811
    with_caps(home, monkeypatch)
    mandate = approved()
    edit(home, lambda d: d["accounts"]["tavily/primary"].pop(field))
    with pytest.raises(Refused, match=field):
        take(mandate)


def test_caps_require_authority_for_every_paid_router_call(app, monkeypatch):  # noqa: F811
    monkeypatch.delenv(paid_policy.FLAG)
    monkeypatch.setenv(paid_policy.CAPS_FLAG, "1")
    refused(digest(app), "no mandate or operator allowance")
    assert not app.calls


def test_caps_count_every_input_byte_as_a_token(app, home, monkeypatch):  # noqa: F811
    configure(home, task_allowance_usd={"emergency-alert-digest": 1})
    prompt = "x" * 100_000                                       # fits 0.05 by the estimate, not by the worst case
    assert app._run_task("emergency-alert-digest", prompt, {})["success"]
    monkeypatch.setenv(paid_policy.CAPS_FLAG, "1")
    refused(app._run_task("emergency-alert-digest", prompt, {}), "per-call limit")
    assert len(app.calls) == 1


# ── (b) per-run money and credit cap ──────────────────────────────────────────

def test_per_run_cap_stops_the_run_and_the_next_run_stays_within_the_mandate(home, monkeypatch):  # noqa: F811
    with_caps(home, monkeypatch, per_run_units=4)
    mandate = approved(kind="standing", depth="standard", ceilings={"tavily/primary": 10, "gemini/paid": 2})
    for _ in range(2):
        commissioning.settle(take(mandate), 2)
    with pytest.raises(Refused, match="per-run limit of 4"):
        take(mandate)
    records.record_outcome(mandate, outcome(), by="agent")
    take(mandate)
    edit(home, lambda d: d["accounts"]["gemini/paid"].update(per_run_units=0.4, per_call=0.5))
    with pytest.raises(Refused, match="per-run limit of 0.4"):                   # money, same rule
        take(mandate, 0.5, "paid", "gemini")


def test_the_proposal_shown_states_the_per_run_limits(home, monkeypatch):  # noqa: F811
    with_caps(home, monkeypatch)
    records.propose(draft(), by="agent")
    assert "2 a call, 6 a run, 12 a month" in xo.proposal_text(records.of_type("proposal")[-1])


# ── (c) approval provenance ───────────────────────────────────────────────────

def test_command_line_approval_is_refused_and_earlier_approvals_confer_nothing(home, monkeypatch, capsys):  # noqa: F811
    from intelligence.commissioning.__main__ import main
    old = approved()
    with_key(home, monkeypatch)
    pid = records.propose(draft(question="A different invented question about ledgers"), by="agent")
    assert main(["decide", pid, "approve", "--by", "principal"]) == 1 and "approve through XO" in capsys.readouterr().err
    assert len(records.of_type("mandate")) == 1 and records.pending()[-1]["id"] == pid
    with pytest.raises(Refused, match="confers no authority"):
        take(old)


def test_signed_approval_confers_authority_and_any_change_removes_it(home, monkeypatch):  # noqa: F811
    with_key(home, monkeypatch)
    mandate = through_xo()
    assert take(mandate).units == 2
    held = records.of_type("mandate")[-1]
    store = records.ib.Store().assessments
    original = store.path.read_text()
    for change in ({"ceilings": {"tavily/primary": 50}}, {"expires_at": "2099-01-01T00:00:00+00:00"}, {"proof": "0" * 64},
                   {"proof": "é"}, {"approved_by": "someone"}):
        lines = [json.loads(x) for x in original.splitlines()]
        lines = [{**x, **change} if x.get("id") == mandate else x for x in lines]
        store.path.write_text("".join(json.dumps(x) + "\n" for x in lines))
        with pytest.raises(Refused, match="confers no authority"):
            take(mandate)
    store.path.write_text(original)
    store.append([{**held, "id": "MAN-copied"}])                  # a signed approval copied under another id
    with pytest.raises(Refused, match="confers no authority"):
        take("MAN-copied")


@pytest.mark.parametrize("how, why", [({"mode": 0o644}, "not private"), ({"key": "short"}, "too short")])
def test_unusable_key_refuses(home, monkeypatch, how, why):  # noqa: F811
    with_key(home, monkeypatch, **how)
    with pytest.raises(Refused, match=why):
        through_xo()
    assert not records.of_type("mandate") and not records.of_type("proposal_decision")


def test_no_key_refuses_and_changed_terms_are_not_approved(home, monkeypatch):  # noqa: F811
    monkeypatch.setenv(provenance.FLAG, "1")
    with pytest.raises(Refused, match="no approval key"):
        through_xo()
    with_key(home, monkeypatch)
    pid = records.propose(draft(question="A different invented question about ledgers"), by="agent")
    with pytest.raises(Refused, match="terms shown"):
        records.decide(pid, "approve", by=xo.BY, via={"channel": "xo-telegram"}, shown="0" * 12)
    assert not records.of_type("mandate")


def fake_update(data=None, chat=7):
    said = []

    async def reply(text, **k):
        said.append((text, k.get("reply_markup")))

    async def edit_text(text):
        said.append((text, None))

    async def answer():
        return None
    return SimpleNamespace(effective_chat=SimpleNamespace(id=chat), update_id=99, message=SimpleNamespace(reply_text=reply),
                           callback_query=SimpleNamespace(data=data, answer=answer, edit_message_text=edit_text)), said


def test_xo_button_signs_only_for_an_allowed_chat_and_the_terms_shown(home, monkeypatch):  # noqa: F811
    with_key(home, monkeypatch)
    monkeypatch.setenv(xo.FLAG, "1")
    records.propose(draft(), by="agent")
    update, said = fake_update()
    allowed = lambda chat: chat == 7
    asyncio.run(xo.cmd_proposals(update, SimpleNamespace(args=[]), allowed=allowed, keyboard=lambda row: row))
    button = said[0][1][0][1]
    assert len(button) <= 64 and button.count("|") == 3
    stranger, heard = fake_update(button, chat=8)
    asyncio.run(xo.handle_callback(stranger, None, allowed=allowed))
    assert not heard and not records.of_type("mandate")
    stale, heard = fake_update(button.rsplit("|", 1)[0])
    asyncio.run(xo.handle_callback(stale, None, allowed=allowed))
    assert "Not recorded" in heard[0][0] and not records.of_type("mandate")
    pressed, heard = fake_update(button)
    asyncio.run(xo.handle_callback(pressed, None, allowed=allowed))
    mandate = records.of_type("mandate")[-1]
    assert mandate["via"]["update"] == 99 and mandate["via"]["chat"] != "7" and take(mandate["id"]).units == 2


def test_unblocking_a_failed_mandate_needs_the_approval_channel(home, monkeypatch):  # noqa: F811
    with_key(home, monkeypatch)
    mandate = through_xo()
    commissioning.settle(take(mandate), None, "failed")
    with pytest.raises(Refused, match="through XO"):
        records.review_failure(mandate, reason="because", by="agent")
    with pytest.raises(Refused, match="no blind rerun"):
        take(mandate)
    assert "reviewed" in xo.control_reply(["review", mandate, "new", "source"], {"channel": "xo-telegram"})
    assert take(mandate).units == 2


# ── (d) standing authorities ──────────────────────────────────────────────────

def test_standing_authority_has_a_longest_life_expires_and_is_not_renewed(home, monkeypatch):  # noqa: F811
    monkeypatch.setenv(config.STANDING_FLAG, "1")
    with pytest.raises(Refused, match="max_mandate_days"):
        approved(kind="standing")
    standing_limits(home, monkeypatch, days=10)
    with pytest.raises(Refused, match="longer than the longest"):
        approved(kind="standing", duration_days=11, question="A different invented question about ledgers")
    mandate = approved(kind="standing", question="Why did the invented ledger service stop")
    with pytest.raises(Refused, match="expired"):
        commissioning.authorise(mandate, purpose="explanatory", provider="tavily", account="primary", units=1,
                                now=datetime.now(timezone.utc) + timedelta(days=8))
    assert len(records.of_type("mandate")) == 1                  # nothing renewed itself
    edit(home, lambda d: d.update(max_mandate_days=3))
    with pytest.raises(Refused, match="longer than the longest"):
        take(mandate)


def test_an_approval_without_recorded_limits_confers_nothing(home, monkeypatch):  # noqa: F811
    old = approved(kind="standing")
    standing_limits(home, monkeypatch)
    with pytest.raises(Refused, match="needs a new approval"):
        take(old)


def test_raising_the_configuration_does_not_widen_a_standing_authority(home, monkeypatch):  # noqa: F811
    standing_limits(home, monkeypatch)
    mandate = approved(kind="standing", depth="standard", ceilings={"tavily/primary": 40})
    edit(home, lambda d: (d["accounts"]["tavily/primary"].update(per_call=20, max_mandate_units=500),
                          d["depth_presets"]["standard"].update(searches=99)))
    with pytest.raises(Refused, match="per-call limit of 2"):
        take(mandate, 20)
    assert ledger.per_call(mandate, "tavily/primary") == 2
    for _ in range(3):
        commissioning.settle(take(mandate), 2)
    with pytest.raises(Refused, match="depth limit"):
        take(mandate)
    edit(home, lambda d: d["accounts"]["tavily/primary"].update(per_call=1))   # tightening applies at once
    assert ledger.per_call(mandate, "tavily/primary") == 1


def test_revocation_stops_spending_and_survives_loss_of_the_register_line(home, monkeypatch):  # noqa: F811
    standing_limits(home, monkeypatch)
    mandate = approved(kind="standing")
    take(mandate)
    assert "revoked" in xo.control_reply(["revoke", mandate, "no", "longer", "wanted"], {})
    with pytest.raises(Refused, match="mandate closed"):
        take(mandate)
    store = records.ib.Store().assessments
    store.path.write_text("".join(x + "\n" for x in store.path.read_text().splitlines() if "mandate_closed" not in x))
    with pytest.raises(Refused, match="halted: revoked"):
        take(mandate)


# ── (e) provider bypasses ─────────────────────────────────────────────────────

def test_closed_bypasses_refuse_search_on_every_router_route_even_with_an_allowance(app, home, monkeypatch):  # noqa: F811
    monkeypatch.delenv(paid_policy.FLAG)
    configure(home, task_allowance_usd={"emergency-alert-digest": 1, "adhd-decompose": 1})
    monkeypatch.setenv(paid_policy.CLOSE_FLAG, "1")
    for task in ("emergency-alert-digest", "adhd-decompose"):
        refused(app._run_task(task, "prompt", {"search": True}), "grounded search is closed")
    assert not app.calls


def test_closed_bypasses_keep_approved_cloud_models_local(app, home, monkeypatch):  # noqa: F811
    configure(home, approved_for_internal=["ollama-cloud"])
    monkeypatch.setenv(paid_policy.CLOSE_FLAG, "1")
    result = app._run_task("fallback-complex", "prompt", {})
    assert app.ollama == [app.MODEL_ESCALATION_SAFE_LOCAL] and result["route_tier"] == "local_safe_degraded"


def test_closed_bypasses_refuse_grounded_agent_search_and_replay(app, monkeypatch):  # noqa: F811
    monkeypatch.delenv(paid_policy.FLAG)
    monkeypatch.setenv(paid_policy.CLOSE_FLAG, "1")
    monkeypatch.setattr(app._agent_route, "search_provider", lambda: "gemini")
    app.state["stage"] = "search"
    code, body = post(app)
    assert code == 200 and body["searches"] == 0 and body["capped"] and not app.calls
    handler = app.RouterHandler.__new__(app.RouterHandler)
    got = {}
    handler._send_json = lambda code, body: got.update(code=code)
    monkeypatch.setenv("PDB_AGENT_REPLAY_ENABLED", "1")
    handler._handle_agent_replay()
    assert got["code"] == 403


def test_closed_bypasses_refuse_direct_cloud_calls_and_the_extra_search(monkeypatch):
    import importlib.util

    from scripts.self_improvement.sources import firecrawl_search
    monkeypatch.setenv(paid_policy.CLOSE_FLAG, "1")
    sent = []
    monkeypatch.setattr(provider_chain.personal_data_policy, "assert_authorised_workload", lambda w: None)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: sent.append(1))
    with pytest.raises(paid_policy.PaidRefused):
        provider_chain.call_gemini("s", "p", api_key="stub")
    spec = importlib.util.spec_from_file_location("runtime_llm_under_test", "platform-runtime/llm.py")
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://cloud.example.org")
    with pytest.raises(runtime.LLMUnavailableError, match="paid authority"):
        runtime.generate_with_ollama("p")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "stub")
    assert firecrawl_search.search(query="q", topic={"id": "t"}, max_per_search=3, timeout=1, retrieved_at="now") == []
    assert not sent


def test_the_bypass_list_names_what_is_not_closed():
    from intelligence.commissioning import paths
    assert all("closed by flag" in what or "NOT closed" in what or "floor by flag" in what for _, what in paths.UNGOVERNED)


# ── (e)(g) fetch floors ───────────────────────────────────────────────────────

@pytest.fixture
def floors(home, monkeypatch):  # noqa: F811
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    base = {"kind": "search", "portfolio": "core", "balance_as_of": stamp, "balance_max_age_hours": 24, "max_mandate_units": 0,
            "per_call": 1}
    edit(home, lambda d: d["accounts"].update({"firecrawl/primary": {**base, "balance": 103, "reserve_floor": 100},
                                               "firecrawl/secondary": {**base, "balance": 500, "reserve_floor": 0},
                                               "brightdata/primary": {**base, "balance": 11, "reserve_floor": 10}}))
    counted, sent = [], []
    monkeypatch.setattr(budget, "_counted_increment", lambda provider, **k: counted.append(provider) or len(counted))
    monkeypatch.setattr(firecrawl_client.urllib.request, "urlopen", lambda *a, **k: sent.append(1))
    monkeypatch.setattr(firecrawl_client, "FIRECRAWL_API_KEY", "key-a")
    monkeypatch.setattr(firecrawl_client, "FIRECRAWL_API_KEY_2", "key-b")
    monkeypatch.setenv(accounting.LEDGER_ENV, str(home / "firecrawl.jsonl"))
    monkeypatch.setenv(accounting.FLOORS_FLAG, "1")
    return SimpleNamespace(home=home, counted=counted, sent=sent)


def test_the_reserve_floor_gives_one_refusal_with_no_request_and_no_other_account(floors):
    for _ in range(3):
        budget.check_and_increment("firecrawl")
    with pytest.raises(budget.FetchBudgetExceeded, match="reserve floor"):
        firecrawl_client.scrape("https://example.org")
    assert floors.counted == ["firecrawl"] * 3 and not floors.sent
    budget.check_and_increment("brightdata")
    with pytest.raises(budget.FetchBudgetExceeded):
        budget.check_and_increment("brightdata")


def test_floors_refuse_over_per_call_stale_unset_and_missing_ledger(floors):
    with pytest.raises(budget.FetchBudgetExceeded, match="per-call"):
        budget.check_and_increment("firecrawl", units=2)
    edit(floors.home, lambda d: d["accounts"]["firecrawl/primary"].update(balance_as_of="2020-01-01T00:00:00+00:00"))
    with pytest.raises(budget.FetchBudgetExceeded, match="out of date"):
        budget.check_and_increment("firecrawl")
    edit(floors.home, lambda d: d["accounts"].pop("firecrawl/primary"))
    with pytest.raises(budget.FetchBudgetExceeded, match="not configured"):
        budget.check_and_increment("firecrawl")
    (floors.home / "com" / "ledger.json").unlink()
    with pytest.raises(budget.FetchBudgetExceeded, match="ledger is missing"):
        budget.check_and_increment("firecrawl_2")
    assert not floors.counted


def test_a_counter_refusal_releases_and_a_crash_before_booking_keeps_the_reservation(floors, monkeypatch):
    def full(provider, **k):
        raise budget.FetchBudgetExceeded("full")
    monkeypatch.setattr(budget, "_counted_increment", full)
    with pytest.raises(budget.FetchBudgetExceeded):
        budget.check_and_increment("firecrawl")
    assert [r["state"] for r in ledger.load()["reservations"].values()] == ["released"]
    ledger.draw("firecrawl", "primary")                           # as a process that died before settling
    assert len(ledger.held()) == 1
    ledger.draw("firecrawl", "primary")
    ledger.draw("firecrawl", "primary")
    with pytest.raises(Refused, match="reserve floor"):
        ledger.draw("firecrawl", "primary")


def _race(queue):
    try:
        ledger.draw("firecrawl", "primary")
        queue.put(1)
    except Refused:
        queue.put(0)


def test_concurrent_draws_cannot_exceed_the_balance_above_the_floor(floors):
    context = multiprocessing.get_context("fork")
    queue = context.Queue()
    workers = [context.Process(target=_race, args=(queue,)) for _ in range(8)]
    for w in workers:
        w.start()
    got = sum(queue.get(timeout=30) for _ in workers)
    for w in workers:
        w.join(timeout=30)
    assert got == 3


# ── (f) crash, unknown outcome, concurrency on the Gemini spend ledger ────────

def booked(app):  # noqa: F811
    return json.loads(app._SPEND_FILE.read_text())


@pytest.fixture
def capped(app, home, monkeypatch):  # noqa: F811
    monkeypatch.setenv(paid_policy.CAPS_FLAG, "1")
    configure(home, task_allowance_usd={"emergency-alert-digest": 0.12})
    return app


def test_the_worst_case_is_written_before_sending_and_replaced_by_the_actual(capped, monkeypatch):
    seen = []
    generate = capped._gemini_generate
    monkeypatch.setattr(capped, "_gemini_generate", lambda *a, **k: seen.append(booked(capped).get("held")) or generate(*a, **k))
    assert digest(capped)["success"]
    assert [h["usd"] for h in seen[0].values()] == [0.05]
    assert not booked(capped)["held"] and 0 < booked(capped)["paid_usd"] < 0.05


def test_a_process_death_keeps_the_hold_and_it_counts(capped, monkeypatch):
    class Died(BaseException):
        pass

    def die(*a, **k):
        raise Died
    monkeypatch.setattr(capped, "_gemini_generate", die)
    for _ in range(2):
        with pytest.raises(Died):
            digest(capped)
    monkeypatch.setattr(capped, "_PAID_IN_FLIGHT", {})            # as after a restart
    assert len(booked(capped)["held"]) == 2
    refused(digest(capped), "allowance")


def test_unknown_outcome_books_the_worst_case_and_a_refused_request_releases_it(capped):
    capped.state["error"] = urllib.error.HTTPError("u", 400, "bad", {}, None)
    assert not digest(capped)["success"] and not booked(capped)["held"] and booked(capped)["paid_usd"] == 0
    capped.state["error"] = TimeoutError("no answer")
    assert not digest(capped)["success"] and not booked(capped)["held"] and booked(capped)["paid_usd"] == 0.05


@pytest.mark.parametrize("damage", [None, "not json"])
def test_a_missing_or_unreadable_spend_ledger_refuses(capped, damage):
    capped._SPEND_FILE.unlink() if damage is None else capped._SPEND_FILE.write_text(damage)
    assert "cannot be read" in digest(capped)["error"] and not capped.calls


def test_a_hold_that_cannot_be_written_refuses(capped, monkeypatch):
    def full(data):
        raise OSError("disk full")
    monkeypatch.setattr(capped, "_spend_write", full)
    refused(digest(capped), "cannot be reserved")
    assert not capped.calls


def test_concurrent_calls_cannot_exceed_the_monthly_ceiling_less_the_reserve(app, home, monkeypatch):  # noqa: F811
    import threading
    monkeypatch.setenv(paid_policy.CAPS_FLAG, "1")
    configure(home, task_allowance_usd={"emergency-alert-digest": 5})
    spend(app, 4.88)                                              # 15 - 10 reserve leaves room for two calls of 0.05
    gate, generate = threading.Event(), app._gemini_generate
    monkeypatch.setattr(app, "_gemini_generate", lambda *a, **k: gate.wait(10) and generate(*a, **k))
    results = []
    workers = [threading.Thread(target=lambda: results.append(digest(app))) for _ in range(6)]
    for w in workers:
        w.start()
    for _ in range(200):
        if len(results) >= 4:
            break
        threading.Event().wait(0.05)
    gate.set()
    for w in workers:
        w.join(timeout=15)
    assert sum(r["success"] for r in results) == 2 and len(app.calls) == 2


def test_held_reservations_are_listed_and_settled_in_full(home, capsys):  # noqa: F811
    from intelligence.commissioning.__main__ import main
    reservation = take(approved())
    assert main(["held"]) == 0 and reservation.id in capsys.readouterr().out
    assert main(["settle-unknown", reservation.id]) == 0 and not ledger.held()
    assert ledger.load()["reservations"][reservation.id]["actual"] == 2


# ── (g) one refusal, nothing else ─────────────────────────────────────────────

def test_a_free_limit_under_caps_defers_without_a_paid_call(capped, monkeypatch):
    monkeypatch.setenv("EMERGENCY_ALERTS_GEMINI_FREE_API_KEY", "stub")
    capped.state["error"] = urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
    refused(digest(capped), "free-tier limit")
    refused(digest(capped), "free-tier limit")
    assert [key for key, _ in capped.calls] == ["EMERGENCY_ALERTS_GEMINI_FREE_API_KEY"]


def test_no_second_model_after_a_failed_stronger_one(app, home, monkeypatch):  # noqa: F811
    configure(home, task_allowance_usd={"pdb-agent": 1})
    monkeypatch.setattr(app._agent_route, "PROFILE_STAGES", {"mixed": {"assess"}})
    app.state["error"] = urllib.error.HTTPError("u", 400, "bad", {}, None)
    monkeypatch.setenv(paid_policy.CAPS_FLAG, "1")
    assert post(app)[0] == 500 and len(app.calls) == 1


def test_one_refusal_when_authority_is_absent(home, monkeypatch):  # noqa: F811
    with_caps(home, monkeypatch)
    with pytest.raises(Refused, match="no mandate"):
        take("MAN-nothing")
    assert not ledger.load()["reservations"] and not os.path.exists(home / "spend.json")


def test_a_mandated_router_call_is_bounded_before_sending_and_refused_once_at_the_run_cap(app, home, monkeypatch):  # noqa: F811
    with_caps(home, monkeypatch)
    edit(home, lambda d: d["accounts"]["gemini/paid"].update(per_run_units=0.05))
    monkeypatch.setenv("PDB_P3_ROUTER_REQUIRE_MANDATE", "1")
    mandate = approved()
    auth = {"mandate_id": mandate, "purpose": "explanatory"}
    assert post(app, **auth)[0] == 200
    assert app.calls[0][1] and app.calls[0][1] * 3.75 / 1e6 < 0.05          # output capped before the request
    used = ledger.used(ledger.load(), mandate, "gemini/paid")
    assert 0 < used < 0.05 and not booked(app)["held"]
    code, body = post(app, **auth)                                         # 0.05 more would pass the run cap
    assert code == 403 and "per-run limit" in body["error"] and len(app.calls) == 1
