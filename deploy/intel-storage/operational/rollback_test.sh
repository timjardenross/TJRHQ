#!/bin/bash
# The rollback path end to end on SYNTHETIC, marker-tagged rows only (RBTEST-20261205), in a throwaway server with no network.
#   rollback_test.sh ADMIN_DIR
# ADMIN_DIR holds 01-rollback-role.sql and 09-rollback-minimum-grants.sql. HOSTED_ROLE_SQL (default: beside this script) is
# hosted_rollback_role.sql, the file that creates the role. They are applied to scratch copies of the hosted database.
# Nothing here connects to hosted, to the live store or to a backup job. Both branches run: superuser (replica mode) and the
# least-privilege role (no replica mode, refusals instead of bypass). The role is NOLOGIN again, and its connection is refused, at the end.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd); admin=$1
IMG=pgvector/pgvector@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd
W=$(mktemp -d /var/tmp/intel-rb.XXXXXX); mkdir "$W/sock"
C=intel-rb-test-$$   # unique per run: a second run must not remove this run's container
trap '[ -n "${KEEP:-}" ] || docker rm -fv $C >/dev/null 2>&1; [ -n "${KEEP:-}" ] || rm -rf "$W"' EXIT INT TERM HUP
export PYTHONDONTWRITEBYTECODE=1
docker run -d --name $C --network none --tmpfs /var/lib/postgresql/data:rw,size=1g --cpus 1.5 --memory 1g -v "$W/sock":/var/run/postgresql \
  -e POSTGRES_HOST_AUTH_METHOD=trust $IMG >/dev/null || exit 1
for _ in $(seq 1 60); do docker exec $C pg_isready -U postgres -q && sleep 3 && docker exec $C pg_isready -U postgres -q && break; sleep 1; done
P() { docker exec -i $C psql -U postgres -X -q -At -v ON_ERROR_STOP=1 "$@"; }
R() { docker exec -i $C psql -U intel_rollback -X -q -At -v ON_ERROR_STOP=1 "$@"; }
pass=0; fail=0
check() { if [ "$2" = "$3" ]; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1: got '$2' want '$3'"; fail=$((fail+1)); fi; }
# python helpers over migrate.py JSON output (plain files in $W)
# a table missing from the plan reads as an empty entry, so the check fails with a value instead of a traceback
pyq() { python3 -I -c 'import json,sys,collections; d=json.load(open(sys.argv[1])); e=collections.defaultdict(dict, {x["table"]: x for x in d}); print(eval(sys.argv[2], {"d": d, "e": e}))' "$1" "$2"; }
digest() { P -d "$1" -c "select md5(coalesce(string_agg(d, ',' order by d), '')) from (select md5(row_to_json(x)::text) d from ($2) x) y" 2>/dev/null; }
denied() { if "$@" >/dev/null 2>&1; then echo allowed; else echo denied; fi; }

# 1. hosted stand-in and local store, built as bulk_load_test.sh builds them
P -c "create database hosted" -c "create database intel template template0" || exit 1
for db in hosted intel; do
  if [ $db = hosted ]; then P -d $db < "$here/stubs.sql" >/dev/null 2>&1
  else sed '/^create role/d' "$here/stubs.sql" | P -d $db >/dev/null 2>&1; fi
  P -d $db -c "create schema if not exists public" >/dev/null 2>&1
  sed '/^CREATE SCHEMA public;/d' "$here/schema.sql" | P -d $db --single-transaction >/dev/null || { echo "schema failed on $db"; exit 1; }
done
P -d intel < "$here/roles.sql" >/dev/null || { echo "roles failed"; exit 1; }
P -d intel < "$here/search.sql" >/dev/null || { echo "search failed"; exit 1; }
P -d intel < "$here/sync_state.sql" >/dev/null || { echo "sync_state failed"; exit 1; }
# hosted policies that exist on the live alert_sites table (0240_alert_sites.sql): row security on, authenticated read
P -d hosted >/dev/null <<'SQL' || { echo "hosted policies failed"; exit 1; }
alter table alert_sites enable row level security;
create policy alert_sites_read on alert_sites for select to authenticated using (true);
SQL
# the rollback role as hosted_rollback_role.sql creates it (throwaway verifier; the role stays NOLOGIN)
P -d hosted -v verifier='SCRAM-SHA-256$4096:c2NyYXRjaHNhbHQ=$c2NyYXRjaGtleQ==:c2NyYXRjaHNpZw==' < "${HOSTED_ROLE_SQL:-$here/hosted_rollback_role.sql}" >/dev/null || { echo "role file failed"; exit 1; }
# the admin package: 01 section A (stop before the login step), then 09
sed '/^-- B. LOGIN STEP/,$d' "$admin/01-rollback-role.sql" | P -d hosted >/dev/null || { echo "01 section A failed"; exit 1; }
P -d hosted < "$admin/09-rollback-minimum-grants.sql" >/dev/null || { echo "09 failed"; exit 1; }

# 2. marker fixtures, identical rows on both sides (every timestamp is explicit, so digests can match)
P -d hosted >/dev/null <<'SQL' || { echo "hosted fixture failed"; exit 1; }
insert into intelligence_source_registry (source_id, source_name, category, priority_rank, url, source_type, jurisdiction, source_ref, created_at, updated_at)
values ('5e7e5000-0000-4000-8000-000000000001','RBTEST-20261205 source','regulatory',1,'https://rbtest.example/','rss','AU','RBTEST-20261205','2026-12-01 00:00+00','2026-12-01 00:00+00');
insert into intelligence_events (event_id, source_id, raw_title, raw_summary, canonical_url, dedup_hash, collected_at, published_at) values
 ('5e7e5000-0000-4000-8000-0000000000a1','5e7e5000-0000-4000-8000-000000000001','RBTEST same','RBTEST same text','https://rbtest.example/a1','RBTEST-20261205-S','2026-12-01 00:00+00','2026-12-01 00:00+00'),
 ('5e7e5000-0000-4000-8000-0000000000a2','5e7e5000-0000-4000-8000-000000000001','RBTEST changed','RBTEST summary before','https://rbtest.example/a2','RBTEST-20261205-C','2026-12-01 00:00+00','2026-12-01 00:00+00'),
 ('5e7e5000-0000-4000-8000-0000000000a3','5e7e5000-0000-4000-8000-000000000001','RBTEST hosted only','RBTEST not local','https://rbtest.example/a3','RBTEST-20261205-H','2026-12-01 00:00+00','2026-12-01 00:00+00'),
 ('5e7e5000-0000-4000-8000-0000000000a4','5e7e5000-0000-4000-8000-000000000001','RBTEST taken down','RBTEST takedown','https://rbtest.example/a4','RBTEST-20261205-T','2026-12-01 00:00+00','2026-12-01 00:00+00');
insert into alert_sites (id, site_type, name, classification, address, suburb, state, postcode, priority, geocode_quality, active, created_at, updated_at)
values ('5e7e5000-0000-4000-8000-0000000000b1','Office','RBTEST-20261205 site','RBTEST','1 Test Street','Testville','NSW','2000','Tier 3','none',true,'2026-12-01 00:00+00','2026-12-01 00:00+00');
SQL
# the local copy of the same rows (a3 and a4 are not local: a4 is taken down, a3 is missing locally)
P -d intel >/dev/null <<'SQL' || { echo "local fixture failed"; exit 1; }
insert into intelligence_source_registry (source_id, source_name, category, priority_rank, url, source_type, jurisdiction, source_ref, created_at, updated_at)
values ('5e7e5000-0000-4000-8000-000000000001','RBTEST-20261205 source','regulatory',1,'https://rbtest.example/','rss','AU','RBTEST-20261205','2026-12-01 00:00+00','2026-12-01 00:00+00');
insert into intelligence_events (event_id, source_id, raw_title, raw_summary, canonical_url, dedup_hash, collected_at, published_at) values
 ('5e7e5000-0000-4000-8000-0000000000a1','5e7e5000-0000-4000-8000-000000000001','RBTEST same','RBTEST same text','https://rbtest.example/a1','RBTEST-20261205-S','2026-12-01 00:00+00','2026-12-01 00:00+00'),
 ('5e7e5000-0000-4000-8000-0000000000a2','5e7e5000-0000-4000-8000-000000000001','RBTEST changed','RBTEST summary before','https://rbtest.example/a2','RBTEST-20261205-C','2026-12-01 00:00+00','2026-12-01 00:00+00');
insert into alert_sites (id, site_type, name, classification, address, suburb, state, postcode, priority, geocode_quality, active, created_at, updated_at)
values ('5e7e5000-0000-4000-8000-0000000000b1','Office','RBTEST-20261205 site','RBTEST','1 Test Street','Testville','NSW','2000','Tier 3','none',true,'2026-12-01 00:00+00','2026-12-01 00:00+00');
insert into intel_deleted (event_id, dedup_hash, reason) values ('5e7e5000-0000-4000-8000-0000000000a4','RBTEST-20261205-T','RBTEST takedown');
SQL
# base state is the template for every scenario
P -c "create database hosted_base template hosted" -c "create database intel_base template intel" || { echo "template failed"; exit 1; }
# the scenario changes, applied on the local side of each scenario only
local_changes_events="update intelligence_events set raw_summary='RBTEST summary after' where dedup_hash='RBTEST-20261205-C';
insert into intelligence_events (event_id, source_id, raw_title, raw_summary, canonical_url, dedup_hash, collected_at)
 values ('5e7e5000-0000-4000-8000-0000000000a5','5e7e5000-0000-4000-8000-000000000001','RBTEST local only','RBTEST local','https://rbtest.example/a5','RBTEST-20261205-L','2026-12-05 09:00+00');"
echo "fixtures ready"

# 3. the role, for the rollback connection only during the test window
P -c "alter role intel_rollback login" >/dev/null
check "window open: role may log in" "$(P -c "select rolcanlogin from pg_roles where rolname='intel_rollback'")" t
check "window open: role connects (so the refusals below are real)" "$(R -d hosted -c "select 1" >/dev/null 2>&1 && echo yes)" yes
echo "== role attributes (window open)"
attr=$(P -d hosted -c "select concat_ws(',', rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication, rolinherit) from pg_roles where rolname='intel_rollback'")
check "role has no superuser, bypassrls, createdb, createrole, replication or inherit" "$attr" "f,f,f,f,f,f"
check "role cannot set replica mode" "$(denied R -d hosted -c "set session_replication_role=replica")" "denied"
check "role cannot read health_snapshot" "$(denied R -d hosted -c "select health_snapshot from public.captains_daily_briefs limit 1")" "denied"
check "role cannot write alert_sites" "$(denied R -d hosted -c "update public.alert_sites set priority=priority")" "denied"
check "role cannot read intelligence_notes" "$(denied R -d hosted -c "select 1 from public.intelligence_notes")" "denied"

run_rb() { # scenario hosted local -> migrate as the role, writes $W/<scenario>.dry.json etc
  SRC_PSQL="docker exec -i $C psql -U intel_rollback -d $2" DST_PSQL="docker exec -i $C psql -U postgres -d $3" \
    timeout 900 python3 -B "$here/migrate.py" rollback > "$W/$1.dry.json" 2> "$W/$1.dry.err"; echo $? > "$W/$1.dry.rc"
}
run_rb_apply() { # scenario hosted local [extra flags]
  local s=$1 h=$2 l=$3; shift 3
  SRC_PSQL="docker exec -i $C psql -U intel_rollback -d $h" DST_PSQL="docker exec -i $C psql -U postgres -d $l" \
    timeout 900 python3 -B "$here/migrate.py" rollback --apply "$@" > "$W/$s.apply.json" 2> "$W/$s.apply.err"; echo $? > "$W/$s.apply.rc"
}
run_su_apply() { # scenario hosted local -> as superuser
  local s=$1 h=$2 l=$3
  SRC_PSQL="docker exec -i $C psql -U postgres -d $h" DST_PSQL="docker exec -i $C psql -U postgres -d $l" \
    timeout 900 python3 -B "$here/migrate.py" rollback --apply > "$W/$s.apply.json" 2> "$W/$s.apply.err"; echo $? > "$W/$s.apply.rc"
}
run_su_dry() {
  local s=$1 h=$2 l=$3
  SRC_PSQL="docker exec -i $C psql -U postgres -d $h" DST_PSQL="docker exec -i $C psql -U postgres -d $l" \
    timeout 900 python3 -B "$here/migrate.py" rollback > "$W/$s.dry.json" 2> "$W/$s.dry.err"; echo $? > "$W/$s.dry.rc"
}
mk() { P -c "create database $1 template hosted_base" >/dev/null && P -c "create database $2 template intel_base" >/dev/null; }

echo "== S1 happy path, least-privilege role"
mk s1rb_h s1rb_l; P -d s1rb_l -c "$local_changes_events" >/dev/null || { echo "S1 local fixture failed"; exit 1; }
run_rb s1rb s1rb_h s1rb_l
check "dry run exit" "$(cat $W/s1rb.dry.rc)" 0
check "dry run: takedown ledger, one entry, still in old" "$(pyq $W/s1rb.dry.json "e['takedowns']['still_in_old']")" 1
check "dry run: one local-only and one changed event" "$(pyq $W/s1rb.dry.json "(e['intelligence_events']['only_local'], e['intelligence_events']['changed'])")" "(1, 1)"
check "dry run: no other table differs" "$(pyq $W/s1rb.dry.json "sorted(k for k,v in e.items() if k not in ('intelligence_events','takedowns') and (v.get('only_local') or v.get('changed')))")" "[]"
check "dry run: writes nothing (takedown still on the stand-in)" "$(P -d s1rb_h -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-T'")" 1
run_rb_apply s1rb s1rb_h s1rb_l
check "apply exit" "$(cat $W/s1rb.apply.rc)" 0
check "apply: takedown deleted on hosted" "$(pyq $W/s1rb.apply.json "e['takedowns']['deleted']")" 1
check "apply: events written" "$(pyq $W/s1rb.apply.json "e['intelligence_events']['written']")" 2
# every post-apply check reads the scenario database the apply wrote to (s1rb_h), never the untouched hosted template
check "takedown row gone on the stand-in" "$(P -d s1rb_h -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-T'")" 0
check "hosted-only row (missing locally) survives" "$(P -d s1rb_h -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-H'")" 1
check "local-only row replayed" "$(P -d s1rb_h -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-L'")" 1
check "changed row replayed" "$(P -d s1rb_h -c "select raw_summary from intelligence_events where dedup_hash='RBTEST-20261205-C'")" "RBTEST summary after"
check "template untouched by the apply (takedown still in hosted)" "$(P -d hosted -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-T'")" 1
run_rb s1rb_after s1rb_h s1rb_l
check "reconcile: second dry run has no differing row" "$(pyq $W/s1rb_after.dry.json "sum(v.get('only_local',0)+v.get('changed',0) for v in e.values())")" 0
check "reconcile: digests of the marker event rows equal (role-side hosted vs local)" \
  "$(digest s1rb_h "select * from intelligence_events where event_id in ('5e7e5000-0000-4000-8000-0000000000a1','5e7e5000-0000-4000-8000-0000000000a2','5e7e5000-0000-4000-8000-0000000000a5')")" \
  "$(digest s1rb_l "select * from intelligence_events where event_id in ('5e7e5000-0000-4000-8000-0000000000a1','5e7e5000-0000-4000-8000-0000000000a2','5e7e5000-0000-4000-8000-0000000000a5')")"

echo "== S1su same data, superuser (replica mode branch)"
mk s1su_h s1su_l; P -d s1su_l -c "$local_changes_events" >/dev/null || { echo "S1su local fixture failed"; exit 1; }
run_su_dry s1su s1su_h s1su_l
check "superuser dry run has the same plan as the role" "$(cat $W/s1su.dry.json | python3 -I -c 'import json,sys; print(json.dumps(json.load(sys.stdin),sort_keys=True))')" "$(cat $W/s1rb.dry.json | python3 -I -c 'import json,sys; print(json.dumps(json.load(sys.stdin),sort_keys=True))')"
run_su_apply s1su s1su_h s1su_l
check "superuser apply exit" "$(cat $W/s1su.apply.rc)" 0
check "superuser apply: same counts" "$(pyq $W/s1su.apply.json "(e['takedowns']['deleted'], e['intelligence_events']['written'])")" "(1, 2)"

echo "== S2 alert_sites differs: read-only, refused, nothing written"
mk s2rb_h s2rb_l; P -d s2rb_l -c "$local_changes_events update alert_sites set priority='Tier 1' where name='RBTEST-20261205 site';" >/dev/null || { echo "S2 local fixture failed"; exit 1; }
run_rb s2rb s2rb_h s2rb_l
check "dry run shows alert_sites blocked for lack of UPDATE" "$(pyq $W/s2rb.dry.json "e['alert_sites']['blocked']")" "the rollback role has no UPDATE"
run_rb_apply s2rb s2rb_h s2rb_l
check "apply refused exit" "$(cat $W/s2rb.apply.rc)" 2
check "apply refusal names the table" "$(grep -c 'alert_sites: the rollback role has no UPDATE' $W/s2rb.apply.err)" 1
check "no event written on refusal (takedown still there)" "$(P -d s2rb_h -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-T'")" 1
check "no local-only event written on refusal" "$(P -d s2rb_h -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-L'")" 0

echo "== S3 trigger-guarded table: role refused, superuser replays without the trigger rewriting the row"
# id is GENERATED ALWAYS, so the fixture must say OVERRIDING SYSTEM VALUE (without it the insert failed and no product was ever local)
local_product="insert into intelligence_products (id, product_key, generated_for, as_of, title, summary, sections, body_md) overriding system value values (920501,'recurring_provider','2026-12-05','2026-12-05 00:00+00','RBTEST-20261205 product','RBTEST summary','{}','RBTEST body');"
mk s3rb_h s3rb_l; P -d s3rb_l -c "$local_changes_events $local_product" >/dev/null || { echo "S3 local fixture failed"; exit 1; }
check "S3 fixture: the local product exists" "$(P -d s3rb_l -c "select count(*) from intelligence_products where title like 'RBTEST%'")" 1
run_rb s3rb s3rb_h s3rb_l
check "dry run shows products blocked by legacy_fill trigger" "$(pyq $W/s3rb.dry.json "'intelligence_products_legacy_fill_trg' in e['intelligence_products'].get('blocked','')")" True
run_rb_apply s3rb s3rb_h s3rb_l
check "apply refused exit" "$(cat $W/s3rb.apply.rc)" 2
check "refusal names the trigger" "$(grep -c 'intelligence_products_legacy_fill_trg' $W/s3rb.apply.err)" 1
check "no product written by the refused role" "$(P -d s3rb_h -c "select count(*) from intelligence_products")" 0
mk s3su_h s3su_l; P -d s3su_l -c "$local_changes_events $local_product" >/dev/null || { echo "S3 superuser local fixture failed"; exit 1; }
run_su_apply s3su s3su_h s3su_l
check "superuser apply exit" "$(cat $W/s3su.apply.rc)" 0
check "product on hosted equals local (no trigger rewrite under replica mode)" \
  "$(P -d s3su_h -c "select md5(row_to_json(p)::text) from intelligence_products p")" "$(P -d s3su_l -c "select md5(row_to_json(p)::text) from intelligence_products p")"

echo "== S4 local rows of a table the role cannot read: refused unless accepted"
mk s4rb_h s4rb_l; P -d s4rb_l -c "$local_changes_events insert into intelligence_notes (title, raw_content) values ('RBTEST-20261205 note','RBTEST note');" >/dev/null || { echo "S4 local fixture failed"; exit 1; }
run_rb s4rb s4rb_h s4rb_l
check "dry run reports notes as not compared" "$(pyq $W/s4rb.dry.json "e['intelligence_notes']['local_rows']")" 1
run_rb_apply s4rb s4rb_h s4rb_l
check "apply refused without acceptance" "$(cat $W/s4rb.apply.rc)" 2
check "refusal names the table" "$(grep -c 'intelligence_notes: not readable' $W/s4rb.apply.err)" 1
check "nothing written by the refused run" "$(P -d s4rb_h -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-L'")" 0
run_rb_apply s4rb_acc s4rb_h s4rb_l --accept-unread
check "apply with acceptance exit" "$(cat $W/s4rb_acc.apply.rc)" 0
check "local-only event replayed when notes are accepted as not compared" "$(P -d s4rb_h -c "select count(*) from intelligence_events where dedup_hash='RBTEST-20261205-L'")" 1
check "notes not written to hosted" "$(P -d s4rb_h -c "select count(*) from intelligence_notes")" 0

# 4. grant matrix actually held by the role (for the package evidence)
echo "== grant matrix of intel_rollback (table: SELECT INSERT UPDATE DELETE)"
P -d hosted -c "select c.relname || ': ' || concat_ws(' ', case when has_table_privilege('intel_rollback', c.oid, 'SELECT') then 'S' end, case when has_table_privilege('intel_rollback', c.oid, 'INSERT') then 'I' end, case when has_table_privilege('intel_rollback', c.oid, 'UPDATE') then 'U' end, case when has_table_privilege('intel_rollback', c.oid, 'DELETE') then 'D' end) from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind='r' and (has_table_privilege('intel_rollback', c.oid, 'SELECT') or has_table_privilege('intel_rollback', c.oid, 'INSERT') or has_table_privilege('intel_rollback', c.oid, 'UPDATE') or has_table_privilege('intel_rollback', c.oid, 'DELETE')) order by 1"
P -d hosted -c "select 'captains_daily_briefs columns readable: ' || count(*) from information_schema.columns c where c.table_schema='public' and c.table_name='captains_daily_briefs' and has_column_privilege('intel_rollback','public.captains_daily_briefs',c.column_name,'SELECT')"

# 5. clean up disposable records on every database the test touched (the template too), then revoke the temporary login.
# Scratch only: replica mode, so the append-only history triggers neither copy the deleted disposable rows into the revisions
# table nor refuse their removal. Every row removed here carries the RBTEST marker.
echo "== cleanup and revocation"
left_of() { P -d $1 -c "select (select count(*) from intelligence_events where dedup_hash like 'RBTEST-20261205-%')+(select count(*) from intelligence_source_registry where source_ref='RBTEST-20261205')+(select count(*) from alert_sites where name like 'RBTEST-20261205%')+(select count(*) from intelligence_notes where title like 'RBTEST-20261205%')+(select count(*) from intelligence_products where title like 'RBTEST%')+(select count(*) from intelligence_products_revisions where title like 'RBTEST%')"; }
for db in hosted s1rb_h s1su_h s2rb_h s3rb_h s3su_h s4rb_h; do
  P -d $db >/dev/null <<'SQL' || echo "cleanup failed on $db"
set session_replication_role=replica;
delete from intelligence_products_revisions where title like 'RBTEST%';
delete from intelligence_products where title like 'RBTEST%';
delete from intelligence_events where dedup_hash like 'RBTEST-20261205-%';
delete from intelligence_source_registry where source_ref='RBTEST-20261205';
delete from alert_sites where name like 'RBTEST-20261205%';
delete from intelligence_notes where title like 'RBTEST-20261205%';
SQL
  check "no disposable rows left in $db" "$(left_of $db)" 0
done
for db in intel s1rb_l s1su_l s2rb_l s3rb_l s3su_l s4rb_l; do
  P -d $db >/dev/null <<'SQL' || echo "cleanup failed on $db"
set session_replication_role=replica;
delete from intelligence_products_revisions where title like 'RBTEST%';
delete from intelligence_products where title like 'RBTEST%';
delete from intelligence_events where dedup_hash like 'RBTEST-20261205-%';
delete from intel_deleted where reason='RBTEST takedown';
delete from intelligence_source_registry where source_ref='RBTEST-20261205';
delete from alert_sites where name like 'RBTEST-20261205%';
delete from intelligence_notes where title like 'RBTEST-20261205%';
SQL
  check "no disposable rows left in $db" "$(left_of $db)" 0
done
P -c "alter role intel_rollback nologin" >/dev/null
check "temporary login revoked (rolcanlogin false)" "$(P -d hosted -c "select rolcanlogin from pg_roles where rolname='intel_rollback'")" "f"
R -d s1rb_h -c "select 1" >/dev/null 2>"$W/refused.err"; check "role cannot connect afterwards" "$(denied R -d s1rb_h -c "select 1")" "denied"
check "refusal is a login refusal" "$(grep -c 'not permitted to log in' "$W/refused.err")" 1
check "role grants unchanged by the window (no temporary grant left)" "$(P -d hosted -c "select count(*) from pg_policies where tablename='alert_sites' and roles @> array['intel_rollback']::name[]")" 1

echo "PASSED $pass  FAILED $fail"
[ $fail = 0 ]
