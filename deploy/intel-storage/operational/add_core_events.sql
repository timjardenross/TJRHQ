-- core_events moves to the local store (DB decision 3, 8 Dec 2026). LOCAL STORE ONLY: nothing here reads or writes hosted data.
-- Not applied by this change. Apply through the owner route, as postgres in database intel:
--   docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f add_core_events.sql
-- Then re-run identity_roles.sql (its 8 Dec amendment block carries the identity grants below, so a re-run keeps them).
-- Creates an EMPTY table. Nothing is copied from hosted: any historical copy is a separate approval.
--
-- Definition: hosted core/infrastructure/supabase/migrations 0055 (table, checks, indexes), 0059 (time_sensitivity),
-- 0061 (metrics), 0091 (source_governed and its partial index), 0198 (dispatch_message_id), 0218 (description).
-- Deliberate differences, as for every local table (README "What deliberately differs"): no row level security or policies
-- (the store is reached only through named roles); there is no pg_cron locally, so the hosted 14-day retention
-- (migration 0231 prune_core_events, cron prune_core_events_daily 03:35) is defined here as the same function and run by
-- units/tjrhq-intel-ops-retention.timer (daily 03:30). Creating the function deletes nothing; the timer is a separate approval.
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

-- Router identities, the same grants as the 8 Dec amendment in identity_roles.sql (a re-run of that file keeps them). No delete.
-- scheduler (18441): publish_event (POST, return=representation needs select), poll_events (GET),
--   mark_event_status and record_dispatch_message_id (PATCH).
-- xo-bot (18440): tg-xo mark_event_status (PATCH), command-bus publish_event (POST).
-- context (18443): poll_events (GET) for the brief routes.
grant select, insert, update on table public.core_events to intel_g_scheduler;
grant select, insert, update on table public.core_events to intel_g_xo_bot;
grant select on table public.core_events to intel_g_context;

-- Retention, same semantics as hosted migration 0231: delete events that occurred more than 14 days ago.
-- Owner-only: owned by postgres and executable by no other role (no intel_app, no router identity, no PUBLIC).
-- Retention runs only through the owner route (tjrhq-intel-ops-retention.service as postgres). intel_app already holds
-- delete on the table itself; it does not also get a security-definer path to the same delete.
create or replace function public.prune_core_events()
returns void
language sql
security definer
set search_path = 'public'
as $$
  delete from public.core_events
  where occurred_at < now() - interval '14 days';
$$;
revoke execute on function public.prune_core_events() from public, intel_app, intel_read;

commit;

-- PostgREST picks up the new table without a restart
notify pgrst, 'reload schema';
