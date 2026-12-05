#!/bin/bash
# Install the SHADOW store on this server. Nothing reads from it; the hosted database stays authoritative. Re-runnable.
#   install_shadow.sh            container, schema, services (timers are enabled separately, after the first seed and sync)
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
SRC="$(cd "$(dirname "$0")" && pwd)"
APP=/opt/tjrhq-intel-ops; DATA=/var/lib/tjrhq-intel-ops
IMAGE=pgvector/pgvector@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd
install -d -m 700 "$APP" "$DATA" "$DATA/postgres"
install -d -m 700 "$DATA/sock"
install -m 600 "$SRC"/*.py "$SRC"/*.sql "$SRC"/tables.txt "$SRC"/sync_tables.txt "$APP/"
install -m 700 "$SRC"/with_sync_secret.sh "$APP/"
cat >/etc/systemd/system/tjrhq-intel-ops-postgres.service <<UNIT
[Unit]
Description=TJRHQ shadow intelligence store (no network; nothing reads from it)
Requires=docker.service
After=docker.service
OnFailure=alert-on-failure@%n.service
StartLimitIntervalSec=600
StartLimitBurst=5
[Service]
ExecStartPre=-/usr/bin/docker rm -f tjrhq-intel-ops
ExecStart=/usr/bin/docker run --name tjrhq-intel-ops --network none --cpus 1.5 --memory 2g --memory-swap 2g --pids-limit 200 \\
  --health-cmd "pg_isready -U postgres -q" --health-interval 60s -e POSTGRES_HOST_AUTH_METHOD=trust \\
  -v $DATA/postgres:/var/lib/postgresql/data -v $DATA/sock:/var/run/postgresql $IMAGE -c listen_addresses= -c shared_buffers=384MB
ExecStop=/usr/bin/docker stop -t 30 tjrhq-intel-ops
# record why it stopped before the container is removed at the next start: exit code and the kernel's out-of-memory flag
ExecStopPost=-/usr/bin/docker inspect -f 'stopped exit={{.State.ExitCode}} oomkilled={{.State.OOMKilled}} finished={{.State.FinishedAt}}' tjrhq-intel-ops
Restart=on-failure
RestartSec=15
[Install]
WantedBy=multi-user.target
UNIT
unit() { # name, description, command, timeout
  cat >"/etc/systemd/system/$1.service" <<UNIT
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
timer() { printf '[Unit]\nDescription=Timer for %s\n[Timer]\nOnCalendar=%s\nRandomizedDelaySec=60\nPersistent=true\n[Install]\nWantedBy=timers.target\n' "$1" "$2" >"/etc/systemd/system/$1.timer"; }
timer tjrhq-intel-ops-sync "*-*-* 00/4:17:00"
timer tjrhq-intel-ops-monitor "*:07/30"
systemctl daemon-reload
systemctl enable --now tjrhq-intel-ops-postgres.service
for i in $(seq 1 90); do docker exec tjrhq-intel-ops pg_isready -U postgres -q 2>/dev/null && sleep 4 && docker exec tjrhq-intel-ops pg_isready -U postgres -q && break; sleep 1; done
P() { docker exec -i tjrhq-intel-ops psql -U postgres -X -q -At -v ON_ERROR_STOP=1 "$@"; }
if [ "$(P -c "select count(*) from pg_database where datname='intel'")" = 0 ]; then
  P -c "create database intel template template0"
  sed '/^create role/d' "$APP/stubs.sql" | P -d intel
  P -c "create role anon nologin; create role authenticated nologin; create role service_role nologin; create role xo_bot nologin; create role telegram_engineer_ro nologin;"
  P -d intel --single-transaction < "$APP/schema.sql" >/dev/null
  P -d intel < "$APP/roles.sql"; P -d intel < "$APP/search.sql"; P -d intel < "$APP/sync_state.sql"
fi
echo "installed: store running; enable the timers after the first seed and synchronisation"
