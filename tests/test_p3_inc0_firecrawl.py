"""PDB_P3_FIRECRAWL_NO_FAILOVER and PDB_P3_FIRECRAWL_ACCOUNTING: no account switching, one refusal on exhaustion, calls versus
credits, per-account reset days and the unexplained difference. Simulated consumption only; no network, temporary ledger.
"""
import io
import json
import urllib.error
import urllib.request
from datetime import date

import pytest

from intelligence.ingestion import external_fetch_budget as budget
from intelligence.ingestion import firecrawl_accounting as accounting
from intelligence.ingestion import firecrawl_client as client
from tools import external_fetch_usage_check as tool


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Fake counter and fake provider: ``counted`` accounts incremented, ``sent`` keys that reached the provider."""
    state = {"counted": [], "sent": [], "answers": []}

    def increment(provider, **kwargs):
        state["counted"].append(provider)
        return len(state["counted"])

    def urlopen(request, timeout=None):
        state["sent"].append(request.get_header("Authorization"))
        answer = state["answers"].pop(0)
        if isinstance(answer, int):
            raise urllib.error.HTTPError("u", answer, "x", {}, io.BytesIO(b"{}"))
        return io.BytesIO(json.dumps(answer).encode())

    monkeypatch.setattr(budget, "check_and_increment", increment)
    monkeypatch.setattr(client.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(client, "FIRECRAWL_API_KEY", "key-a")
    monkeypatch.setattr(client, "FIRECRAWL_API_KEY_2", "key-b")
    monkeypatch.setattr(client, "_wait_for_spacing", lambda provider: None)
    monkeypatch.setattr(client.time, "sleep", lambda seconds: None)
    monkeypatch.setenv(accounting.LEDGER_ENV, str(tmp_path / "ledger.jsonl"))
    for name in (accounting.ACCOUNTING_FLAG, accounting.NO_FAILOVER_FLAG):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(accounting, "_exhausted", set())
    state["ledger"] = tmp_path / "ledger.jsonl"
    return state


def ok(credits=None):
    return {"success": True, "data": {"markdown": "text", "metadata": {} if credits is None else {"creditsUsed": credits}}}


def ceiling_reached(world, monkeypatch):
    def refuse(provider, **kwargs):
        world["counted"].append(provider)
        raise budget.FetchBudgetExceeded(f"{provider} has reached its safe ceiling")

    monkeypatch.setattr(budget, "check_and_increment", refuse)


def test_flags_off_writes_nothing_and_keeps_failover_and_cycle(world, monkeypatch):
    world["answers"] = [ok()]
    client.scrape("https://example.org")
    assert not world["ledger"].exists()
    assert budget.effective_budget("firecrawl") is budget.PROVIDERS["firecrawl"]

    def primary_full(provider, **kwargs):
        if provider == "firecrawl":
            raise budget.FetchBudgetExceeded("full")
        return 1

    monkeypatch.setattr(budget, "check_and_increment", primary_full)
    assert client._acquire_account() == ("key-b", "firecrawl_2")


def test_flag_on_ceiling_gives_one_refusal_no_switch_and_no_request(world, monkeypatch):
    monkeypatch.setenv(accounting.NO_FAILOVER_FLAG, "1")
    ceiling_reached(world, monkeypatch)
    with pytest.raises(budget.FetchBudgetExceeded):
        client.scrape("https://example.org")
    assert (world["counted"], world["sent"]) == (["firecrawl"], [])


def test_provider_payment_required_stops_the_account_without_retry_or_further_spend(world, monkeypatch):
    monkeypatch.setenv(accounting.NO_FAILOVER_FLAG, "1")
    world["answers"] = [402]
    with pytest.raises(budget.FetchBudgetExceeded):
        client.scrape("https://example.org")
    assert (world["counted"], world["sent"]) == (["firecrawl"], ["Bearer key-a"])
    monkeypatch.setattr(accounting, "_exhausted", set())               # as after a restart: the record still holds
    with pytest.raises(budget.FetchBudgetExceeded):
        client.scrape("https://example.org/2")
    assert (world["counted"], world["sent"]) == (["firecrawl"], ["Bearer key-a"])


def test_each_account_is_used_only_when_named(world, monkeypatch):
    monkeypatch.setenv(accounting.NO_FAILOVER_FLAG, "1")
    world["answers"] = [ok()]
    client.scrape("https://example.org", account="firecrawl_2")
    assert (world["counted"], world["sent"]) == (["firecrawl_2"], ["Bearer key-b"])
    monkeypatch.setattr(client, "FIRECRAWL_API_KEY", "")
    with pytest.raises(client.FirecrawlNotConfigured):
        client.scrape("https://example.org")
    assert len(world["sent"]) == 1


def test_per_account_allowance_and_reset_day(monkeypatch):
    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")
    primary, secondary = budget.effective_budget("firecrawl"), budget.effective_budget("firecrawl_2")
    assert (primary.cap, primary.anchor_day, primary.ceiling) == (5000, 19, 1700)
    assert (secondary.cap, secondary.anchor_day, secondary.ceiling) == (1000, 6, 850)
    assert budget._cycle_bounds(date(2026, 12, 18), primary.anchor_day) == (date(2026, 11, 19), date(2026, 12, 19))
    assert budget._cycle_bounds(date(2026, 12, 6), secondary.anchor_day)[0] == date(2026, 12, 6)
    assert budget.effective_budget("brightdata") is budget.PROVIDERS["brightdata"]
    monkeypatch.setenv("PDB_P3_FIRECRAWL_SECONDARY_RESET_DAY", "11")
    monkeypatch.setenv("PDB_P3_FIRECRAWL_SECONDARY_CEILING", "9999")
    assert (budget.effective_budget("firecrawl_2").anchor_day, budget.effective_budget("firecrawl_2").ceiling) == (11, 1000)
    monkeypatch.setenv("PDB_P3_FIRECRAWL_SECONDARY_RESET_DAY", "soon")
    with pytest.raises(budget.FetchBudgetCheckFailed):
        budget.effective_budget("firecrawl_2")


def test_calls_and_credits_are_separate_and_outside_use_is_unexplained(world, monkeypatch, capsys):
    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")
    world["answers"] = [ok(5), 429, ok()]
    client.scrape("https://example.org/a")
    client.scrape("https://example.org/b")                              # one call, two requests, one estimated credit
    records = [json.loads(line) for line in world["ledger"].read_text().splitlines()]
    assert [(r["requests"], r["credits"], r["basis"]) for r in records] == [(1, 5, "reported"), (2, 1, "estimated")]
    result = accounting.reconcile("firecrawl", remaining=4000, ledger_calls=2)
    assert (result["provider_used"], result["recorded_calls"], result["recorded_credits"], result["estimated_credits"],
            result["unexplained_difference"]) == (1000, 2, 6, 1, 994)
    monkeypatch.setattr(budget, "current_usage", lambda provider: {"call_count": 2})
    assert tool.reconcile(["firecrawl=4000"]) == 0
    assert "Unexplained difference: 994 credits" in capsys.readouterr().out


def test_unreadable_counter_is_said_not_zero(world, monkeypatch, capsys):
    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")

    def down(provider):
        raise budget.FetchBudgetCheckFailed("down")

    monkeypatch.setattr(budget, "current_usage", down)
    assert tool.reconcile(["firecrawl_2=1000"]) == 1
    assert "unreadable calls on the budget counter" in capsys.readouterr().out


def test_search_records_credits_and_stops_on_an_exhausted_account(world, monkeypatch):
    from scripts.self_improvement.sources import firecrawl_search

    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")
    monkeypatch.setenv(accounting.NO_FAILOVER_FLAG, "1")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "key-a")
    monkeypatch.setattr(firecrawl_search, "_budget_gate", lambda: budget)
    arguments = {"query": "q", "topic": {}, "max_per_search": 5, "timeout": 1, "retrieved_at": "2026-12-04T00:00:00Z"}
    world["answers"] = [{"data": []}, 402]
    assert firecrawl_search.search(**arguments) == [] and firecrawl_search.search(**arguments) == []
    assert firecrawl_search.search(**arguments) == []                     # exhausted: not counted, not sent
    assert (len(world["counted"]), len(world["sent"])) == (2, 2)
    calls = [json.loads(line) for line in world["ledger"].read_text().splitlines()]
    assert [(r["op"], r["credits"]) for r in calls if r["kind"] == "call"] == [("search", 2), ("search", 0)]
