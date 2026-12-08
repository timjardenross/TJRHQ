-- domain_heartbeats moves to the local store (DB decision 3, 8 Dec 2026). LOCAL STORE ONLY: nothing here reads or writes hosted data.
-- Not applied by this change. Apply through the owner route, as postgres in database intel:
--   docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f add_domain_heartbeats.sql
-- Then re-run identity_roles.sql (its amendment block carries the scheduler grants below, so a re-run keeps them).
-- Creates an EMPTY table and its latest-row view. Nothing is copied from hosted: any historical copy is a separate approval.
--
-- Definition: hosted core/infrastructure/supabase/migrations 0071 (table, status check, indexes), 0222 (composite index),
-- 0168 (view domain_heartbeats_latest).
-- Deliberate differences:
--   * NO foreign key to domain_registry. Hosted has domain_key references domain_registry(domain_key) on delete cascade;
--     domain_registry is hosted configuration and is not part of this move, so the reference cannot be kept locally. An unknown
--     domain_key is therefore accepted here (hosted would refuse it). Moving or copying domain_registry is a separate decision.
--   * The registry-joined view domain_heartbeat_latest (0071/0073: is_stale, never_succeeded) is NOT created: it needs
--     domain_registry. It stays hosted and will no longer see heartbeats written here (see the PR's blockers).
--   * View is security_invoker, as every local view (a reader needs select on the base table, which the scheduler has).
--   * No row level security or policies (README "What deliberately differs"); hosted retention (prune_domain_heartbeats, keep
--     latest per domain, pg_cron) is not scheduled here.
-- Idempotent.

begin;

create table if not exists public.domain_heartbeats (
    heartbeat_id   uuid        primary key default gen_random_uuid(),
    domain_key     text        not null,
    checked_at     timestamptz not null default now(),
    status         text        not null check (status in ('ok', 'failed', 'skipped')),
    detail         text,
    error_message  text,
    latency_ms     int
);

comment on table public.domain_heartbeats is
  'Rolling event log, one row per run attempt of a domain. Local copy of the hosted definition without the domain_registry '
  'reference (DB decision 3, 8 Dec 2026). Written by core/platform/heartbeat.py record_heartbeat().';

create index if not exists idx_domain_heartbeats_domain_key on public.domain_heartbeats (domain_key);
create index if not exists idx_domain_heartbeats_checked_at on public.domain_heartbeats (checked_at desc);
create index if not exists idx_domain_heartbeats_domain_key_checked_at on public.domain_heartbeats (domain_key, checked_at desc);

create or replace view public.domain_heartbeats_latest with (security_invoker = true) as
select distinct on (domain_key)
  heartbeat_id,
  domain_key,
  checked_at,
  status,
  detail,
  error_message,
  latency_ms
from public.domain_heartbeats
order by domain_key, checked_at desc;

-- Base roles, as roles.sql gives every local table
grant select, insert, update, delete on table public.domain_heartbeats to intel_app;
grant select on table public.domain_heartbeats to intel_read;
grant select on table public.domain_heartbeats_latest to intel_app, intel_read;

-- Scheduler identity (port 18441): record_heartbeat(s) (POST), morning_cycle get_status (GET domain_heartbeats),
-- captains_brief coverage caveats (GET domain_heartbeats_latest). No update or delete: heartbeats are append-only.
grant select, insert on table public.domain_heartbeats to intel_g_scheduler;
grant select on table public.domain_heartbeats_latest to intel_g_scheduler;

commit;

-- PostgREST picks up the new table without a restart
notify pgrst, 'reload schema';
