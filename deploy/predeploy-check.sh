#!/bin/bash
# Read-only check to run before merging anything that will restart services. Exit 0 = clear, 1 = wait or escalate.
# It does not see a conversation or approval held in a bot's memory: the activity lines are for a person to judge.
set -uo pipefail
REPO_ROOT="${PREDEPLOY_REPO_ROOT:-/opt/starship-endeavour}"
AUTO_DEPLOY_URGENT_FLAG=/nonexistent   # the check reports the period itself; an urgent flag must not hide it
. "$(dirname "${BASH_SOURCE[0]}")/release-window.sh"
rc=0
block() { echo "BLOCK: $1"; rc=1; }
in_protected_period && block "protected period (see release-window.sh)"
[ ! -e /var/lib/tjrhq/release-hold ] || block "release hold is set"
running="$(journalctl -u intelligence-scheduler --since "-30 min" --no-pager -o cat 2>/dev/null | python3 -c '
import re, sys
open_jobs = {}
for line in sys.stdin:
    m = re.search(r"Running job \"(.+?) \(trigger", line)
    if m: open_jobs[m.group(1)] = 1
    m = re.search(r"Job \"(.+?) \(trigger.*(executed successfully|raised an exception)", line)
    if m: open_jobs.pop(m.group(1), None)
print(", ".join(open_jobs))')"
[ -z "$running" ] || block "scheduler job in flight: $running"
for u in command-bus tg-xo tg-capacitybot; do
  echo "activity $u, last 10 min: $(journalctl -u "$u" --since "-10 min" --no-pager -o cat 2>/dev/null | grep -ciE "approv|executing|callback|received") line(s)"
done
echo "live commit $(git -C "$REPO_ROOT" rev-parse --short=9 HEAD); remote main $(git -C "$REPO_ROOT" ls-remote origin refs/heads/main | cut -c1-9)"
[ $rc = 0 ] && echo "CLEAR"
exit $rc
