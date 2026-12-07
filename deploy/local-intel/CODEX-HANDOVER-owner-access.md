# Codex handover: owner-access blocker (local intelligence store)

Status: independent diagnosis requested. Do not request or paste credentials into chat. Do not bypass authentication.

## Facts (verified, 7 Dec 2026)
- Local REST: container `tjrhq-local-rest` (PostgREST v13), unix socket mounted from `/run/tjrhq-local-rest`; db uri secret mounted from `/etc/tjrhq-local-rest/db-uri`; JWT secret from `/etc/tjrhq-local-rest/jwt-secret`.
- Router: `/opt/tjrhq-local-rest/router.py` (identity listeners 18440–18447) and `rest_proxy.py`; identities in `identities.template.json`; per-group DB roles named `intel_g_<group>`.
- Postgres behind the REST service: container `tjrhq-intel-ops` (image pgvector, uid 962), socket dir `/var/lib/tjrhq-intel-ops/sock` mounted into the REST container at `/var/run/postgresql`. Peer authentication refuses the cluster role `postgres` from inside the container (tested read-only, 7 Dec).
- Container `tjrhq-intel-pg` is a separate pgvector instance (database `intel`, schema `intel`, no `intelligence_events`). It is NOT the store that serves `intelligence_events`.
- No owner procedure or owner credential path is documented in the repo or ops records read so far.

## Questions for independent diagnosis
1. Which mechanism did the 6 Dec cutover use for owner-run migrations, grants, verification and backup? Look at: deploy/intel-storage/operational/*.py (migrate.py, enforce.py, role_access_test.py), the cutover runbook under docs/, and the backup job of tjrhq-intel-ops.
2. Where does the owner role's credential live (Infisical path, systemd credential, or a root-only file), and which unit or wrapper reads it? Report the path and mechanism, never the value.
3. Is there an approved one-shot runner (for example run-with-infisical-bot.sh with a named owner group) that executes SQL as the owner?

## Procedure to run once access is established
See `deploy/local-intel/OWNER-PROCEDURE-content-signals-insert.sql` (INSERT on content_signals for intel_g_scheduler; revokes UPDATE/DELETE/TRUNCATE; verification and rollback). The assurance views and role procedure are a second, separate script to be drafted after diagnosis.

## Constraints
- No new privileged access path. No `SUPABASE_SERVICE_ROLE_KEY` reuse for DB owner actions.
- Each execution recorded: operator, time, statement list, before/after privilege output.
