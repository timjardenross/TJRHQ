# Vercel deployment policy and quota containment (2026-11-24)

## What happened (evidence, read-only)
- Project `usstjros` (root `lcars-portal`) hit `api-deployments-free-per-day` (100/day, Hobby) at about 05:37Z on 2026-11-24.
- The 100 most recent deployments span 2026-11-23 08:21Z to 2026-11-24 05:44Z, and a further 31 earlier in the same trailing 24 h were listed, so at least 131 were created in 24 h. Peaks: 29 in the 08:00Z hour (23 Nov), 15 at 22:00Z, 12 at 03:00Z, 16 at 05:00Z.
- **92 of the 100 listed were CANCELED, only 3 READY.** The existing `ignoreCommand` in `lcars-portal/vercel.json` cancels builds for commits that do not touch the portal, but a canceled (ignored) deployment is still a created deployment and still counts. So the guard cannot protect the quota.
- Triggers found: (1) Vercel Git integration on every push to every branch, 95 of 100 attributed to the connected GitHub user: agent branches `claude/**` (rem-669-*, supabase-ro-access, provenance, brief-reliability, ...), merge commits, draft PRs; (2) production deployments on every merge to `main` (20 canceled + 3 ready in the window), including Python/SQL/docs-only merges. No `.github` workflow, deploy hook or retry mechanism references Vercel (`git grep` of `.github`), and only 1 duplicate commit SHA was seen.

## Quota accounting and reset (verified vs not)
- Verified: canceled and ignored deployments count toward the daily allowance; previews and production share the allowance.
- Not verified: whether the 24 h window is rolling or fixed. The error says "try again in 24 hours / 1 day". Do not assume a fixed reset time. Plan: once per hour, count deployments created in the trailing 24 h with `tools/ops/vercel_deploy_budget.py` (read-only; no retries, nothing is created) and make the first explicit deployment only when the count is well under the internal budget. If the allowance frees gradually as the early-window deployments age out (first at about 08:21Z), that confirms a rolling window.

## Operating model
1. **No automatic previews.** Agent branches, worktrees, draft PRs and routine commits create no Vercel deployment. GitHub CI, tests, lint and builds run unchanged (they are GitHub Actions, not Vercel).
2. **Portal-only production.** A merge to `main` creates a production deployment only when the portal root changed (`enableAffectedProjectsDeployments`); Python, SQL and docs merges create none.
3. **Explicit previews.** A preview is created on request for frontend acceptance (Vercel `create_deployment` with the branch and SHA, the CLI, or a deploy hook), never by a push.
4. **Governed production.** Production follows the existing release process: portal changes are consolidated into one release PR/merge, and a deployment of the same commit and target is not repeated (do not use `forceNew`).
5. **Internal budget (not targets):** at most 10 previews and 10 routine production deployments per rolling 24 h, leaving capacity for emergency release and recovery. `tools/ops/vercel_deploy_budget.py <list-deployments.json> --target preview|production [--emergency]` returns exit 3 when the budget is reached; non-essential deployments stop at that point. Emergency releases may use the platform allowance until it is exhausted.
6. **Rollback is unchanged:** Vercel instant rollback to a previous production deployment (a promotion, no new build) stays available.

## Project settings: what was applied, and what the Hobby plan does not allow
Authorised 2026-11-24 and applied with `update_project` on `prj_4wr0sCWTYuPWbs4K0ijW49NBoMgi` (no upgrade, no spend):
1. `deploymentPolicy.deploymentSources` (disable Git-triggered previews at project level): **refused by Vercel: 403 `pro_plan_required` ("Deployment policies are not available for Hobby")**. Not applied; the plan is not upgraded. Substitute controls, all free: (a) `lcars-portal/vercel.json` `git.deploymentEnabled` disables Git deployments for `claude/**`, `worktree-*`, `archive/**`, `dependabot/**`, `self-improvement` (read from each pushed commit, so a branch is protected once it contains this file; merge `main` into an older branch and the push itself is already protected); (b) the agent deployment gate below; (c) explicit previews only.
2. `enableAffectedProjectsDeployments: true`: the call returned success. Vercel's project read (`get_project`) does not expose this field and `updatedAt` did not advance, so the new value **could not be confirmed by reading it back**. Previous value: not exposed by the read API (the UI default is off). It is verified behaviourally: after capacity returns, a Python-only merge to `main` must create no deployment in the deployment list (not a canceled one).
   Rollback: `update_project` with `{"enableAffectedProjectsDeployments": false}`.
- **`config/osint_intelligence_missions.json`** is a portal build-time dependency: `lcars-portal/next.config.mjs` traces it into the bundle of `/api/settings/intelligence/taxonomy` and `/api/health-osint/intelligence-summary` (read with `fs.readFileSync`). It sits outside the portal root, so "skip unaffected" cannot see it. Trigger preserved: the `portal-trigger-guard` workflow requires any PR that changes that file to bump `lcars-portal/MISSIONS_CONFIG_VERSION` (inside the root), which triggers the one portal deployment that picks the file up.

## Deployment gate (connects the budget check to the real paths)
`.claude/hooks/vercel_deploy_gate.py` (PreToolUse, registered in `.claude/settings.json`) refuses the Vercel `create_deployment` tool and `vercel` CLI deploys run through Bash unless a fresh single-use ticket for the kind (preview or production) exists. A ticket is issued only by `python tools/ops/vercel_deploy_budget.py <deployments.json> --target preview|production --issue-ticket [--emergency]`, from a current deployment list, when the internal budget allows. The hook never auto-approves (the normal permission prompt still applies); rollbacks, promotions and all read tools are untouched. Issuance writes the ticket atomically (temp file + `os.replace`); consumption claims it with an atomic rename, so when several agents try at once exactly one succeeds (tested with 8 concurrent consumers x 20 rounds). Tickets live in the machine temp directory (`VERCEL_DEPLOY_TICKET_DIR` overrides) and expire after 30 minutes. Limit: it governs deployments created by agents in this repository; it cannot see deployments created in the Vercel dashboard or by the Git integration, which is why the Git-side controls above exist.

## Verification
Done now (no deployments created): project settings and `vercel.json` inspected; deployment history analysed; budget tests (`tests/test_vercel_deploy_budget.py`) pass; CI and build validation are GitHub Actions and are unaffected.
After the settings are applied and capacity returns (needs live capacity): (a) a commit on a `claude/*` branch and a draft PR create no deployment; (b) a Python-only merge to `main` creates none; (c) an explicitly requested preview deploys; (d) a portal release merge deploys to production once; (e) rollback to the previous production deployment works. Record each with the deployment list.

## Remaining limitations (documented, accepted)
- **Dashboard and Git-integration deployments are outside the ticket gate.** The gate and budget cover deployments created by agents in this repository (Vercel `create_deployment`, `vercel` CLI via Bash). A deployment created in the Vercel dashboard, by a branch the `vercel.json` guard does not name, or by the Git integration is not blocked by it; the guard names `claude/**`, `worktree-*`, `archive/**`, `dependabot/**` and `self-improvement`. Other branch names, and any branch that does not yet contain this `vercel.json`, can still trigger a preview on push.
- **Tickets are shared per machine** (temp directory), so any agent on the same machine could consume a ticket issued for another; they are single-use, kind-specific and expire in 30 minutes. They are not shared across machines.
- **Project-level controls the Hobby plan does not offer:** deployment policy (403 `pro_plan_required`). No upgrade is authorised.
- **`enableAffectedProjectsDeployments` is UNVERIFIED** (the API call succeeded but the value cannot be read back). Do not rely on it for capacity protection until a Python-only merge to `main` is observed to create no deployment record at all (not a canceled one).
- **Quota window:** whether it is rolling or fixed is unverified; the hourly read-only count records the observed behaviour.

## Branch-guard coverage (update)
The guard in `lcars-portal/vercel.json` now names `claude/**`, `fix/**`, `feat/**`, `feature/**`, `chore/**`, `docs/**`, `hotfix/**`, `bugfix/**`, `codex/**`, `agent/**`, `bot/**`, `test/**`, `tmp/**`, `review/**`, `wip/**`, `worktree-*`, `archive/**`, `dependabot/**` and `self-improvement`. The push hook additionally refuses a `git push` from a branch whose name is outside those prefixes (other than `main`), so the gap that let `fix/oaic-sources-2kq-repair` create a deployment record is closed for any agent session that has this hook. Remaining limit: a branch pushed by a person or tool outside these sessions with an unguarded name still creates a (ignored) deployment record; keep to the `claude/<topic>` naming.

## Automation-pushed branches (`state/**`, `mistral/**`)
Two automated writers push branch names that must stay out of Vercel previews, so both prefixes are in the `lcars-portal/vercel.json` `git.deploymentEnabled` guard (value `false`):
- `mistral/**`: `core/engineering/providers/github_pr.py` builds `mistral/<custom_id>` (`_BRANCH_PREFIX`, lines 193 and 266) and pushes it with `--force-with-lease` (lines 207 and 314) before opening a draft PR.
- `state/**`: reserved for the mechanical state branch (`state/self-improvement`, #757). The guard must be on `main` BEFORE the first state-branch push, because Vercel reads `vercel.json` from the pushed commit and a state branch tree is frozen at its bootstrap tip.
Already guarded and also automation-pushed: `self-improvement` (`scripts/self_improvement/auto_remediation.py` pushes only that branch) and `dependabot/**` (`.github/dependabot.yml`). No other automation-pushed prefix is provable from code; do not add speculative ones here.

## Update 2026-12-05: `portal-trigger-guard` workflow removed
The `usstjros` project is paused: every push to `main` creates a blocked deployment and nothing is served from it. The guard
existed only to force a Vercel build when `config/osint_intelligence_missions.json` changed. On the VM the two API routes read
that file from disk on each request, so no rebuild or version bump is needed there. `lcars-portal/MISSIONS_CONFIG_VERSION` is
kept. If the portal is ever deployed to Vercel again, restore the guard from git history (`.github/workflows/portal-trigger-guard.yml`).
Disconnecting `usstjros` and `lcars-portal` from this repository in Vercel is proposed in `docs/ops/CI.md` and not yet done.
