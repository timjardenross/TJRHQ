#!/usr/bin/env python3
"""What can the synchronisation role actually do? Run AS that role: SYNC_PSQL is a psql command line that logs in as it.

Positive: every approved table and column reads. Negative: nothing else reads, nothing writes, inherited and PUBLIC privileges
included (the has_*_privilege functions count both), and the excluded publisher is not visible. Prints names and counts only.
Exit status 1 when any control fails.
"""
import os
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WITHHELD = {"captains_daily_briefs": ["brief_text", "health_snapshot"], "alert_silences": ["reason"]}
USER_SCHEMAS = "nspname not in ('pg_catalog','information_schema') and nspname not like 'pg\\_%'"


def run(sql: str, before: str | None = None) -> tuple[int, str]:
    """``before`` runs first in the same session but its own transaction."""
    commands = [arg for statement in (before, sql) if statement for arg in ("-c", statement)]
    done = subprocess.run([*shlex.split(os.environ["SYNC_PSQL"]), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", *commands],
                          capture_output=True, text=True, check=False)
    return done.returncode, (done.stdout if done.returncode == 0 else done.stderr).strip()


def lines(sql: str) -> list[str]:
    code, out = run(sql)
    if code:
        raise RuntimeError(out[-300:])
    return [x for x in out.splitlines() if x]


def main() -> int:
    approved = [t for t in (HERE / "sync_tables.txt").read_text().split()]
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(("PASS" if ok else "FAIL"), name, ("- " + str(detail)[:300]) if detail != "" else "")

    me = lines("select current_user")[0]
    attributes = lines("select concat_ws(',', rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, rolinherit) from pg_roles where rolname=current_user")[0]
    check("no superuser, createdb, createrole, replication, bypassrls or inherit", attributes == "f,f,f,f,f,f", f"{me}: {attributes}")
    members = lines("select r.rolname from pg_auth_members m join pg_roles r on r.oid=m.roleid join pg_roles u on u.oid=m.member where u.rolname=current_user")
    check("member of no other role", not members, members)

    unreadable = []
    for table in approved:
        columns = "*"
        if table in WITHHELD:
            keep = lines(f"select attname from pg_attribute where attrelid='public.{table}'::regclass and attnum>0 and not attisdropped order by attnum")  # nosec B608 - names from the catalogue and listed files
            columns = ", ".join(c for c in keep if c not in WITHHELD[table])
        code, out = run(f"select {columns} from public.{table} limit 1")  # nosec B608 - names from the catalogue and listed files
        if code:
            unreadable.append(f"{table}: {out[-80:]}")
    check(f"reads all {len(approved)} approved tables", not unreadable, unreadable)
    for table, columns in WITHHELD.items():
        for column in columns:
            code, out = run(f"select {column} from public.{table} limit 1")  # nosec B608 - names from the catalogue and listed files
            check(f"cannot read {table}.{column}", code != 0 and "permission denied" in out)

    readable = lines("select n.nspname||'.'||c.relname from pg_class c join pg_namespace n on n.oid=c.relnamespace where c.relkind in ('r','p','v','m','f') "  # nosec B608 - names from the catalogue and listed files
                     f"and {USER_SCHEMAS} and has_schema_privilege(n.oid,'usage') and (has_table_privilege(c.oid,'select') or has_any_column_privilege(c.oid,'select'))")
    extra = sorted(set(readable) - {f"public.{t}" for t in approved})
    check("reads no other table or view in any schema", not extra, extra)
    writable = lines("select n.nspname||'.'||c.relname from pg_class c join pg_namespace n on n.oid=c.relnamespace where c.relkind in ('r','p','v','m','f') "  # nosec B608 - names from the catalogue and listed files
                     f"and {USER_SCHEMAS} and has_schema_privilege(n.oid,'usage') and (has_table_privilege(c.oid,'insert,update,delete,truncate,references,trigger') "
                     "or has_any_column_privilege(c.oid,'insert,update,references'))")
    check("holds no write privilege on any table or view", not writable, writable)
    check("holds no sequence privilege", not lines(f"select c.relname from pg_class c join pg_namespace n on n.oid=c.relnamespace where {USER_SCHEMAS} and "  # nosec B608 - names from the catalogue and listed files
                                                   "has_schema_privilege(n.oid,'usage') and case when c.relkind='S' then has_sequence_privilege(c.oid,'usage,update,select') "
                                                   "else false end"))
    schemas = lines(f"select nspname from pg_namespace where {USER_SCHEMAS} and has_schema_privilege(oid,'usage') order by 1")  # nosec B608 - names from the catalogue and listed files
    check("no access to authentication, vault, storage, scheduler or archive schemas", not set(schemas) & {"auth", "vault", "storage", "cron", "pgmq", "archive", "realtime"}, schemas)
    check("cannot create objects in any schema or database", not lines(f"select nspname from pg_namespace where {USER_SCHEMAS} and has_schema_privilege(oid,'create')")  # nosec B608 - names from the catalogue and listed files
          and lines("select has_database_privilege(current_database(),'create')") == ["f"])

    functions = lines("select n.nspname||'.'||p.proname||':'||p.prosecdef||':'||(p.prorettype='trigger'::regtype or p.prorettype='event_trigger'::regtype) "  # nosec B608 - names from the catalogue and listed files
                      f"from pg_proc p join pg_namespace n on n.oid=p.pronamespace where {USER_SCHEMAS} and has_schema_privilege(n.oid,'usage') "
                      "and has_function_privilege(p.oid,'execute')")
    definer = sorted({f.split(":")[0] for f in functions if f.endswith(":true:false")})
    check("can call no SECURITY DEFINER function", not definer, definer)
    callable_ = sorted({f.split(":")[0] for f in functions if f.endswith(":false")})
    print("INFO ordinary functions callable through PUBLIC (they run with this role's own rights):", len(callable_), ", ".join(callable_)[:600])

    target = approved[1]
    for verb, sql in (("insert", f"insert into public.{target} default values"), ("update", f"update public.{target} set raw_title=raw_title where false"),  # nosec B608 - names from the catalogue and listed files
                      ("delete", f"delete from public.{target} where false"), ("create table", "create table public.x_probe(i int)"),  # nosec B608 - names from the catalogue and listed files
                      ("create role", "create role x_probe_role"), ("set role", "set role postgres")):
        code, out = run(sql, before="set default_transaction_read_only=off")
        refused = code != 0 and any(w in out for w in ("permission denied", "must be able", "to create role", "CREATEROLE"))
        check(f"{verb} is refused even with the read-only setting switched off", refused, "" if refused else out[-160:] or "it succeeded")
    temp = lines("select has_database_privilege(current_database(),'temporary')")[0]
    print("INFO temporary tables allowed by the database default for every role:", temp)
    large = lines("select has_function_privilege('pg_catalog.lo_create(oid)','execute')")[0]
    print("INFO large objects creatable by the database default for every role (needs the read-only setting switched off):", large)

    visible = lines("select count(*) from public.intelligence_events where canonical_url ilike '%theguardian.com%'")[0]
    by_source = lines("select count(*) from public.intelligence_events e join public.intelligence_source_registry s using (source_id) where s.source_name ilike '%guardian%'")[0]
    signals = lines("select count(*) from public.content_signals where canonical_url ilike '%theguardian.com%'")[0]
    check("the excluded publisher's events and derived rows are invisible", (visible, by_source, signals) == ("0", "0", "0"), f"{visible},{by_source},{signals}")
    print("INFO visible events:", lines("select count(*) from public.intelligence_events")[0])
    print(f"{sum(results)} passed, {len(results) - sum(results)} failed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
