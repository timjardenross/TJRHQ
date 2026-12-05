#!/bin/bash
# Create (or reset) the rollback write role on hosted and store its connection in the secrets manager folder /intel-rollback.
# Nothing secret is printed or put in argv. Hosted change: hosted_rollback_role.sql (creation) and a password change for that role only.
set -euo pipefail
cd /root/work/storage
R=/opt/starship-endeavour/platform-runtime
DOMAIN="http://127.0.0.1:8446/api"; PROJECT_ID="53c88035-a1eb-44b3-ab03-3d3a8899748c"; ENVIRONMENT="prod"
SQL=/root/work/storage/wt/deploy/intel-storage/operational/hosted_rollback_role.sql
W=$(mktemp -d /dev/shm/intel-rb.XXXXXX); chmod 700 "$W"; trap 'rm -rf "$W"' EXIT INT TERM HUP
set -a; source "$R/.infisical-auth.env"; set +a
source "$R/lib-infisical.sh"
infisical_wait_ready >/dev/null; infisical_login >/dev/null
set -a; infisical_source_path "/" "$PROJECT_ID" "$ENVIRONMENT" >/dev/null; set +a
W="$W" python3 -I - <<'PY'
import base64, hashlib, hmac, os, secrets, urllib.parse
w = os.environ["W"]; u = urllib.parse.urlsplit(os.environ["SUPABASE_DB_URL"])
password = secrets.token_urlsafe(40)
salt = secrets.token_bytes(16)
salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 4096)
client = hmac.new(salted, b"Client Key", "sha256").digest()
server = hmac.new(salted, b"Server Key", "sha256").digest()
b = lambda x: base64.b64encode(x).decode()
verifier = f"SCRAM-SHA-256$4096:{b(salt)}${b(hashlib.sha256(client).digest())}:{b(server)}"
url = f"postgresql://intel_rollback:{password}@{u.hostname}:{u.port or 5432}{u.path}?sslmode=require"
for name, value in (("url", url), ("url.env", "INTEL_ROLLBACK_DB_URL=" + url + "\n"), ("verifier.sql", "\\set verifier '" + verifier + "'\n")):
    with open(os.open(f"{w}/{name}", os.O_WRONLY | os.O_CREAT, 0o600), "w") as handle:
        handle.write(value)
PY
cat "$W/verifier.sql" "$SQL" | /root/prodops-assurance/release/recovery/psql.sh >/dev/null 2>"$W/err" || { echo "role not created or changed (see the error length: $(wc -c <"$W/err") bytes; not printed)"; exit 1; }
infisical secrets set --file="$W/url.env" --path=/intel-rollback --env="$ENVIRONMENT" --projectId="$PROJECT_ID" --domain="$DOMAIN" --token="$INFISICAL_TOKEN" >/dev/null 2>&1 || { echo "storing the secret failed"; exit 1; }
back="$(infisical secrets get INTEL_ROLLBACK_DB_URL --path=/intel-rollback --env="$ENVIRONMENT" --projectId="$PROJECT_ID" --domain="$DOMAIN" --token="$INFISICAL_TOKEN" --plain --silent)"
[ "$back" = "$(cat "$W/url")" ] || { echo "stored value does not read back as written"; exit 1; }
unset back; echo "rollback role created and secret stored in /intel-rollback"
