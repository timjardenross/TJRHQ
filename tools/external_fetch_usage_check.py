#!/usr/bin/env python3
"""External fetch-path budget check (Firecrawl / Bright Data hard-cap
circuit breaker, 2026-08-10).

Read-only companion to intelligence/ingestion/external_fetch_budget.py —
same "check without mutating" philosophy as tools/registry_staleness_check.py
and tools/id_counter_drift_check.py. Shows each provider's current-billing-
cycle usage against its safe ceiling and real vendor cap, without
incrementing anything (uses external_fetch_budget.current_usage(), never
check_and_increment()).

Usage:
    python3 tools/external_fetch_usage_check.py [provider ...]
    python3 tools/external_fetch_usage_check.py --remaining firecrawl=N [--remaining firecrawl_2=N]
        N = credits the provider's dashboard shows as remaining. Needs PDB_P3_FIRECRAWL_ACCOUNTING=1. Reports calls, credits
        and the part of provider consumption the platform did not record, as an unexplained difference.

With no arguments, checks all known providers (firecrawl, brightdata).
Exit code 0 if every checked provider is under its safe ceiling and the
usage read succeeded, 1 if any provider is at/over its ceiling or its
usage could not be read (a read failure is reported as a problem, never
silently shown as "0 used").
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intelligence.ingestion import external_fetch_budget, firecrawl_accounting


def reconcile(entries: list[str]) -> int:
    if not firecrawl_accounting.accounting_enabled():
        print("--remaining needs PDB_P3_FIRECRAWL_ACCOUNTING=1")
        return 2
    exit_code = 0
    for entry in entries:
        provider, _, remaining = entry.partition("=")
        if provider not in ("firecrawl", "firecrawl_2") or not remaining.isdigit():
            print(f"expected firecrawl=N or firecrawl_2=N, got {entry!r}")
            return 2
        try:
            ledger_calls = external_fetch_budget.current_usage(provider)["call_count"]
        except Exception as exc:  # noqa: BLE001 - an unreadable counter is shown as unreadable, never as zero
            print(f"{provider}: budget counter unreadable: {exc}")
            ledger_calls, exit_code = None, 1
        try:
            print(firecrawl_accounting.describe(firecrawl_accounting.reconcile(provider, int(remaining), ledger_calls)))
        except (OSError, ValueError) as exc:
            print(f"{provider}: credit record unreadable: {exc}")
            exit_code = 1
    return exit_code


def check(providers: list[str]) -> int:
    exit_code = 0
    print(f"{'Provider':<12}{'Cycle':<24}{'Used':<8}{'Ceiling':<10}{'RealCap':<9}{'Headroom':<10}{'%':<8}")

    for provider in providers:
        try:
            usage = external_fetch_budget.current_usage(provider)
        except Exception as exc:  # noqa: BLE001 - per-provider usage check inside a CLI reporting loop — one bad provider must not abort the report; already printed + non-zero exit_code set
            print(f"{provider:<12}COULD NOT READ USAGE: {exc}")
            exit_code = 1
            continue

        cycle = f"{usage['billing_cycle_start']}..{usage['billing_cycle_end']}"
        pct = usage["pct_of_ceiling"]
        print(
            f"{provider:<12}{cycle:<24}{usage['call_count']:<8}{usage['ceiling']:<10}"
            f"{usage['cap']:<9}{usage['headroom']:<10}{pct if pct is not None else '?':<8}"
        )

        if usage["headroom"] <= 0:
            print(f"  -> AT OR OVER SAFE CEILING — {provider} calls are currently being refused.")
            exit_code = 1
        elif pct is not None and pct >= 90:
            print(f"  -> approaching ceiling ({pct}% of {usage['ceiling']}).")

    return exit_code


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["--remaining"]:
        sys.exit(reconcile([a for a in args if a != "--remaining"]))
    providers = args or sorted(external_fetch_budget.PROVIDERS)
    unknown = [p for p in providers if p not in external_fetch_budget.PROVIDERS]
    if unknown:
        print(f"Unknown provider(s): {unknown} (known: {sorted(external_fetch_budget.PROVIDERS)})")
        sys.exit(2)
    sys.exit(check(providers))


if __name__ == "__main__":
    main()
