#!/usr/bin/env python3
"""Apply the publisher rule to everything already in a store, whatever put it there: seed, bulk load, synchronisation or restore.

    enforce.py --target-socket DIR [--target-db intel] [--check]
One rule (redact.py). Items (events, signals) that reproduce the publisher, or whose provenance cannot be established, keep identity,
address and dates only; signals of a withheld event go with it; compiled text loses such lines. Legitimate references stay.
--check changes nothing and exits 1 if anything still needs withholding: run it on a restored copy before anyone may read it.
Prints counts only.
"""
import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redact
from sync import SETTINGS, q, shape


async def _write(db, table: str, key: list[str], record, changed: dict) -> None:
    async with db.transaction():
        await db.execute("set local session_replication_role = replica")
        sets = ", ".join(f"{q(c)}=${i + 1}" for i, c in enumerate(changed))
        tests = " and ".join(f"{q(k)}=${len(changed) + i + 1}" for i, k in enumerate(key))
        await db.execute(f"update public.{q(table)} set {sets} where {tests}", *changed.values(), *[record[k] for k in key])  # nosec B608 - catalogue names


async def restricted_sources(db) -> frozenset:
    """Registered sources that are the excluded publisher itself. A bulk load carries their rows; the sync role never sees them."""
    return frozenset(str(r["source_id"]) for r in await db.fetch("select source_id, source_name from public.intelligence_source_registry")
                     if redact.PUBLISHER_NAME.match(r["source_name"] or "") or "guardian australia" in (r["source_name"] or "").lower())


async def items(db, apply: bool) -> dict:
    out: dict = {}
    withheld_events: set = set()
    restricted = await restricted_sources(db)
    for table in redact.ITEM_TEXT:          # events first: a signal follows its event
        columns, key = await shape(db, table)
        names = [c for c, _, _ in columns]
        verdicts: Counter = Counter()
        pending = 0
        held_keys = {r["k"] for r in await db.fetch("select k from intel_sync.withheld where tbl=$1 and verdict=$2", table, redact.HELD)}
        for record in await db.fetch(f"select * from public.{q(table)}"):  # nosec B608 - catalogue name
            row = dict(record)
            if row.get("raw_title") == redact.WITHHELD_PUBLISHER:
                if table == "intelligence_events":
                    withheld_events.add(row["event_id"])
                continue
            verdict = redact.judge_item(table, row, restricted)
            if table == "content_signals" and row.get("event_id") in withheld_events:
                verdict = "reproduced"
            ident = "|".join(str(record[k]) for k in key)
            if verdict not in ("reproduced", "uncertain") and ident in held_keys:
                verdict = redact.HELD
            if verdict:
                verdicts[verdict] += 1
            if verdict not in ("reproduced", "uncertain", redact.HELD):
                continue
            if table == "intelligence_events":
                withheld_events.add(row["event_id"])
            pending += 1
            if apply:
                new = redact.withhold_item(table, row)
                changed = {c: new[c] for c in names if c in new and new[c] != row[c]}
                await _write(db, table, key, record, changed)
                async with db.transaction():
                    await db.execute("insert into intel_sync.withheld (tbl,k,verdict) values ($1,$2,$3) on conflict (tbl,k) do update set verdict=excluded.verdict",
                                     table, ident, verdict)
        out[table] = {"verdicts": dict(verdicts), "to_withhold": pending}
    return out


async def compiled(db, apply: bool) -> dict:
    removed_by_table: dict = {}
    for table, scope in redact.SCOPE.items():
        columns, key = await shape(db, table)
        wanted = [(c, kind) for c, kind, _ in columns
                  if kind in ("text", "jsonb", "json", "text[]", "character varying") and c not in key and (scope is None or c in scope)
                  and c not in ("canonical_url", "dedup_hash")]
        if not wanted:
            continue
        selected = ", ".join(q(c) for c in key + [c for c, _ in wanted])
        total = 0
        for record in await db.fetch(f"select {selected} from public.{q(table)}"):  # nosec B608 - catalogue names
            new = {}
            for column, kind in wanted:
                value, removed = redact.column(record[column], kind in ("json", "jsonb"))
                if removed:
                    new[column] = value
                    total += removed
            if new and apply:
                await _write(db, table, key, record, new)
        if total:
            removed_by_table[table] = total
    return removed_by_table


async def run(args) -> int:
    db = await asyncpg.connect(host=args.target_socket, user="postgres", database=args.target_db, server_settings=SETTINGS)
    found = await items(db, apply=not args.check)
    lines = await compiled(db, apply=not args.check)
    await db.close()
    print(json.dumps({"mode": "check" if args.check else "apply", "items": found, "compiled": lines}))
    pending = sum(v["to_withhold"] for v in found.values()) + sum(lines.values())
    return 1 if args.check and pending else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--target-socket", default="/var/lib/tjrhq-intel-ops/sock")
    parser.add_argument("--target-db", default="intel")
    parser.add_argument("--check", action="store_true")
    sys.exit(asyncio.run(run(parser.parse_args())))
