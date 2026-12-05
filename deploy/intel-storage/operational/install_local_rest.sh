#!/bin/bash
# Install the local REST front, router and PostgREST units. Installs only: nothing is enabled, started or routed here.
# Run as root from the operational folder. Idempotent.
set -euo pipefail
umask 022
SVC=tjrhq-intel-rest
UID_=961
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)

getent group "$SVC" >/dev/null || groupadd --system --gid "$UID_" "$SVC"
id "$SVC" >/dev/null 2>&1 || useradd --system --uid "$UID_" --gid "$SVC" --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$SVC"
[ "$(id -u "$SVC")" = "$UID_" ] || { echo "$SVC has an unexpected uid; units assume $UID_" >&2; exit 1; }

install -d -m 0755 /opt/tjrhq-local-rest
install -m 0644 "$here/rest_proxy.py" "$here/router.py" "$here/local_guard.py" "$here/mint_token.py" "$here/local_names.txt" "$here/hosted_routes.txt" /opt/tjrhq-local-rest/
install -m 0755 "$here/run_router_with_infisical.sh" /opt/tjrhq-local-rest/
install -d -m 0750 -o root -g "$SVC" /etc/tjrhq-local-rest
install -d -m 0700 -o root -g root /etc/tjrhq-local-rest/tokens

for unit in "$here"/units/*.service; do
  install -m 0644 -o root -g root "$unit" /etc/systemd/system/"$(basename "$unit")"
done
systemctl daemon-reload
for unit in tjrhq-local-rest-postgrest tjrhq-local-rest-front tjrhq-local-router; do
  state=$(systemctl is-enabled "$unit.service" 2>/dev/null || true)
  [ "$state" = "enabled" ] && { echo "$unit is enabled; disable it: nothing may be enabled before cutover" >&2; exit 1; }
done
echo "installed: units in /etc/systemd/system (not enabled), code in /opt/tjrhq-local-rest, identity $SVC ($UID_)"
