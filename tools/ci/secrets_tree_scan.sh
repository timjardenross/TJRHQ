#!/bin/bash
# Whole-tree secrets scan, used by .github/workflows/ci.yml (weekly, manual, and whenever the scan's own files change).
#
#   tools/ci/secrets_tree_scan.sh        needs gitleaks on PATH (or GITLEAKS=/path/to/gitleaks)
#
# 1. Scans every tracked file at HEAD (an export, so ignored and untracked files on a workstation play no part).
# 2. Proves the scan can still fail: plants a made-up key in files that have an allowlist entry in .gitleaks.toml and
#    requires every one to be reported. An allowlist entry that had grown to cover a whole file would fail here.
set -euo pipefail

GITLEAKS="${GITLEAKS:-gitleaks}"
ROOT="$(git rev-parse --show-toplevel)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

mkdir "$WORK/tree"
git -C "$ROOT" archive HEAD | tar -x -C "$WORK/tree"
cp "$ROOT/.gitleaks.toml" "$WORK/config.toml"   # the working copy's config, so a change to it is tested before it lands
cd "$WORK/tree"

echo "Scanning every tracked file at $(git -C "$ROOT" rev-parse --short HEAD)"
"$GITLEAKS" dir . --no-banner --redact --config "$WORK/config.toml"

# Files with an allowlist entry; the planted value is assembled here so this script never holds a matchable string itself.
PLANT_IN=(
  tests/test_notification_error_redaction.py
  tools/ops/run_live_cycle.py
  deploy/caddy/RELEASE-RUNBOOK.md
)
planted="k9Xw2Qm7""Zr4Tn8Lp3""Vs6Hd1Jf5Gb0Yc"
for f in "${PLANT_IN[@]}"; do
  [ -f "$f" ] || { echo "self-test: $f no longer exists; update PLANT_IN in tools/ci/secrets_tree_scan.sh" >&2; exit 1; }
  printf '\napi_key = "%s"\n' "$planted" >> "$f"
done
rc=0
"$GITLEAKS" dir . --no-banner --redact --config "$WORK/config.toml" --report-format json --report-path "$WORK/planted.json" \
  >/dev/null 2>&1 || rc=$?
found="$(python3 -c 'import json,sys; print(len({f["File"] for f in json.load(open(sys.argv[1]))}))' "$WORK/planted.json")"
if [ "$rc" != 1 ] || [ "$found" != "${#PLANT_IN[@]}" ]; then
  echo "self-test FAILED: planted a made-up key in ${#PLANT_IN[@]} allowlisted files; the scan exited $rc and reported $found of them." >&2
  echo "An allowlist entry in .gitleaks.toml is hiding more than the one value it was written for." >&2
  exit 1
fi
echo "self-test passed: a made-up key planted in ${#PLANT_IN[@]} allowlisted files was reported in all of them"
