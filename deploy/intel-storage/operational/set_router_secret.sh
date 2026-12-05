#!/bin/bash
# Store the hosted REST URL that the local router reads, in the secrets manager folder /intel-router (key ROUTER_HOSTED_URL).
# It is a copy of the platform's SUPABASE_URL. No key is read or stored here: the hosted service key is never copied into this folder.
# Nothing secret is printed or put in argv. Re-running overwrites the same key with the same value.
set -euo pipefail
umask 077
R=/opt/starship-endeavour/platform-runtime
DOMAIN="http://127.0.0.1:8446/api"; PROJECT_ID="53c88035-a1eb-44b3-ab03-3d3a8899748c"; ENVIRONMENT="prod"
W=$(mktemp -d /dev/shm/intel-router.XXXXXX); chmod 700 "$W"; trap 'rm -rf "$W"' EXIT INT TERM HUP
set -a; source "$R/.infisical-auth.env"; set +a
source "$R/lib-infisical.sh"
infisical_wait_ready >/dev/null; infisical_login >/dev/null
infisical secrets folders create --name=intel-router --path=/ --env="$ENVIRONMENT" --projectId="$PROJECT_ID" --domain="$DOMAIN" --token="$INFISICAL_TOKEN" >/dev/null 2>"$W/folder.err" || true
url="$(infisical secrets get SUPABASE_URL --path=/ --env="$ENVIRONMENT" --projectId="$PROJECT_ID" --domain="$DOMAIN" --token="$INFISICAL_TOKEN" --plain --silent)"
[ -n "$url" ] || { echo "SUPABASE_URL is not readable in the root folder"; exit 1; }
printf 'ROUTER_HOSTED_URL=%s\n' "$url" >"$W/router.env"
infisical secrets set --file="$W/router.env" --path=/intel-router --env="$ENVIRONMENT" --projectId="$PROJECT_ID" --domain="$DOMAIN" --token="$INFISICAL_TOKEN" >/dev/null 2>&1 || { echo "storing the secret failed"; exit 1; }
back="$(infisical secrets get ROUTER_HOSTED_URL --path=/intel-router --env="$ENVIRONMENT" --projectId="$PROJECT_ID" --domain="$DOMAIN" --token="$INFISICAL_TOKEN" --plain --silent)"
[ "$back" = "$url" ] || { echo "stored value does not read back as written"; exit 1; }
unset back url
echo "ROUTER_HOSTED_URL stored in /intel-router (value not printed)"
