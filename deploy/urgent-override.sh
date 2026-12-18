#!/bin/bash
# EMERGENCY ONLY: let auto-deploy pull and restart inside a protected period (see release-window.sh) for the next 15 minutes.
# Usage: urgent-override.sh "what is broken and why it cannot wait"    Cancel: delete the flag it prints.
set -euo pipefail
REPO_ROOT="${URGENT_REPO_ROOT:-/opt/starship-endeavour}"
reason="${1:-}"
[ "${#reason}" -ge 15 ] || { echo "a written reason of at least 15 characters is required" >&2; exit 2; }
dir="$(git -C "$REPO_ROOT" rev-parse --absolute-git-dir)/auto-deploy-state"
[ -d "$dir" ] || { echo "no auto-deploy state directory: $dir" >&2; exit 2; }
log="$dir/urgent-override.log"; touch "$log"; chown --reference="$dir" "$log" 2>/dev/null || true
by="${SUDO_USER:-$(id -un)}"
printf 'reason=%s\nby=%s\nat=%s\n' "$(tr '\n' ' ' <<<"$reason")" "$by" "$(date -Is)" >"$dir/urgent-restart"
chmod 644 "$dir/urgent-restart"
echo "$(date -Is) requested by=$by reason=$reason" >>"$log"
logger -t auto-deploy "URGENT OVERRIDE requested by $by: $reason" || true
echo "override set for 15 minutes: $dir/urgent-restart"
