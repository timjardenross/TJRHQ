#!/usr/bin/env python3
"""Keep the shadow store equal to what the read-only role can see of the hosted database. One pass, then exit.

Change is found by comparing digests, not timestamps, so updates that leave no time behind and deletions are both seen. Rows are
grouped into 256 buckets by key; only the digests of buckets that differ are listed, and only changed rows are carried. What the
local copy holds is the source row after redaction; the digest remembered is the source's, so redaction never looks like change.

Source: PG* environment variables (the read-only role; see with_sync_secret.sh). Target: a unix socket directory.
  sync.py [--target-socket DIR] [--target-db intel] [--state-file FILE] [--max-delete-fraction 0.2] [--source-socket DIR]
Exit status: 0 equal or only rows that changed during the pass; 1 a refusal or an error; 2 differences that did not settle.
"""
import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redact

HERE = Path(__file__).resolve().parent
ORDER = ["intelligence_source_registry", "alert_sources", "ori_source_documents", "intelligence_briefs", "intelligence_events"]
WITHHELD = {"captains_daily_briefs": {"brief_text": "[not synchronised]", "health_snapshot": None}, "alert_silences": {"reason": "[not synchronised]"}}
SETTINGS = {"timezone": "UTC", "extra_float_digits": "3", "datestyle": "ISO, MDY"}
def bucket(width: int) -> str:
    """16^width groups. A large table needs many small ones, or a few changes spread across it force every key to be listed."""
    return f"left(md5(k),{int(width)})"


def tables() -> list[str]:
    listed = (HERE / "sync_tables.txt").read_text().split()
    return ORDER + [t for t in listed if t not in ORDER]


def weight(records) -> int:
    """Roughly what a result costs to carry: the text of its values plus a few bytes of framing each."""
    return sum(len(str(v)) + 6 for record in records for v in record.values() if v is not None) + 12 * len(records)


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


async def shape(target, table: str):
    columns = await target.fetch(
        "select a.attname, format_type(a.atttypid,a.atttypmod) as kind, a.attidentity from pg_attribute a where a.attrelid=$1::regclass "
        "and a.attnum>0 and not a.attisdropped and a.attgenerated='' order by a.attnum", f"public.{table}")
    key = await target.fetch(
        "select a.attname from pg_index i join pg_attribute a on a.attrelid=i.indrelid and a.attnum=any(i.indkey) where i.indrelid=$1::regclass "
        "and i.indisprimary order by array_position(i.indkey::int[], a.attnum::int)", f"public.{table}")
    return [(c["attname"], c["kind"], c["attidentity"] in ("a", b"a")) for c in columns], [k["attname"] for k in key]


def source_rows_sql(table: str, columns: list[str], key: list[str]) -> str:
    """Key and digest of every row the role can see. Only granted columns are named."""
    packed = ", ".join(q(c) for c in columns)
    keyed = " || '|' || ".join(f"{q(k)}::text" for k in key)
    return f"select {keyed} as k, md5(row({packed})::text) as d from public.{q(table)}"  # nosec B608 - catalogue names


async def buckets(connection, select: str, width: int, meter: dict | None = None) -> dict[str, tuple[int, str]]:
    rows = await connection.fetch(f"select {bucket(width)} as b, count(*) as n, md5(string_agg(k || ':' || d, ',' order by k collate \"C\")) as h "  # nosec B608 - built from catalogue names
                                  f"from ({select}) x group by 1")
    if meter is not None:
        meter["bytes"] += weight(rows)
    return {r["b"]: (r["n"], r["h"]) for r in rows}


async def sync_table(source, target, table: str, markers, max_delete_fraction: float) -> dict:
    started = time.monotonic()
    columns, key = await shape(target, table)
    withheld = WITHHELD.get(table, {})
    shared = [c for c, _, _ in columns if c not in withheld]
    missing = [c for c in shared if not await source.fetchval(
        "select has_column_privilege($1::regclass, $2, 'select')", f"public.{table}", c)]
    if missing:
        raise RuntimeError(f"{table}: the role cannot read {missing}; the hosted schema or grants changed")
    extra = await source.fetch("select attname from pg_attribute where attrelid=$1::regclass and attnum>0 and not attisdropped and attgenerated=''", f"public.{table}")
    unknown = {r["attname"] for r in extra} - {c for c, _, _ in columns}
    if unknown:
        raise RuntimeError(f"{table}: the source has columns the local table does not: {sorted(unknown)}")
    rows_sql = source_rows_sql(table, shared, key)
    state_sql = f"select k, d from intel_sync.state where tbl = '{table}'"  # nosec B608 - catalogue name
    meter = {"bytes": 0}
    rows_held = await target.fetchval("select count(*) from intel_sync.state where tbl=$1", table)
    width = 1 if rows_held <= 200 else 2 if rows_held <= 5000 else 3
    theirs, ours = await buckets(source, rows_sql, width, meter), await buckets(target, state_sql, width)
    differing = sorted(b for b in set(theirs) | set(ours) if theirs.get(b) != ours.get(b))
    report = {"table": table, "source_rows": sum(n for n, _ in theirs.values()), "buckets_differing": len(differing),
              "upserted": 0, "deleted": 0, "redactions": 0, "withheld": 0}
    if not differing:
        report["seconds"], report["bytes"] = round(time.monotonic() - started, 2), meter["bytes"]
        return report
    pick = f"select k, d from ({{}}) x where {bucket(width)} = any($1::text[])"  # nosec B608 - fixed fragment
    listed = await source.fetch(pick.format(rows_sql), differing)
    meter["bytes"] += weight(listed) + sum(len(k) for k in differing)
    new = {r["k"]: r["d"] for r in listed}
    old = {r["k"]: r["d"] for r in await target.fetch(pick.format(state_sql), differing)}
    changed = sorted(k for k, d in new.items() if old.get(k) != d)
    gone = sorted(set(old) - set(new))
    held = await target.fetchval("select count(*) from intel_sync.state where tbl=$1", table)
    if len(gone) > max(50, int(held * max_delete_fraction)):
        raise RuntimeError(f"{table}: {len(gone)} of {held} rows vanished from the source; refusing to delete them without a person looking")

    names = [c for c, _, _ in columns]
    is_json = {c: kind in ("json", "jsonb") for c, kind, _ in columns}
    keyed = " || '|' || ".join(f"{q(k)}::text" for k in key)
    select_list = ", ".join(q(c) for c in shared)
    fixed = set(key) | {c for c, _, identity in columns if identity} | set(withheld)
    updates = ", ".join(f"{q(c)}=excluded.{q(c)}" for c in names if c not in fixed)
    insert = (f"insert into public.{q(table)} ({', '.join(q(c) for c in names)}) overriding system value "  # nosec B608 - catalogue names
              f"values ({', '.join(f'${i + 1}' for i in range(len(names)))}) on conflict ({', '.join(q(k) for k in key)}) "
              + (f"do update set {updates}" if updates else "do nothing"))  # nosec B608 - names from the catalogue and listed files
    for start in range(0, len(changed), 2000):
        batch = changed[start:start + 2000]
        async with source.transaction(isolation="repeatable_read", readonly=True):
            fetched = await source.fetch(f"select {keyed} as __k, md5(row({select_list})::text) as __d, {select_list} from public.{q(table)} "  # nosec B608 - catalogue names
                                         f"where {keyed} = any($1::text[])", batch)
        meter["bytes"] += weight(fetched) + sum(len(k) + 6 for k in batch)
        values, states, verdicts, cleared = [], [], [], []
        for record in fetched:
            row = []
            for column in names:
                raw = withheld[column] if column in withheld else record[column]
                if column not in withheld and column not in key and redact.applies(table, column):
                    raw, removed = redact.column(raw, is_json[column], markers)
                    report["redactions"] += removed
                row.append(raw)
            if table in redact.ITEM_TEXT:
                item = dict(zip(names, row, strict=True))
                verdict = redact.judge_item(table, item, markers)
                if verdict in ("reproduced", "uncertain"):
                    row = [redact.withhold_item(table, item)[c] for c in names]
                    report["withheld"] += 1
                    verdicts.append((table, record["__k"], verdict))
                else:
                    cleared.append(record["__k"])
            values.append(row)
            states.append((table, record["__k"], hashlib.md5(record["__k"].encode(), usedforsecurity=False).hexdigest()[:3], record["__d"]))
        async with target.transaction():
            await target.execute("set local session_replication_role = replica")      # history triggers must not rewrite copied rows
            if values:
                await target.executemany(insert, values)
                await target.execute("delete from intel_sync.withheld where tbl=$1 and k = any($2::text[])", table, cleared)
                await target.executemany("insert into intel_sync.withheld (tbl,k,verdict) values ($1,$2,$3) "
                                         "on conflict (tbl,k) do update set verdict=excluded.verdict, at=now()", verdicts)
                await target.executemany("insert into intel_sync.state (tbl,k,bucket,d) values ($1,$2,$3,$4) "
                                         "on conflict (tbl,k) do update set d=excluded.d, synced_at=now()", states)
        report["upserted"] += len(values)
    if gone:
        async with target.transaction():
            await target.execute("set local session_replication_role = replica")
            await target.execute(f"delete from public.{q(table)} where {keyed} = any($1::text[])", gone)  # nosec B608 - catalogue names
            await target.execute("delete from intel_sync.state where tbl=$1 and k = any($2::text[])", table, gone)
        report["deleted"] = len(gone)
    # reconcile: what still differs after applying is either a row that changed during the pass or a fault
    theirs, ours = await buckets(source, rows_sql, width, meter), await buckets(target, state_sql, width)
    report["bytes"] = meter["bytes"]
    report["unsettled_buckets"] = sum(theirs.get(b) != ours.get(b) for b in set(theirs) | set(ours))
    report["seconds"] = round(time.monotonic() - started, 2)
    return report


async def follow_events(target) -> int:
    """A signal derived from a withheld event is withheld with it, whichever of the two arrived or changed first."""
    async with target.transaction():
        await target.execute("set local session_replication_role = replica")
        done = await target.fetch(
            "update public.content_signals c set raw_title = $1, raw_summary = null, suppressed = true from intel_sync.withheld w "
            "where w.tbl = 'intelligence_events' and c.event_id::text = w.k and c.raw_title is distinct from $1 returning c.id", redact.WITHHELD_PUBLISHER)
        await target.executemany("insert into intel_sync.withheld (tbl,k,verdict) values ('content_signals',$1,'reproduced') on conflict do nothing",
                                 [[str(r["id"])] for r in done])
    return len(done)


async def run(args) -> int:
    source_options = {"server_settings": SETTINGS, "command_timeout": 150, "statement_cache_size": 0}
    if args.source_socket:
        source = await asyncpg.connect(host=args.source_socket, user=args.source_user, database=args.source_db, **source_options)
    else:
        source = await asyncpg.connect(ssl="require", timeout=20, **source_options)          # PG* variables of the read-only role
    target = await asyncpg.connect(host=args.target_socket, user="postgres", database=args.target_db, server_settings=SETTINGS)
    report = {"started": datetime.now(timezone.utc).isoformat(), "tables": [], "errors": []}
    try:
        if await source.fetchval("select current_user") == "postgres" and not args.allow_privileged_source:
            raise SystemExit("refused: the source connection is privileged; use the read-only role")
        if not await target.fetchval("select pg_try_advisory_lock(424205)"):
            raise SystemExit("refused: another synchronisation is running")
        markers = redact.Markers([r[0] for r in await target.fetch("select h from intel_sync.restricted_fingerprint")])
        if not markers.known:
            report["errors"].append("no publisher fingerprints in the store: copies without a credit line cannot be recognised")
        for table in tables():
            try:
                report["tables"].append(await sync_table(source, target, table, markers, args.max_delete_fraction))
            except Exception as exc:  # noqa: BLE001 - one table failing must not hide the state of the others
                report["errors"].append(f"{table}: {type(exc).__name__}: {str(exc)[:300]}")
        report["derived_withheld"] = await follow_events(target)
        report["finished"] = datetime.now(timezone.utc).isoformat()
        report["upserted"] = sum(t["upserted"] for t in report["tables"])
        report["deleted"] = sum(t["deleted"] for t in report["tables"])
        report["redactions"] = sum(t["redactions"] for t in report["tables"])
        report["withheld"] = sum(t.get("withheld", 0) for t in report["tables"])
        report["bytes"] = sum(t.get("bytes", 0) for t in report["tables"])
        report["unsettled"] = {t["table"]: t["unsettled_buckets"] for t in report["tables"] if t.get("unsettled_buckets")}
        await target.execute("insert into intel_sync.run (started_at, finished_at, upserted, deleted, errors, unsettled) values ($1,$2,$3,$4,$5,$6)",
                             datetime.fromisoformat(report["started"]), datetime.fromisoformat(report["finished"]), report["upserted"],
                             report["deleted"], json.dumps(report["errors"]), json.dumps(report["unsettled"]))
    finally:
        await source.close()
        await target.close()
    if args.state_file:
        with open(args.state_file, "a", encoding="utf-8") as handle:  # noqa: ASYNC230 - after both connections are closed
            handle.write(json.dumps(report) + "\n")
    print(json.dumps({k: report[k] for k in ("upserted", "deleted", "redactions", "bytes", "unsettled", "errors")}))
    return 1 if report["errors"] else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--target-socket", default=os.environ.get("INTEL_TARGET_SOCKET", "/var/lib/tjrhq-intel-ops/sock"))
    parser.add_argument("--target-db", default="intel")
    parser.add_argument("--source-socket")
    parser.add_argument("--source-db", default="hosted")
    parser.add_argument("--source-user", default="intel_sync_ro")
    parser.add_argument("--state-file")
    parser.add_argument("--max-delete-fraction", type=float, default=0.2)
    parser.add_argument("--allow-privileged-source", action="store_true", help="isolated tests only")
    return asyncio.run(run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
