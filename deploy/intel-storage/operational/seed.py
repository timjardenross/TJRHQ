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
import enforce
import redact
from sync import SETTINGS, q, shape

QUARANTINED = ("select e.event_id from public.intelligence_events e left join public.intelligence_source_registry s using (source_id) "
               "where coalesce(s.source_name,'') ilike '%guardian%' or coalesce(e.canonical_url,'') ilike '%theguardian.com%'")
IDENTITY = ("event_id", "source_id", "dedup_hash", "canonical_url", "collected_at", "published_at", "signal_status", "canonical_signal_id", "score_method")
TITLE = "[withheld: restricted publisher]"


async def main_async(args) -> dict:
    source = await asyncpg.connect(host=args.source_socket, user="postgres", database=args.source_db, server_settings=SETTINGS)
    target = await asyncpg.connect(host=args.target_socket, user="postgres", database=args.target_db, server_settings=SETTINGS)
    report: dict = {}
    theirs = await source.fetch(f"select raw_title, raw_summary from public.intelligence_events where event_id in ({QUARANTINED})")  # nosec B608 - constant
    known = redact.fingerprints([r["raw_title"] for r in theirs], [r["raw_summary"] or "" for r in theirs])
    markers = redact.Markers(known)
    async with target.transaction():
        await target.executemany("insert into intel_sync.restricted_fingerprint (h) values ($1) on conflict do nothing", [[h] for h in sorted(known)])
    report["fingerprints"] = len(known)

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

    # everything already copied is judged by the same rule: items first, then compiled text
    report["items"] = await enforce.items(target, markers, apply=True)
    removed_by_table = await enforce.compiled(target, markers, apply=True)
    report["compiled_removals"] = removed_by_table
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
