#!/bin/bash
# Protected-period helpers for deploy/auto-deploy.sh (sourced, not executed).
#
# 2026-12-18 (Principal direction: fix, verify, deploy, confirm): the fixed 09:30/14:30 release windows are gone. A merged
# change is pulled and the stale services restart on the next 5-minute cycle, except inside the protected periods below,
# where a restart or a HEAD change would break a release gate (same process and commit from its "pre" to its "last" run)
# or interrupt the morning collection or a brief. All times Australia/Melbourne, both ends included:
#   06:00-07:10  daily collection, legacy morning gate and 07:00 brief
#   07:30-08:10  ed-6 morning gate and 08:00 brief
#   12:25-12:40  midday brief
#   17:10-18:10  evening gate and 18:00 brief
# The pull is held with the restarts so running services never sit on a tree that moved under them.
# Override for urgent remediation or rollback: touch the flag file below; it counts for 60 minutes. Inside a gate period this
# can hold that edition, so treat it as an escalation. The brief-window HOLD in auto-deploy.sh still applies on top.
# AUTO_DEPLOY_RELEASE_WINDOWS=0 switches the protection off entirely (operators should not).
RELEASE_WINDOWS="${AUTO_DEPLOY_RELEASE_WINDOWS:-1}"

melbourne_mins() {
  local hm
  hm="${AUTO_DEPLOY_NOW_HHMM:-$(TZ=Australia/Melbourne date +%H:%M)}"   # AUTO_DEPLOY_NOW_HHMM: test override only
  echo $((10#${hm%%:*} * 60 + 10#${hm##*:}))
}

in_protected_period() {
  local mins; mins="$(melbourne_mins)"
  # 06:00-07:10 = 360-430, 07:30-08:10 = 450-490, 12:25-12:40 = 745-760, 17:10-18:10 = 1030-1090
  { [ "$mins" -ge 360 ] && [ "$mins" -le 430 ]; } ||
  { [ "$mins" -ge 450 ] && [ "$mins" -le 490 ]; } ||
  { [ "$mins" -ge 745 ] && [ "$mins" -le 760 ]; } ||
  { [ "$mins" -ge 1030 ] && [ "$mins" -le 1090 ]; }
}

urgent_flag_active() {
  local f="${AUTO_DEPLOY_URGENT_FLAG:-${AUTO_DEPLOY_STATE_DIR:-$(git rev-parse --absolute-git-dir)/auto-deploy-state}/urgent-restart}"
  [ -n "$(find "$f" -maxdepth 0 -mmin -60 2>/dev/null)" ]
}

# True when a restart, rebuild or pull must wait for the current protected period to end.
restart_deferred() {
  [ "$RELEASE_WINDOWS" = "1" ] || return 1
  urgent_flag_active && return 1
  in_protected_period
}
