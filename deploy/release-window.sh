#!/bin/bash
# Protected-period helpers for deploy/auto-deploy.sh (sourced, not executed).
#
# 2026-12-18 (Principal direction: fix, verify, deploy, confirm): the fixed 09:30/14:30 release windows are gone. A merged
# change is pulled and the stale services restart on the next 5-minute cycle. Inside a protected period NOTHING is pulled,
# rebuilt or restarted: a restart or a HEAD change would break a release gate (same process and commit from its "pre" to its
# "last" run) or interrupt the morning collection or a brief. Melbourne time, both ends included; each starts 5 minutes early
# so a deploy that begins just before cannot still be restarting when the protected work starts:
#   05:55-07:10  daily collection, legacy morning gate and 07:00 brief
#   07:25-08:10  ed-6 morning gate and 08:00 brief
#   12:20-12:40  midday brief
#   17:05-18:10  evening gate and 18:00 brief
# Emergency override ONLY: deploy/urgent-override.sh "<reason>". It lasts 15 minutes, needs a written reason, and every run
# that uses it appends to urgent-override.log beside the flag. No record, no override. An empty or hand-touched flag is
# ignored. Inside a gate period an override can hold that edition. The brief-window HOLD in auto-deploy.sh still applies.

in_protected_period() {
  local mins; mins="$(melbourne_mins)"
  # 05:55-07:10 = 355-430, 07:25-08:10 = 445-490, 12:20-12:40 = 740-760, 17:05-18:10 = 1025-1090
  { [ "$mins" -ge 355 ] && [ "$mins" -le 430 ]; } ||
  { [ "$mins" -ge 445 ] && [ "$mins" -le 490 ]; } ||
  { [ "$mins" -ge 740 ] && [ "$mins" -le 760 ]; } ||
  { [ "$mins" -ge 1025 ] && [ "$mins" -le 1090 ]; }
}

melbourne_mins() {
  local hm
  hm="${AUTO_DEPLOY_NOW_HHMM:-$(TZ=Australia/Melbourne date +%H:%M)}"   # AUTO_DEPLOY_NOW_HHMM: test override only
  echo $((10#${hm%%:*} * 60 + 10#${hm##*:}))
}

urgent_flag_path() {
  echo "${AUTO_DEPLOY_URGENT_FLAG:-${AUTO_DEPLOY_STATE_DIR:-$(git rev-parse --absolute-git-dir)/auto-deploy-state}/urgent-restart}"
}

# True only for a fresh flag with a written reason AND a successful audit record.
urgent_override_active() {
  local f line log
  f="$(urgent_flag_path)"
  [ -n "$(find "$f" -maxdepth 0 -mmin -15 2>/dev/null)" ] || return 1
  line="$(head -n 1 "$f" 2>/dev/null)"
  if ! [[ "$line" =~ ^reason=.{15,} ]]; then
    echo "[auto-deploy] urgent flag IGNORED: no written reason (use deploy/urgent-override.sh)" >&2
    return 1
  fi
  log="$(dirname "$f")/urgent-override.log"
  if ! printf '%s used head=%s %s\n' "$(date -Is)" "$(git rev-parse --short=9 HEAD 2>/dev/null)" "$(tr '\n' ' ' <"$f")" >>"$log" 2>/dev/null; then
    echo "[auto-deploy] urgent override REFUSED: cannot write $log" >&2
    return 1
  fi
  echo "[auto-deploy] URGENT OVERRIDE of a protected period: $line" >&2
}

# True when a pull, rebuild or restart must wait for the current protected period to end.
restart_deferred() {
  in_protected_period || return 1
  urgent_override_active && return 1
  return 0
}
