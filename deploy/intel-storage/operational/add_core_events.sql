-- core_events moves to the local store (DB decision 3, 8 Dec 2026). LOCAL STORE ONLY: nothing here reads or writes hosted data.
-- Not applied by this change. Apply through the owner route, as postgres in database intel:
--   docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f add_core_events.sql
-- Then re-run identity_roles.sql (its amendment block carries the scheduler grant below, so a re-run keeps it).
-- Creates an EMPTY table. Nothing is copied from hosted: any historical copy is a separate approval.
--
-- Definition: hosted core/infrastructure/supabase/migrations 0055 (table, checks, indexes), 0059 (time_sensitivity),
-- 0061 (metrics), 0091 (source_governed and its partial index), 0198 (dispatch_message_id), 0218 (description).
-- Deliberate differences, as for every local table (README "What deliberately differs"): no row level security or policies
-- (the store is reached only through named roles); hosted retention (prune_core_events, 14 days, pg_cron) is not scheduled here.
-- Idempotent.

begin;

create table if not exists public.core_events (
    event_id            uuid        primary key default gen_random_uuid(),
    event_type          text        not null,
    domain              text        not null,
    source              text        not null,
    occurred_at         timestamptz not null default now(),
    importance          smallint    check (importance between 0 and 100),
    confidence          smallint    check (confidence between 0 and 100),
    relevance           smallint    check (relevance between 0 and 100),
    linked_entities     jsonb       not null default '[]',
    linked_missions     jsonb       not null default '[]',
    linked_documents    jsonb       not null default '[]',
    recommended_action  text,
    status              text        not null default 'new'
                          check (status in ('new', 'acknowledged', 'acted_on', 'dismissed', 'superseded')),
    created_at          timestamptz not null default now(),
    time_sensitivity    smallint    check (time_sensitivity between 0 and 100),
    metrics             jsonb       not null default '{}',
    source_governed     boolean     default false,
    dispatch_message_id bigint,
    description         text
);

comment on table public.core_events is
  'Canonical cross-platform event log (MSN-0210C §6). Local copy of the hosted definition (DB decision 3, 8 Dec 2026). '
  'Populated via core/platform/event_bus.py publish_event().';

create index if not exists core_events_occurred_at_idx on public.core_events (occurred_at desc);
create index if not exists core_events_type_idx on public.core_events (event_type);
create index if not exists core_events_domain_idx on public.core_events (domain);
create index if not exists core_events_status_idx on public.core_events (status);
create index if not exists idx_core_events_source_governed on public.core_events (source_governed) where source_governed = true;

-- Base roles, as roles.sql gives every local table
grant select, insert, update, delete on table public.core_events to intel_app;
grant select on table public.core_events to intel_read;

-- Scheduler identity (port 18441): publish_event (POST, return=representation needs select), poll_events (GET),
-- mark_event_status and record_dispatch_message_id (PATCH). No delete.
grant select, insert, update on table public.core_events to intel_g_scheduler;

commit;

-- PostgREST picks up the new table without a restart
notify pgrst, 'reload schema';
