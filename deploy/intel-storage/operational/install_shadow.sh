#!/bin/bash
# Install the SHADOW store on this server. Nothing reads from it; the hosted database stays authoritative. Re-runnable.
#   install_shadow.sh            container, schema, services (timers are enabled separately, after the first seed and sync)
#
# Socket model (what the live store runs; a clean install must reproduce it):
#   - the container runs as host user tjrhq-intel-pg (uid 962, gid 962, no login) via docker --user 962:962, with
#     --group-add 961. There is no user-namespace remap, so the cluster is owned by host uid 962 (the data directory
#     is 0700 tjrhq-intel-pg:tjrhq-intel-pg). The parent /var/lib/tjrhq-intel-ops is 0700 root.
#   - the image entrypoint, and the docker exec clients in this script, reach the server through peer auth as OS root
#     (pg_ident map rootonly), so every docker exec here runs with -u root.
#   - the socket directory is root:tjrhq-intel-rest 3770 (setgid: the socket takes gid 961; sticky: no member can unlink it).
#     Only the REST identity (gid 961) is granted it. The container reads /etc/tjrhq-intel-ops/container-group, a copy of the
#     image /etc/group plus tjrhq-intel-rest, bind-mounted read-only at /etc/group, because gosu resets supplementary groups.
#   - pg_hba.conf and pg_ident.conf come from this directory: postgres by peer for OS root only; all other roles scram-sha-256.
#   - the authenticator password is NOT set here (it lives in the root-only /etc/tjrhq-local-rest/db-uri; see install_local_rest.sh).
# Test overrides (scratch installs only): APP DATA ETC UNITS CONTAINER SYSTEMCTL.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
SRC="$(cd "$(dirname "$0")" && pwd)"
APP=${APP:-/opt/tjrhq-intel-ops}; DATA=${DATA:-/var/lib/tjrhq-intel-ops}
ETC=${ETC:-/etc/tjrhq-intel-ops}; UNITS=${UNITS:-/etc/systemd/system}
CN=${CONTAINER:-tjrhq-intel-ops}; SYSTEMCTL=${SYSTEMCTL:-systemctl}
IMAGE=pgvector/pgvector@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd
REST_GROUP=tjrhq-intel-rest; REST_GID=961
PG_USER=tjrhq-intel-pg; PG_UID=962; PG_GID=962   # container user (docker --user) and owner of the cluster on the host

# identity and directories
if getent group "$REST_GROUP" >/dev/null; then
  [ "$(getent group "$REST_GROUP" | cut -d: -f3)" = "$REST_GID" ] || { echo "group $REST_GROUP exists with a different gid" >&2; exit 1; }
else
  groupadd --system --gid "$REST_GID" "$REST_GROUP"
fi
if getent group "$PG_USER" >/dev/null; then
  [ "$(getent group "$PG_USER" | cut -d: -f3)" = "$PG_GID" ] || { echo "group $PG_USER exists with a different gid" >&2; exit 1; }
else
  groupadd --system --gid "$PG_GID" "$PG_USER"
fi
if getent passwd "$PG_USER" >/dev/null; then
  [ "$(getent passwd "$PG_USER" | cut -d: -f3)" = "$PG_UID" ] || { echo "user $PG_USER exists with a different uid" >&2; exit 1; }
else
  useradd --system --uid "$PG_UID" --gid "$PG_GID" --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin "$PG_USER"
fi
install -d -m 700 -o root -g root "$APP" "$DATA"
install -d -m 700 -o "$PG_UID" -g "$PG_GID" "$DATA/postgres"
chown "$PG_UID":"$PG_GID" "$DATA/postgres"; chmod 700 "$DATA/postgres"  # non-recursive: matches the live cluster
install -d -m 3770 -o root -g "$REST_GROUP" "$DATA/sock"
chown root:"$REST_GROUP" "$DATA/sock"; chmod 3770 "$DATA/sock"          # install -d does not reliably set setgid on existing dirs
install -m 600 "$SRC"/*.py "$SRC"/*.sql "$SRC"/tables.txt "$SRC"/sync_tables.txt "$APP/"
install -m 700 "$SRC"/with_sync_secret.sh "$SRC"/localintel_backup.sh "$APP/"

# container group file: image /etc/group plus the REST group (regenerated from the image on every run)
install -d -m 755 "$ETC"
{ docker run --rm --entrypoint cat "$IMAGE" /etc/group; echo "$REST_GROUP:x:$REST_GID:postgres"; } >"$ETC/container-group.tmp"
install -m 644 -o root -g root "$ETC/container-group.tmp" "$ETC/container-group"; rm -f "$ETC/container-group.tmp"

# The postgres unit. Two shapes:
#   fresh (no cluster yet): initdb runs with trust and the image entrypoint's own psql uses the default socket directory,
#                           so the socket-directory argument and PGHOST are left out until the cluster exists;
#   steady (the live shape): socket on /var/run/pgsock, PGHOST for docker exec clients, no trust variable.
# The entrypoint resets /var/run/postgresql, which is why the socket is never mounted there.
postgres_unit() { # $1 = 1 for a fresh cluster
  local init_env="" sock_args="-c unix_socket_directories=/var/run/pgsock" pgh=" -e PGHOST=/var/run/pgsock"
  if [ "$1" = 1 ]; then init_env=" -e POSTGRES_HOST_AUTH_METHOD=trust"; sock_args=""; pgh=""; fi
  cat >"$UNITS/tjrhq-intel-ops-postgres.service" <<UNIT
[Unit]
Description=TJRHQ shadow intelligence store (no network; nothing reads from it)
Requires=docker.service
After=docker.service
OnFailure=alert-on-failure@%n.service
StartLimitIntervalSec=600
StartLimitBurst=5
[Service]
ExecStartPre=-/usr/bin/docker rm -f $CN
ExecStart=/usr/bin/docker run --name $CN --network none --cpus 1.5 --memory 2g --memory-swap 2g --pids-limit 200 --user $PG_UID:$PG_GID --group-add $REST_GID \\
  --health-cmd "pg_isready -U postgres -q" --health-interval 60s$pgh$init_env \\
  -v $DATA/postgres:/var/lib/postgresql/data -v $DATA/sock:/var/run/pgsock -v $ETC/container-group:/etc/group:ro $IMAGE -c listen_addresses= $sock_args -c shared_buffers=384MB
ExecStop=/usr/bin/docker stop -t 30 $CN
ExecStopPost=-/usr/bin/docker inspect -f 'stopped exit={{.State.ExitCode}} oomkilled={{.State.OOMKilled}} finished={{.State.FinishedAt}}' $CN
Restart=on-failure
RestartSec=15
[Install]
WantedBy=multi-user.target
UNIT
}
FRESH=0; [ -f "$DATA/postgres/PG_VERSION" ] || FRESH=1
postgres_unit "$FRESH"
unit() { # name, description, command, timeout
  cat >"$UNITS/$1.service" <<UNIT
[Unit]
Description=$2
Requires=tjrhq-intel-ops-postgres.service
After=tjrhq-intel-ops-postgres.service network-online.target
OnFailure=alert-on-failure@%n.service
[Service]
Type=oneshot
ExecStart=$3
Environment=PYTHONDONTWRITEBYTECODE=1
Nice=10
IOSchedulingClass=idle
CPUQuota=60%
MemoryMax=800M
TimeoutStartSec=$4
UMask=0077
UNIT
}
PY=/opt/starship-endeavour/platform-runtime/.venv/bin/python
unit tjrhq-intel-ops-sync "TJRHQ shadow synchronisation from hosted (read-only role)" "$APP/with_sync_secret.sh $PY $APP/sync.py --state-file $DATA/sync.jsonl" 900
unit tjrhq-intel-ops-monitor "TJRHQ shadow health and hosted capacity monitor" "$APP/with_sync_secret.sh $PY $APP/monitor.py" 180
timer() { printf '[Unit]\nDescription=Timer for %s\n[Timer]\nOnCalendar=%s\nRandomizedDelaySec=60\nPersistent=true\n[Install]\nWantedBy=timers.target\n' "$1" "$2" >"$UNITS/$1.timer"; }
timer tjrhq-intel-ops-sync "*-*-* 00/4:17:00"
timer tjrhq-intel-ops-monitor "*:07/30"
wait_ready() {
  for i in $(seq 1 90); do docker exec -u root "$CN" pg_isready -U postgres -q 2>/dev/null && sleep 4 && docker exec -u root "$CN" pg_isready -U postgres -q && break; sleep 1; done
}
P() { docker exec -u root -i "$CN" psql -U postgres -X -q -At -v ON_ERROR_STOP=1 "$@"; }
$SYSTEMCTL daemon-reload
$SYSTEMCTL enable --now tjrhq-intel-ops-postgres.service
wait_ready
# access model: written after initdb (which left trust), then reloaded; root peer is the only local login without a password
install -m 600 -o "$PG_UID" -g "$PG_GID" "$SRC/pg_hba.conf" "$DATA/postgres/pg_hba.conf"
install -m 600 -o "$PG_UID" -g "$PG_GID" "$SRC/pg_ident.conf" "$DATA/postgres/pg_ident.conf"
P -c "select pg_reload_conf()" >/dev/null
# socket mode 0660 (owner postgres, group tjrhq-intel-rest via the setgid directory); applied at the restart below on a fresh cluster
P -c "alter system set unix_socket_permissions = '0660'" >/dev/null
if [ "$(P -c "select count(*) from pg_database where datname='intel'")" = 0 ]; then
  P -c "create database intel template template0"
  sed '/^create role/d' "$APP/stubs.sql" | P -d intel
  P -c "create role anon nologin; create role authenticated nologin; create role service_role nologin; create role xo_bot nologin; create role telegram_engineer_ro nologin;"
  P -d intel --single-transaction < "$APP/schema.sql" >/dev/null
  P -d intel < "$APP/roles.sql"; P -d intel < "$APP/search.sql"; P -d intel < "$APP/sync_state.sql"
fi
if [ "$FRESH" = 1 ]; then # steady unit (live shape) for the rest of the life of the store
  postgres_unit 0; $SYSTEMCTL daemon-reload; $SYSTEMCTL restart tjrhq-intel-ops-postgres.service; wait_ready
fi
echo "installed: store running; enable the timers after the first seed and synchronisation"
echo "note: the authenticator password is not set by this script (see install_local_rest.sh / db-uri)"
