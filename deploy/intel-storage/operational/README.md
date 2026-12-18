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
| `rest_proxy.py`, `mint_token.py` | PostgREST on a unix socket, reached on loopback under `/rest/v1` |
| `router.py` | Sends local tables to the local store and everything else to hosted, so no reader changes |
| `controls_test.sql`, `compat.py` | Controls and behaviour comparison |
| `mac_pull.sh` | Second backup destination, prepared for approval |
| `add_<table>.sql`, `domain_registry_replay.py` | Tables moved local after `schema.sql` was generated (DB decision 3); registry rows replayed from the migrations only |
| `units/<unit>.service.d/zz-intel-routing.conf`, `units/tjrhq-intel-ops-retention.*` | Routing drop-ins and the local log retention timer, prepared for approval (not installed) |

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
exists locally, no schedule); health correlations and other cross-domain data stay hosted (`core_events` moves whole under DB
decision 3: `add_core_events.sql`, retention by `units/tjrhq-intel-ops-retention.*`, enabled only on approval); portal browser code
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
