# Local authoritative intelligence store (operational)

State: **built and rehearsed in an isolated environment. Not installed, not deployed, nothing cut over.**
The earlier evidence-store pilot (isolated container, matched backup, restore quarantine, deletion ledger) stays on its own branch `claude/intel-package-c-prep`; this folder does not import it.

## Pieces

| File | Purpose |
|---|---|
| `schema.sql` | The intelligence tables exactly as live (generated from a schema-only dump, not from migrations) |
| `tables.txt`, `local_names.txt` | Tables that move; names the routing front treats as local |
| `prune.sql`, `stubs.sql` | How `schema.sql` is regenerated from a dump of the whole public schema |
| `roles.sql` | `intel_app`, `intel_read`, `authenticator`; anonymous requests get nothing |
| `search.sql` | Full-text retrieval (empty until a permission basis is recorded per source) and the takedown ledger |
| `migrate.py` | Load, incremental reconcile, verify (counts and per-row digests), rollback replay |
| `matched.py` | One database snapshot plus the authoritative file registers, with a manifest; check after restore |
| `rest_proxy.py`, `local_guard.py`, `mint_token.py` | PostgREST on a unix socket, reached on loopback under `/rest/v1` (installed, inactive: see last section) |
| `router.py` | Fail closed: local tables to the local store (local token only), the explicit `hosted_routes.txt` list to hosted, everything else refused |
| `controls_test.sql`, `compat.py` | Controls and behaviour comparison |
| `mac_pull.sh` | Second backup destination, prepared for approval |

Regenerate the schema: load a schema-only dump into an empty database with `stubs.sql`, run `prune.sql` with
`-v keep="$(paste -sd, tables.txt)"` on a copy whose name contains `schema` or `scratch`, dump the public schema without owners or
privileges, and keep `SET check_function_bodies = false;` at the top.

## What deliberately differs from the hosted database

* No row level security: the store is reached only through named roles on this host.
* Events of an excluded publisher are identity stubs (identifiers, hash, address, dates, source), suppressed. Derived rows of those
  events, and derived rows carrying the publisher's address, are not copied. Brief text that already quotes the publisher is copied as
  it stands: a decision is outstanding.
* `captains_daily_briefs.health_snapshot` is empty locally; personal data stays hosted. Brief text can still contain a capacity
  block: a decision is outstanding.
* `verify` compares the target with this projection of the source, so the two exclusions above are equal by design, not by copy.

## Cutover (needs a separate decision; not rehearsed against production)

1. Preconditions: a full recovery from a second destination; backup of the local store scheduled and fresh; a way to write to the
   hosted database during rollback confirmed (`session_replication_role` needs the right privilege there).
2. Install in the existing container as a separate database; the REST service and `router.py` as units on loopback.
3. `migrate.py load` from a restored dump, then reconcile from live. A full pass reads every row: budget hosted egress, or refresh
   from the nightly dump. **Incremental reading by watermark is not built yet.**
4. Pause collection, load once more, `migrate.py verify`, point `SUPABASE_URL` at the front, resume, watch.
5. Freeze the hosted intelligence tables read-only. Retire nothing without approval.

## Rollback

Pause collection, `migrate.py rollback` (dry run), then `--apply`, point `SUPABASE_URL` back, resume. It writes only rows that differ,
never a stub over the full record, never the withheld column. Records in the takedown ledger are deleted from the old database too;
a row merely missing locally never is.

## Takedowns

While hosted is authoritative: delete the record in hosted (the next synchronisation removes the copy) and add its id and hash to
`intel_deleted` so that no restore or reload brings it back. After cutover: delete locally with the ledger entry; rollback carries it.
Backups keep earlier copies until their retention passes.

## Not covered

Schema changes after generation (the loader refuses on any column difference); hosted scheduled prune of source health (the function
exists locally, no schedule); `core_events` mirror, health correlations and other cross-domain data stay hosted; portal browser code
that writes intelligence notes with a user token would be refused by the front.

## The publisher rule

The restriction follows provenance and permitted use, not the publisher's name (`redact.py`, `judge`, `judge_item`). It is
deterministic: the item's registered source, its address and publisher fields, attribution and syndication lines, and links.
Reproduced or syndicated content is withheld; so is anything mentioning the publisher whose origin is not established (aggregator
or missing address, its link, a compiled line that is not a plain reference). Independent reporting and references stay. Text
similarity is not used (5 December decision): an uncredited copy is not recognised. Digests made earlier on 5 December are held
unused in `intel_quarantine` (superuser only, left out of matched sets) pending assessment; do not read or regenerate them.
A recorded hold (`held-permission` in `intel_sync.withheld`) keeps an item out through every synchronisation and bulk load
until its originating publisher's permission is established. The same rule runs in every synchronisation, `bulk_load.sh` (the only supported bulk load), `enforce.py --check` on a restored copy
before anyone may read it, the search index and rollback (which never writes a withheld or redacted row over an original).
`seed.py` reads a restored protected backup: it needs the Captain's approval before any further run.

## Data checksums (before cutover)

Off in the shadow today. In the planned maintenance window: pause synchronisation; take a matched set and restore-check it;
`systemctl stop tjrhq-intel-ops-postgres`; run `pg_checksums --enable --progress` from the same image on the data directory; start;
`pg_amcheck --heapallindexed` and `verify_shadow.py`; resume synchronisation. A kill test, if repeated, is announced beforehand.

## Local REST and router: installed, inactive (5 December)

Installed by `install_local_rest.sh` (units in `/etc/systemd/system`, code in `/opt/tjrhq-local-rest`). Nothing is enabled and
nothing is routed. The production platform still points at hosted. Scratch-tested only; see `/root/work/storage/evidence/agent2-rest-router.md`.

Pieces: `local_guard.py` (path decoding, routing decision, token check, shared by both), `rest_proxy.py` (front, 127.0.0.1:18431),
`router.py` (127.0.0.1:18430), `test_local_guard.py` (28 unit tests: `python3 -B test_local_guard.py`), `rotate_local_tokens.sh`,
`install_local_rest.sh`, `units/` (`tjrhq-local-rest-postgrest`, `tjrhq-local-rest-front`, `tjrhq-local-router`).

### Path rules (front and router)

The path is split on raw `/`, then each segment is decoded exactly once. Refused with 400: a bad escape, a '%' left after that one
decode (double encoding), an encoded `/` (`%2F`), a `.` or `..` segment (literal or `%2e`), an empty segment, control or non-ASCII
bytes, a name outside `[a-z0-9_]`, and any REST path with more than one segment after the table name. Routing uses the decoded,
lower-cased name only. The front forwards the canonical path, never the raw one.

### Routing ownership (fail closed)

* Local: a `/rest/v1` table or rpc name in `local_names.txt`. Needs a local token (see below).
* Hosted: only a canonical path listed in `hosted_routes.txt` (`ROUTER_HOSTED_ROUTES`), sent with the caller's headers unchanged (the
  caller's own anon or publishable `apikey` is forwarded; the router holds no hosted key at all, and no service key is needed). The
  file is EMPTY: no health, personal or
  authentication route exists in `local_names.txt` or any repository config, so none is guessed. Startup refuses a list that names a
  local table or function.
* Everything else is refused, with no fallback: 404 for an unknown or unlisted route (including unknown names and `/auth/v1/...`
  not listed), 400 for ambiguous, encoded or malformed requests, 405 for PUT, OPTIONS, TRACE, CONNECT and unknown verbs (refused
  before the body is read), 400 for chunked or malformed framing. The local front (`rest_proxy.py`) has no hosted route at all.
* Tests: `test_local_guard.py` (37 tests at this commit, stub upstreams only). `python3 -B test_local_guard.py`.

### Local access: service tokens only

* The router and front accept only tokens minted by `mint_token.py`: HS256 over the local signing secret, role `intel_app` or
  `intel_read`, unexpired. The hosted key, anon, and any other role are refused for local names (401).
* The caller's own token is forwarded unchanged, so the router never widens a role. `intel_read` is refused writes at the router (403)
  and by PostgREST.
* Two identities, both minted by `mint_token.py` and stored root-only: `write.token` (`intel_app`) and `read.token` (`intel_read`),
  in `/etc/tjrhq-local-rest/tokens` (directory 0700, files 0600, root). The front and router do not hold these tokens. They hold
  the signing secret, `/etc/tjrhq-local-rest/jwt-secret` (0400, owned by the service identity), so they can verify tokens.
* Cutover gap: the platform sends one key to one base URL. For local names it must send a local token, which means a
  platform-side change (choose the token per table). That change is not made here.

### Rotation

`rotate_local_tokens.sh` (run as root; `TOKEN_DAYS` sets lifetime, default 365). It writes a new signing secret and two new tokens,
replaces the old files atomically, restarts whichever local units are running, and checks that the old write token now returns 401.
Old tokens stop working because the secret changed. Rotating the existing shared production credentials is not part of this script
and was not done.

The current tokens were minted 5 December 2026 at 18:13 with the default 365-day lifetime. They live only in `/etc/tjrhq-local-rest/tokens/`, not in
Infisical. Before expiry, or after any suspected exposure, run `rotate_local_tokens.sh` as root and check the printed statuses.

### Router secrets (Infisical)

The router reads one secrets manager folder, `/intel-router`, with one key: `ROUTER_HOSTED_URL` (a copy of the platform's
`SUPABASE_URL`, stored by `set_router_secret.sh`). The root folder is deliberately not used for the router: it holds the hosted
service key. The router starts through `run_router_with_infisical.sh`, which is run as root (to read the bootstrap credential), fetches
only `/intel-router`, and drops to uid 961 before the router starts. The unit's `ExecStart` is that wrapper; there is no systemd URL
override or drop-in. The wrapper refuses to start if the folder cannot be read or has no `ROUTER_HOSTED_URL`. Rotating the URL: change
`SUPABASE_URL` in the root folder, re-run `set_router_secret.sh`, restart the router. Local tokens are not in Infisical.

### Service identity

* `tjrhq-intel-rest`, system uid/gid 961, no login shell, no home. The front, the router and the PostgREST container run as it
  (`--user 961:961`). The units are not enabled, so it runs only when started.
* Docker: the PostgREST unit uses `SupplementaryGroups=docker` so it can run the container. That is the only grant. The user's own
  group list is not changed. The docker group is root-equivalent, so this is a known risk rather than a boundary. Follow-up before
  cutover: rootless docker for this identity, or a native PostgREST binary run directly, which removes the group grant.
* Socket: `/run/tjrhq-local-rest` is created by systemd for this identity (0750). The scratch test confirmed an unprivileged local account
  cannot connect to the scratch store socket.

### Cutover items still open (not done, not decided)

1. Live shadow socket: fixed 2026-12-05 (agent 2). `pg_hba.conf`: `postgres` by peer for host root only (`pg_ident` map `rootonly`),
   every other role scram-sha-256, no TCP. Socket directory `2750` owned by uid 999 (the container postgres identity that already
   owns the data directory) with group `tjrhq-intel-rest`; socket `0660`. The socket is on its own bind path (`/var/run/pgsock`),
   because the image entrypoint resets `/var/run/postgresql` to 1775 on every start. `authenticator` has a scram password, stored
   root-owned in `/etc/tjrhq-local-rest/db-uri` (0440, group `tjrhq-intel-rest`) and read by PostgREST via `PGRST_DB_URI=@...`.
   Residual: the owner is uid 999, not root. Root-only ownership needs an ACL (`setfacl`) or a user namespace; the ACL package
   install was refused in this session, so it is open. `install_shadow.sh` still describes the pre-fix unit and must be reconciled
   before any reinstall.
2. The platform must send a local token for local names (see above).
3. Router egress: `IPAddressDeny=any` with loopback allowed refuses the hosted route. Cutover must add the hosted egress address.
4. Placeholders on purpose: the PostgREST unit's `LOCAL_PG_SOCKET_DIR` is `/var/lib/tjrhq-local-rest/UNCONFIGURED` and its
   `ExecStartPre` refuses to start without a socket there; the router's `ROUTER_HOSTED_URL` now comes from `/intel-router` (see above),
   so only the PostgREST socket directory is a placeholder. Cutover edits that `Environment=` line. No env files are used, because the repository hook
   `no-raw-env-secrets` (USS-TJR-MSN-0371) rejects `EnvironmentFile=` in deploy units.
5. The PostgREST unit no longer `Requires=` the live store's postgres unit. Cutover should restore that dependency.
