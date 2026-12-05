#!/bin/bash
# Restore the latest local-store set FROM GOOGLE DRIVE into an empty networkless server and check it. Prints counts only.
set -uo pipefail
cd /root/work/storage 2>/dev/null || true
PY=/opt/starship-endeavour/platform-runtime/.venv/bin/python
export RESTIC_REPOSITORY="rclone:gdrive2:starship-backups-v2-localintel" RESTIC_PASSWORD_FILE=/root/.restic-pass PYTHONDONTWRITEBYTECODE=1
IMG=pgvector/pgvector@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd
O=/opt/tjrhq-intel-ops
W=$(mktemp -d /var/tmp/drive-restore.XXXXXX); mkdir "$W/sock"; chmod 700 "$W"
trap 'docker rm -fv drive-restore >/dev/null 2>&1; rm -rf "$W"' EXIT INT TERM HUP
restic -o rclone.program=/usr/local/bin/rclone restore latest --tag localintel --target "$W/r" >/dev/null 2>&1 || { echo "restore from drive failed"; exit 1; }
set=$(dirname "$(find "$W/r" -name manifest.json | head -1)")
[ -f "$set/intel.sql" ] || { echo "no set in the restored snapshot"; exit 1; }
echo "restored_from_drive=yes files=$(find "$set/files" -type f | wc -l) dump_bytes=$(stat -c %s "$set/intel.sql")"
docker run -d --name drive-restore --network none --tmpfs /var/lib/postgresql/data:rw,size=3g --cpus 1.5 --memory 3g -v "$W/sock":/var/run/postgresql -e POSTGRES_PASSWORD=rc $IMG >/dev/null
for i in $(seq 1 60); do docker exec drive-restore pg_isready -U postgres -q && sleep 3 && docker exec drive-restore pg_isready -U postgres -q && break; sleep 1; done
R() { docker exec -i drive-restore psql -U postgres -X -q -At -v ON_ERROR_STOP=1 "$@"; }
grep -vE "^(CREATE|ALTER) ROLE postgres" "$set/roles.sql" | sed -E 's/ LOGIN/ NOLOGIN/' | R >/dev/null || { echo "roles failed"; exit 1; }
R -c "create database intel template template0" || exit 1
sed '/^CREATE SCHEMA public;/d' "$set/intel.sql" | R -d intel >/dev/null 2>&1 || { echo "restore of dump failed"; exit 1; }
echo "check_manifest=$(DST_PSQL="docker exec -i drive-restore psql -U postgres -d intel" $PY -B $O/matched.py check "$set" "$set/files" 2>&1 | tail -1)"
echo "publisher_rule_check=$($PY -B $O/enforce.py --target-socket "$W/sock" --check >/dev/null 2>&1; echo rc=$?)"
echo "controls=$(docker exec -i drive-restore psql -U postgres -d intel -X -At -q < /opt/tjrhq-intel-ops/controls_test.sql 2>/dev/null | grep -c '|t$')/10"
echo "quarantine_schema_present=$(R -d intel -c "select count(*) from pg_namespace where nspname='intel_quarantine'")"
echo "withheld_rows=$(R -d intel -c "select count(*) from intel_sync.withheld")"
echo "read_role_can_write=$(R -d intel -c "select has_table_privilege('intel_sync_ro','intelligence_events','insert,update,delete')" 2>/dev/null || echo n/a)"
