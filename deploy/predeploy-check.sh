#!/bin/bash
# Read-only check before merging anything that will restart services, and again after (service health).
# Exit 0 = CLEAR, 1 = BLOCK: wait, or escalate. Changes nothing.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/release-window.sh"
REPO_ROOT="${PREDEPLOY_REPO_ROOT:-/opt/starship-endeavour}"
GATES="${PREDEPLOY_GATE_DIR:-/root/work/p3/ops/containment-20261213}"
rc=0
block() { echo "BLOCK: $1"; rc=1; }

in_protected_period && block "protected period (see release-window.sh)"

# release gates
[ ! -e /var/lib/tjrhq/release-hold ] || block "release hold is set"
for f in GATE-MORNING-RESULT.txt GATE-EOD-RESULT.txt; do
  if [ ! -r "$GATES/$f" ]; then block "cannot read $f"; continue; fi
  last="$(grep -E '^[0-9-]{10} [0-9:]{8} (pre|last|post) (PASS|FAIL|CHECK)' "$GATES/$f" | tail -1)"
  echo "gate $f: ${last:0:60}"
  case "$last" in *" FAIL"*|*" CHECK"*|"") block "latest verdict in $f is not PASS";; esac
done

# service health, and active commands: any process beyond the unit's idle set is work a restart would kill
for spec in context-service:3 intelligence-scheduler:2 model-router:2 command-centre:1 command-bus:1 tg-xo:1 tg-capacitybot:1; do
  u="${spec%:*}"; idle="${spec#*:}"
  state="$(systemctl is-active "$u")"; restarts="$(systemctl show -p NRestarts --value "$u")"
  cg="$(systemctl show -p ControlGroup --value "$u")"
  n="$(wc -l <"/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null || echo 0)"
  echo "service $u: $state restarts=$restarts processes=$n (idle $idle)"
  [ "$state" = active ] || block "$u is $state"
  [ "$n" -le "$idle" ] || block "$u has $((n - idle)) extra process(es): a command may be running"
done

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

# pending approvals: stored ones survive a restart; the two held only in bot memory cannot be seen from outside
echo "pending approvals: stored approvals survive a restart. NOT VISIBLE and lost by it: an unconfirmed XO /revs_generate button, a half-entered capacity bot experiment"
echo "live commit $(git -C "$REPO_ROOT" rev-parse --short=9 HEAD); remote main $(git -C "$REPO_ROOT" ls-remote origin refs/heads/main | cut -c1-9)"
[ $rc = 0 ] && echo "CLEAR"
exit $rc
