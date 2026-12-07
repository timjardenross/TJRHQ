-- DRAFT for Codex review. Owner-run only. Restricted assurance role: SELECT on named views, no table grants, no write.
-- Not executed. Revision A (7 Dec 2026). Review points are listed at the end.

-- A. Role (no login until the owner sets it through the approved secret path; no password in this file)
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'intel_g_assurance') then
    create role intel_g_assurance nologin noinherit nosuperuser nocreatedb nocreaterole noreplication nobypassrls;
  end if;
end $$;
alter role intel_g_assurance set statement_timeout = '30s';
alter role intel_g_assurance set default_transaction_read_only = on;

-- B. Views (owned by the owner role; security_barrier so caller predicates cannot leak underlying rows)
create or replace view public.assurance_events_v with (security_barrier = true) as
select event_id, source_id, collected_at, published_at, event_type, rank_score, suppressed, disposition, brief_id,
       case when source_id::text = any (array[]::text[]) then null else raw_title end as raw_title,   -- restricted-id list filled from the rights config
       case when source_id::text = any (array[]::text[]) then null else canonical_url end as canonical_url
from public.intelligence_events;

create or replace view public.assurance_sources_v with (security_barrier = true) as
select source_id, source_name, category, active, priority_rank, source_type, jurisdiction
from public.intelligence_source_registry;

create or replace view public.assurance_source_health_v with (security_barrier = true) as
select health_id, source_id, checked_at, status, items_retrieved, http_status, content_valid
from public.intelligence_source_health;

-- C. Grants (views only)
revoke all on all tables in schema public from intel_g_assurance;
grant select on public.assurance_events_v, public.assurance_sources_v, public.assurance_source_health_v to intel_g_assurance;
grant usage on schema public to intel_g_assurance;

-- D. Denial matrix (owner verifies with has_table_privilege; operator verifies through the listener). Expected:
--   select on public.intelligence_events                 -> f   (underlying table denied)
--   select on public.intelligence_briefs                 -> f
--   select on public.content_signals                     -> f
--   insert/update/delete/truncate on any public table    -> f
--   select on assurance_events_v / _sources_v / _health_v -> t
--   execute on any function                              -> f (PUBLIC execute revoked as well:)
revoke execute on all functions in schema public from public, intel_g_assurance;

-- E. Review points for Codex:
--   1. raw_title/canonical_url masking list is EMPTY in this draft; the approved list must come from the source-rights config (metadata-only sources).
--   2. views are owned by the owner role; confirm the owner role is not itself a superuser-equivalent exposed to the identity.
--   3. the intel_g_assurance identity needs a router identity entry with table grants limited to the three view names.
--   4. freshness check (max collected_at) must read from the views, not from the underlying table.
-- R. Rollback: drop view public.assurance_events_v, public.assurance_sources_v, public.assurance_source_health_v; revoke usage on schema public from intel_g_assurance; drop role intel_g_assurance (only if it has no other grants).
