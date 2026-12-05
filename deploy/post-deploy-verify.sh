#!/bin/bash
# Post-deployment verification for the services auto-deploy.sh manages. Read-only: it restarts nothing and changes nothing.
#
#   deploy/post-deploy-verify.sh            report; exit 1 if a managed service is down or crash-looping
#   deploy/post-deploy-verify.sh --strict   also exit 1 if a service still runs code older than the checkout
#
# For each unit in auto-deploy-services.conf, plus lcars-portal.service:
#   masked                      reported, never a failure (held off on purpose)
#   not active (running)        FAIL
#   up for less than SETTLE s   waits once for the remainder, then checks again, so a crash loop is not read as healthy
#   deployed commit != HEAD     PENDING: auto-deploy.sh records the commit each service was last restarted on; a difference
#                               means the restart is still to come (routine releases wait for the 09:30 / 14:30 windows)
#
# Not installed as a unit. Run it by hand after a release, or see docs/ops/CI.md for the proposed wiring.

set -uo pipefail

REPO_ROOT="${AUTO_DEPLOY_REPO_ROOT:-/opt/starship-endeavour}"
SERVICES_CONF="${AUTO_DEPLOY_SERVICES_CONF:-$REPO_ROOT/deploy/auto-deploy-services.conf}"
SYSTEMCTL="${POST_DEPLOY_SYSTEMCTL:-systemctl}"
SETTLE="${POST_DEPLOY_SETTLE_SECONDS:-30}"
STRICT=0
[ "${1:-}" = "--strict" ] && STRICT=1

cd "$REPO_ROOT" || { echo "FAIL cannot enter $REPO_ROOT"; exit 1; }
HEAD_SHA="$(git rev-parse HEAD 2>/dev/null || true)"
STATE_DIR="${AUTO_DEPLOY_STATE_DIR:-$(git rev-parse --absolute-git-dir 2>/dev/null)/auto-deploy-state}"

prop() { "$SYSTEMCTL" show -p "$2" --value "$1" 2>/dev/null || true; }

# Seconds since the unit became active; empty if unknown.
uptime_of() {
  local ts epoch
  ts="$(prop "$1" ActiveEnterTimestamp)"
  [ -z "$ts" ] && return 0
  epoch="$(date -d "$ts" +%s 2>/dev/null)" || return 0
  echo $(( $(date +%s) - epoch ))
}

running() { [ "$(prop "$1" ActiveState)" = "active" ] && [ "$(prop "$1" SubState)" = "running" ]; }

fail=0
pending=0

# $1 unit, $2 state-file key, $3 path whose changes make the unit stale
verify() {
  local unit="$1" key="$2" path="$3" up sha
  if [ "$(prop "$unit" LoadState)" = "masked" ]; then
    echo "SKIP    $unit: masked"
    return
  fi
  if ! running "$unit"; then
    echo "FAIL    $unit: $(prop "$unit" ActiveState)/$(prop "$unit" SubState)"
    fail=1
    return
  fi
  up="$(uptime_of "$unit")"
  if [ -n "$up" ] && [ "$up" -lt "$SETTLE" ]; then
    sleep $(( SETTLE - up ))
    if ! running "$unit"; then
      echo "FAIL    $unit: did not stay up for ${SETTLE}s after its last start"
      fail=1
      return
    fi
  fi
  sha="$(cat "$STATE_DIR/$key.sha" 2>/dev/null || true)"
  if [ -n "$sha" ] && [ -n "$HEAD_SHA" ] && [ "$sha" != "$HEAD_SHA" ] && ! git diff --quiet "$sha" HEAD -- "$path" 2>/dev/null; then
    echo "PENDING $unit: running, on ${sha:0:9}; checkout is ${HEAD_SHA:0:9}"
    pending=1
    return
  fi
  echo "OK      $unit"
}

verify lcars-portal.service lcars-portal lcars-portal
if [ -f "$SERVICES_CONF" ]; then
  while IFS= read -r line; do
    svc="$(echo "$line" | sed 's/#.*//' | xargs || true)"
    [ -z "$svc" ] && continue
    verify "$svc" "svc-$svc" .
  done < "$SERVICES_CONF"
else
  echo "FAIL    services list not found: $SERVICES_CONF"
  fail=1
fi

if [ "$fail" -ne 0 ]; then echo "post-deploy verification: FAILED"; exit 1; fi
if [ "$pending" -ne 0 ] && [ "$STRICT" -eq 1 ]; then echo "post-deploy verification: restarts pending (strict)"; exit 1; fi
echo "post-deploy verification: passed"
