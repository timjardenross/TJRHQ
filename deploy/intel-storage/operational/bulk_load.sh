#!/bin/bash
# The only supported bulk load: readers are shut out until the loaded copy has been reconciled and the publisher rule applied and checked.
#   SRC_PSQL=... DST_PSQL=... bulk_load.sh TARGET_SOCKET_DIR TARGET_DB
# Any failure leaves the readers shut out. The target needs sync_state.sql applied (the rule records what it withheld there).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sock=$1 db=$2
py=${INTEL_PYTHON:-/opt/starship-endeavour/platform-runtime/.venv/bin/python}
dst() { $DST_PSQL -X -q -At -v ON_ERROR_STOP=1 -c "$1"; }
[ "$(dst "select current_database()")" = "$db" ] || { echo "refused: DST_PSQL does not point at $db" >&2; exit 1; }
[ -n "$(dst "select to_regclass('intel_sync.withheld')")" ] || { echo "refused: sync_state.sql is not applied to the target" >&2; exit 1; }
dst "revoke connect on database \"$db\" from public"
dst "select count(pg_terminate_backend(pid)) from pg_stat_activity where datname='$db' and pid <> pg_backend_pid() and usename <> 'postgres'" >/dev/null
echo "readers_shut=1"
"$py" -B "$here/migrate.py" load
"$py" -B "$here/migrate.py" verify >/dev/null && echo "reconciled_before_rule=1"
"$py" -B "$here/enforce.py" --target-socket "$sock" --target-db "$db"
"$py" -B "$here/enforce.py" --target-socket "$sock" --target-db "$db" --check
dst "grant connect on database \"$db\" to public"
echo "readers_open=1"
