# CI model (2026-12-05)

One workflow, `.github/workflows/ci.yml`. One required check, `merge-gate`. Deployment is not done by GitHub: the VM pulls
`main` on a timer (`deploy/auto-deploy.sh`), so CI's job is to say whether `main` is fit to be pulled.

## Tiers

| Tier | Job | Runs when | What it proves |
|---|---|---|---|
| 1 | `fast-checks` | every run | no secret in the pushed commits (gitleaks), ruff, no raw `.env` in `deploy/*.service`, the three repository gates, shell syntax of every `*.sh` |
| 2 | `test (<component>)` | a file under the component, or under something it imports, changed | that component's own tests, in its own environment |
| 3 | `regression` | any change that is not plain documentation | the root `tests/` suite (about 7,400 tests), in parallel |
| 3 | `database` | SQL, migrations, the local store, backup scripts or the database credential boundary changed | the tests that need a real PostgreSQL: migration expand, contract and rollback, and the proof that the read-only role cannot write |
| 4 | `merge-gate` | every run | every tier that applied succeeded |
| 5 | `deploy/post-deploy-verify.sh` | on the VM, after a release | the services auto-deploy manages are up, stay up, and are on the deployed commit |

A change to CI itself (`.github/workflows/`, `.github/actions/`, `tools/ci/`, `pytest.ini`, root `conftest.py`), the weekly
schedule (Sunday 03:17 Melbourne) and a manual run select every tier.

## How a tier is selected, and why it cannot be skipped silently

`tools/ci/scope.py` reads the list of changed files and writes which tiers apply. It fails towards running more:

- no usable file list, or an empty one, selects the root suite or everything;
- a path it does not recognise counts as code;
- documentation is skipped only in `docs/`, `Missions/`, `knowledge/missions/`, `USS-TJR-Control/` and top-level files, and
  only when no test or gate script mentions the file's name.

`merge-gate` always runs (the workflow has no path filter, so the required check can never sit pending). It accepts a
skipped tier only when `scope` said the tier did not apply; a failure, a cancellation or an unexplained skip fails it.
The `database` job also fails if a test skipped for want of a database.

`tests/test_ci_scope.py` holds these rules to the repository. It fails when a test file exists that no tier runs, when a
component has no tests, when a job is missing from `merge-gate`, or when a job has no timeout.

## Changing it

- New directory with its own tests and requirements: add an entry to `COMPONENTS` in `tools/ci/scope.py`.
- New test that needs PostgreSQL: make it skip without `INTEL_TEST_PG_CONTAINER` (or `TEST_DATABASE_URL`), add it to
  `DATABASE_TESTS`, and add the paths it protects to `DATABASE_PATHS`.
- A failure that only appears in the parallel root suite: run `python -m pytest tests -n 0` to rule ordering in or out.
  Tests that share state across files are the usual cause.

## Not covered (known, deliberate or pending)

- `tests/test_product_history_db.py` and `tests/test_wp11_cutover_db.py` (55 tests) need preserved production rows
  (`INTEL_PRODUCTS_EVIDENCE_DIR`) that are not in the repository. They run on the VM only.
- 4 tests check paths that exist only on the VM (`/opt/starship-endeavour/...`, the injection classifier environment).
- `tools/` test files (20) have never run in CI and do not pass on a clean runner. Listed in `NOT_RUN`.
- `lcars-portal/` TypeScript: no Node job. The UI is retired; its API routes still run on the VM and are built there.
- bandit and detect-secrets are configured for local pre-commit only.
- The active public site (tjrmindbody.com) is built from a different repository and is untouched by this workflow.

## Post-deployment verification

`deploy/post-deploy-verify.sh` is read-only (`systemctl show` and `git`). It exits 1 when a managed service is not running or
does not stay up for 30 seconds, and reports `PENDING` when a service is still on an older commit (routine restarts wait for
the 09:30 and 14:30 windows); `--strict` turns `PENDING` into a failure. It is not installed. Proposed wiring, for approval:
`ExecStartPost=-/opt/starship-endeavour/deploy/post-deploy-verify.sh` on `auto-deploy.service`, so the result lands in the
journal after every cycle without affecting the deploy.

## Proposed, not applied (each needs the Captain's decision)

1. **Disconnect the retired Vercel projects from this repository.** `usstjros` creates a blocked production deployment and a
   red `Vercel` commit status on every push to `main` (30 of the last 30). `lcars-portal` last deployed in September and
   errored. In each: Vercel, Project, Settings, Git, Disconnect. Code, domains and history stay. `tjrmindbody` is connected
   to `TJR-website-public` and is not affected.
2. **Whole-tree secrets scan in the weekly run.** A first whole-tree scan reports 13 matches, all read and confirmed not
   credentials (record keys, a public key fingerprint, environment variable names, test values, a placeholder). Turning the
   scan on needs allowlist entries for them in `.gitleaks.toml`.
3. **Branch protection.** No change is needed: the required check keeps its name. Optional hardening: "Require branches to be
   up to date" is off, and administrators may bypass, so a direct push to `main` is checked only after it lands.
