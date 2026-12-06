"""Firecrawl calls versus credits, exhaustion, and reconciliation with what the provider says was used.

The shared database counter (external_fetch_budget) counts permitted calls. Credits are what the provider bills, and one call is not
always one credit; they are appended here to a small host file. Accounts are named only by their budget keys ("firecrawl",
"firecrawl_2"). Flags, both OFF by default:

  PDB_P3_FIRECRAWL_ACCOUNTING   per-account allowance and reset day (external_fetch_budget.effective_budget) and this credit record.
                                Earlier counter rows overlapping the real provider period are carried over; a counter or ledger
                                that cannot be established refuses the call
  PDB_P3_FIRECRAWL_NO_FAILOVER  no automatic account switching; an account the provider reports exhausted is not called again until
                                its billing cycle turns over
"""
from __future__ import annotations

import json
import logging
import os
from datetime import UTC, date, datetime
from pathlib import Path

log = logging.getLogger(__name__)

ACCOUNTING_FLAG = "PDB_P3_FIRECRAWL_ACCOUNTING"
NO_FAILOVER_FLAG = "PDB_P3_FIRECRAWL_NO_FAILOVER"
FLOORS_FLAG = "PDB_P3_FETCH_FLOORS"            # reserve floors enforced (external_fetch_budget); never any failover with it
LEDGER_ENV = "PDB_P3_FIRECRAWL_LEDGER"
DEFAULT_LEDGER = "/var/lib/tjrhq/collection/firecrawl-ledger.jsonl"

_exhausted: set[tuple[str, str]] = set()      # (account, cycle start): holds even if the file cannot be written


def _on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def accounting_enabled() -> bool:
    return _on(ACCOUNTING_FLAG)


def floors_enforced() -> bool:
    return _on(FLOORS_FLAG)


def no_failover() -> bool:
    return _on(NO_FAILOVER_FLAG) or floors_enforced()


def _path() -> Path:
    return Path(os.environ.get(LEDGER_ENV) or DEFAULT_LEDGER)


def _cycle(account: str, today: date | None = None) -> str:
    from intelligence.ingestion import external_fetch_budget as budget

    return budget._cycle_bounds(today or datetime.now(UTC).date(), budget.effective_budget(account).anchor_day)[0].isoformat()


def _write(record: dict) -> None:
    path = _path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": datetime.now(UTC).isoformat(timespec="seconds"), **record}) + "\n")


def _append(record: dict) -> None:
    try:
        _write(record)
    except OSError as exc:
        log.warning("[firecrawl] accounting record not written: %s", exc)


def _records() -> list[dict]:
    """Raises OSError when the file exists but cannot be read; a damaged line is skipped."""
    try:
        text = _path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    out = []
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            out.append(record)
    return out


def ledger_records_strict() -> list[dict] | None:
    """For enforcement: None when there is no ledger; raises OSError or ValueError when any of it cannot be read."""
    try:
        text = _path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    records = [json.loads(line) for line in text.splitlines() if line.strip()]
    if not all(isinstance(record, dict) for record in records):
        raise ValueError("damaged Firecrawl ledger")
    return records


def open_ledger() -> None:
    """Create the ledger before the first call is counted under corrected accounting. Raises OSError when it cannot."""
    if not _path().exists():
        _write({"kind": "opened"})


def reported_credits(body: object) -> int | None:
    """Credits the provider says this response used, or None when it does not say."""
    if not isinstance(body, dict):
        return None
    data = body.get("data")
    metadata = data.get("metadata") if isinstance(data, dict) else None
    for holder in (metadata, body):
        value = holder.get("creditsUsed") if isinstance(holder, dict) else None
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def record_call(account: str, op: str, requests: int, credits: int, basis: str, ok: bool) -> None:
    """One permitted call: ``requests`` HTTP requests sent, ``credits`` used ("reported" by the provider or "estimated")."""
    if not accounting_enabled():
        return
    try:
        cycle = _cycle(account)
    except RuntimeError as exc:                       # accounting never breaks a fetch that was already made
        log.warning("[firecrawl] accounting record not written: %s", exc)
        return
    _append({"kind": "call", "account": account, "cycle": cycle, "op": op, "requests": requests, "credits": credits,
             "basis": basis, "ok": ok})


def mark_exhausted(account: str) -> None:
    key = (account, _cycle(account))
    _exhausted.add(key)
    _append({"kind": "exhausted", "account": account, "cycle": key[1]})
    log.error("[firecrawl] %s reported exhausted: no further calls on it until its billing cycle turns over", account)


def is_exhausted(account: str, today: date | None = None) -> bool:
    cycle = _cycle(account, today)
    cycles, since = {cycle}, None
    if accounting_enabled():
        # A mark written under another reset day still holds until the provider's own reset.
        from intelligence.ingestion import external_fetch_budget as budget

        day = today or datetime.now(UTC).date()
        start = budget.accounting_window(day, budget.effective_budget(account).anchor_day)[2]
        cycles.add(start.isoformat())
        since = start.isoformat()
    if any((account, c) in _exhausted for c in cycles):
        return True
    try:
        return any(r.get("kind") == "exhausted" and r.get("account") == account
                   and (r.get("cycle") == cycle or (since is not None and str(r.get("at", ""))[:10] >= since))
                   for r in _records())
    except (OSError, ValueError) as exc:
        log.warning("[firecrawl] exhaustion record unreadable: %s", exc)
        return False        # the provider refuses an exhausted account itself; with corrected accounting the budget check refuses


def reconcile(account: str, remaining: int, ledger_calls: int | None, today: date | None = None) -> dict:
    """Compare the provider's remaining balance (read by a person from its dashboard) with what the platform recorded this cycle."""
    from intelligence.ingestion import external_fetch_budget as budget

    allowance = budget.effective_budget(account).cap
    cycle = _cycle(account, today)
    calls = [r for r in _records() if r.get("kind") == "call" and r.get("account") == account and r.get("cycle") == cycle]
    credits = sum(int(r.get("credits") or 0) for r in calls)
    used = allowance - remaining
    return {
        "account": account, "cycle_start": cycle, "allowance": allowance, "remaining": remaining, "provider_used": used,
        "counter_calls": ledger_calls, "recorded_calls": len(calls), "recorded_credits": credits,
        "estimated_credits": sum(int(r.get("credits") or 0) for r in calls if r.get("basis") != "reported"),
        "recorded_since": min((r["at"] for r in calls if r.get("at")), default=None),
        "unexplained_difference": used - credits,
    }


def describe(result: dict) -> str:
    counter = "unreadable" if result["counter_calls"] is None else result["counter_calls"]
    since = result["recorded_since"] or "nothing recorded"
    return (f"{result['account']} (cycle from {result['cycle_start']}): allowance {result['allowance']}, remaining "
            f"{result['remaining']}, provider shows {result['provider_used']} credits used.\n"
            f"  Platform: {counter} calls on the budget counter; {result['recorded_calls']} calls / {result['recorded_credits']} "
            f"credits in the credit record ({result['estimated_credits']} of them estimated; since {since}).\n"
            f"  Unexplained difference: {result['unexplained_difference']} credits (provider minus platform record; includes any use "
            f"outside the platform and anything before the record began; cause not established).")
