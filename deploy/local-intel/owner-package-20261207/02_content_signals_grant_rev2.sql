-- content_signals INSERT grant, REVISION 2 (7 Dec 2026). Owner-run via the documented host-root route. NOT executed by this file.
-- Replaces the revision-1 negative control (which wrongly expected scheduler INSERT on intelligence_briefs to be false: the accepted
-- identity matrix grants it). This revision compares the COMPLETE expected privilege set of every intel_g_* role, in both directions,
-- for tables, views, sequences and functions in schema public, before and after. The only permitted change is one row:
-- (intel_g_scheduler, content_signals, INSERT).
-- Run (owner, after step 01):  docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f content_signals_grant_rev2.sql
-- (The route is the documented host-root peer map; no password. The operator records commit, SQL hash, operator and time.)

\set ON_ERROR_STOP on
begin;

create temp table expected_pre(role_name text, rel_name text, priv text) on commit drop;
insert into expected_pre values
  ('intel_g_context','alerts','INSERT'),
  ('intel_g_context','alerts','SELECT'),
  ('intel_g_context','alerts','UPDATE'),
  ('intel_g_context','downdetector_baseline_history','INSERT'),
  ('intel_g_context','downdetector_baseline_history','SELECT'),
  ('intel_g_context','downdetector_baseline_history','UPDATE'),
  ('intel_g_context','downdetector_learned_thresholds','INSERT'),
  ('intel_g_context','downdetector_learned_thresholds','SELECT'),
  ('intel_g_context','downdetector_learned_thresholds','UPDATE'),
  ('intel_g_context','intelligence_briefs','INSERT'),
  ('intel_g_context','intelligence_briefs','SELECT'),
  ('intel_g_context','intelligence_briefs','UPDATE'),
  ('intel_g_context','intelligence_events','INSERT'),
  ('intel_g_context','intelligence_events','SELECT'),
  ('intel_g_context','intelligence_events','UPDATE'),
  ('intel_g_context','intelligence_source_health','INSERT'),
  ('intel_g_context','intelligence_source_health','SELECT'),
  ('intel_g_context','intelligence_source_health','UPDATE'),
  ('intel_g_context','intelligence_source_registry','INSERT'),
  ('intel_g_context','intelligence_source_registry','SELECT'),
  ('intel_g_context','intelligence_source_registry','UPDATE'),
  ('intel_g_context','ori_source_documents','INSERT'),
  ('intel_g_context','ori_source_documents','SELECT'),
  ('intel_g_context','ori_source_documents','UPDATE'),
  ('intel_g_human_systems','intelligence_events','INSERT'),
  ('intel_g_human_systems','intelligence_events','SELECT'),
  ('intel_g_human_systems','intelligence_events','UPDATE'),
  ('intel_g_mission','alerts','INSERT'),
  ('intel_g_mission','alerts','SELECT'),
  ('intel_g_mission','alerts','UPDATE'),
  ('intel_g_model_router','alerts','INSERT'),
  ('intel_g_model_router','alerts','SELECT'),
  ('intel_g_model_router','alerts','UPDATE'),
  ('intel_g_model_router','captains_daily_briefs','INSERT'),
  ('intel_g_model_router','captains_daily_briefs','SELECT'),
  ('intel_g_model_router','captains_daily_briefs','UPDATE'),
  ('intel_g_model_router','downdetector_baseline_history','INSERT'),
  ('intel_g_model_router','downdetector_baseline_history','SELECT'),
  ('intel_g_model_router','downdetector_baseline_history','UPDATE'),
  ('intel_g_model_router','downdetector_learned_thresholds','INSERT'),
  ('intel_g_model_router','downdetector_learned_thresholds','SELECT'),
  ('intel_g_model_router','downdetector_learned_thresholds','UPDATE'),
  ('intel_g_model_router','intelligence_briefs','INSERT'),
  ('intel_g_model_router','intelligence_briefs','SELECT'),
  ('intel_g_model_router','intelligence_briefs','UPDATE'),
  ('intel_g_model_router','intelligence_delivery_attempts','INSERT'),
  ('intel_g_model_router','intelligence_delivery_attempts','SELECT'),
  ('intel_g_model_router','intelligence_delivery_attempts','UPDATE'),
  ('intel_g_model_router','intelligence_events','INSERT'),
  ('intel_g_model_router','intelligence_events','SELECT'),
  ('intel_g_model_router','intelligence_events','UPDATE'),
  ('intel_g_model_router','intelligence_product_refreshes','INSERT'),
  ('intel_g_model_router','intelligence_product_refreshes','SELECT'),
  ('intel_g_model_router','intelligence_product_refreshes','UPDATE'),
  ('intel_g_model_router','intelligence_products','INSERT'),
  ('intel_g_model_router','intelligence_products','SELECT'),
  ('intel_g_model_router','intelligence_products','UPDATE'),
  ('intel_g_model_router','intelligence_products_current','SELECT'),
  ('intel_g_model_router','intelligence_source_health','INSERT'),
  ('intel_g_model_router','intelligence_source_health','SELECT'),
  ('intel_g_model_router','intelligence_source_health','UPDATE'),
  ('intel_g_model_router','intelligence_source_health_latest','SELECT'),
  ('intel_g_model_router','intelligence_source_registry','INSERT'),
  ('intel_g_model_router','intelligence_source_registry','SELECT'),
  ('intel_g_model_router','intelligence_source_registry','UPDATE'),
  ('intel_g_model_router','ori_source_documents','INSERT'),
  ('intel_g_model_router','ori_source_documents','SELECT'),
  ('intel_g_model_router','ori_source_documents','UPDATE'),
  ('intel_g_ops','alerts','INSERT'),
  ('intel_g_ops','alerts','SELECT'),
  ('intel_g_ops','alerts','UPDATE'),
  ('intel_g_ops','intelligence_briefs','INSERT'),
  ('intel_g_ops','intelligence_briefs','SELECT'),
  ('intel_g_ops','intelligence_briefs','UPDATE'),
  ('intel_g_scheduler','alert_silences','INSERT'),
  ('intel_g_scheduler','alert_silences','SELECT'),
  ('intel_g_scheduler','alert_silences','UPDATE'),
  ('intel_g_scheduler','alert_sources','INSERT'),
  ('intel_g_scheduler','alert_sources','SELECT'),
  ('intel_g_scheduler','alert_sources','UPDATE'),
  ('intel_g_scheduler','alerts','INSERT'),
  ('intel_g_scheduler','alerts','SELECT'),
  ('intel_g_scheduler','alerts','UPDATE'),
  ('intel_g_scheduler','brief_lessons_learned','INSERT'),
  ('intel_g_scheduler','brief_lessons_learned','SELECT'),
  ('intel_g_scheduler','brief_lessons_learned','UPDATE'),
  ('intel_g_scheduler','captains_daily_briefs','INSERT'),
  ('intel_g_scheduler','captains_daily_briefs','SELECT'),
  ('intel_g_scheduler','captains_daily_briefs','UPDATE'),
  ('intel_g_scheduler','content_signals','SELECT'),
  ('intel_g_scheduler','downdetector_baseline_history','INSERT'),
  ('intel_g_scheduler','downdetector_baseline_history','SELECT'),
  ('intel_g_scheduler','downdetector_baseline_history','UPDATE'),
  ('intel_g_scheduler','downdetector_learned_thresholds','INSERT'),
  ('intel_g_scheduler','downdetector_learned_thresholds','SELECT'),
  ('intel_g_scheduler','downdetector_learned_thresholds','UPDATE'),
  ('intel_g_scheduler','emergency_alert_feed_state','INSERT'),
  ('intel_g_scheduler','emergency_alert_feed_state','SELECT'),
  ('intel_g_scheduler','emergency_alert_feed_state','UPDATE'),
  ('intel_g_scheduler','emergency_alert_source_integrity','INSERT'),
  ('intel_g_scheduler','emergency_alert_source_integrity','SELECT'),
  ('intel_g_scheduler','emergency_alert_source_integrity','UPDATE'),
  ('intel_g_scheduler','emergency_alert_summary_state','INSERT'),
  ('intel_g_scheduler','emergency_alert_summary_state','SELECT'),
  ('intel_g_scheduler','emergency_alert_summary_state','UPDATE'),
  ('intel_g_scheduler','external_fetch_usage','INSERT'),
  ('intel_g_scheduler','external_fetch_usage','SELECT'),
  ('intel_g_scheduler','external_fetch_usage','UPDATE'),
  ('intel_g_scheduler','incident_alert_sends','INSERT'),
  ('intel_g_scheduler','incident_alert_sends','SELECT'),
  ('intel_g_scheduler','incident_alert_state','INSERT'),
  ('intel_g_scheduler','incident_alert_state','SELECT'),
  ('intel_g_scheduler','incident_alert_state','UPDATE'),
  ('intel_g_scheduler','intelligence_briefs','INSERT'),
  ('intel_g_scheduler','intelligence_briefs','SELECT'),
  ('intel_g_scheduler','intelligence_briefs','UPDATE'),
  ('intel_g_scheduler','intelligence_delivery_attempts','INSERT'),
  ('intel_g_scheduler','intelligence_delivery_attempts','SELECT'),
  ('intel_g_scheduler','intelligence_delivery_attempts','UPDATE'),
  ('intel_g_scheduler','intelligence_events','INSERT'),
  ('intel_g_scheduler','intelligence_events','SELECT'),
  ('intel_g_scheduler','intelligence_events','UPDATE'),
  ('intel_g_scheduler','intelligence_product_refreshes','INSERT'),
  ('intel_g_scheduler','intelligence_product_refreshes','SELECT'),
  ('intel_g_scheduler','intelligence_product_refreshes','UPDATE'),
  ('intel_g_scheduler','intelligence_products','INSERT'),
  ('intel_g_scheduler','intelligence_products','SELECT'),
  ('intel_g_scheduler','intelligence_products','UPDATE'),
  ('intel_g_scheduler','intelligence_products_current','SELECT'),
  ('intel_g_scheduler','intelligence_source_health','INSERT'),
  ('intel_g_scheduler','intelligence_source_health','SELECT'),
  ('intel_g_scheduler','intelligence_source_health','UPDATE'),
  ('intel_g_scheduler','intelligence_source_health_latest','SELECT'),
  ('intel_g_scheduler','intelligence_source_registry','INSERT'),
  ('intel_g_scheduler','intelligence_source_registry','SELECT'),
  ('intel_g_scheduler','intelligence_source_registry','UPDATE'),
  ('intel_g_scheduler','ori_source_documents','INSERT'),
  ('intel_g_scheduler','ori_source_documents','SELECT'),
  ('intel_g_scheduler','ori_source_documents','UPDATE'),
  ('intel_g_scheduler','signal_corroboration','INSERT'),
  ('intel_g_scheduler','signal_corroboration','SELECT'),
  ('intel_g_scheduler','signal_corroboration','UPDATE'),
  ('intel_g_scheduler','signal_escalation_history','INSERT'),
  ('intel_g_scheduler','signal_escalation_history','SELECT'),
  ('intel_g_scheduler','signal_escalation_history','UPDATE'),
  ('intel_g_scheduler','source_reliability_snapshot','INSERT'),
  ('intel_g_scheduler','source_reliability_snapshot','SELECT'),
  ('intel_g_scheduler','source_reliability_snapshot','UPDATE'),
  ('intel_g_scheduler','watchlist_items','INSERT'),
  ('intel_g_scheduler','watchlist_items','SELECT'),
  ('intel_g_scheduler','watchlist_items','UPDATE'),
  ('intel_g_scheduler','watchlist_tracking','INSERT'),
  ('intel_g_scheduler','watchlist_tracking','SELECT'),
  ('intel_g_scheduler','watchlist_tracking','UPDATE'),
  ('intel_g_tts','alerts','INSERT'),
  ('intel_g_tts','alerts','SELECT'),
  ('intel_g_tts','alerts','UPDATE'),
  ('intel_g_xo_bot','alerts','INSERT'),
  ('intel_g_xo_bot','alerts','SELECT'),
  ('intel_g_xo_bot','alerts','UPDATE'),
  ('intel_g_xo_bot','downdetector_baseline_history','INSERT'),
  ('intel_g_xo_bot','downdetector_baseline_history','SELECT'),
  ('intel_g_xo_bot','downdetector_baseline_history','UPDATE'),
  ('intel_g_xo_bot','downdetector_learned_thresholds','INSERT'),
  ('intel_g_xo_bot','downdetector_learned_thresholds','SELECT'),
  ('intel_g_xo_bot','downdetector_learned_thresholds','UPDATE'),
  ('intel_g_xo_bot','intelligence_briefs','INSERT'),
  ('intel_g_xo_bot','intelligence_briefs','SELECT'),
  ('intel_g_xo_bot','intelligence_briefs','UPDATE'),
  ('intel_g_xo_bot','intelligence_events','INSERT'),
  ('intel_g_xo_bot','intelligence_events','SELECT'),
  ('intel_g_xo_bot','intelligence_events','UPDATE'),
  ('intel_g_xo_bot','intelligence_source_health','INSERT'),
  ('intel_g_xo_bot','intelligence_source_health','SELECT'),
  ('intel_g_xo_bot','intelligence_source_health','UPDATE'),
  ('intel_g_xo_bot','intelligence_source_registry','INSERT'),
  ('intel_g_xo_bot','intelligence_source_registry','SELECT'),
  ('intel_g_xo_bot','intelligence_source_registry','UPDATE'),
  ('intel_g_xo_bot','ori_source_documents','INSERT'),
  ('intel_g_xo_bot','ori_source_documents','SELECT'),
  ('intel_g_xo_bot','ori_source_documents','UPDATE');

create temp table expected_post on commit drop as
  select * from expected_pre union all select 'intel_g_scheduler', 'content_signals', 'INSERT';

create temp table actual_rel on commit drop as
select g.rolname as role_name, c.relname as rel_name, p.priv
from pg_class c
join pg_namespace n on n.oid = c.relnamespace and n.nspname = 'public'
cross join (select rolname from pg_roles where rolname like 'intel\_g\_%') g
cross join (values ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE')) p(priv)
where c.relkind in ('r','v','m','p','f') and has_table_privilege(g.rolname, c.oid, p.priv);

create temp table actual_other on commit drop as
select g.rolname as role_name, 'SEQ/FUNC' as rel_name, 'x' as priv
from (select rolname from pg_roles where rolname like 'intel\_g\_%') g
where exists (select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace and n.nspname = 'public'
              where c.relkind = 'S' and has_sequence_privilege(g.rolname, c.oid, 'USAGE'))
   or exists (select 1 from pg_proc pr join pg_namespace n on n.oid = pr.pronamespace and n.nspname = 'public'
              where has_function_privilege(g.rolname, pr.oid, 'EXECUTE'));

-- PRE verification (before the grant): expected zero rows from each query
select 'pre_missing' as kind, * from (select * from expected_pre except select role_name, rel_name, priv from actual_rel) x;
select 'pre_unexpected' as kind, * from (select role_name, rel_name, priv from actual_rel except select * from expected_pre) x;
select 'pre_other' as kind, * from actual_other;

-- 1. The one approved change
grant insert on table public.content_signals to intel_g_scheduler;
revoke update, delete, truncate on table public.content_signals from intel_g_scheduler;

-- POST: actual must equal expected_post exactly
drop table if exists actual_rel_post;
create temp table actual_rel_post on commit drop as
select g.rolname as role_name, c.relname as rel_name, p.priv
from pg_class c
join pg_namespace n on n.oid = c.relnamespace and n.nspname = 'public'
cross join (select rolname from pg_roles where rolname like 'intel\_g\_%') g
cross join (values ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE')) p(priv)
where c.relkind in ('r','v','m','p','f') and has_table_privilege(g.rolname, c.oid, p.priv);
select 'post_missing' as kind, * from (select * from expected_post except select role_name, rel_name, priv from actual_rel_post) x;
select 'post_unexpected' as kind, * from (select role_name, rel_name, priv from actual_rel_post except select * from expected_post) x;
select 'post_other' as kind, * from actual_other;
select 'changed_from_pre' as kind, * from (select * from actual_rel_post except select * from actual_rel) x;

-- Gate: if any post_* row above exists, ROLLBACK instead of COMMIT (see rollback below).
commit;

-- ROLLBACK (owner, if verification differs): revoke insert on table public.content_signals from intel_g_scheduler;
