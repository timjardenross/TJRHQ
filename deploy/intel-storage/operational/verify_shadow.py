#!/usr/bin/env python3
"""Independent check of the shadow itself: recompute each local row's digest and compare it with the source digest remembered when it
was copied. A difference is either redaction or withholding (counted) or damage. Also counts rows with no source record.

verify_shadow.py [--target-socket DIR]   prints counts per table; exit 1 on an unexplained difference.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redact
from sync import SETTINGS, WITHHELD, q, shape, source_rows_sql, tables

REDACTABLE = ("text", "jsonb", "json", "text[]", "character varying")


async def run(args) -> int:
    db = await asyncpg.connect(host=args.target_socket, user="postgres", database=args.target_db, server_settings=SETTINGS)
    out, bad = {}, 0
    for table in tables():
        columns, key = await shape(db, table)
        shared = [c for c, _, _ in columns if c not in WITHHELD.get(table, {})]
        rows = source_rows_sql(table, shared, key)
        counts = await db.fetchrow(
            f"select count(*) filter (where x.k is not null and s.k is not null) as copied, count(*) filter (where x.d is distinct from s.d and x.k is not null and s.k is not null) as differ, "  # nosec B608 - catalogue names
            f"count(*) filter (where x.k is null) as missing_locally, count(*) filter (where s.k is null) as without_source_record "
            f"from ({rows}) x full join (select k, d from intel_sync.state where tbl = '{table}') s on s.k = x.k")
        explained = 0
        if counts["differ"] and table in redact.ITEM_TEXT:
            explained = await db.fetchval(
                f"select count(*) from intel_sync.withheld w join intel_sync.state s on s.tbl = w.tbl and s.k = w.k join ({rows}) x on x.k = s.k "  # nosec B608 - catalogue names
                f"where w.tbl = '{table}' and x.d <> s.d")
        elif counts["differ"]:
            text_columns = [c for c, kind, _ in columns if kind in REDACTABLE and c in shared and redact.applies(table, c)]
            keyed = " || '|' || ".join(f"t.{q(k)}::text" for k in key)
            forms = ("'%[withheld: restricted publisher]%'", """'%"withheld": "restricted publisher"%'""")
            has_marker = " or ".join(f"t.{q(c)}::text like {form}" for c in text_columns for form in forms) or "false"
            explained = await db.fetchval(
                f"select count(*) from public.{q(table)} t join intel_sync.state s on s.tbl = '{table}' and s.k = {keyed} "  # nosec B608 - catalogue names
                f"join ({rows}) x on x.k = s.k where x.d <> s.d and ({has_marker})")
        entry = {"copied": counts["copied"], "redacted": explained, "unexplained": counts["differ"] - explained,
                 "missing_locally": counts["missing_locally"], "local_only": counts["without_source_record"]}
        bad += entry["unexplained"] + entry["missing_locally"]
        if counts["copied"] or counts["without_source_record"]:
            out[table] = entry
    stubs = await db.fetchval("select count(*) from intelligence_events where raw_title = $1", redact.WITHHELD_PUBLISHER)
    await db.close()
    print(json.dumps({"tables": out, "publisher_stubs_or_redacted_titles": stubs, "unexplained_total": bad}, indent=1))
    return 1 if bad else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--target-socket", default="/var/lib/tjrhq-intel-ops/sock")
    parser.add_argument("--target-db", default="intel")
    sys.exit(asyncio.run(run(parser.parse_args())))
