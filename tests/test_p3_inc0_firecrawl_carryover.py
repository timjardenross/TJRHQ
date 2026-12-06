"""PDB_P3_FIRECRAWL_ACCOUNTING: moving the reset day never creates a fresh allowance before the provider's own reset.
A fake counter and ledger in tmp_path; no network, no database.
"""
import json
from datetime import UTC, date, datetime

import pytest

from intelligence.ingestion import external_fetch_budget as budget
from intelligence.ingestion import firecrawl_accounting as accounting
from tools.intelligence import verify_operational as vo


class Counter:
    """external_fetch_usage rows with the database function's check-and-increment."""

    def __init__(self):
        self.rows, self.now = {}, date(2026, 12, 4)

    def put(self, provider, start, end, calls, updated=None):
        self.rows[provider, start] = {"billing_cycle_start": start, "billing_cycle_end": end, "call_count": calls,
                                      "updated_at": f"{updated or start}T01:00:00+00:00"}

    def get(self, provider, query, timeout):
        rows = [dict(r) for (p, s), r in self.rows.items()
                if p == provider and ("billing_cycle_start=eq." not in query or f"eq.{s}&" in query)]
        return sorted(rows, key=lambda r: r["billing_cycle_start"], reverse=True)

    def increment(self, provider, start, end, ceiling, timeout):
        if (provider, start.isoformat()) not in self.rows:
            self.put(provider, start.isoformat(), end.isoformat(), 0)
        row = self.rows[provider, start.isoformat()]
        if row["call_count"] >= ceiling:
            return False, row["call_count"]
        row["call_count"] += 1
        return True, row["call_count"]


@pytest.fixture
def counter(monkeypatch, tmp_path):
    c = Counter()
    c.ledger = tmp_path / "ledger.jsonl"
    c.put("firecrawl", "2026-10-09", "2026-11-09", 500)
    c.put("firecrawl", "2026-11-09", "2026-12-09", 877)
    c.put("firecrawl_2", "2026-10-09", "2026-11-09", 100)
    c.put("firecrawl_2", "2026-11-09", "2026-12-09", 40)
    monkeypatch.setattr(budget, "_get_rows", c.get)
    monkeypatch.setattr(budget, "_rpc_try_increment", c.increment)
    monkeypatch.setenv(accounting.LEDGER_ENV, str(c.ledger))
    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")
    monkeypatch.delenv(accounting.NO_FAILOVER_FLAG, raising=False)
    for label in ("PRIMARY", "SECONDARY"):
        for name in ("ALLOWANCE", "RESET_DAY", "CEILING"):
            monkeypatch.delenv(f"PDB_P3_FIRECRAWL_{label}_{name}", raising=False)
    monkeypatch.setattr(accounting, "_exhausted", set())
    return c


def spend(provider, day):
    return budget.check_and_increment(provider, today=day)


def used(provider, day):
    return budget.current_usage(provider, today=day)["call_count"]


def test_activation_carries_everything_and_frees_nothing_before_the_reset(counter):
    day = date(2026, 12, 5)
    assert (used("firecrawl", day), used("firecrawl_2", day)) == (877, 140)
    assert spend("firecrawl", day) == 878
    assert counter.rows["firecrawl", "2026-11-19"]["call_count"] == 1
    assert budget.current_usage("firecrawl", today=day)["headroom"] == 1700 - 878
    # the old reset day (9th) passes: nothing is freed
    assert used("firecrawl", date(2026, 12, 9)) == 878


def test_primary_reset_the_19th_still_counts_and_the_20th_is_the_new_period(counter):
    spend("firecrawl", date(2026, 12, 5))
    assert spend("firecrawl", date(2026, 12, 18)) == 879
    assert spend("firecrawl", date(2026, 12, 19)) == 880           # reset time of day unknown: previous period still counts
    assert spend("firecrawl", date(2026, 12, 20)) == 2             # only the call made on the 19th is carried


def test_secondary_reset_the_6th(counter):
    day = date(2026, 12, 6)
    assert spend("firecrawl_2", day) == 141
    # from the 7th the old 9 Nov..9 Dec row still overlaps the provider period and counts in full
    assert spend("firecrawl_2", date(2026, 12, 7)) == 42
    assert used("firecrawl_2", date(2027, 1, 6)) == 42
    assert used("firecrawl_2", date(2027, 1, 7)) == 0


def test_ceiling_applies_to_the_carried_total_without_counting_the_refusal(counter):
    counter.put("firecrawl", "2026-11-09", "2026-12-09", 1699)
    day = date(2026, 12, 5)
    assert spend("firecrawl", day) == 1700
    with pytest.raises(budget.FetchBudgetExceeded):
        spend("firecrawl", day)
    assert counter.rows["firecrawl", "2026-11-19"]["call_count"] == 1
    counter.put("firecrawl_2", "2026-11-09", "2026-12-09", 900)
    with pytest.raises(budget.FetchBudgetExceeded):
        spend("firecrawl_2", day)
    assert ("firecrawl_2", "2026-11-06") not in counter.rows


def test_configuration_lowers_the_ceiling(counter, monkeypatch):
    monkeypatch.setenv("PDB_P3_FIRECRAWL_PRIMARY_CEILING", "877")
    with pytest.raises(budget.FetchBudgetExceeded):
        spend("firecrawl", date(2026, 12, 5))


def test_rollback_and_reactivation_count_both_kinds_of_row(counter, monkeypatch):
    spend("firecrawl", date(2026, 12, 5))
    monkeypatch.delenv(accounting.ACCOUNTING_FLAG)
    assert spend("firecrawl", date(2026, 12, 10)) == 1               # flag off: today's behaviour, unchanged
    assert used("firecrawl", date(2026, 12, 10)) == 1
    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")
    assert used("firecrawl", date(2026, 12, 11)) == 877 + 1 + 1
    assert used("firecrawl", date(2026, 12, 20)) == 1                # the 9 Dec row overlaps the period from 19 Dec


def test_flag_off_neither_reads_nor_writes_the_ledger(counter, monkeypatch):
    monkeypatch.delenv(accounting.ACCOUNTING_FLAG)
    counter.ledger.write_text("damaged\n")
    assert spend("firecrawl", date(2026, 12, 4)) == 878
    assert counter.ledger.read_text() == "damaged\n"


@pytest.mark.parametrize("break_it", ["no_rows", "bad_row", "future_row", "read_fails", "damaged", "unreadable", "lost_ledger",
                                      "unwritable"])
def test_unestablished_consumption_refuses_and_counts_nothing(counter, monkeypatch, tmp_path, break_it):
    day = date(2026, 12, 5)
    if break_it == "no_rows":
        counter.rows.clear()
    elif break_it == "bad_row":
        counter.put("firecrawl", "2026-11-09", "2026-12-09", None)
    elif break_it == "future_row":                                    # the clock has gone backwards
        counter.put("firecrawl", "2026-12-09", "2027-01-09", 3)
    elif break_it == "read_fails":
        def down(*args):
            raise budget.FetchBudgetCheckFailed("down")
        monkeypatch.setattr(budget, "_get_rows", down)
    elif break_it == "damaged":
        counter.ledger.write_text('{"kind": "opened"}\nnot json\n')
    elif break_it == "unreadable":
        counter.ledger.mkdir()
    elif break_it == "lost_ledger":
        spend("firecrawl", day)
        counter.ledger.unlink()
    elif break_it == "unwritable":
        (tmp_path / "file").write_text("")
        monkeypatch.setenv(accounting.LEDGER_ENV, str(tmp_path / "file" / "ledger.jsonl"))
    before = json.dumps(sorted((list(k), v) for k, v in counter.rows.items()))
    with pytest.raises(budget.FetchBudgetCheckFailed):
        spend("firecrawl", day)
    assert json.dumps(sorted((list(k), v) for k, v in counter.rows.items())) == before


def test_a_counter_that_lost_calls_is_floored_by_the_ledger_call_records(counter):
    at = "2026-12-04T00:00:00+00:00"
    record = {"at": at, "kind": "call", "account": "firecrawl", "credits": 5}
    counter.ledger.write_text("".join(json.dumps(record) + "\n" for _ in range(1000)))
    assert used("firecrawl", date(2026, 12, 5)) == 1000              # calls, not the 5000 credits
    assert spend("firecrawl", date(2026, 12, 5)) == 1001


@pytest.mark.parametrize("day, anchor, expected", [
    (date(2027, 1, 5), 6, ("2026-12-06", "2027-01-06", "2026-12-06")),
    (date(2027, 1, 6), 6, ("2027-01-06", "2027-02-06", "2026-12-06")),
    (date(2027, 1, 1), 19, ("2026-12-19", "2027-01-19", "2026-12-19")),
    (date(2027, 1, 19), 19, ("2027-01-19", "2027-02-19", "2026-12-19")),
    (date(2027, 1, 20), 19, ("2027-01-19", "2027-02-19", "2027-01-19")),
    (date(2027, 2, 28), 31, ("2027-01-31", "2027-02-28", "2027-01-31")),
    (date(2027, 3, 1), 31, ("2027-02-28", "2027-03-31", "2027-01-31")),
])
def test_window_edges(day, anchor, expected):
    assert tuple(d.isoformat() for d in budget.accounting_window(day, anchor)) == expected


def test_exhaustion_marked_under_the_old_reset_day_still_holds(counter, monkeypatch):
    monkeypatch.delenv(accounting.ACCOUNTING_FLAG)
    counter.ledger.write_text(json.dumps({"at": "2026-12-02T00:00:00+00:00", "kind": "exhausted", "account": "firecrawl",
                                          "cycle": "2026-11-09"}) + "\n")
    monkeypatch.setenv(accounting.ACCOUNTING_FLAG, "1")
    assert accounting.is_exhausted("firecrawl", date(2026, 12, 5))
    assert accounting.is_exhausted("firecrawl", date(2026, 12, 19))
    assert not accounting.is_exhausted("firecrawl", date(2026, 12, 20))


def verdict(counter, day):
    rows = [{"provider": "firecrawl", **r} for r in counter.get("firecrawl", "", 0)]
    ctx = vo.Ctx.__new__(vo.Ctx)
    ctx.results, ctx.now = {"external_fetch_usage": rows}, datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    return vo.check_firecrawl(ctx)


def test_verification_agrees_with_the_enforced_total_and_ceiling(counter, monkeypatch):
    spend("firecrawl", date(2026, 12, 5))
    assert "878/1700 used" in verdict(counter, date(2026, 12, 5)).detail
    monkeypatch.setenv("PDB_P3_FIRECRAWL_PRIMARY_CEILING", "800")
    result = verdict(counter, date(2026, 12, 5))
    assert result.verdict == vo.FAIL and "878/800" in result.detail
    assert "current_date - 70" in vo.build_queries()["external_fetch_usage"]
    monkeypatch.delenv(accounting.ACCOUNTING_FLAG)
    assert "current_date - 1 order" in vo.build_queries()["external_fetch_usage"]
    assert "877/1700 used" in verdict(counter, date(2026, 12, 5)).detail
