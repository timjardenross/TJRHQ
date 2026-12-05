#!/usr/bin/env bash
# Starts the local router (127.0.0.1:18430) with ONLY the secrets manager folder /intel-router in its environment (ROUTER_HOSTED_URL).
# It does not use the root folder, so the platform's hosted service key is never loaded into the router. Injected values override
# the unit's Environment= lines (verified), so no systemd override or drop-in is used for the hosted URL.
#
# The bootstrap credential is readable only by root (run-with-infisical.sh pattern), so this script starts as root, fetches the
# folder, then drops to the service identity (uid/gid 961, tjrhq-intel-rest) before the router starts. Fails closed: if the folder
# cannot be read or lacks ROUTER_HOSTED_URL, nothing starts.
#   run_router_with_infisical.sh        (ROUTER_HOME defaults to /opt/tjrhq-local-rest; PLATFORM_RUNTIME to the platform runtime)
set -euo pipefail
umask 077
R="${PLATFORM_RUNTIME:-/opt/starship-endeavour/platform-runtime}"
HOME_DIR="${ROUTER_HOME:-/opt/tjrhq-local-rest}"
PORT=18430
SVC_UID=961
DOMAIN="http://127.0.0.1:8446/api"; PROJECT_ID="53c88035-a1eb-44b3-ab03-3d3a8899748c"; ENVIRONMENT="prod"
[ "$(id -u)" = 0 ] || { echo "run_router_with_infisical.sh: must start as root (it drops to uid $SVC_UID)" >&2; exit 1; }
# The unit has no outbound network (IPAddressDeny=any): the CLI update check would block, so it is switched off.
export INFISICAL_DISABLE_UPDATE_CHECK=true

set -a; source "$R/.infisical-auth.env"; set +a
source "$R/lib-infisical.sh"
infisical_wait_ready
infisical_login

# the folder must hold the hosted URL; the value is checked, never printed
out="$(timeout 60 infisical export --domain="$DOMAIN" --projectId="$PROJECT_ID" --env="$ENVIRONMENT" --path=/intel-router --format=dotenv </dev/null 2>/dev/null)" \
  || { echo "run_router_with_infisical.sh: /intel-router could not be read - refusing to start" >&2; exit 1; }
grep -q '^ROUTER_HOSTED_URL=.' <<<"$out" \
  || { echo "run_router_with_infisical.sh: /intel-router has no ROUTER_HOSTED_URL - refusing to start" >&2; exit 1; }
unset out

# Not exec'd: a stop (SIGTERM from systemd) must end with status 0, otherwise infisical's "signal: terminated" status counts as a
# failure and runs OnFailure. A crash of the router still exits non-zero.
child=""
on_term() { if [ -n "$child" ]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" 2>/dev/null || true; fi; exit 0; }
trap on_term TERM INT
infisical run \
  --domain="$DOMAIN" \
  --projectId="$PROJECT_ID" \
  --env="$ENVIRONMENT" \
  --path=/intel-router \
  -- env -u INFISICAL_TOKEN -u INFISICAL_UA_CLIENT_ID -u INFISICAL_UA_CLIENT_SECRET \
     setpriv --reuid="$SVC_UID" --regid="$SVC_UID" --clear-groups \
     /usr/bin/python3 -I "$HOME_DIR/router.py" "$PORT" &
child=$!
rc=0
wait "$child" || rc=$?
exit "$rc"
