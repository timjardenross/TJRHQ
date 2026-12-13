# CI model (2026-12-05)

One workflow, `.github/workflows/ci.yml`. One required check, `merge-gate`. Deployment is not done by GitHub: the VM pulls
`main` on a timer (`deploy/auto-deploy.sh`), so CI's job is to say whether `main` is fit to be pulled.

## Tiers

| Tier | Job | Runs when | What it proves |
|---|---|---|---|
| 1 | `fast-checks` | every run | no secret in the pushed commits (gitleaks; the whole tree weekly), ruff, no raw `.env` in `deploy/*.service`, the three repository gates, shell syntax of every `*.sh` |
| 2 | `test (<component>)` | a file under the component, or under something it imports, changed | that component's own tests, in its own environment |
| 3 | `regression` | any change that is not plain documentation | the root `tests/` suite (about 7,400 tests), in parallel |
| 3 | `database` | SQL, migrations, the local store, backup scripts or the database credential boundary changed | the tests that need a real PostgreSQL: migration expand, contract and rollback, and the proof that the read-only role cannot write |
| 4 | `merge-gate` | every run | every tier that applied succeeded |
| 5 | `deploy/post-deploy-verify.sh` | on the VM, by hand (not installed yet) | the services auto-deploy manages are up, stay up, and are on the deployed commit; process state, not application health |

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

## Secrets scanning

Two scans, both in `fast-checks`, both using `.gitleaks.toml`:

- every run: the commits the run introduces;
- weekly, on a manual run, and whenever `.gitleaks.toml`, `tools/ci/secrets_tree_scan.sh` or the workflow changes: every
  tracked file (`tools/ci/secrets_tree_scan.sh`).

The whole-tree scan also tests itself: it plants a made-up key in three files that have allowlist entries and fails unless
all three are reported. An allowlist entry must name both the file and the exact text (`condition = "AND"`,
`regexTarget = "match"`) and one rule. Do not allow a directory or a whole file; the self-test fails if an entry hides more
than its one value. The 13 matches of the first whole-tree scan (2026-12-05) were each read and are listed with their
reason in `.gitleaks.toml`.

## Post-deployment verification

`deploy/post-deploy-verify.sh` checks process state only: each service auto-deploy manages is running, stayed up through a
30-second settling period without restarting, and runs the commit auto-deploy last recorded for it. It does not test that
an application works. It restarts nothing and rolls nothing back.

| Result | Meaning | Exit |
|---|---|---|
| `OK` | running, stable, nothing it runs changed since its deployed commit | 0 |
| `PENDING` | running an older commit; its restart waits for a release window | 0 (`--strict`: 1) |
| `SKIP` | masked (held off or retired on purpose) | 0 |
| `MAINT` | named in the maintenance file | 0 |
| `UNKNOWN` | not installed, no usable deployment record, or git could not compare | 2 (`--strict`: 1) |
| `FAIL` | not running, or restarted during the settling period | 1 |

- Maintenance: create `.git/auto-deploy-state/maintenance` (empty for every unit, or one unit name per line). It is
  honoured for 24 hours after its last change, then ignored.
- Which changes make a unit stale is auto-deploy's rule, not a second one: `lcars-portal/` for the portal, and for the rest
  `deploy/service_paths.py` once that exists (draft PR 881), otherwise the whole repository.
- The settling wait happens once per run, and not at all when every unit has been up for 30 seconds.

### Wiring (prepared, not installed)

`deploy/post-deploy-verify.service` is in the repository and installed nowhere. It runs the script non-strict after an
auto-deploy cycle that succeeded, writes the result to `.git/auto-deploy-state/post-deploy-verify.json`, and on `FAIL`
pages through the existing `alert-on-failure@` unit (two-hour cooldown). `UNKNOWN` is recorded and does not page. It is a
separate unit, so its result cannot fail `auto-deploy.service`, cause a redeploy, or restart anything.

**Deferred. Do not install until the Captain authorises activation.** The CI/CD stream was accepted and closed on
2026-12-05 with this as its one open item. Activation depends on all three of:

- the intelligence database cutover has succeeded and the platform has been operationally stable since;
- draft PR 881 (dependency-aware restarts) is resolved, merged or dropped;
- the script has been checked against the final production service inventory, including the new local database services.
  Today it covers `lcars-portal.service` and the units in `deploy/auto-deploy-services.conf` only; a database service
  that auto-deploy does not manage is not checked unless that list, or the script, is extended.

Until then nothing about shared deployment behaviour changes. Once activation is authorised, as root on the VM:

1. `systemctl --version` is 249 or newer (`OnSuccess=` needs it).
2. Run `deploy/post-deploy-verify.sh` by hand as `deploy`. Units with no record report `UNKNOWN` until their next restart;
   confirm that is the only reason for any `UNKNOWN`.
3. `cp deploy/post-deploy-verify.service /etc/systemd/system/`
4. Create `/etc/systemd/system/auto-deploy.service.d/post-deploy-verify.conf` containing `[Unit]` and
   `OnSuccess=post-deploy-verify.service`, then `systemctl daemon-reload`.

To remove: delete the drop-in and the unit, `systemctl daemon-reload`.

## Decisions

1. **Retired Vercel projects** (done 2026-12-05): `usstjros` and `lcars-portal` are disconnected from this repository;
   the next push to `main` carried no `Vercel` status and created no deployment. Projects, deployments, domains and
   environment variables were kept. `tjrmindbody` is connected to `TJR-website-public` and was not touched.
2. **Whole-tree secrets scan** (approved 2026-12-05): in place, see above.
3. **Post-deployment verification** (approved for preparation 2026-12-05): prepared, not installed. Activation is
   deferred; the dependencies are listed under "Wiring" above.
4. **Branch protection.** No change is needed: the required check keeps its name. Optional hardening, not decided: "Require
   branches to be up to date" is off, and administrators may bypass, so a direct push to `main` is checked only after it
   lands.
