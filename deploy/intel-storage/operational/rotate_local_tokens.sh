#!/bin/bash
# Rotate the local signing secret and the two local service tokens (write = intel_app, read = intel_read).
# Changing the secret invalidates every token signed with the old one, so the old tokens stop working when the services restart.
#   rotate_local_tokens.sh            write the new secret and tokens; restart any local unit that is running; check old tokens refused
#   TOKEN_DAYS=90 rotate_local_tokens.sh   token lifetime (default 365)
# Prints only paths, statuses and the expiry date. Never prints a secret or a token.
set -euo pipefail
umask 077
SVC=tjrhq-intel-rest
DIR=/etc/tjrhq-local-rest
OPT=/opt/tjrhq-local-rest
DAYS=${TOKEN_DAYS:-365}
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
[ -f "$OPT/mint_token.py" ] || { echo "$OPT/mint_token.py missing; run install_local_rest.sh first" >&2; exit 1; }
install -d -m 0700 -o root -g root "$DIR/tokens"
W=$(mktemp -d "$DIR/.rotate.XXXXXX")
trap 'rm -rf "$W"' EXIT

# 1. new signing secret, 48 random bytes as base64, no trailing newline, readable only by the service identity
head -c 48 /dev/urandom | base64 -w0 >"$W/jwt-secret"
chown "$SVC:$SVC" "$W/jwt-secret"; chmod 0400 "$W/jwt-secret"

# 2. the two service tokens, minted with the new secret
python3 -I -B "$OPT/mint_token.py" intel_app "$W/jwt-secret" "$DAYS" >"$W/write.token"
python3 -I -B "$OPT/mint_token.py" intel_read "$W/jwt-secret" "$DAYS" >"$W/read.token"
chown root:root "$W/write.token" "$W/read.token"; chmod 0600 "$W/write.token" "$W/read.token"

# 3. keep the old write token only to prove it is refused after the restart; it is deleted at the end
old_write=""; [ -f "$DIR/tokens/write.token" ] && { cp -p "$DIR/tokens/write.token" "$W/old-write.token"; old_write="$W/old-write.token"; }

# 4. replace in place (atomic rename), so no unit ever reads a half-written file
install -m 0400 -o "$SVC" -g "$SVC" "$W/jwt-secret" "$DIR/jwt-secret.new" && mv -f "$DIR/jwt-secret.new" "$DIR/jwt-secret"
install -m 0600 -o root -g root "$W/write.token" "$DIR/tokens/write.token.new" && mv -f "$DIR/tokens/write.token.new" "$DIR/tokens/write.token"
install -m 0600 -o root -g root "$W/read.token" "$DIR/tokens/read.token.new" && mv -f "$DIR/tokens/read.token.new" "$DIR/tokens/read.token"
rm -f "$DIR/tokens/"*.old "$DIR/jwt-secret.old"

# 5. restart the local units that are running so they read the new secret; units that are stopped read it when started
restarted=0
for unit in tjrhq-local-rest-postgrest tjrhq-local-rest-front tjrhq-local-router; do
  if systemctl is-active --quiet "$unit.service"; then
    systemctl restart "$unit.service"; restarted=$((restarted + 1))
  fi
done
echo "rotated: $DIR/jwt-secret, $DIR/tokens/write.token, $DIR/tokens/read.token (expires in $DAYS days); running units restarted: $restarted"

# 6. the old write token must now be refused by the router (only checked when the router is running)
if [ -n "$old_write" ] && systemctl is-active --quiet tjrhq-local-router.service; then
  sleep 3
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $(cat "$old_write")" "http://127.0.0.1:18430/rest/v1/alerts?select=id&limit=1" || true)
  echo "old write token through the router: HTTP $code (expected 401)"
fi
