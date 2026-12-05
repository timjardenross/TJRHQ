#!/bin/bash
# Encrypted off-host backup of the local intelligence store and its authoritative file registers, after each successful sync.
# Own repository on the existing Google Drive remote (a separate repository from the nightly and the tjrhq-intel sets: pruning here
# can never reach them). Excludes the quarantined content digests (schema intel_quarantine, never dumped). Prints counts only.
set -uo pipefail
umask 077
PY=/opt/starship-endeavour/platform-runtime/.venv/bin/python
RESTIC=/usr/bin/restic
export RESTIC_REPOSITORY="rclone:gdrive2:starship-backups-v2-localintel"
export RESTIC_PASSWORD_FILE=/root/.restic-pass
RS=(restic -o rclone.program=/usr/local/bin/rclone)
STATE=/var/lib/tjrhq-intel-ops/localintel-backup.json
W=$(mktemp -d /var/tmp/localintel.XXXXXX)
trap 'rm -rf "$W"' EXIT INT TERM HUP
fail() { echo "localintel backup: $1" >&2; exit 1; }
[ -f "$RESTIC_PASSWORD_FILE" ] || fail "password file missing"
if ! "$RESTIC" -o rclone.program=/usr/local/bin/rclone cat config >/dev/null 2>&1; then
  "$RESTIC" -o rclone.program=/usr/local/bin/rclone init >/dev/null 2>&1 || fail "repository init failed"
fi
DST_PSQL="docker exec -u root -i tjrhq-intel-ops psql -U postgres -d intel" DUMP_CMD="docker exec -u root tjrhq-intel-ops pg_dump -U postgres -d intel" \
  PYTHONDONTWRITEBYTECODE=1 "$PY" -B /opt/tjrhq-intel-ops/matched.py make "$W/set" \
  /var/lib/tjrhq/judgements /var/lib/tjrhq/investigations /var/lib/tjrhq/collection /var/lib/tjrhq/agent/runs >"$W/make.json" || fail "set not taken"
# roles and grants, without password hashes (credentials are restored from the secrets manager, never from the set)
docker exec -u root tjrhq-intel-ops pg_dumpall -U postgres --roles-only --no-role-passwords >"$W/set/roles.sql" || fail "roles not taken"
watermark=$(docker exec -u root tjrhq-intel-ops psql -U postgres -d intel -At -c "select coalesce(max(collected_at)::text,'') from public.intelligence_events")
"${RS[@]}" backup --tag localintel --group-by host,tags --json "$W/set" >"$W/backup.json" 2>"$W/backup.err" || fail "restic backup failed"
"${RS[@]}" forget --tag localintel --group-by host,tags --keep-daily 7 --keep-weekly 4 --keep-monthly 3 --prune >/dev/null 2>&1 || fail "retention failed"
snap=$("${RS[@]}" snapshots --tag localintel --latest 1 --json | "$PY" -c 'import json,sys; s=json.load(sys.stdin)[-1]; print(s["id"][:8], s["time"])')
"$PY" -c 'import json,sys; print(json.dumps({"snapshot": sys.argv[1], "time": sys.argv[2], "source_watermark": sys.argv[3]}))' ${snap} "$watermark" >"$STATE.tmp" && mv -f "$STATE.tmp" "$STATE"
echo "localintel backup: snapshot ${snap} watermark ${watermark}"
