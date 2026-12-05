#!/usr/bin/env bash
# Run a command with ONLY the synchronisation role's connection in its environment (secrets manager folder /intel-sync), as
# PG* variables so nothing secret appears in an argument. No other project secret is loaded.
#   with_sync_secret.sh <command> [args...]
set -euo pipefail
R="${PLATFORM_RUNTIME:-/opt/starship-endeavour/platform-runtime}"
DOMAIN="${INFISICAL_DOMAIN:-http://127.0.0.1:8446/api}"
PROJECT_ID="${INFISICAL_PROJECT_ID:-53c88035-a1eb-44b3-ab03-3d3a8899748c}"
ENVIRONMENT=prod
set -a; source "$R/.infisical-auth.env"; set +a
source "$R/lib-infisical.sh"
infisical_wait_ready >/dev/null; infisical_login >/dev/null
url="$(infisical secrets get INTEL_SYNC_DB_URL --path=/intel-sync --env="$ENVIRONMENT" --projectId="$PROJECT_ID" --domain="$DOMAIN" --token="$INFISICAL_TOKEN" --plain --silent)"
[ -n "$url" ] || { echo "no synchronisation connection in the secrets manager" >&2; exit 1; }
eval "$(URL="$url" python3 -I -c '
import os, shlex, urllib.parse as p
u = p.urlsplit(os.environ["URL"])
for k, v in (("PGHOST", u.hostname), ("PGPORT", u.port or 5432), ("PGUSER", u.username), ("PGPASSWORD", p.unquote(u.password or "")),
             ("PGDATABASE", u.path.lstrip("/")), ("PGSSLMODE", dict(p.parse_qsl(u.query)).get("sslmode", "require")), ("PGCONNECT_TIMEOUT", 15)):
    print(f"export {k}={shlex.quote(str(v))}")
')"
unset url INFISICAL_TOKEN INFISICAL_UA_CLIENT_ID INFISICAL_UA_CLIENT_SECRET
exec "$@"
