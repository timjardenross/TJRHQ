-- Rollback (owner). Use only if a verification step differs. Each statement is independent; run what applies.
\set ON_ERROR_STOP on
begin;
-- undo step 02 (content_signals INSERT only):
revoke insert on table public.content_signals from intel_g_scheduler;
-- undo step 03 (assurance views; no data changed):
drop view if exists public.assurance_events_v, public.assurance_sources_v, public.assurance_source_health_v;
-- undo step 04 grants and step 01 role (only if the role has no other grants):
revoke all on all tables in schema public from intel_g_assurance;
revoke usage on schema public from intel_g_assurance;
revoke intel_g_assurance from authenticator;
drop role if exists intel_g_assurance;
commit;
-- Post-rollback check: content_signals privileges for intel_g_scheduler must equal the pre-run snapshot (no INSERT).
select has_table_privilege('intel_g_scheduler','public.content_signals','INSERT') as ins_should_be_false;
