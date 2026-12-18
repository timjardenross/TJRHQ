-- domain_heartbeats moves to the local store (DB decision 3, 8 Dec 2026). LOCAL STORE ONLY: nothing here reads or writes hosted data.
-- Not applied by this change. Apply AFTER add_domain_registry.sql (the foreign key and the registry-joined view need it), through
-- the owner route, as postgres in database intel:
--   docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f add_domain_heartbeats.sql
-- Then add_verification_state.sql and a re-run of identity_roles.sql (its amendment block carries every identity grant).
-- Creates an EMPTY table. Nothing is copied from hosted: continuity at cutover is handled in code (MONITORING_CUTOVER_AT, see
-- core/platform/monitoring_cutover.py and the PR); any copy of hosted rows is a separate Principal approval.
--
-- Definition: hosted core/infrastructure/supabase/migrations 0071 (table, status check, indexes, foreign key to domain_registry
-- on delete cascade), 0222 (composite index), 0071/0073/0112 (view domain_heartbeat_latest, final form 0112: proof of life is
-- ok or skipped, active domains only), 0168 (view domain_heartbeats_latest), 0231 (prune_domain_heartbeats, 14 days keeping the
-- newest row and the newest ok/skipped row per domain).
-- Deliberate differences:
--   * Views are security_invoker, as every local view: a reader needs select on the base tables, which the identity grants give.
--   * No row level security or policies (README "What deliberately differs").
--   * The prune function is not security definer and nobody but the owner may execute it: it runs only from
--     tjrhq-intel-ops-retention.service as postgres (hosted runs it from pg_cron as the owner). Enabling that timer is a
--     separate approval.
-- Idempotent.

begin;

create table if not exists public.domain_heartbeats (
    heartbeat_id   uuid        primary key default gen_random_uuid(),
    domain_key     text        not null references public.domain_registry (domain_key) on delete cascade,
    checked_at     timestamptz not null default now(),
    status         text        not null check (status in ('ok', 'failed', 'skipped')),
    detail         text,
    error_message  text,
    latency_ms     int
);

comment on table public.domain_heartbeats is
  'Rolling event log, one row per run attempt of a domain. Local copy of the hosted definition (DB decision 3, 8 Dec 2026). '
  'Written by core/platform/heartbeat.py record_heartbeat(s).';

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

create or replace view public.domain_heartbeat_latest with (security_invoker = true) as
select
  r.domain_key,
  r.display_name,
  r.category,
  r.expected_cadence_minutes,
  r.grace_period_minutes,
  ok.checked_at        as last_success_at,
  latest.checked_at    as last_checked_at,
  latest.status        as last_status,
  latest.error_message as last_error_message,
  (ok.checked_at is null) as never_succeeded,
  (
    ok.checked_at is null
    or ok.checked_at < now() - ((r.expected_cadence_minutes + r.grace_period_minutes) || ' minutes')::interval
  ) as is_stale
from public.domain_registry r
left join lateral (
  select checked_at, status, error_message
  from public.domain_heartbeats hb
  where hb.domain_key = r.domain_key
  order by hb.checked_at desc
  limit 1
) latest on true
left join lateral (
  select checked_at
  from public.domain_heartbeats hb2
  where hb2.domain_key = r.domain_key and hb2.status in ('ok', 'skipped')
  order by hb2.checked_at desc
  limit 1
) ok on true
where r.active;

-- Retention, 0231 semantics: rows older than 14 days go, except the newest row per domain and the newest ok/skipped row per
-- domain (the view above reads both however old they are).
create or replace function public.prune_domain_heartbeats()
returns void
language sql
set search_path = 'public'
as $$
  with keep as (
    (select distinct on (domain_key) heartbeat_id
       from public.domain_heartbeats
      order by domain_key, checked_at desc)
    union
    (select distinct on (domain_key) heartbeat_id
       from public.domain_heartbeats
      where status in ('ok', 'skipped')
      order by domain_key, checked_at desc)
  )
  delete from public.domain_heartbeats h
  where h.checked_at < now() - interval '14 days'
    and h.heartbeat_id not in (select heartbeat_id from keep);
$$;
revoke execute on function public.prune_domain_heartbeats() from public;

-- Base roles, as roles.sql gives every local table
grant select, insert, update, delete on table public.domain_heartbeats to intel_app;
grant select on table public.domain_heartbeats to intel_read;
grant select on table public.domain_heartbeats_latest, public.domain_heartbeat_latest to intel_app, intel_read;

-- Identity grants (scheduler, xo-bot, context, monitoring, mission, human-systems) are in identity_roles.sql, re-run after this file.

commit;

-- PostgREST picks up the new objects without a restart
notify pgrst, 'reload schema';
