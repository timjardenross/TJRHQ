#!/usr/bin/env python3
"""Bulk load, reconcile, verify and roll back the operational intelligence tables.

Both ends are addressed as a psql command line (SRC_PSQL and DST_PSQL), so the same code works against a restored backup, a live
read-only connection or the local store, and no connection string appears in an argument. Rows travel as COPY streams.

    migrate.py load      source -> target, upsert by primary key (repeat to reconcile incrementally)
    migrate.py verify    counts and ordered per-row digests for every table, identity sets, relationships
    migrate.py rollback  target -> source: only rows that differ, never a quarantined row and never a column that was withheld

Quarantine (publisher exclusion): an event of a quarantined source keeps only what stops it being collected again (identifiers, hash,
address, dates, source). Nothing derived from it is copied. The full record stays only where it already is.
"""
import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# only eligible intelligence notes are ever copied to the local store (note_eligibility.py)
from note_eligibility import ELIGIBLE_SQL

QUARANTINE_NAME = os.environ.get("INTEL_QUARANTINE_NAME", "%guardian%")
QUARANTINE_HOST = os.environ.get("INTEL_QUARANTINE_HOST", "%theguardian.com%")
STUB_TITLE = "[withheld: restricted publisher]"
# columns an identity stub keeps; every other event column is written as its empty value
IDENTITY_COLUMNS = ("event_id", "source_id", "dedup_hash", "canonical_url", "collected_at", "published_at", "created_at", "updated_at",
                    "signal_status", "canonical_signal_id")
# personal data that stays hosted: (table, column) written as NULL in the target and never written back
WITHHELD = {("captains_daily_briefs", "health_snapshot")}
# parents before children (checked again afterwards: foreign keys are not enforced while rows are copied)
ORDER = ["intelligence_source_registry", "alert_sources", "ori_source_documents", "intelligence_briefs", "intelligence_events"]
# tables whose rows hang off an event: rows of a quarantined event are not copied
EVENT_CHILDREN = {"content_signals": ["event_id"], "signal_corroboration": ["signal_id", "corroborating_signal_id"],
                  "signal_escalation_history": ["signal_id"], "intelligence_event_validation": ["event_id"],
                  "watchlist_tracking": ["event_id"], "intelligence_notes": ["event_id"]}


class Db:
    def __init__(self, env: str):
        command = os.environ.get(env)
        if not command:
            raise SystemExit(f"{env} is not set")
        self.command = shlex.split(command)

    def run(self, sql: str, *, stdin: bytes | None = None) -> bytes:
        """One psql session. With ``stdin`` the SQL is passed as -c and the bytes feed COPY FROM STDIN."""
        args = [*self.command, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"]
        args += ["-c", sql] if stdin is not None else ["-f", "-"]
        done = subprocess.run(args, input=stdin if stdin is not None else sql.encode(), capture_output=True, check=False)
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace")[-600:])
        return done.stdout

    def rows(self, sql: str) -> list[list[str]]:
        return [line.split("\x1f") for line in self.run("\\pset fieldsep '\x1f'\nset timezone='UTC';\n" + sql).decode().splitlines() if line]


def tables() -> list[str]:
    listed = [t for t in (HERE / "tables.txt").read_text().split() if t]
    return ORDER + [t for t in listed if t not in ORDER]


def shape(db: Db, table: str) -> tuple[list[tuple[str, str]], list[str]]:
    columns = db.rows(f"select a.attname, format_type(a.atttypid,a.atttypmod) from pg_attribute a where a.attrelid=to_regclass('public.{table}') "  # nosec B608 - names come from the catalogue and tables.txt
                      "and a.attnum>0 and not a.attisdropped and a.attgenerated='' order by a.attnum;")
    key = db.rows(f"select a.attname from pg_index i join pg_attribute a on a.attrelid=i.indrelid and a.attnum=any(i.indkey) "  # nosec B608 - names come from the catalogue and tables.txt
                  f"where i.indrelid=to_regclass('public.{table}') and i.indisprimary order by array_position(i.indkey::int[], a.attnum::int);")
    return [(c[0], c[1]) for c in columns], [k[0] for k in key]


def generated_always(db: Db, table: str) -> set[str]:
    """Identity columns PostgreSQL only lets an insert set (with OVERRIDING SYSTEM VALUE), never an update."""
    return {r[0] for r in db.rows(f"select attname from pg_attribute where attrelid=to_regclass('public.{table}') and attidentity='a';")}  # nosec B608 - names come from the catalogue and tables.txt


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def quarantined_events() -> str:
    """A subquery naming the event ids that must not be carried in full."""
    return ("select e.event_id from public.intelligence_events e left join public.intelligence_source_registry s using (source_id) "  # nosec B608 - names come from the catalogue and tables.txt
            f"where coalesce(s.source_name,'') ilike {lit(QUARANTINE_NAME)} or coalesce(e.canonical_url,'') ilike {lit(QUARANTINE_HOST)}")


def stub_value(column: str, kind: str, not_null: bool) -> str:
    if column == "raw_title":
        return lit(STUB_TITLE)
    if column == "suppressed":          # a stub is never shown
        return "true"
    if column == "suppression_reason":
        return lit("restricted publisher: identity kept only to prevent re-collection")
    if not not_null:
        return f"null::{kind}"
    empty = {"boolean": "false", "jsonb": "'{}'", "json": "'{}'", "integer": "0", "numeric": "0", "double precision": "0", "bigint": "0",
             "smallint": "0", "real": "0"}
    base = kind.split("(")[0]
    if base.endswith("[]"):
        return f"'{{}}'::{kind}"
    if base in empty:
        return f"{empty[base]}::{kind}"
    return f"t.{q(column)}"          # a required text or enum is a classification label, not publisher text


def projection(src: Db, table: str, columns: list[tuple[str, str]]) -> str:
    """The SELECT that defines what the target should hold. Loading and verifying both read the source through it."""
    required = {r[0] for r in src.rows(f"select attname from pg_attribute where attrelid=to_regclass('public.{table}') and attnotnull and attnum>0;")}  # nosec B608 - names come from the catalogue and tables.txt
    out = []
    for column, kind in columns:
        if (table, column) in WITHHELD:
            out.append(f"null::{kind} as {q(column)}")
        elif table == "intelligence_events" and column not in IDENTITY_COLUMNS:
            out.append(f"case when x.event_id is null then t.{q(column)} else {stub_value(column, kind, column in required)} end as {q(column)}")
        else:
            out.append(f"t.{q(column)}")
    sql = f"select {', '.join(out)} from public.{q(table)} t"  # nosec B608 - names come from the catalogue and tables.txt
    names = {c for c, _ in columns}
    if table == "intelligence_events":
        sql += f" left join ({quarantined_events()}) x on x.event_id=t.event_id"
    tests = []
    if table in EVENT_CHILDREN:
        tests += [f"(t.{q(c)} is null or t.{q(c)} not in ({quarantined_events()}))" for c in EVENT_CHILDREN[table] if c in names]
        if "canonical_url" in names:          # a derived row can carry the publisher's address while hanging off another event
            tests.append(f"coalesce(t.canonical_url,'') not ilike {lit(QUARANTINE_HOST)}")
    if table == "intelligence_notes":         # personal and non-eligible notes stay hosted (note_eligibility.py)
        tests.append(f"({ELIGIBLE_SQL})")
    if tests:
        sql += " where " + " and ".join(tests)
    return sql


def column_list(columns) -> str:
    return ", ".join(q(c) for c, _ in columns)


def digest(db: Db, select: str, key: list[str]) -> tuple[int, str]:
    """Row count and one digest over the per-row digests in primary-key order. UTC, so equal instants read equally."""
    order = ", ".join(f"d.{q(k)}::text collate \"C\"" for k in key)
    out = db.run(f"set timezone='UTC'; set extra_float_digits=3;\ncopy (select md5(row_to_json(d)::text) from ({select}) d order by {order}) to stdout;\n")  # nosec B608 - names come from the catalogue and tables.txt
    return out.count(b"\n"), hashlib.sha256(out).hexdigest()


def load_table(src: Db, dst: Db, table: str) -> dict:
    columns, key = shape(src, table)
    if not columns:
        return {"table": table, "status": "absent in source"}
    target, _ = shape(dst, table)
    if [c for c, _ in target] != [c for c, _ in columns] or not key:
        extra = sorted({c for c, _ in columns} ^ {c for c, _ in target})
        if extra or not key:
            raise RuntimeError(f"{table}: source and target differ in columns {extra} or it has no primary key; refusing to load")
    names = column_list(columns)
    data = src.run(f"set timezone='UTC'; set extra_float_digits=3;\ncopy (select {names} from ({projection(src, table, columns)}) p) to stdout;\n")  # nosec B608 - names come from the catalogue and tables.txt
    fixed = set(key) | generated_always(dst, table)
    updates = ", ".join(f"{q(c)}=excluded.{q(c)}" for c, _ in columns if c not in fixed)
    conflict = ", ".join(q(k) for k in key)
    action = (f"do update set {updates} where md5(row({', '.join('t.' + q(c) for c, _ in columns)})::text) "  # nosec B608 - names come from the catalogue and tables.txt
              f"is distinct from md5(row({', '.join('excluded.' + q(c) for c, _ in columns)})::text)") if updates else "do nothing"
    # replica mode: history triggers must not rewrite copied rows, and order inside a self-referencing table cannot be guaranteed
    sql = (f"set session_replication_role=replica; set timezone='UTC';\n"
           f"create temp table incoming (like public.{q(table)} including defaults);\n"
           f"copy incoming ({names}) from stdin;\n")
    merge = (f"with done as (insert into public.{q(table)} as t ({names}) overriding system value select {names} from incoming "  # nosec B608 - names come from the catalogue and tables.txt
             f"on conflict ({conflict}) {action} returning 1) select count(*) from done;\n")
    script = sql.encode() + data + b"\\.\n" + merge.encode()
    args = [*dst.command, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "--single-transaction", "-f", "-"]
    done = subprocess.run(args, input=script, capture_output=True, check=False)
    if done.returncode:
        raise RuntimeError(f"{table}: {done.stderr.decode(errors='replace')[-600:]}")
    return {"table": table, "read": data.count(b"\n"), "written": int(done.stdout.decode().strip().splitlines()[-1])}


def orphans(db: Db) -> dict[str, int]:
    """Every single-column foreign key checked by query, because rows were copied with enforcement off."""
    fks = db.rows("select c.conrelid::regclass, a.attname, c.confrelid::regclass, b.attname, c.conname from pg_constraint c "
                  "join pg_attribute a on a.attrelid=c.conrelid and a.attnum=c.conkey[1] join pg_attribute b on b.attrelid=c.confrelid and b.attnum=c.confkey[1] "
                  "where c.contype='f' and c.connamespace='public'::regnamespace and array_length(c.conkey,1)=1;")
    found = {}
    for child, column, parent, parent_column, name in fks:
        count = int(db.rows(f"select count(*) from {child} c where c.{q(column)} is not null and not exists "  # nosec B608 - names come from the catalogue and tables.txt
                            f"(select 1 from {parent} p where p.{q(parent_column)}=c.{q(column)});")[0][0])
        if count:
            found[name] = count
    return found


def verify(src: Db, dst: Db) -> dict:
    report = {"tables": {}, "differences": []}
    for table in tables():
        columns, key = shape(src, table)
        if not columns:
            continue
        want = digest(src, projection(src, table, columns), key)
        have = digest(dst, f"select {column_list(columns)} from public.{q(table)} t", key)  # nosec B608 - names come from the catalogue and tables.txt
        report["tables"][table] = {"source_rows": want[0], "target_rows": have[0], "digest_equal": want[1] == have[1]}
        if want != have:
            report["differences"].append(table)
    for label, expression in (("event_ids", "event_id::text"), ("dedup_hashes", "dedup_hash")):
        sql = f"select md5(coalesce(string_agg({expression}, ',' order by {expression} collate \"C\"),'')), count({expression}), count(distinct {expression}) from public.intelligence_events;"  # nosec B608 - names come from the catalogue and tables.txt
        a, b = src.rows(sql)[0], dst.rows(sql)[0]
        report[label] = {"equal": a == b, "count": int(b[1]), "distinct": int(b[2])}
        if a != b:
            report["differences"].append(label)
    report["orphans_source"], report["orphans_target"] = orphans(src), orphans(dst)
    report["quarantined_events"] = int(src.rows(f"select count(*) from ({quarantined_events()}) x;")[0][0])  # nosec B608 - names come from the catalogue and tables.txt
    return report


def takedowns(src: Db, dst: Db, apply: bool) -> list[dict]:
    """Records taken down since cutover must not survive in the old authority either. Only the takedown ledger drives this: a row
    merely missing locally is never deleted there. A dependency that refuses the delete stops the rollback with its name."""
    if dst.rows("select to_regclass('public.intel_deleted') is not null;")[0][0] != "t":
        return []
    ids = [r[0] for r in dst.rows("select event_id from public.intel_deleted order by 1;")]
    if not ids:
        return []
    listed = f"select value::uuid from json_array_elements_text({lit(json.dumps(ids))}::json)"  # nosec B608 - names from the catalogue and listed files
    there = int(src.rows(f"select count(*) from public.intelligence_events where event_id in ({listed});")[0][0])  # nosec B608 - names from the catalogue and listed files
    entry = {"table": "takedowns", "recorded": len(ids), "still_in_old": there, "deleted": 0}
    if there and apply:
        entry["deleted"] = int(src.rows(f"with gone as (delete from public.intelligence_events where event_id in ({listed}) returning 1) "  # nosec B608 - names from the catalogue and listed files
                                        "select count(*) from gone;")[0][0])
    return [entry]


def rollback(src: Db, dst: Db, apply: bool) -> list[dict]:
    """Replay into the old authority what only the local store has. Rows are compared by digest; nothing is ever deleted there."""
    out = takedowns(src, dst, apply)
    for table in tables():
        columns, key = shape(dst, table)
        if not columns or not shape(src, table)[0]:
            continue
        kept = [c for c in columns if (table, c[0]) not in WITHHELD]
        names, keys = column_list(kept), ", ".join(q(k) for k in key)

        def row_digests(db: Db, select: str, keys=keys, names=names) -> dict[str, str]:
            text = db.run(f"set timezone='UTC'; set extra_float_digits=3;\ncopy (select row({keys})::text, md5(row({names})::text) from ({select}) d) to stdout;\n")  # nosec B608 - names come from the catalogue and tables.txt
            return dict(line.rsplit("\t", 1) for line in text.decode().splitlines())

        old = row_digests(src, projection(src, table, columns))
        new = row_digests(dst, f"select {column_list(columns)} from public.{q(table)}")  # nosec B608 - names come from the catalogue and tables.txt
        skip = set()
        if table == "intelligence_events":
            text = src.run(f"copy (select row({keys})::text from public.{q(table)} where event_id in ({quarantined_events()})) to stdout;\n")  # nosec B608 - names come from the catalogue and tables.txt
            skip = set(text.decode().splitlines())
        # a row that was withheld, redacted or never synchronised here must never replace the original there
        lowered = "lower(row_to_json(t)::text)"
        marked = dst.run(f"copy (select row({keys})::text from public.{q(table)} t where {lowered} like '%[withheld: %' "  # nosec B608 - names from the catalogue and listed files
                         f"or {lowered} like '%\"withheld\": \"restricted publisher\"%' or {lowered} like '%\"withheld\":\"restricted publisher\"%' "  # nosec B608 - names from the catalogue and listed files
                         f"or {lowered} like '%[not synchronised]%') to stdout;\n")  # nosec B608 - names from the catalogue and listed files
        skip |= set(marked.decode().splitlines())
        changed = sorted(k for k, v in new.items() if old.get(k) != v and k not in skip)
        entry = {"table": table, "only_local": sum(k not in old for k in changed), "changed": sum(k in old for k in changed), "written": 0}
        if changed and apply:
            data = dst.run(f"set timezone='UTC'; set extra_float_digits=3;\ncopy (select {names} from public.{q(table)} where row({keys})::text in "  # nosec B608 - names come from the catalogue and tables.txt
                           f"(select value from json_array_elements_text({lit(json.dumps(changed))}::json))) to stdout;\n")
            fixed = set(key) | generated_always(src, table)
            updates = ", ".join(f"{q(c)}=excluded.{q(c)}" for c, _ in kept if c not in fixed)
            action = f"do update set {updates}" if updates else "do nothing"  # nosec B608 - names come from the catalogue and tables.txt
            script = (f"set session_replication_role=replica; set timezone='UTC';\ncreate temp table incoming (like public.{q(table)} including defaults);\n"
                      f"copy incoming ({names}) from stdin;\n").encode() + data + b"\\.\n" + (
                f"with done as (insert into public.{q(table)} ({names}) overriding system value select {names} from incoming "  # nosec B608 - names come from the catalogue and tables.txt
                f"on conflict ({keys}) {action} returning 1) select count(*) from done;\n").encode()
            done = subprocess.run([*src.command, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "--single-transaction", "-f", "-"],
                                  input=script, capture_output=True, check=False)
            if done.returncode:
                raise RuntimeError(f"rollback {table}: {done.stderr.decode(errors='replace')[-600:]}")
            entry["written"] = int(done.stdout.decode().strip().splitlines()[-1])
        if changed:
            out.append(entry)
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=["load", "verify", "rollback"])
    parser.add_argument("--apply", action="store_true", help="rollback only: write (default is a dry run)")
    args = parser.parse_args(argv)
    src, dst = Db("SRC_PSQL"), Db("DST_PSQL")
    if args.command == "load":
        for table in tables():
            print(json.dumps(load_table(src, dst, table)), flush=True)
        return 0
    if args.command == "verify":
        report = verify(src, dst)
        print(json.dumps(report, indent=1))
        return 1 if report["differences"] or set(report["orphans_target"]) - set(report["orphans_source"]) else 0
    print(json.dumps(rollback(src, dst, args.apply), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
