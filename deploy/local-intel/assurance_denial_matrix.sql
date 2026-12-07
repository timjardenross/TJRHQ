-- Denial matrix for role intel_g_assurance (revision B). Owner-run AFTER assurance_views_rev_b.sql and the grants below.
-- Every row must be the expected value. Any mismatch = ROLLBACK (see rollback in the revision notes).
begin;
-- Grants (views only). Must run after the role exists (role creation is in the revision-B procedure, owner-run).
revoke all on all tables in schema public from intel_g_assurance;
revoke all on all sequences in schema public from intel_g_assurance;
revoke all on all functions in schema public from intel_g_assurance, public;
revoke create on schema public from intel_g_assurance;
grant usage on schema public to intel_g_assurance;
grant select on public.assurance_events_v, public.assurance_sources_v, public.assurance_source_health_v to intel_g_assurance;
commit;

with checks(check_name, expected, actual) as (values
  -- login and role attributes
  ('rolcanlogin', false, (select rolcanlogin from pg_roles where rolname = 'intel_g_assurance')),
  ('rolsuper', false, (select rolsuper from pg_roles where rolname = 'intel_g_assurance')),
  ('rolcreaterole', false, (select rolcreaterole from pg_roles where rolname = 'intel_g_assurance')),
  ('rolcreatedb', false, (select rolcreatedb from pg_roles where rolname = 'intel_g_assurance')),
  ('rolbypassrls', false, (select rolbypassrls from pg_roles where rolname = 'intel_g_assurance')),
  -- views: allowed
  ('select assurance_events_v', true, has_table_privilege('intel_g_assurance', 'public.assurance_events_v', 'SELECT')),
  ('select assurance_sources_v', true, has_table_privilege('intel_g_assurance', 'public.assurance_sources_v', 'SELECT')),
  ('select assurance_source_health_v', true, has_table_privilege('intel_g_assurance', 'public.assurance_source_health_v', 'SELECT')),
  -- underlying tables: denied (restricted data)
  ('select intelligence_events', false, has_table_privilege('intel_g_assurance', 'public.intelligence_events', 'SELECT')),
  ('select intelligence_briefs', false, has_table_privilege('intel_g_assurance', 'public.intelligence_briefs', 'SELECT')),
  ('select content_signals', false, has_table_privilege('intel_g_assurance', 'public.content_signals', 'SELECT')),
  ('select captains_daily_briefs', false, has_table_privilege('intel_g_assurance', 'public.captains_daily_briefs', 'SELECT')),
  ('select intelligence_source_registry', false, has_table_privilege('intel_g_assurance', 'public.intelligence_source_registry', 'SELECT')),
  ('select intelligence_source_health', false, has_table_privilege('intel_g_assurance', 'public.intelligence_source_health', 'SELECT')),
  -- writes: denied on every relation
  ('insert intelligence_events', false, has_table_privilege('intel_g_assurance', 'public.intelligence_events', 'INSERT')),
  ('update intelligence_events', false, has_table_privilege('intel_g_assurance', 'public.intelligence_events', 'UPDATE')),
  ('delete intelligence_events', false, has_table_privilege('intel_g_assurance', 'public.intelligence_events', 'DELETE')),
  ('truncate intelligence_events', false, has_table_privilege('intel_g_assurance', 'public.intelligence_events', 'TRUNCATE')),
  ('insert assurance_events_v', false, has_table_privilege('intel_g_assurance', 'public.assurance_events_v', 'INSERT')),
  ('update assurance_events_v', false, has_table_privilege('intel_g_assurance', 'public.assurance_events_v', 'UPDATE')),
  ('delete assurance_events_v', false, has_table_privilege('intel_g_assurance', 'public.assurance_events_v', 'DELETE')),
  -- schema: no create (DDL)
  ('create on schema public', false, has_schema_privilege('intel_g_assurance', 'public', 'CREATE')),
  -- functions and sequences: none
  ('execute any public function', false,
     exists (select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace and n.nspname = 'public'
             where has_function_privilege('intel_g_assurance', p.oid, 'EXECUTE'))),
  ('usage any public sequence', false,
     exists (select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace and n.nspname = 'public'
             where c.relkind = 'S' and has_sequence_privilege('intel_g_assurance', c.oid, 'USAGE'))),
  -- the view set is the only relation set readable (no other public relation selectable)
  ('other public relations readable', false,
     exists (select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace and n.nspname = 'public'
             where c.relkind in ('r','v','m','p','f') and c.relname not in ('assurance_events_v','assurance_sources_v','assurance_source_health_v')
               and has_table_privilege('intel_g_assurance', c.oid, 'SELECT')))
)
select check_name, expected, actual, (expected = actual) as ok from checks where expected is distinct from actual;
-- Zero rows = pass. Positive view-read check (run as the assurance identity through the listener, not owner SQL):
--   SELECT count(*) FROM assurance_events_v; SELECT count(*) FROM assurance_sources_v; plus a freshness read: max(collected_at).
-- Negative identity checks through the listener: a read of intelligence_events, content_signals or a write returns 403/42501.
