#!/usr/bin/env python3
"""Final-state domain_registry rows, replayed from the repo's own migrations only (DB decision 3, 8 Dec 2026).

No hosted read: the rows come from replaying, in migration order, every insert into / update of domain_registry in
core/infrastructure/supabase/migrations (PROVENANCE below) on an in-memory SQLite table with the hosted columns. The statements
are executed exactly as written (they use only syntax SQLite shares with PostgreSQL: insert ... on conflict do nothing, ||,
like ... escape). The table DDL is not replayed: the in-memory table has the final column set from the start, which is the same
result because the two later columns (active 0112, critical 0173) are added with constant defaults.

    python3 domain_registry_replay.py           # print the insert block of add_domain_registry.sql
    python3 domain_registry_replay.py --check   # exit 1 if add_domain_registry.sql differs from the replay

LOCAL_ADDITIONS lists rows registered in the local store only. Rows created outside migrations (if any were ever added directly in the hosted database) are not represented: see
add_domain_registry.sql.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = ROOT / "core" / "infrastructure" / "supabase" / "migrations"
TARGET = Path(__file__).resolve().parent / "add_domain_registry.sql"

# Every migration that inserts into or updates domain_registry, in apply order. A test fails if another migration does.
PROVENANCE = ("0071", "0072", "0083", "0112", "0113", "0114", "0116", "0117", "0167", "0170", "0171", "0172", "0173",
              "0174", "0176", "0177", "0180", "0181", "0182", "0188", "0192", "0193", "0227", "0253")
COLUMNS = ("domain_key", "display_name", "category", "expected_cadence_minutes", "grace_period_minutes", "notes", "active",
           "critical")
# Rows registered in the local store only, applied after the migration replay (on conflict do nothing, so a later hosted migration
# that registers the same key wins). content_scoring: the daily 06:15 _content_scoring_job heartbeat (intelligence/scheduler.py,
# CONTENT_INTEL_PUSH_ENABLED, PR 937); unregistered, its heartbeats hit the domain_heartbeats foreign key and the failure alert
# never fires. Same shape as the other daily scheduler jobs (1440 / 240).
LOCAL_ADDITIONS = (
    (
        "insert into domain_registry (domain_key, display_name, category, expected_cadence_minutes, grace_period_minutes, notes)"
        " values ('content_scoring', 'Content Intelligence Scoring', 'job', 1440, 240,"
        " 'intelligence/scheduler.py, daily 06:15 (CONTENT_INTEL_PUSH_ENABLED)') on conflict (domain_key) do nothing"
    ),
)
BEGIN, END = "-- BEGIN replayed rows (domain_registry_replay.py)", "-- END replayed rows"
_DML = re.compile(r"^\s*(insert\s+into|update)\s+(public\.)?domain_registry\b", re.IGNORECASE)


def statements(sql: str) -> list[str]:
    """Split SQL into statements, respecting quotes, comments and dollar quoting. Comments are dropped."""
    out, buf, i, n = [], [], 0, len(sql)
    while i < n:
        c = sql[i]
        if sql.startswith("--", i):
            i = sql.find("\n", i)
            i = n if i < 0 else i
            continue
        if sql.startswith("/*", i):
            i = sql.index("*/", i) + 2
            continue
        if c == "'":
            j = i + 1
            while True:
                j = sql.index("'", j)
                if sql.startswith("''", j):
                    j += 2
                    continue
                break
            buf.append(sql[i:j + 1])
            i = j + 1
            continue
        m = re.match(r"\$[A-Za-z_]*\$", sql[i:])
        if m:
            tag = m.group(0)
            j = sql.index(tag, i + len(tag)) + len(tag)
            buf.append(sql[i:j])
            i = j
            continue
        if c == ";":
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(c)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return [s for s in out if s]


def migration_file(prefix: str) -> Path:
    found = sorted(MIGRATIONS.glob(f"{prefix}_*.sql"))
    if len(found) != 1:
        raise SystemExit(f"expected one migration {prefix}_*.sql, found {len(found)}")
    return found[0]


def registry_dml(path: Path) -> list[str]:
    return [s for s in statements(path.read_text(encoding="utf-8")) if _DML.match(s)]


def replay() -> list[tuple]:
    db = sqlite3.connect(":memory:")
    db.execute("create table domain_registry (domain_key text primary key, display_name text not null, category text not null,"
               " expected_cadence_minutes int not null, grace_period_minutes int not null, notes text,"
               " active boolean not null default true, critical boolean not null default false)")
    for prefix in PROVENANCE:
        for stmt in registry_dml(migration_file(prefix)):
            db.execute(stmt)
    for stmt in LOCAL_ADDITIONS:
        db.execute(stmt)
    query = f"select {', '.join(COLUMNS)} from domain_registry order by domain_key"  # nosec B608 - constant column list, in-memory SQLite
    return db.execute(query).fetchall()


def _lit(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, int):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def insert_block(rows: list[tuple]) -> str:
    lines = [BEGIN, f"insert into public.domain_registry ({', '.join(COLUMNS)}) values"]
    for k, row in enumerate(rows):
        vals = [_lit(v) for v in row[:6]] + [("true" if row[6] else "false"), ("true" if row[7] else "false")]
        lines.append(f"  ({', '.join(vals)})" + ("," if k < len(rows) - 1 else ""))
    lines += ["on conflict (domain_key) do nothing;", END]
    return "\n".join(lines) + "\n"


def current_block() -> str:
    text = TARGET.read_text(encoding="utf-8")
    start, end = text.index(BEGIN), text.index(END) + len(END) + 1
    return text[start:end]


if __name__ == "__main__":
    block = insert_block(replay())
    if "--check" in sys.argv:
        same = current_block() == block
        print("add_domain_registry.sql matches the migration replay" if same else "add_domain_registry.sql DIFFERS from the replay")
        sys.exit(0 if same else 1)
    sys.stdout.write(block)
