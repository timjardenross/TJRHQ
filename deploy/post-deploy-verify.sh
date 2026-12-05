#!/bin/bash
# Post-deployment verification for the services auto-deploy.sh manages. It restarts nothing, deploys nothing and rolls
# nothing back; the only thing it can write is the status file named by --record.
#
# WHAT THIS IS: a process-state check. It says whether each managed unit is running, stayed up through a settling period
# and runs the commit auto-deploy.sh last recorded for it. It does NOT test that an application works: a unit can pass
# here and still serve errors. Functional health stays with each service's own checks and alerts.
#
#   deploy/post-deploy-verify.sh                  report
#   deploy/post-deploy-verify.sh --strict         PENDING and UNKNOWN also count as failure
#   deploy/post-deploy-verify.sh --record FILE    also write the result to FILE as JSON (atomic)
#
# Exit: 0 passed (PENDING, SKIP and MAINT allowed) | 1 a unit is down or unstable (or --strict) | 2 nothing failed, but
# something could not be verified (UNKNOWN).
#
# Per unit (lcars-portal.service plus every unit in auto-deploy-services.conf):
#   SKIP     masked: held off or retired on purpose (the convention auto-deploy.sh follows; see PAUSES.md)
#   MAINT    named in the maintenance file (below): not checked
#   FAIL     not active (running); or it restarted during the settling period
#   UNKNOWN  not installed on this host; no deployment record, or one naming a commit this checkout lacks; or git could
#            not compare the two commits. Never reported as OK.
#   PENDING  running an older commit and something it runs changed since: its restart is still to come (routine
#            releases wait for the 09:30 / 14:30 windows, and a brief window can hold two services a little longer)
#   OK       running, stable, nothing it runs changed since the commit it was deployed from
#
# Settling: every unit is read once, then the script sleeps ONCE for the longest remaining settle time (zero when every
# unit has already been up for SETTLE seconds), then reads again. A unit whose start time or restart counter moved in
# between is a FAIL, so a crash loop that happens to be up at both reads is still caught.
#
# What "something it runs changed" means is taken from auto-deploy.sh, not decided here: lcars-portal/ for the portal;
# for the rest deploy/service_paths.py when that file exists (the per-unit map auto-deploy.sh then uses), else the whole
# repository (the rule auto-deploy.sh uses today).
#
# Approved maintenance: create <state dir>/maintenance (the directory that holds the urgent-restart flag). Empty means
# every unit; otherwise one unit name per line. It is honoured for POST_DEPLOY_MAINTENANCE_HOURS (default 24) after its
# last modification and ignored after that, so a forgotten file cannot silence the check for good.
#
# NOT INSTALLED. See docs/ops/CI.md for the prepared unit and the conditions for wiring it in.

set -uo pipefail

REPO_ROOT="${AUTO_DEPLOY_REPO_ROOT:-/opt/starship-endeavour}"
SERVICES_CONF="${AUTO_DEPLOY_SERVICES_CONF:-$REPO_ROOT/deploy/auto-deploy-services.conf}"
SYSTEMCTL="${POST_DEPLOY_SYSTEMCTL:-systemctl}"
SETTLE="${POST_DEPLOY_SETTLE_SECONDS:-30}"
MAINT_HOURS="${POST_DEPLOY_MAINTENANCE_HOURS:-24}"
PYTHON="${AUTO_DEPLOY_PYTHON:-/usr/bin/python3}"
STRICT=0
RECORD=""
while [ $# -gt 0 ]; do
  case "$1" in
    --strict) STRICT=1 ;;
    --record) RECORD="${2:-}"; shift ;;
    *) echo "usage: $0 [--strict] [--record FILE]" >&2; exit 64 ;;
  esac
  shift
done

cd "$REPO_ROOT" || { echo "FAIL    cannot enter $REPO_ROOT"; exit 1; }
HEAD_SHA="$(git rev-parse --verify --quiet 'HEAD^{commit}' 2>/dev/null || true)"
STATE_DIR="${AUTO_DEPLOY_STATE_DIR:-$(git rev-parse --absolute-git-dir 2>/dev/null)/auto-deploy-state}"
SERVICE_PATHS="$REPO_ROOT/deploy/service_paths.py"
MAINT_FILE="${POST_DEPLOY_MAINTENANCE_FILE:-$STATE_DIR/maintenance}"

prop() { "$SYSTEMCTL" show -p "$2" --value "$1" 2>/dev/null || true; }
running() { [ "$(prop "$1" ActiveState)" = "active" ] && [ "$(prop "$1" SubState)" = "running" ]; }

MAINT_ACTIVE=0
if [ -e "$MAINT_FILE" ]; then
  if [ -n "$(find "$MAINT_FILE" -maxdepth 0 -mmin "-$((MAINT_HOURS * 60))" 2>/dev/null)" ]; then
    MAINT_ACTIVE=1
  else
    echo "NOTE    maintenance file is older than ${MAINT_HOURS}h and is ignored: $MAINT_FILE"
  fi
fi
in_maintenance() {
  [ "$MAINT_ACTIVE" = 1 ] || return 1
  ! grep -q '[^[:space:]]' "$MAINT_FILE" 2>/dev/null && return 0   # empty file: every unit
  grep -qxF "$1" "$MAINT_FILE" 2>/dev/null
}

units=("lcars-portal.service")
have_conf=1
if [ -f "$SERVICES_CONF" ]; then
  while IFS= read -r line; do
    svc="$(echo "$line" | sed 's/#.*//' | xargs || true)"
    [ -n "$svc" ] && units+=("$svc")
  done < "$SERVICES_CONF"
else
  have_conf=0
fi

declare -A status detail started restarts

# First read: sort out the units that need no settling, and find the longest settle time still outstanding.
wait_for=0
now="$(date +%s)"
for u in "${units[@]}"; do
  load="$(prop "$u" LoadState)"
  if [ "$load" = "masked" ]; then status[$u]=SKIP; detail[$u]="masked"; continue; fi
  if in_maintenance "$u"; then status[$u]=MAINT; detail[$u]="approved maintenance, not checked"; continue; fi
  if [ "$load" = "not-found" ]; then
    status[$u]=UNKNOWN; detail[$u]="not installed on this host (if it was retired, take it out of auto-deploy-services.conf)"; continue
  fi
  if ! running "$u"; then
    status[$u]=FAIL; detail[$u]="$(prop "$u" ActiveState)/$(prop "$u" SubState)"; continue
  fi
  started[$u]="$(prop "$u" ActiveEnterTimestamp)"
  restarts[$u]="$(prop "$u" NRestarts)"
  left="$SETTLE"   # start time unreadable: settle in full
  if epoch="$(date -d "${started[$u]}" +%s 2>/dev/null)" && [ -n "${started[$u]}" ]; then
    left=$(( SETTLE - (now - epoch) ))
  fi
  [ "$left" -gt "$wait_for" ] && wait_for="$left"
done

[ "$wait_for" -gt 0 ] && sleep "$wait_for"

# Is the unit behind what it should run? Sets status/detail for one running, settled unit.
check_commit() {
  local u="$1" key path sha rc why
  if [ "$u" = "lcars-portal.service" ]; then key="lcars-portal"; path="lcars-portal"; else key="svc-$u"; path="."; fi
  if [ -z "$HEAD_SHA" ]; then status[$u]=UNKNOWN; detail[$u]="running; the checkout has no readable HEAD"; return; fi
  sha="$(tr -d '[:space:]' < "$STATE_DIR/$key.sha" 2>/dev/null || true)"
  if [ -z "$sha" ]; then status[$u]=UNKNOWN; detail[$u]="running; no deployment record ($key.sha)"; return; fi
  if ! git cat-file -e "$sha^{commit}" 2>/dev/null; then
    status[$u]=UNKNOWN; detail[$u]="running; deployment record names a commit this checkout does not have (${sha:0:12})"; return
  fi
  if [ "$sha" = "$HEAD_SHA" ]; then status[$u]=OK; detail[$u]="on ${HEAD_SHA:0:9}"; return; fi
  rc=0; git diff --quiet "$sha" HEAD -- "$path" 2>/dev/null || rc=$?
  if [ "$rc" -gt 1 ]; then
    status[$u]=UNKNOWN; detail[$u]="running; git could not compare ${sha:0:9} with ${HEAD_SHA:0:9} (exit $rc)"; return
  fi
  if [ "$rc" = 1 ] && [ "$path" = "." ] && [ -f "$SERVICE_PATHS" ]; then
    # Same question auto-deploy.sh asks: exit 1 = nothing this unit runs changed; anything else = restart needed.
    rc=0; why="$(AUTO_DEPLOY_REPO_ROOT="$REPO_ROOT" "$PYTHON" "$SERVICE_PATHS" changed "$u" "$sha" 2>&1)" || rc=$?
    if [ "$rc" = 1 ]; then rc=0; else rc=1; fi
  fi
  if [ "$rc" = 0 ]; then
    status[$u]=OK; detail[$u]="on ${sha:0:9}; nothing it runs changed up to ${HEAD_SHA:0:9}"
  else
    status[$u]=PENDING; detail[$u]="on ${sha:0:9}; checkout is ${HEAD_SHA:0:9}, restart still to come"
  fi
}

# Second read: still up, and not restarted in between.
for u in "${units[@]}"; do
  [ -n "${status[$u]:-}" ] && continue
  if ! running "$u"; then
    status[$u]=FAIL; detail[$u]="did not stay up: $(prop "$u" ActiveState)/$(prop "$u" SubState)"; continue
  fi
  n="$(prop "$u" NRestarts)"
  if [ "$(prop "$u" ActiveEnterTimestamp)" != "${started[$u]}" ] || [ "$n" != "${restarts[$u]}" ]; then
    status[$u]=FAIL; detail[$u]="restarted during the ${SETTLE}s settling period (restart count ${restarts[$u]:-?} -> ${n:-?})"; continue
  fi
  check_commit "$u"
  case "$n" in ''|0) ;; *) detail[$u]="${detail[$u]}; systemd has restarted it $n time(s) since the unit was loaded" ;; esac
done

fail=0; pending=0; unknown=0
[ "$have_conf" = 0 ] && { echo "FAIL    services list not found: $SERVICES_CONF"; fail=1; }
for u in "${units[@]}"; do
  printf '%-7s %s: %s\n' "${status[$u]}" "$u" "${detail[$u]}"
  case "${status[$u]}" in FAIL) fail=1 ;; PENDING) pending=1 ;; UNKNOWN) unknown=1 ;; esac
done

if [ "$fail" = 1 ]; then result=failed; code=1
elif [ "$STRICT" = 1 ] && { [ "$pending" = 1 ] || [ "$unknown" = 1 ]; }; then result="failed (strict: pending or unverified)"; code=1
elif [ "$unknown" = 1 ]; then result="unverified"; code=2
elif [ "$pending" = 1 ]; then result="passed, restarts pending"; code=0
else result=passed; code=0
fi

if [ -n "$RECORD" ]; then
  {
    printf '{"checked_at":"%s","head":"%s","result":"%s","exit_code":%s,"scope":"process state only, not application health","units":{' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$HEAD_SHA" "$result" "$code"
    sep=""
    for u in "${units[@]}"; do printf '%s"%s":"%s"' "$sep" "$u" "${status[$u]}"; sep=","; done
    printf '}}\n'
  } > "$RECORD.tmp" 2>/dev/null && mv "$RECORD.tmp" "$RECORD" 2>/dev/null \
    || echo "NOTE    could not write the status file $RECORD" >&2
fi

echo "post-deploy verification (process state only, not application health): $result"
exit "$code"
