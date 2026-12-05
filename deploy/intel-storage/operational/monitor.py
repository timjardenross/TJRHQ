#!/usr/bin/env python3
"""Health and capacity of the shadow store and of the hosted database. Exit 1 raises the platform's failure alert.

Checks: the store answers; the last synchronisation succeeded and is recent; server disk, memory and swap; hosted database size
against 400, 450 and 480 MB (read with the read-only role). A condition alerts once a day, not on every run.
"""
import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import asyncpg

LEVELS = ((480, "URGENT decision needed: hosted database at or above 480 MB"), (450, "hosted database at or above 450 MB: stop unnecessary new growth"),
          (400, "hosted database at or above 400 MB: accelerate recovery and migration"))


def memory() -> dict:
    info = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    gb = {k: int(v.split()[0]) / 1048576 for k, v in info.items()}
    return {"available_gb": round(gb["MemAvailable"], 1), "swap_used_gb": round(gb["SwapTotal"] - gb["SwapFree"], 1), "swap_total_gb": round(gb["SwapTotal"], 1)}


def stray_scratch(max_age_s: int = 3600) -> list[str]:
    """Restore and rehearsal containers that outlived their run (only a hard kill leaves one)."""
    done = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}} {{.ID}}"], capture_output=True, text=True, check=False)
    stray = []
    for line in done.stdout.splitlines():
        name, ident = line.split()
        if name.startswith(("role-scratch", "intel-seed", "drill-", "intel-rec", "intel-rc", "intel-dev")):
            made = subprocess.run(["docker", "inspect", "-f", "{{.Created}}", ident], capture_output=True, text=True, check=False).stdout[:19]
            if made and time.time() - datetime.fromisoformat(made + "+00:00").timestamp() > max_age_s:
                stray.append(name)
    return stray


async def collect(args) -> tuple[dict, list[str]]:
    problems: list[str] = []
    facts = {"at": datetime.now(timezone.utc).isoformat(), "disk_free_gb": round(shutil.disk_usage("/").free / 1e9), **memory(),
             "load_1m": float(Path("/proc/loadavg").read_text().split()[0])}
    if facts["disk_free_gb"] < 80:
        problems.append("server free disk below 80 GB")
    if facts["available_gb"] < 3:
        problems.append("server memory available below 3 GB")
    if facts["swap_used_gb"] > 0.9 * facts["swap_total_gb"]:
        problems.append("server swap above 90 percent")
    stray = stray_scratch()
    if stray:
        problems.append(f"scratch database containers older than an hour: {', '.join(stray)}")
    try:
        store = await asyncpg.connect(host=args.target_socket, user="postgres", database="intel", timeout=15)
        facts["shadow_mb"] = await store.fetchval("select pg_database_size(current_database())") // 1048576
        last = await store.fetchrow("select finished_at, errors, unsettled, upserted, deleted from intel_sync.run order by id desc limit 1")
        await store.close()
        if last is None:
            problems.append("no synchronisation has completed")
        else:
            facts["last_sync_age_min"] = round((time.time() - last["finished_at"].timestamp()) / 60)
            if facts["last_sync_age_min"] > args.max_sync_age_min:
                problems.append(f"last synchronisation is {facts['last_sync_age_min']} minutes old")
            if json.loads(last["errors"]):
                problems.append("the last synchronisation reported errors")
    except (OSError, asyncpg.PostgresError) as exc:
        problems.append(f"shadow store unavailable: {type(exc).__name__}")
    runs = Path(args.dir) / "sync.jsonl"
    if runs.exists():
        since = time.time() - 86400
        passes = [json.loads(line) for line in runs.read_text().splitlines()[-40:]]
        facts["sync_payload_mb_24h"] = round(sum(p.get("bytes", 0) for p in passes if datetime.fromisoformat(p["started"]).timestamp() > since) / 1048576, 1)
        if facts["sync_payload_mb_24h"] > 60:
            problems.append("synchronisation carried more than 60 MB in 24 hours: egress allowance at risk")
    try:
        hosted = await asyncpg.connect(ssl="require", timeout=20, statement_cache_size=0)
        facts["hosted_mb"] = await hosted.fetchval("select pg_database_size(current_database())") / 1048576
        await hosted.close()
        facts["hosted_mb"] = round(facts["hosted_mb"], 1)
        for level, message in LEVELS:
            if facts["hosted_mb"] >= level:
                problems.append(message)
                break
    except (OSError, asyncpg.PostgresError) as exc:
        problems.append(f"hosted size not read: {type(exc).__name__}")
    return facts, problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--target-socket", default="/var/lib/tjrhq-intel-ops/sock")
    parser.add_argument("--dir", default="/var/lib/tjrhq-intel-ops")
    parser.add_argument("--max-sync-age-min", type=int, default=330)
    args = parser.parse_args()
    facts, problems = asyncio.run(collect(args))
    log, seen = Path(args.dir) / "monitor.jsonl", Path(args.dir) / "alerted.json"
    with log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({**facts, "problems": problems}) + "\n")
    today = facts["at"][:10]
    alerted = json.loads(seen.read_text()) if seen.exists() else {}
    fresh = [p for p in problems if alerted.get(p.split(":")[0]) != today]
    for problem in fresh:
        alerted[problem.split(":")[0]] = today
    seen.write_text(json.dumps(alerted))
    print(json.dumps({**facts, "problems": problems, "alerting": bool(fresh)}))
    return 1 if fresh else 0


if __name__ == "__main__":
    sys.exit(main())
