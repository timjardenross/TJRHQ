-- verification_state moves to the local store (DB decision 3, 8 Dec 2026). LOCAL STORE ONLY: nothing here reads or writes hosted data.
-- Not applied by this change. Apply through the owner route, as postgres in database intel:
--   docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f add_verification_state.sql
-- Then re-run identity_roles.sql (its amendment block carries the scheduler grant below, so a re-run keeps it).
-- Creates an EMPTY table. Nothing is copied from hosted: any historical copy is a separate approval.
--
-- Definition: hosted core/infrastructure/supabase/migrations 0071 (table, state check, index). No later column changes.
-- Deliberate differences, as for every local table (README "What deliberately differs"): no row level security or policies
-- (the store is reached only through named roles); hosted retention (prune_verification_state, 14 days keeping the newest row,
-- pg_cron) is not scheduled here.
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

-- Base roles, as roles.sql gives every local table
grant select, insert, update, delete on table public.verification_state to intel_app;
grant select on table public.verification_state to intel_read;

-- Scheduler identity (port 18441): infra_narrative reads the latest row only. The scheduler never writes it.
grant select on table public.verification_state to intel_g_scheduler;

commit;

-- PostgREST picks up the new table without a restart
notify pgrst, 'reload schema';
