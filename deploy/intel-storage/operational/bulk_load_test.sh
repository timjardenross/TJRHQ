#!/bin/bash
# The bulk path end to end on SYNTHETIC rows only, in a throwaway server with no network: load, reconcile, publisher rule, rollback.
#   bulk_load_test.sh STUBS_SQL_FILE
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd); stubs=$1
IMG=pgvector/pgvector@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd
W=$(mktemp -d /var/tmp/intel-bulk.XXXXXX); mkdir "$W/sock"
trap 'docker rm -fv intel-bulk >/dev/null 2>&1; rm -rf "$W"' EXIT INT TERM HUP
export PYTHONDONTWRITEBYTECODE=1
docker run -d --name intel-bulk --network none --tmpfs /var/lib/postgresql/data:rw,size=1g --cpus 1.5 --memory 1g -v "$W/sock":/var/run/postgresql \
  -e POSTGRES_HOST_AUTH_METHOD=trust $IMG >/dev/null || exit 1
for _ in $(seq 1 60); do docker exec intel-bulk pg_isready -U postgres -q && sleep 3 && docker exec intel-bulk pg_isready -U postgres -q && break; sleep 1; done
P() { docker exec -i intel-bulk psql -U postgres -X -q -At -v ON_ERROR_STOP=1 "$@"; }
P -c "create database src" -c "create database intel template template0" || exit 1
for db in src intel; do
  if [ $db = src ]; then P -d $db < "$stubs" >/dev/null 2>&1
  else sed '/^create role/d' "$stubs" | P -d $db >/dev/null 2>&1; fi
  P -d $db -c "create schema if not exists public" >/dev/null 2>&1
  sed '/^CREATE SCHEMA public;/d' "$here/schema.sql" | P -d $db --single-transaction >/dev/null || { echo "schema failed on $db"; exit 1; }
done
for f in roles.sql search.sql sync_state.sql; do P -d intel < "$here/$f" >/dev/null || { echo "$f failed"; exit 1; }; done
P -d src >/dev/null <<'SQL' || { echo "synthetic rows failed"; exit 1; }
insert into intelligence_source_registry (source_id, source_name, category, priority_rank, url, source_type, jurisdiction) values
 ('00000000-0000-0000-0000-000000000001','Guardian Australia','regulatory',1,'https://www.theguardian.com/x','rss','AU'),
 ('00000000-0000-0000-0000-000000000002','Synthetic Wire','regulatory',1,'https://wire.example/','rss','AU'),
 ('00000000-0000-0000-0000-000000000003','Google News - Synthetic','regulatory',1,'https://news.google.com/rss','rss','AU');
insert into intelligence_events (event_id, source_id, raw_title, raw_summary, canonical_url, dedup_hash) values
 ('10000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000001','Synthetic own story','SYNTHETIC OWN TEXT','https://www.theguardian.com/a','h1'),
 ('10000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000003','Synthetic outage - The Guardian','SYNTHETIC SYNDICATED','https://news.google.com/rss/articles/b','h2'),
 ('10000000-0000-0000-0000-000000000003','00000000-0000-0000-0000-000000000003','What the Guardian found','SYNTHETIC UNCERTAIN','https://news.google.com/rss/articles/c','h3'),
 ('10000000-0000-0000-0000-000000000004','00000000-0000-0000-0000-000000000002','Minister tells the Guardian a review is under way','SYNTHETIC REFERENCE','https://wire.example/d','h4'),
 ('10000000-0000-0000-0000-000000000005','00000000-0000-0000-0000-000000000002','Regulator statement on outage','SYNTHETIC INDEPENDENT','https://wire.example/e','h5'),
 ('10000000-0000-0000-0000-000000000006','00000000-0000-0000-0000-000000000002','Report awaiting permission','SYNTHETIC HELD','https://wire.example/g','h6');
insert into content_signals (id, event_id, event_id_text, raw_title, raw_summary, canonical_url) values
 ('20000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000002','x','Derived headline','SYNTHETIC DERIVED','https://wire.example/f'),
 ('20000000-0000-0000-0000-000000000002','10000000-0000-0000-0000-000000000005','y','Kept signal','SYNTHETIC KEPT','https://wire.example/e');
SQL
P -d intel -c "insert into intel_sync.withheld (tbl,k,verdict) values ('intelligence_events','10000000-0000-0000-0000-000000000006','held-permission')"
before=$(P -d src -c "select md5(string_agg(e::text, '' order by event_id)) from intelligence_events e")
export SRC_PSQL="docker exec -i intel-bulk psql -U postgres -d src" DST_PSQL="docker exec -i intel-bulk psql -U postgres -d intel"
fail=0
check() { if [ "$2" = "$3" ]; then echo "PASS $1"; else echo "FAIL $1: got '$2' want '$3'"; fail=1; fi; }
"$here/bulk_load.sh" "$W/sock" intel > "$W/load.log" 2>&1; check "bulk load exit" $? 0
check "readers reopened only at the end" "$(grep -c '^readers_open=1' "$W/load.log")" 1
text() { P -d intel -c "select coalesce(raw_summary,'-') from intelligence_events where dedup_hash='$1'"; }
check "own-source story is a stub" "$(text h1)" "-"
check "syndicated headline withheld" "$(text h2)" "-"
check "unestablished provenance withheld" "$(text h3)" "-"
check "reference kept" "$(text h4)" "SYNTHETIC REFERENCE"
check "a recorded permission hold survives a bulk load" "$(text h6)" "-"
check "independent report kept" "$(text h5)" "SYNTHETIC INDEPENDENT"
check "signal of a withheld event withheld" "$(P -d intel -c "select count(*) from content_signals where raw_summary='SYNTHETIC DERIVED'")" 0
check "signal of a kept event kept" "$(P -d intel -c "select count(*) from content_signals where raw_summary='SYNTHETIC KEPT'")" 1
check "no restricted text anywhere in the event or signal tables" "$(P -d intel -c "select (select count(*) from intelligence_events where raw_summary ~ 'OWN TEXT|SYNDICATED|UNCERTAIN')+(select count(*) from content_signals where raw_summary like '%DERIVED%')")" 0
check "withheld titles are not searchable" "$(P -d intel -c "select count(*) from intelligence_events where raw_title ~* 'guardian' and raw_summary is null and not suppressed")" 0
python3 -B "$here/migrate.py" rollback --apply >/dev/null 2>&1; check "rollback exit" $? 0
check "originals untouched after rollback" "$(P -d src -c "select md5(string_agg(e::text, '' order by event_id)) from intelligence_events e")" "$before"
# a failing load must leave the readers shut out
P -d intel -c "alter table content_signals add column surplus text" >/dev/null
"$here/bulk_load.sh" "$W/sock" intel >/dev/null 2>&1; check "a failed load reports failure" "$([ $? -ne 0 ] && echo yes)" yes
check "and leaves readers shut out" "$(P -d intel -c "select has_database_privilege('intel_read','intel','connect')")" f
[ $fail = 0 ] || sed -n 1,40p "$W/load.log"
exit $fail
