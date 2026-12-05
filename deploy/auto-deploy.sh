#!/bin/bash
# Pull-based auto-deploy for the VM half of this platform (2026-09-07).
#
# Merging a PR on GitHub only ever updated main - nothing on this VM ever
# checked GitHub, so every backend fix required the Captain to SSH in and
# `git pull` by hand (confirmed: no webhook receiver, no self-hosted GitHub
# Actions runner, no auto-deploy script anywhere in this repo before this
# one). The frontend (lcars-portal) already closes this loop automatically
# via Vercel; this closes the other half, on the same polling-timer pattern
# every other job on this VM already uses (see auto-deploy.timer) rather
# than exposing a new inbound webhook endpoint.
#
# Safety rules, in order:
#   1. Never touches a working tree with uncommitted changes to a TRACKED
#      file - a manual in-progress edit on this VM always wins over
#      automation. Aborts loudly instead. Untracked files are not checked
#      here (see the dirty-check below for why - they can't be endangered
#      by a fast-forward pull the way a modified tracked file can).
#   2. Fast-forward only. Never merges, never rebases, never resolves a
#      conflict. If history has diverged, stop and surface it - this repo's
#      main should only ever move forward from this VM's point of view.
#   3. Never runs `git push` - read-only against GitHub, this VM only ever
#      pulls.
#
# 2026-09-21 (staleness rework — see memory
# auto-deploy-skips-restart-on-local-commits-2026-09-21): this used to
# ONLY restart services inside the "we just pulled a new commit" branch,
# which is exactly the case a commit made DIRECTLY ON THIS VM (the normal
# in-place Claude-session workflow) never hits — that commit is already
# at HEAD locally the moment it's made, so there is nothing to pull, so
# nothing ever restarted. Diagnosed live: intelligence-scheduler.service
# ran for 2 days on a pre-rename AttentionDecision class after a same-VM
# commit renamed one of its fields, and only surfaced when its weekly
# drill job finally exercised the mismatch.
#
# Fix: service restarts are now driven by STALENESS (does the unit's own
# `ActiveEnterTimestamp` predate the newest relevant commit already on
# disk), checked unconditionally on every run of this script regardless
# of whether a pull happened this cycle. This one mechanism now covers
# both cases:
#   - a real `git pull` landing new commits (the newest commit's time
#     moves forward, almost certainly past every running service's start
#     time) - same effective behaviour as the old "restart on any pull";
#   - a commit already made directly on this VM before this script ever
#     ran (no pull needed - HEAD hasn't moved, but the commit's own
#     timestamp is still newer than a long-running service's start time).
#
# Service scoping:
#   - lcars-portal.service: staleness measured against the newest commit
#     touching `lcars-portal/` specifically (it needs `npm ci && npm run
#     build` first, not just a restart - a Next.js production server is
#     pre-compiled).
#   - Everything else in SERVICES_CONF (see auto-deploy-services.conf):
#     staleness measured against the whole repo, then (2026-12-03) narrowed
#     by deploy/service_paths.py to the paths each unit actually runs - see
#     the "path-aware staleness" block below.
#   - The rest of this VM's automation (delivery-reconciler.timer,
#     hq-evolution.timer, etc.) needs NO restart at all: they're oneshot
#     jobs re-invoked fresh from disk on their own schedule, so they pick
#     up new code on their very next scheduled run automatically.
#
# A restart target that doesn't exist (wrong or stale unit name, or one
# that has simply never been started so has no ActiveEnterTimestamp) just
# logs a warning and moves on - it never silently restarts the WRONG unit
# under a different name. See auto-deploy-services.conf's own header for
# why that list must be verified against this VM's actual `systemctl`
# output, not assumed from this repo's deploy/*.service filenames
# (confirmed drift: this repo's xo-bot.service file names a unit that
# isn't what actually runs - telegram-bots/xo/app.py's own restart
# command targets "tg-xo.service" instead).

set -euo pipefail

# Overridable via env for testing; production always runs with the defaults.
REPO_ROOT="${AUTO_DEPLOY_REPO_ROOT:-/opt/starship-endeavour}"
BRANCH="${AUTO_DEPLOY_BRANCH:-main}"
SERVICES_CONF="${AUTO_DEPLOY_SERVICES_CONF:-$REPO_ROOT/deploy/auto-deploy-services.conf}"
SYSTEMCTL="${AUTO_DEPLOY_SYSTEMCTL:-systemctl}"
LOG_PREFIX="[auto-deploy]"

cd "$REPO_ROOT"

# 2026-09-22: hq-evolution.service writes several files under
# data/self-improvement/ every cycle (evolution_summary.json,
# finding_staleness.jsonl, opportunity_id_counter.txt) but never commits
# them - deliberately (evolution_orchestrator.py's own module docstring:
# "never touches git ... HQ Evolution's overnight authority ends at
# investigation and proposal"). Left uncommitted, the very next cycle
# permanently dirties this checkout, and the dirty-check below then aborts
# EVERY cycle forever after that - not just for hq-evolution's own next
# run, for every service in SERVICES_CONF plus lcars-portal, since this is
# the one shared checkout all of them are staleness-checked against.
# Confirmed live: an unbroken streak of these ABORTs in journalctl from at
# least 2026-09-19 to 2026-09-22.
#
# STASHED, not committed. A commit was the first fix tried here and it was
# wrong: this script's own rules #2 and #3 above (fast-forward only, never
# push) mean a local commit can only ever be reconciled with origin/$BRANCH
# by being an ancestor of it or vice versa. The moment origin/$BRANCH ALSO
# advances independently before this VM's own commit is separately pushed
# upstream (by whatever out-of-band process produces the periodic "chore
# (self-improvement): auto-sync tracked state files" commits already seen
# on main), the two histories have genuinely diverged and `git merge
# --ff-only` can never succeed again - reproducing, one layer up, the
# exact permanent-divergence bug this whole fix exists to close (see
# run_daily_cycle.sh's own near-identical fix and its comment for the
# general shape of that failure). Confirmed live in testing: a real
# incoming commit plus one local auto-commit produced exactly this
# "Not possible to fast-forward" abort. A stash never becomes history, so
# it can never diverge from anything - it's popped back the moment the
# pull window closes below, on every exit path (clean pull, no-op, or a
# genuine fast-forward failure on something ELSE), so the live files on
# disk (read directly by anything that doesn't go through git, e.g. a
# dashboard) are only ever unavailable for the few seconds the pull
# itself takes, never for as long as some OTHER unrelated dirty file
# happens to block the rest of this cycle.
STASHED_SELF_IMPROVEMENT=0
if [ -n "$(git status --porcelain --untracked-files=no -- data/self-improvement)" ]; then
  # 2026-09-22: confirmed live - this failed silently ("Cannot save the
  # current status", exit 1, no further script output) the first two
  # times this ran on the VM. Root cause: `deploy` (the user
  # auto-deploy.service runs as) has never needed a git identity before
  # this stash - every git operation here before it was a fetch or a
  # fast-forward merge, neither of which creates a commit. A stash entry
  # IS a commit (git stash push calls commit-tree internally), and
  # git-stash's own wrapper collapses commit-tree's real "empty ident
  # name/email not allowed" failure into that generic one-liner. Passing
  # identity inline here - rather than relying on the `deploy` account
  # having git config set up out-of-band - means this doesn't depend on
  # implicit VM-provisioning state that can silently go missing again on
  # a fresh box (same class of gap as the tools/.venv-alert mistake this
  # file's own alert-dispatch code just went through).
  git -c user.name="auto-deploy.sh" -c user.email="auto-deploy@starship-endeavour.local" \
    stash push --quiet -- data/self-improvement
  STASHED_SELF_IMPROVEMENT=1
fi

restore_self_improvement_stash() {
  if [ "$STASHED_SELF_IMPROVEMENT" = "1" ]; then
    if git stash pop --quiet; then
      STASHED_SELF_IMPROVEMENT=0
    else
      echo "$LOG_PREFIX WARNING: could not restore stashed data/self-improvement/ changes - see \`git stash list\` on this VM. Needs a human." >&2
    fi
  fi
}

# --untracked-files=no: a new untracked file (several live processes on this
# VM drop one, e.g. self-improvement/mission-dispatch handoff docs, before a
# separate job commits it later) can't be endangered by a fast-forward pull -
# it isn't part of the tree git is fast-forwarding. The one real edge case
# (an incoming commit adds a file at that same untracked path) is still
# caught: `git merge --ff-only` below refuses to clobber an untracked file
# and fails loudly, which is exactly the existing "fast-forward failed"
# abort path. What this check still must catch is an uncommitted EDIT to an
# already-tracked file - that's the one thing a pull could actually stomp on.
#
# 2026-09-26 (fresh HQ audit found auto-deploy.service ABORTing on EVERY
# cycle, with journalctl showing an unbroken streak - no auto-deploy had
# landed in a long time): mission-engineering-dispatch.service runs every
# 15 minutes and, as part of its normal, expected operation, rewrites
# these TRACKED files every single cycle:
#   - .id-counters.json
#   - data/self-improvement/review/evolution_summary.json
#   - data/self-improvement/review/finding_staleness.jsonl
#   - data/self-improvement/review/opportunity_id_counter.txt
#   - data/self-improvement/review/mission_dispatch_log.jsonl (its own
#     idempotent dispatch log - DISPATCH_LOG_NAME in
#     core/engineering/mission_dispatch.py)
# sync-self-improvement-state.service already owns committing the first
# four of these on its own 3-minute cycle (see its STATE_FILES allowlist
# in deploy/sync-self-improvement-state.sh) - mission_dispatch_log.jsonl
# is the same class of mechanically-rewritten state file but isn't yet in
# that allowlist (a separate, pre-existing gap, not fixed here). Either
# way, none of these five paths are ever a human's real in-progress edit,
# so a modification confined to them is not the "manual WIP" case this
# guard exists to protect - it's `data/self-improvement/review/` acting
# exactly as its own header describes: "mechanically-rewritten tracked
# state files", permanently re-dirtying the tree faster than the 3-minute
# sync job can commit-and-push it, tripping this guard on every 5-minute
# auto-deploy cycle in between.
#
# Fix: exclude the specific known-owned paths from the dirty-check
# pathspec, not the untracked-files flag above (that would silently widen
# protection for genuinely untracked human/other-automation output too,
# which is not the fix this bug needs) and not by committing them here
# (that would blur ownership - these paths are already owned and
# committed by sync-self-improvement-state.service; auto-deploy.sh has no
# business writing to git history). A real uncommitted edit ANYWHERE else
# - including a new, not-yet-allowlisted file under
# data/self-improvement/review/ that isn't one of the paths above, or any
# genuine human WIP - still trips this guard exactly as before.
#
# 2026-11-08: core/mission-control/registry/mission-index.txt is no longer
# tracked. The registry lives outside the checkout (MISSION_REGISTRY_PATH),
# so it is not excluded here.
DIRTY_CHECK_EXCLUDES=(
  ':!.id-counters.json'
  ':!data/self-improvement/review'
  ':!Missions/Engineering-Handoffs'
)
if [ -n "$(git status --porcelain --untracked-files=no -- . "${DIRTY_CHECK_EXCLUDES[@]}")" ]; then
  # 2026-09-15's OnFailure= alert for this exact ABORT was disabled the
  # same day for paging every 5-minute retry through ordinary short-lived
  # human WIP (alert_on_systemd_failure.py's own _EXPECTED_NOISE entry
  # still suppresses it unconditionally today, and rightly so for THAT
  # case). That fix-for-a-fix traded "too noisy" for "silent forever" -
  # this exact ABORT then ran unbroken for 3+ days (see the stash step
  # above for the specific cause this time, now closed). Debounced instead
  # of either extreme: alert_on_stale_dirty_tree.py only pages once the
  # SAME dirty episode has persisted past its own threshold (long enough
  # that no few-minutes human edit ever pages, short enough that the next
  # unknown cause surfaces same-day instead of running silent for days),
  # reusing alert_on_systemd_failure.py's own cooldown so it can't spam
  # once it does start alerting.
  /usr/bin/python3 "$REPO_ROOT/tools/alert_on_stale_dirty_tree.py" mark \
    || echo "$LOG_PREFIX WARNING: dirty-tree alert check failed" >&2
  echo "$LOG_PREFIX ABORT: working tree is dirty (uncommitted changes to tracked files) - not pulling, not checking staleness this cycle. Resolve manually." >&2
  restore_self_improvement_stash
  exit 1
fi
/usr/bin/python3 "$REPO_ROOT/tools/alert_on_stale_dirty_tree.py" clear \
  || echo "$LOG_PREFIX WARNING: dirty-tree alert state clear failed" >&2

# Release windows (09:30 and 14:30 Melbourne), urgent flag and the deferral rules live in release-window.sh so the
# state-sync job obeys the same ones. See that file for the reasoning.
# shellcheck source=deploy/release-window.sh
. "$(dirname "${BASH_SOURCE[0]}")/release-window.sh"

git fetch origin "$BRANCH" --quiet

LOCAL_SHA="$(git rev-parse HEAD)"
REMOTE_SHA="$(git rev-parse "origin/$BRANCH")"

if [ "$LOCAL_SHA" = "$REMOTE_SHA" ]; then
  echo "$LOG_PREFIX up to date ($LOCAL_SHA) - nothing to pull."
elif restart_deferred; then
  echo "$LOG_PREFIX DEFER pull: origin/$BRANCH is ahead ($LOCAL_SHA -> $REMOTE_SHA) but routine releases run only at 09:30 and 14:30 Melbourne; the working tree stays on one version until then (urgent: touch the urgent-restart flag)"
else
  if ! git merge --ff-only "origin/$BRANCH"; then
    echo "$LOG_PREFIX ABORT: fast-forward failed (history diverged?) - needs a human." >&2
    restore_self_improvement_stash
    exit 1
  fi
  echo "$LOG_PREFIX pulled $LOCAL_SHA -> $REMOTE_SHA"
  git diff --name-only "$LOCAL_SHA" "$REMOTE_SHA" | sed "s|^|$LOG_PREFIX   changed: |"
fi

restore_self_improvement_stash

# ── Staleness-driven restarts (runs every cycle, pull or no pull) ──────────

# Epoch seconds a unit last became active, or empty if it's never been
# started (unknown/stale unit name) - `systemctl show` never errors even
# for a name that doesn't exist, it just returns an empty value, so this
# stays consistent with the existing "wrong/stale unit name just logs a
# warning" contract.
#
# 2026-09-22: confirmed live - this used "$SYSTEMCTL" (the restart-scoped
# override point, AUTO_DEPLOY_SYSTEMCTL) for this READ too, not just the
# actual restart call below. In production AUTO_DEPLOY_SYSTEMCTL points at
# deploy/scoped-restart.sh, which only ever implemented the `restart` verb
# (by design - it's the one command the non-root `deploy` user is allowed
# to run as root) and rejects anything else, including `show`, with a
# usage error. That error was swallowed by `2>/dev/null || true` below, so
# every staleness check has been silently returning "never started" and
# skipping every restart through the real production path since that
# scoping was introduced - invisible until this exact function got
# exercised end-to-end for the first time in this incident. Reading a
# unit's ActiveEnterTimestamp needs no privilege at all (confirmed live:
# a plain, unprivileged `systemctl show` works fine as `deploy`, no
# polkit prompt) - unlike `restart`, which is the one thing that actually
# needs the scoped wrapper. Using plain `systemctl` here instead of
# "$SYSTEMCTL" fixes the read path without touching that security-reviewed
# restart-only binary at all.
unit_active_since_epoch() {
  local ts
  ts="$(systemctl show -p ActiveEnterTimestamp --value "$1" 2>/dev/null || true)"
  [ -z "$ts" ] && return 1
  date -d "$ts" +%s 2>/dev/null || return 1
}

# 2026-11-23: freshness is decided by comparing TREES, not commit timestamps.
# `git log -1 --format=%ct -- <path>` is wrong for merge commits: when a merge's tree equals its
# second parent's (the usual "merge the PR head" case), history simplification drops the merge and
# reports the PR branch's own, older commit time - which can predate the unit's start, so the
# service looked fresh while the pulled code (#666: lcars-portal/) was never built. The branch
# commit time also says nothing about WHEN the code reached this checkout.
#
# Instead each component records the commit it was last deployed from (inside .git, so it never
# dirties the tree and is never part of history), and is stale iff its path differs between that
# commit's tree and HEAD's tree. Merge commits need no special handling: only trees are compared.
# With no record yet (first run after this change, or a record for a commit that no longer exists),
# the baseline is the newest first-parent commit at or before the unit's start/build time, which
# errs toward redeploying rather than skipping.
STATE_DIR="${AUTO_DEPLOY_STATE_DIR:-$(git rev-parse --absolute-git-dir)/auto-deploy-state}"
mkdir -p "$STATE_DIR" 2>/dev/null || true

# $1 = component key, $2 = fallback epoch (bootstrap only). Prints the baseline commit, or nothing.
baseline_for() {
  local f="$STATE_DIR/$1.sha" sha
  if [ -f "$f" ]; then
    sha="$(cat "$f" 2>/dev/null || true)"
    if [ -n "$sha" ] && git cat-file -e "$sha^{commit}" 2>/dev/null; then echo "$sha"; return 0; fi
  fi
  [ -n "${2:-}" ] && git rev-list -1 --first-parent --before="@$2" HEAD 2>/dev/null || true
}

# $1 = baseline commit (may be empty), $2 = path (default: whole repo). True if the path differs.
# No baseline, or any git error, counts as changed: deploy rather than skip.
component_changed() {
  [ -z "${1:-}" ] && return 0
  ! git diff --quiet "$1" HEAD -- "${2:-.}" 2>/dev/null
}

# $1 = component key, $2 = the commit that was actually deployed. Callers capture it BEFORE building or
# restarting and pass that fixed value: the checkout is shared (other services and sessions advance it
# independently - see AGENTS.md), so HEAD at write time may be newer than the code that was deployed.
# Recording the later HEAD would mark unbuilt code as deployed and suppress the retry (atomic; best-effort -
# a failed write only means a redeploy).
record_deployed() {
  local f="$STATE_DIR/$1.sha"
  [ -n "${2:-}" ] && printf '%s\n' "$2" > "$f.tmp" 2>/dev/null && mv "$f.tmp" "$f" 2>/dev/null \
    || echo "$LOG_PREFIX WARNING: could not record deployed commit for $1 (will be treated as stale next cycle)" >&2
}

# A unit the Captain has deliberately MASKED (`systemctl mask`, see PAUSES.md)
# must never be touched by a deploy: `systemctl restart` starts a stopped
# unit, so an unconditional staleness restart would revive a bot that was
# held off on purpose (e.g. a revoked Telegram token). Only a masked unit is
# skipped. A merely inactive/failed unit is still handled by the existing
# logic below, so a service that crashed does get restarted by a deploy.
# LoadState needs no privilege (same as ActiveEnterTimestamp above).
unit_is_masked() {
  [ "$(systemctl show -p LoadState --value "$1" 2>/dev/null || true)" = "masked" ]
}

if unit_is_masked lcars-portal.service; then
  echo "$LOG_PREFIX SKIP lcars-portal.service: unit is masked (deliberately held off) - no rebuild, no restart"
elif LP_START_TS="$(unit_active_since_epoch lcars-portal.service)"; then
  # 2026-10-20: service start time alone is not enough. A restart WITHOUT a
  # rebuild (00:26) moved the start time past the newest commit, so this
  # check saw "fresh" while .next/ still held a build from before PRs
  # #441-#449 - the portal served stale code with no signal. .next/BUILD_ID
  # is rewritten by every `next build`, so its mtime is when the running
  # bundle was actually produced. Only checked when it exists: a checkout
  # with no build yet is the unit's own startup problem, not staleness.
  LP_BUILD_ID_FILE="$REPO_ROOT/lcars-portal/.next/BUILD_ID"
  LP_BUILD_TS=""
  if [ -f "$LP_BUILD_ID_FILE" ]; then
    LP_BUILD_TS="$(stat -c %Y "$LP_BUILD_ID_FILE" 2>/dev/null || true)"
  fi
  LP_STALE_REASON=""
  LP_BOOT_TS="$LP_START_TS"
  if [ -n "$LP_BUILD_TS" ] && [ "$LP_BUILD_TS" -lt "$LP_START_TS" ]; then LP_BOOT_TS="$LP_BUILD_TS"; fi
  LP_BASE="$(baseline_for lcars-portal "$LP_BOOT_TS")"
  if component_changed "$LP_BASE" lcars-portal; then
    if [ ! -f "$STATE_DIR/lcars-portal.sha" ] && [ -n "$LP_BUILD_TS" ] && [ "$LP_BUILD_TS" -lt "$LP_START_TS" ]; then
      LP_STALE_REASON="built (.next/BUILD_ID) before the newest lcars-portal/ change"
    else
      LP_STALE_REASON="lcars-portal/ differs from the last deployed state"
    fi
  fi
  if [ -n "$LP_STALE_REASON" ] && restart_deferred; then
    echo "$LOG_PREFIX DEFER lcars-portal.service: stale ($LP_STALE_REASON) but routine releases run only at 09:30 and 14:30 Melbourne (urgent: touch the urgent-restart flag)"
  elif [ -n "$LP_STALE_REASON" ]; then
    echo "$LOG_PREFIX lcars-portal.service is stale ($LP_STALE_REASON) - rebuilding"
    LP_DEPLOY_SHA="$(git rev-parse HEAD)"   # fixed before the build; this is what gets recorded on success
    ( cd "$REPO_ROOT/lcars-portal" && npm ci --no-audit --no-fund && "$REPO_ROOT/platform-runtime/run-with-infisical.sh" npm run build )
    # 2026-09-21: OLLAMA_MODEL_DEFAULT misconfig (misspelled secret key ->
    # code fell back to a model Ollama doesn't have) silently killed AI
    # Review/Polish/Generate for an unknown period - no error, no crash, just
    # honest-fallback scaffold mode forever. Fail the deploy loudly here
    # instead of restarting into the same silent failure again.
    echo "$LOG_PREFIX checking OLLAMA_MODEL_DEFAULT against Ollama's pulled models"
    if ! "$REPO_ROOT/platform-runtime/run-with-infisical.sh" "$REPO_ROOT/platform-runtime/check-ollama-model-default.sh"; then
      echo "$LOG_PREFIX ABORT: OLLAMA_MODEL_DEFAULT is missing or unavailable - not restarting lcars-portal.service into a broken AI config. Needs a human." >&2
      exit 1
    fi
    echo "$LOG_PREFIX restarting lcars-portal.service"
    if "$SYSTEMCTL" restart lcars-portal.service; then
      record_deployed lcars-portal "$LP_DEPLOY_SHA"
    else
      echo "$LOG_PREFIX WARNING: restart failed for lcars-portal.service" >&2
    fi
  fi
else
  echo "$LOG_PREFIX WARNING: lcars-portal.service has no ActiveEnterTimestamp (never started / wrong unit name?) - skipping staleness check for it" >&2
fi

# 2026-11-02: a staleness restart of intelligence-scheduler at 07:00:30 killed
# _morning_brief_job 30s into its run (triggered 07:00:00, process exited
# status=1 mid-job) - the 07:00 Captain's brief was never sent, and nothing
# re-fires a cron job missed by a restart. Hold restarts of the services that
# run/serve the briefs while a brief window is open; staleness persists, so
# the next 5-minute cycle after the window closes restarts them as normal.
# Windows (Australia/Melbourne): 06:55-07:10 (morning + Monday weekly),
# 12:25-12:40 (midday), 17:55-18:10 (EOD) - see intelligence/scheduler.py.
BRIEF_PROTECTED_SERVICES="intelligence-scheduler.service context-service.service"

in_brief_window() {
  local mins
  mins="$(melbourne_mins)"
  # 06:55-07:10 = 415-430, 12:25-12:40 = 745-760, 17:55-18:10 = 1075-1090
  { [ "$mins" -ge 415 ] && [ "$mins" -le 430 ]; } ||
  { [ "$mins" -ge 745 ] && [ "$mins" -le 760 ]; } ||
  { [ "$mins" -ge 1075 ] && [ "$mins" -le 1090 ]; }
}

# 2026-12-03: path-aware staleness. Until now ANY repo change restarted every unit below (a tests-only merge restarted
# ten daemons, killed an in-flight PDB shadow cycle via model-router and paged "Service Down: tg-xo.service is
# deactivating"). When the repo differs from a unit's last deployed commit, deploy/service_paths.py now decides whether
# anything that unit actually runs changed (its entrypoint's import closure, launchers, requirements, shared config).
# It fails toward restarting: unknown unit, no baseline, any error or an unclassified path -> restart, i.e. the old rule.
# A skipped unit has its baseline advanced (its code is identical) and is marked; the nightly safety window below restarts
# every marked unit once, so a dependency the static map misses can leave a unit on old code for at most ~24 h.
# Rollback: AUTO_DEPLOY_PATH_AWARE=0 (unit drop-in) restores the whole-repo rule without reverting this change.
PATH_AWARE="${AUTO_DEPLOY_PATH_AWARE:-1}"
SERVICE_PATHS="$(dirname "${BASH_SOURCE[0]}")/service_paths.py"
export SERVICE_PATHS_CACHE_DIR="$STATE_DIR"

# 03:30-03:39 Melbourne: restart units whose deploys were skipped as irrelevant since their last restart (safety net).
in_safety_window() {
  local mins; mins="$(melbourne_mins)"
  [ "$mins" -ge 210 ] && [ "$mins" -le 219 ]
}

# Planned-restart marker read by core/coordination/command_bus.py: a non-active state within its grace window after
# this timestamp is re-checked instead of paged. Best-effort; a missing marker only means a possible alert.
mark_planned_restart() {
  mkdir -p "$STATE_DIR/planned-restart" 2>/dev/null && date +%s > "$STATE_DIR/planned-restart/$1" 2>/dev/null || true
}

# $1 = unit, $2 = reason. Restart through the scoped wrapper and record the deployed commit on success.
# Exit 75 from the wrapper = the unit is busy (e.g. PDB agent cycle holds its lock): staleness persists, retried next cycle.
restart_unit() {
  local svc="$1" why="$2" sha rc
  echo "$LOG_PREFIX $svc is stale ($why) - restarting"
  sha="$(git rev-parse HEAD)"   # fixed before the restart; this is what gets recorded on success
  mark_planned_restart "$svc"
  rc=0; "$SYSTEMCTL" restart "$svc" || rc=$?
  if [ "$rc" = 0 ]; then
    record_deployed "svc-$svc" "$sha"
    rm -f "$STATE_DIR/svc-$svc.skipped" 2>/dev/null || true
  elif [ "$rc" = 75 ]; then
    echo "$LOG_PREFIX HOLD $svc: busy (in-flight work holds its lock) - retrying next cycle"
  else
    echo "$LOG_PREFIX WARNING: restart failed for $svc (wrong/stale unit name?)" >&2
  fi
}

if [ -f "$SERVICES_CONF" ]; then
  while IFS= read -r line; do
    svc="$(echo "$line" | sed 's/#.*//' | xargs || true)"
    [ -z "$svc" ] && continue
    if unit_is_masked "$svc"; then
      echo "$LOG_PREFIX SKIP $svc: unit is masked (deliberately held off) - not checking staleness, not restarting"
      continue
    fi
    if svc_start_ts="$(unit_active_since_epoch "$svc")"; then
      svc_base="$(baseline_for "svc-$svc" "$svc_start_ts")"
      if component_changed "$svc_base"; then
        why="repo differs from the last deployed state"
        if [ "$PATH_AWARE" = "1" ] && [ -n "$svc_base" ]; then
          rc=0; why="$(AUTO_DEPLOY_REPO_ROOT="$REPO_ROOT" /usr/bin/python3 "$SERVICE_PATHS" changed "$svc" "$svc_base" 2>&1)" || rc=$?
          if [ "$rc" = 1 ]; then
            echo "$LOG_PREFIX SKIP $svc: $why - no restart"
            record_deployed "svc-$svc" "$(git rev-parse HEAD)"
            touch "$STATE_DIR/svc-$svc.skipped" 2>/dev/null || true
            continue
          fi
        fi
        if restart_deferred; then
          echo "$LOG_PREFIX DEFER $svc: stale ($why) but routine releases run only at 09:30 and 14:30 Melbourne (urgent: touch the urgent-restart flag)"
          continue
        fi
        case " $BRIEF_PROTECTED_SERVICES " in
          *" $svc "*)
            if in_brief_window; then
              echo "$LOG_PREFIX HOLD $svc: stale but a Captain's brief window is open - deferring restart to a later cycle"
              continue
            fi
            ;;
        esac
        restart_unit "$svc" "$why"
      elif [ -f "$STATE_DIR/svc-$svc.skipped" ] && in_safety_window; then
        restart_unit "$svc" "nightly safety net: changes were skipped as irrelevant since its last restart"
      fi
    else
      echo "$LOG_PREFIX WARNING: $svc has no ActiveEnterTimestamp (never started / wrong unit name?) - skipping staleness check for it" >&2
    fi
  done < "$SERVICES_CONF"
fi

echo "$LOG_PREFIX done."

# ── #757 provenance AUDIT (observe-only, default OFF) ──────────────────────
# Deliberately the LAST step, after the pull/DEFER decision, the restarts and the "done" line, so it cannot delay, alter or
# reorder any of them, and it never touches DEFER/urgent/brief-window logic. Runs only with DEPLOY_PROVENANCE_AUDIT=1 and only when
# origin/$BRANCH is ahead of the HEAD this run started from (a new commit would be, or just was, pulled). It records verified /
# unverified-direct-push / unavailable per new SHA in .git/auto-deploy-state/provenance/audit.jsonl and NEVER blocks, stops or
# restarts anything: `timeout ... || true` in a subshell with errexit off, stdin closed, and this script's exit status is unchanged.
# Anonymous GitHub API unless DEPLOY_PROVENANCE_TOKEN_FILE names a token file. See deploy/provenance_audit.py.
if [ "${DEPLOY_PROVENANCE_AUDIT:-0}" = "1" ] && [ "$LOCAL_SHA" != "$REMOTE_SHA" ]; then
  (
    set +e
    PROV_PY="${AUTO_DEPLOY_PYTHON:-/usr/bin/python3}"
    PROV_TOOL="$(dirname "${BASH_SOURCE[0]}")/provenance_audit.py"
    PROV_FINAL=""
    [ "$(git rev-parse HEAD 2>/dev/null)" != "$LOCAL_SHA" ] && PROV_FINAL="--final-run"
    if [ -f "$PROV_TOOL" ] && command -v timeout >/dev/null 2>&1; then
      # shellcheck disable=SC2086
      timeout -k 5 "${DEPLOY_PROVENANCE_TIMEOUT_S:-60}" "$PROV_PY" "$PROV_TOOL" --repo-root "$REPO_ROOT" --old "$LOCAL_SHA" --new "$REMOTE_SHA" \
        --dir "$STATE_DIR/provenance" $PROV_FINAL </dev/null \
        || echo "$LOG_PREFIX provenance-audit: did not complete (ignored, deployment unaffected)" >&2
    else
      echo "$LOG_PREFIX provenance-audit: auditor or timeout(1) missing - skipped" >&2
    fi
  ) || true
fi
