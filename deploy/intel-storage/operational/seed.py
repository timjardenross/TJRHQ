#!/usr/bin/env python3
"""The parts of the shadow that never come over the synchronisation role, taken from a restored nightly dump in a networkless scratch
database: identity stubs of the excluded publisher's events, and the intelligence sections of historical brief text.

    seed.py --source-socket DIR [--source-db hosted] [--target-socket DIR]
The excluded publisher's headlines are held in memory only, to find them where a brief or a value quotes them. Prints counts only.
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

QUARANTINED = ("select e.event_id from public.intelligence_events e left join public.intelligence_source_registry s using (source_id) "
               "where coalesce(s.source_name,'') ilike '%guardian%' or coalesce(e.canonical_url,'') ilike '%theguardian.com%'")
IDENTITY = ("event_id", "source_id", "dedup_hash", "canonical_url", "collected_at", "published_at", "signal_status", "canonical_signal_id", "score_method")
TITLE = "[withheld: restricted publisher]"
REDACT_TABLES = ("intelligence_briefs", "intelligence_products", "intelligence_products_revisions", "intelligence_incident_snapshots",
                 "ori_source_documents", "intelligence_events", "content_signals", "alerts", "incident_alert_state", "watchlist_items",
                 "brief_lessons_learned", "intelligence_event_validation", "signal_escalation_history")


async def main_async(args) -> dict:
    source = await asyncpg.connect(host=args.source_socket, user="postgres", database=args.source_db, server_settings=SETTINGS)
    target = await asyncpg.connect(host=args.target_socket, user="postgres", database=args.target_db, server_settings=SETTINGS)
    report: dict = {}
    headlines = [r[0] for r in await source.fetch(f"select raw_title from public.intelligence_events where event_id in ({QUARANTINED})")]  # nosec B608 - constant
    markers = redact.Markers(headlines)

    columns, _ = await shape(target, "intelligence_events")
    names = [c for c, _, _ in columns]
    rows = await source.fetch(f"select {', '.join(q(c) for c in IDENTITY)} from public.intelligence_events where event_id in ({QUARANTINED})")  # nosec B608 - constant
    required = {r[0] for r in await target.fetch("select attname from pg_attribute where attrelid='public.intelligence_events'::regclass and attnotnull and attnum>0")}
    given = {"raw_title": TITLE, "suppressed": True, "suppression_reason": "restricted publisher: identity kept only to prevent re-collection",
             "cps230_relevance": False, "dependency_risk": False, "actioned": False, "confidence": 0, "score_provenance": "{}"}
    used = [c for c in names if c in IDENTITY or c in given]
    missing = required - set(used)
    if missing:
        raise SystemExit(f"stub would leave required columns empty: {sorted(missing)}")
    async with target.transaction():
        await target.execute("set local session_replication_role = replica")
        await target.executemany(
            f"insert into public.intelligence_events ({', '.join(q(c) for c in used)}) values ({', '.join(f'${i + 1}' for i in range(len(used)))}) "  # nosec B608 - catalogue names
            "on conflict (event_id) do nothing", [[r[c] if c in IDENTITY else given[c] for c in used] for r in rows])
    report["publisher_stubs"] = len(rows)

    briefs = await source.fetch("select id, brief_type, brief_text from public.captains_daily_briefs")
    changed = publisher = personal = total_lines = withheld_lines = 0
    headings: Counter = Counter()
    updates = []
    for brief in briefs:
        text, stats = redact.brief_text(brief["brief_text"], brief["brief_type"], markers)
        total_lines += stats["lines"]
        withheld_lines += stats["publisher"] + stats["personal"]
        headings.update(stats["withheld_headings"])
        publisher += bool(stats["publisher"])
        personal += bool(stats["personal"])
        changed += text != brief["brief_text"]
        updates.append((text, brief["id"]))
    async with target.transaction():
        await target.execute("set local session_replication_role = replica")
        await target.executemany("update public.captains_daily_briefs set brief_text=$1 where id=$2", updates)
    report["briefs"] = {"total": len(briefs), "changed": changed, "with_publisher_lines_removed": publisher, "with_personal_sections_withheld": personal,
                        "lines": total_lines, "lines_withheld": withheld_lines, "withheld_headings": dict(headings.most_common(80))}

    # everything already copied is checked against the headlines too (the synchronisation knows only the name and address)
    removed_by_table = {}
    for table in REDACT_TABLES:
        columns, key = await shape(target, table)
        text_columns = [(c, kind) for c, kind, _ in columns if kind in ("text", "jsonb", "json", "text[]", "character varying") and c not in key]
        if not text_columns:
            continue
        where = " where raw_title <> '[withheld: restricted publisher]'" if table == "intelligence_events" else ""
        selected = ", ".join(q(c) for c in key + [c for c, _ in text_columns])
        total = 0
        for record in await target.fetch(f"select {selected} from public.{q(table)}{where}"):  # nosec B608 - catalogue names
            new = {}
            for column, kind in text_columns:
                if column in ("canonical_url", "dedup_hash"):
                    continue
                value, removed = redact.column(record[column], kind in ("json", "jsonb"), markers)
                if removed:
                    new[column] = value
                    total += removed
            if new:
                async with target.transaction():
                    await target.execute("set local session_replication_role = replica")
                    sets = ", ".join(f"{q(c)}=${i + 1}" for i, c in enumerate(new))
                    tests = " and ".join(f"{q(k)}=${len(new) + i + 1}" for i, k in enumerate(key))
                    await target.execute(f"update public.{q(table)} set {sets} where {tests}", *new.values(), *[record[k] for k in key])  # nosec B608 - catalogue names
        if total:
            removed_by_table[table] = total
    report["headline_or_name_removals"] = removed_by_table
    await source.close()
    await target.close()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source-socket", required=True)
    parser.add_argument("--source-db", default="hosted")
    parser.add_argument("--target-socket", default="/var/lib/tjrhq-intel-ops/sock")
    parser.add_argument("--target-db", default="intel")
    print(json.dumps(asyncio.run(main_async(parser.parse_args()))))
