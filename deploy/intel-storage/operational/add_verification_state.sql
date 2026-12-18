-- verification_state moves to the local store (DB decision 3, 8 Dec 2026). LOCAL STORE ONLY: nothing here reads or writes hosted data.
-- Not applied by this change. Apply after add_domain_registry.sql and add_domain_heartbeats.sql, through the owner route, as
-- postgres in database intel:
--   docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f add_verification_state.sql
-- Then re-run identity_roles.sql (its amendment block carries every identity grant).
-- Creates an EMPTY table. Nothing is copied from hosted: the dead-man's switch treats "no row yet" as pending only inside the
-- cutover window (MONITORING_CUTOVER_AT, core/platform/monitoring_cutover.py), and as blind after it.
--
-- Definition: hosted core/infrastructure/supabase/migrations 0071 (table, state check, index; no later column changes),
-- 0231 (prune_verification_state: older than 14 days, always keeping the newest row).
-- Deliberate differences, as for every local table (README "What deliberately differs"): no row level security or policies;
-- the prune function is owner-only (not security definer) and runs only from tjrhq-intel-ops-retention.service (separate approval).
-- Idempotent.

begin;

create table if not exists public.verification_state (
    state_id           uuid        primary key default gen_random_uuid(),
    computed_at        timestamptz not null default now(),
    state              text        not null check (state in ('sure', 'unsure')),
    degraded_domains   jsonb       not null default '[]'::jsonb,
    reason             text
);

comment on table public.verification_state is
  'One row per verification pass run (spec §4). Local copy of the hosted definition (DB decision 3, 8 Dec 2026). '
  'Written by core/platform/verification_engine.py; read as "latest 1".';

create index if not exists idx_verification_state_computed_at on public.verification_state (computed_at desc);

-- Retention, 0231 semantics: rows older than 14 days go, except the newest row.
create or replace function public.prune_verification_state()
returns void
language sql
set search_path = 'public'
as $$
  delete from public.verification_state
  where computed_at < now() - interval '14 days'
    and state_id <> (
      select state_id from public.verification_state
      order by computed_at desc, state_id
      limit 1
    );
$$;
revoke execute on function public.prune_verification_state() from public;

-- Base roles, as roles.sql gives every local table
grant select, insert, update, delete on table public.verification_state to intel_app;
grant select on table public.verification_state to intel_read;

-- Identity grants (scheduler: select; monitoring: select, insert) are in identity_roles.sql, re-run after this file.

commit;

-- PostgREST picks up the new table without a restart
notify pgrst, 'reload schema';
