#!/bin/bash
# Retirement of the hosted-to-local synchronisation after a successful cutover. PREPARED ONLY: not run on production by the 6 Dec change.
# The sync code stays in the repo (sync.py, with_sync_secret.sh, the unit template in install_shadow.sh), so rollback is a unit change.
#
# Usage: retire_hosted_sync.sh [check|backup-timer|retire|verify|rollback]     (default: check, which changes nothing)
#   check          read-only: preconditions and current unit state
#   backup-timer   needs CUTOVER_APPROVED=yes. localbackup runs today only as OnSuccess of the sync service (drop-in
#                  onsuccess-backup.conf). Before the sync is retired it needs its own daily timer, or the backup stops.
#   retire         needs CUTOVER_APPROVED=yes. Stops, disables and masks the sync timer and service; sets the monitor to
#                  MODE=post_cutover with a drop-in. Refuses while a sync run is in progress. Then runs verify.
#   verify         read-only: the post-retirement state, then one read-only monitor run in post_cutover mode.
#   rollback       needs CUTOVER_APPROVED=yes. Unmasks and re-enables the sync, removes the MODE drop-in (monitor back to pre_cutover).
# Test overrides: SYSTEMCTL UNITS APP DATA PY.
set -uo pipefail
SYSTEMCTL=${SYSTEMCTL:-systemctl}
UNITS=${UNITS:-/etc/systemd/system}
APP=${APP:-/opt/tjrhq-intel-ops}
DATA=${DATA:-/var/lib/tjrhq-intel-ops}
PY=${PY:-/opt/starship-endeavour/platform-runtime/.venv/bin/python}
SYNC_TIMER=tjrhq-intel-ops-sync.timer
SYNC_SERVICE=tjrhq-intel-ops-sync.service
BACKUP_TIMER=tjrhq-intel-ops-localbackup.timer
BACKUP_SERVICE=tjrhq-intel-ops-localbackup.service
MONITOR_TIMER=tjrhq-intel-ops-monitor.timer
ROUTER=tjrhq-local-router.service
MODE_DROPIN="$UNITS/tjrhq-intel-ops-monitor.service.d/mode.conf"
fail() { echo "retire_hosted_sync: $*" >&2; exit 1; }
state() { $SYSTEMCTL "$1" "$2" 2>/dev/null || true; }   # the state word on stdout; is-* exit non-zero for anything but active or enabled
need_approval() { [ "${CUTOVER_APPROVED:-}" = yes ] || fail "this step changes units: set CUTOVER_APPROVED=yes once cutover is signed off"; }
[ "$(id -u)" = 0 ] || [ "${SYSTEMCTL}" != systemctl ] || fail "run as root"

check_line() { # label, expected, actual
  if [ "$2" = "$3" ]; then echo "ok    $1: $3"; return 0; fi
  echo "WAIT  $1: $3 (expected $2)"; return 1
}

check() {
  local rc=0
  check_line "router $ROUTER" active "$(state is-active "$ROUTER")" || rc=1
  check_line "backup timer $BACKUP_TIMER" enabled "$(state is-enabled "$BACKUP_TIMER")" || rc=1   # blocker until backup-timer has run
  check_line "backup state file" yes "$([ -f "$DATA/localintel-backup.json" ] && echo yes || echo no)" || rc=1
  check_line "sync timer $SYNC_TIMER" enabled "$(state is-enabled "$SYNC_TIMER")" || rc=1       # expected before retire
  check_line "monitor timer $MONITOR_TIMER" active "$(state is-active "$MONITOR_TIMER")" || rc=1
  return $rc
}

backup_timer() {
  need_approval
  [ -f "$UNITS/$BACKUP_SERVICE" ] || fail "$BACKUP_SERVICE is not installed in $UNITS: install it before adding a timer"
  cat >"$UNITS/$BACKUP_TIMER" <<UNIT
[Unit]
Description=Timer for the local intelligence store backup (replaces the sync OnSuccess trigger after cutover)
[Timer]
OnCalendar=*-*-* 02:45:00
RandomizedDelaySec=300
Persistent=true
[Install]
WantedBy=timers.target
UNIT
  $SYSTEMCTL daemon-reload
  $SYSTEMCTL enable --now "$BACKUP_TIMER" || fail "could not enable $BACKUP_TIMER"
}

retire() {
  need_approval
  [ "$(state is-enabled "$BACKUP_TIMER")" = enabled ] || fail "$BACKUP_TIMER is not enabled: run backup-timer first"
  case "$(state is-active "$SYNC_SERVICE")" in active | activating | deactivating) fail "a sync run is in progress: retire after it finishes" ;; esac
  $SYSTEMCTL disable --now "$SYNC_TIMER" || fail "could not disable $SYNC_TIMER"
  $SYSTEMCTL mask "$SYNC_SERVICE" || fail "could not mask $SYNC_SERVICE (a manual start would sync from hosted)"
  mkdir -p "$(dirname "$MODE_DROPIN")"
  printf '[Service]\nEnvironment=MODE=post_cutover\n' >"$MODE_DROPIN"
  $SYSTEMCTL daemon-reload
  verify
}

verify() {
  local rc=0
  check_line "sync timer enabled" disabled "$(state is-enabled "$SYNC_TIMER")" || rc=1
  check_line "sync timer active" inactive "$(state is-active "$SYNC_TIMER")" || rc=1
  check_line "sync service masked" masked "$(state is-enabled "$SYNC_SERVICE")" || rc=1
  check_line "sync service active" inactive "$(state is-active "$SYNC_SERVICE")" || rc=1
  check_line "backup timer enabled" enabled "$(state is-enabled "$BACKUP_TIMER")" || rc=1
  check_line "backup timer active" active "$(state is-active "$BACKUP_TIMER")" || rc=1
  check_line "monitor timer active" active "$(state is-active "$MONITOR_TIMER")" || rc=1
  check_line "monitor MODE drop-in" yes "$([ -f "$MODE_DROPIN" ] && echo yes || echo no)" || rc=1
  if [ "$rc" = 0 ] && [ -x "$APP/with_sync_secret.sh" ]; then
    echo "read-only monitor run in post_cutover mode:"
    MODE=post_cutover "$APP/with_sync_secret.sh" "$PY" "$APP/monitor.py" --read-only || rc=1
  fi
  return $rc
}

rollback() {
  need_approval
  rm -f "$MODE_DROPIN"
  $SYSTEMCTL unmask "$SYNC_SERVICE" || fail "could not unmask $SYNC_SERVICE"
  $SYSTEMCTL daemon-reload
  $SYSTEMCTL enable --now "$SYNC_TIMER" || fail "could not enable $SYNC_TIMER"
  echo "sync re-enabled; the monitor returns to MODE=pre_cutover (its default)"
}

case "${1:-check}" in
  check) check ;;
  backup-timer) backup_timer ;;
  retire) retire ;;
  verify) verify ;;
  rollback) rollback ;;
  *) fail "unknown subcommand: $1" ;;
esac
