#!/usr/bin/env python3
"""Health of the local intelligence store and of the hosted database's capacity. Exit 1 raises the platform's failure alert.

MODE=pre_cutover (default): the hosted-to-local synchronisation still feeds the store, so its freshness, errors and egress are checked.
MODE=post_cutover: the local store is authoritative. The sync checks are not run; local write freshness, the router probe and a check
that the sync timer stays disabled take their place. Both modes: the store answers (socket and SELECT 1); data checksums are on and no
checksum failure or unhealthy container is recorded; the local backup succeeded recently; server disk, memory, swap and stray scratch
containers; the hosted database size against 400, 450 and 480 MB (a capacity check, read with the sync role, so it stays in both modes).
A condition alerts once a day, not on every run. --read-only prints the result and writes no log and no alert state.
"""

import argparse
import asyncio
import http.client
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
from mint_token import mint

MODES = ("pre_cutover", "post_cutover")
CONTAINER = "tjrhq-intel-ops"
ROUTER_PORT = 18430
ROUTER_LOCAL_PROBE = "/rest/v1/intelligence_events?select=event_id&limit=1"  # a local name (local_names.txt)
ROUTER_UNLISTED_PROBE = (
    "/rest/v1/tjrhq_monitor_unlisted_probe"  # in neither list: must be refused with 404
)
SYNC_TIMER = "tjrhq-intel-ops-sync.timer"
SYNC_SERVICE = "tjrhq-intel-ops-sync.service"
PG_SOCKET_FILE = ".s.PGSQL.5432"  # the server socket inside --target-socket, which is the socket directory
BACKUP_STATE = "localintel-backup.json"  # written by localintel_backup.sh only after a successful snapshot
LEVELS = (
    (480, "URGENT decision needed: hosted database at or above 480 MB"),
    (450, "hosted database at or above 450 MB: stop unnecessary new growth"),
    (400, "hosted database at or above 400 MB: accelerate recovery and migration"),
)

Run = Callable[[list[str]], tuple[int, str]]


class LocalError(Exception):
    """A query against the local store failed or could not run."""


def run_cmd(argv: list[str]) -> tuple[int, str]:
    try:
        done = subprocess.run(
            argv, capture_output=True, text=True, check=False, timeout=60
        )
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""
    return done.returncode, done.stdout


def local_sql(run: Run, sql: str) -> str:
    """One read-only statement in the local store, as OS root through peer auth (docker exec -u root)."""
    rc, out = run(
        [
            "docker",
            "exec",
            "-u",
            "root",
            CONTAINER,
            "psql",
            "-U",
            "postgres",
            "-d",
            "intel",
            "-X",
            "-q",
            "-At",
            "-c",
            sql,
        ]
    )
    if rc != 0:
        raise LocalError(f"psql exit {rc}")
    return out.strip()


def is_socket(path: str) -> bool:
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def memory() -> dict:
    info = dict(
        line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines()
    )
    gb = {k: int(v.split()[0]) / 1048576 for k, v in info.items()}
    return {
        "available_gb": round(gb["MemAvailable"], 1),
        "swap_used_gb": round(gb["SwapTotal"] - gb["SwapFree"], 1),
        "swap_total_gb": round(gb["SwapTotal"], 1),
    }


def stray_scratch(run: Run, max_age_s: int = 3600) -> list[str]:
    """Restore and rehearsal containers that outlived their run (only a hard kill leaves one)."""
    _, listing = run(["docker", "ps", "-a", "--format", "{{.Names}} {{.ID}}"])
    stray = []
    for line in listing.splitlines():
        name, ident = line.split()
        if name.startswith(
            (
                "role-scratch",
                "intel-seed",
                "drill-",
                "intel-rec",
                "intel-rc",
                "intel-dev",
            )
        ):
            _, created = run(["docker", "inspect", "-f", "{{.Created}}", ident])
            made = created[:19]
            if (
                made
                and time.time() - datetime.fromisoformat(made + "+00:00").timestamp()
                > max_age_s
            ):
                stray.append(name)
    return stray


def server_checks(run: Run) -> tuple[dict, list[str]]:
    facts = {
        "disk_free_gb": round(shutil.disk_usage("/").free / 1e9),
        **memory(),
        "load_1m": float(Path("/proc/loadavg").read_text().split()[0]),
    }
    problems = []
    if facts["disk_free_gb"] < 80:
        problems.append("server free disk below 80 GB")
    if facts["available_gb"] < 3:
        problems.append("server memory available below 3 GB")
    if facts["swap_used_gb"] > 0.9 * facts["swap_total_gb"]:
        problems.append("server swap above 90 percent")
    stray = stray_scratch(run)
    if stray:
        problems.append(
            f"scratch database containers older than an hour: {', '.join(stray)}"
        )
    return facts, problems


def check_store(run: Run, socket_dir: str) -> tuple[dict, list[str], bool]:
    """(a) The local store is reachable: its socket exists and SELECT 1 answers."""
    if not is_socket(os.path.join(socket_dir, PG_SOCKET_FILE)):
        return (
            {"store_reachable": False},
            ["local store unavailable: socket missing"],
            False,
        )
    try:
        answer = local_sql(run, "select 1")
    except LocalError as exc:
        return (
            {"store_reachable": False},
            [f"local store unavailable: SELECT 1 failed ({exc})"],
            False,
        )
    if answer != "1":
        return (
            {"store_reachable": False},
            ["local store unavailable: SELECT 1 returned an unexpected answer"],
            False,
        )
    return {"store_reachable": True}, [], True


def check_integrity(run: Run) -> tuple[dict, list[str]]:
    """(c) Data checksums are on, no checksum failure is recorded, and the container reports healthy."""
    row = json.loads(
        local_sql(
            run,
            "select row_to_json(t) from (select current_setting('data_checksums') as checksums, "
            "(select coalesce(sum(checksum_failures), 0) from pg_stat_database) as checksum_failures) t",
        )
    )
    _, health = run(["docker", "inspect", "-f", "{{.State.Health.Status}}", CONTAINER])
    facts = {
        "checksums": row["checksums"],
        "checksum_failures": int(row["checksum_failures"]),
        "container_health": health.strip() or "unknown",
    }
    problems = []
    if row["checksums"] != "on":
        problems.append("local store data checksums are not on")
    if facts["checksum_failures"] > 0:
        problems.append(
            f"local store checksum failures recorded: {facts['checksum_failures']}"
        )
    if facts["container_health"] != "healthy":
        problems.append(
            f"local store container not healthy: {facts['container_health']}"
        )
    return facts, problems


def check_writes(
    run: Run, now: float, max_event_min: int, max_note_h: int
) -> tuple[dict, list[str]]:
    """(b) Latest local writes advance while collection runs. Events: collected_at (the write time of a row, set on insert).
    Notes: updated_at. Notes are manual capture and may be idle, so they have their own, longer limit."""
    row = json.loads(
        local_sql(
            run,
            "select row_to_json(t) from (select extract(epoch from (select max(collected_at) from public.intelligence_events)) "
            "as events_epoch, extract(epoch from (select max(updated_at) from public.intelligence_notes)) as notes_epoch) t",
        )
    )
    facts, problems = {}, []
    if row["events_epoch"] is None:
        problems.append("local intelligence_events has no writes")
    else:
        age_min = round((now - float(row["events_epoch"])) / 60)
        facts["events_write_age_min"] = age_min
        if age_min > max_event_min:
            problems.append(
                f"local intelligence writes stale: events {age_min} min old, limit {max_event_min}"
            )
    if row["notes_epoch"] is not None:
        age_h = round((now - float(row["notes_epoch"])) / 3600, 1)
        facts["notes_write_age_h"] = age_h
        if age_h > max_note_h:
            problems.append(
                f"local intelligence writes stale: notes {age_h} h old, limit {max_note_h}"
            )
    return facts, problems


def check_backup(directory: Path, now: float, max_age_h: int) -> tuple[dict, list[str]]:
    """(e) The local store backup last succeeded recently. The state file is written only after a successful snapshot."""
    state = directory / BACKUP_STATE
    try:
        stamp = state.stat().st_mtime
        data = json.loads(state.read_text())
    except FileNotFoundError:
        return {}, ["local store backup never succeeded"]
    except (OSError, ValueError):
        return {}, ["local store backup state unreadable"]
    if not isinstance(data, dict) or "snapshot" not in data:
        return {}, ["local store backup state unreadable: no snapshot"]
    age_h = (now - stamp) / 3600
    facts = {"backup_age_h": round(age_h, 1)}
    problems = (
        [
            f"local store backup stale: last success {age_h:.0f} h ago, limit {max_age_h} h"
        ]
        if age_h > max_age_h
        else []
    )
    return facts, problems


def check_sync_status(run: Run, now: float, max_age_min: int) -> tuple[dict, list[str]]:
    """Pre-cutover only: the last hosted-to-local synchronisation finished recently and without errors."""
    row = local_sql(
        run,
        "select row_to_json(t) from (select extract(epoch from finished_at) as finished_epoch, errors "
        "from intel_sync.run order by id desc limit 1) t",
    )
    if not row:
        return {}, ["no synchronisation has completed"]
    last = json.loads(row)
    age_min = round((now - float(last["finished_epoch"])) / 60)
    problems = []
    if age_min > max_age_min:
        problems.append(
            f"last synchronisation stale: {age_min} minutes old, limit {max_age_min}"
        )
    if last["errors"]:
        problems.append("the last synchronisation reported errors")
    return {"last_sync_age_min": age_min}, problems


def check_sync_payload(runs: Path, now: float) -> tuple[dict, list[str]]:
    """Pre-cutover only: egress carried by the synchronisation in the last 24 hours."""
    if not runs.exists():
        return {}, []
    since = now - 86400
    passes = [json.loads(line) for line in runs.read_text().splitlines()[-40:]]
    mb = round(
        sum(
            p.get("bytes", 0)
            for p in passes
            if datetime.fromisoformat(p["started"]).timestamp() > since
        )
        / 1048576,
        1,
    )
    problems = (
        [
            "synchronisation carried more than 60 MB in 24 hours: egress allowance at risk"
        ]
        if mb > 60
        else []
    )
    return {"sync_payload_mb_24h": mb}, problems


def check_sync_disabled(run: Run) -> tuple[dict, list[str]]:
    """Post-cutover: the hosted-to-local synchronisation stays disabled and not running."""
    _, enabled = run(["systemctl", "is-enabled", SYNC_TIMER])
    _, timer_active = run(["systemctl", "is-active", SYNC_TIMER])
    _, service_active = run(["systemctl", "is-active", SYNC_SERVICE])
    facts = {
        "sync_timer_enabled": enabled.strip(),
        "sync_timer_active": timer_active.strip(),
        "sync_service_active": service_active.strip(),
    }
    running = {"active", "activating"}
    bad = (
        enabled.strip() == "enabled"
        or timer_active.strip() in running
        or service_active.strip() in running
    )
    return facts, [
        "hosted-to-local sync still enabled or running after cutover"
    ] if bad else []


def router_get(path: str, token: str | None) -> int:
    """Status of one GET to the loopback router; 0 when it cannot be reached. The token is sent and never printed."""
    conn = http.client.HTTPConnection("127.0.0.1", ROUTER_PORT, timeout=10)
    try:
        conn.request(
            "GET", path, headers={"authorization": f"Bearer {token}"} if token else {}
        )
        response = conn.getresponse()
        response.read()
        return response.status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        conn.close()


def check_router(
    secret_file: str, http_get: Callable[[str, str | None], int]
) -> tuple[dict, list[str]]:
    """(d) The router serves a local name with a valid local token (200), refuses the same name without one (401), and answers an
    unlisted name with 404. A local read token is minted from the root-only signing secret for this probe only."""
    try:
        token = mint("intel_read", Path(secret_file).read_text().strip(), 1)
    except (OSError, UnicodeDecodeError):
        return {}, ["router probe could not read the local token secret"]
    local, anonymous, unlisted = (
        http_get(ROUTER_LOCAL_PROBE, token),
        http_get(ROUTER_LOCAL_PROBE, None),
        http_get(ROUTER_UNLISTED_PROBE, token),
    )
    facts = {
        "router_local_status": local,
        "router_anonymous_status": anonymous,
        "router_unlisted_status": unlisted,
    }
    problems = []
    if local != 200:
        problems.append(f"router local-name probe failed: status {local}")
    if anonymous != 401:
        problems.append(
            f"router local-name probe without a token failed: status {anonymous}"
        )
    if unlisted != 404:
        problems.append(f"router unlisted-name probe failed: status {unlisted}")
    return facts, problems


async def hosted_size_mb() -> float:
    hosted = await asyncpg.connect(ssl="require", timeout=20, statement_cache_size=0)
    try:
        return (
            await hosted.fetchval("select pg_database_size(current_database())")
            / 1048576
        )
    finally:
        await hosted.close()


async def collect(
    args,
    *,
    run: Run = run_cmd,
    hosted=hosted_size_mb,
    http_get=router_get,
    server=server_checks,
    now: float | None = None,
) -> tuple[dict, list[str]]:
    now = time.time() if now is None else now
    problems: list[str] = []
    facts: dict = {
        "at": datetime.fromtimestamp(now, UTC).isoformat(),
        "mode": args.mode,
    }

    def take(result: tuple[dict, list[str]]) -> None:
        facts.update(result[0])
        problems.extend(result[1])

    def guarded(check, *call_args) -> tuple[dict, list[str]]:
        try:
            return check(*call_args)
        except LocalError as exc:
            return {}, [f"local store query failed: {exc}"]

    take(server(run))
    store_facts, store_problems, reachable = check_store(run, args.target_socket)
    take((store_facts, store_problems))
    take(check_backup(Path(args.dir), now, args.max_backup_age_h))
    if reachable:
        take(guarded(check_integrity, run))
    if args.mode == "pre_cutover":
        if reachable:
            take(guarded(check_sync_status, run, now, args.max_sync_age_min))
        take(check_sync_payload(Path(args.dir) / "sync.jsonl", now))
    else:
        if reachable:
            take(
                guarded(
                    check_writes,
                    run,
                    now,
                    args.max_event_write_age_min,
                    args.max_note_write_age_h,
                )
            )
        take(check_router(args.router_secret, http_get))
        take(check_sync_disabled(run))
    try:
        mb = await hosted()
        facts["hosted_mb"] = round(mb, 1)
        for level, message in LEVELS:
            if facts["hosted_mb"] >= level:
                problems.append(message)
                break
    except (OSError, asyncpg.PostgresError) as exc:
        problems.append(f"hosted size not read: {type(exc).__name__}")
    return facts, problems


def alert_key(problem: str) -> str:
    return problem.split(":")[0]


def fresh_problems(problems: list[str], alerted: dict, today: str) -> list[str]:
    """Problems not yet alerted today. Keys are the text before the first colon, so a changing number never re-alerts."""
    return [p for p in problems if alerted.get(alert_key(p)) != today]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--mode",
        default=os.environ.get("MODE", "pre_cutover"),
        help="pre_cutover or post_cutover (default: $MODE)",
    )
    parser.add_argument(
        "--target-socket",
        default="/var/lib/tjrhq-intel-ops/sock",
        help="socket directory of the local store",
    )
    parser.add_argument("--dir", default="/var/lib/tjrhq-intel-ops")
    parser.add_argument(
        "--max-sync-age-min", type=int, default=330, help="pre_cutover only"
    )
    parser.add_argument(
        "--max-event-write-age-min", type=int, default=240, help="post_cutover only"
    )
    parser.add_argument(
        "--max-note-write-age-h", type=int, default=72, help="post_cutover only"
    )
    parser.add_argument("--max-backup-age-h", type=int, default=30)
    parser.add_argument(
        "--router-secret",
        default="/etc/tjrhq-local-rest/jwt-secret",
        help="root-only signing secret for the router probe",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="print the result; write no monitor log and no alert state",
    )
    args = parser.parse_args(argv)
    if args.mode not in MODES:
        parser.error(f"mode must be one of: {', '.join(MODES)}")
    facts, problems = asyncio.run(collect(args))
    log, seen = Path(args.dir) / "monitor.jsonl", Path(args.dir) / "alerted.json"
    today = facts["at"][:10]
    alerted = json.loads(seen.read_text()) if seen.exists() else {}
    fresh = fresh_problems(problems, alerted, today)
    if not args.read_only:
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({**facts, "problems": problems}) + "\n")
        for problem in fresh:
            alerted[alert_key(problem)] = today
        seen.write_text(json.dumps(alerted))
    print(json.dumps({**facts, "problems": problems, "alerting": bool(fresh)}))
    return 1 if fresh else 0


if __name__ == "__main__":
    sys.exit(main())
