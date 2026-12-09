-- Local per-group identity roles (6 Dec 2026). LOCAL STORE ONLY: nothing here touches hosted data.
-- Source of truth: identities.template.json (tables and operations). Each intel_g_<group> role gets
-- exactly the listed table grants and nothing else. Run as postgres in database intel:
--   docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f identity_roles.sql
-- Idempotent: roles are created only if missing, attributes are re-applied, and each role's
-- privileges are revoked and re-granted, so re-running converges to the same state.
-- Ends with a read-only verification block placed after every grant: its first SELECT returns zero rows when correct, on the
-- first run and on every re-run.

begin;

do $$
declare g text;
begin
  foreach g in array array['intel_g_xo_bot', 'intel_g_scheduler', 'intel_g_model_router', 'intel_g_context', 'intel_g_ops', 'intel_g_human_systems', 'intel_g_mission', 'intel_g_tts', 'intel_g_monitoring'] loop
    if not exists (select 1 from pg_roles where rolname = g) then
      execute format('create role %I nologin', g);
    end if;
    execute format('alter role %I nologin noinherit nocreatedb nocreaterole nosuperuser nobypassrls noreplication', g);
    execute format('grant %I to authenticator', g);
    execute format('revoke all on all tables in schema public from %I', g);
    execute format('revoke all on all sequences in schema public from %I', g);
    execute format('revoke all on all functions in schema public from %I', g);
    execute format('revoke all on schema public from %I', g);
    execute format('grant usage on schema public to %I', g);
  end loop;
end $$;

-- Table grants, exactly as identities.template.json
-- group xo-bot (port 18440), role intel_g_xo_bot
grant select, insert, update on table public.alerts to intel_g_xo_bot;
grant select, insert, update on table public.downdetector_baseline_history to intel_g_xo_bot;
grant select, insert, update on table public.downdetector_learned_thresholds to intel_g_xo_bot;
grant select, insert, update on table public.intelligence_briefs to intel_g_xo_bot;
grant select, insert, update on table public.intelligence_events to intel_g_xo_bot;
grant select, insert, update on table public.intelligence_source_health to intel_g_xo_bot;
grant select, insert, update on table public.intelligence_source_registry to intel_g_xo_bot;
grant select, insert, update on table public.ori_source_documents to intel_g_xo_bot;

-- group scheduler (port 18441), role intel_g_scheduler
grant select, insert, update on table public.alert_silences to intel_g_scheduler;
grant select, insert, update on table public.alert_sources to intel_g_scheduler;
grant select, insert, update on table public.alerts to intel_g_scheduler;
grant select, insert, update on table public.brief_lessons_learned to intel_g_scheduler;
grant select, insert, update on table public.captains_daily_briefs to intel_g_scheduler;
grant select on table public.content_signals to intel_g_scheduler;
grant select, insert, update on table public.downdetector_baseline_history to intel_g_scheduler;
grant select, insert, update on table public.downdetector_learned_thresholds to intel_g_scheduler;
grant select, insert, update on table public.emergency_alert_feed_state to intel_g_scheduler;
grant select, insert, update on table public.emergency_alert_source_integrity to intel_g_scheduler;
grant select, insert, update on table public.emergency_alert_summary_state to intel_g_scheduler;
grant select, insert, update on table public.external_fetch_usage to intel_g_scheduler;
grant select on table public.incident_alert_sends to intel_g_scheduler;
grant select on table public.incident_alert_state to intel_g_scheduler;
grant select, insert, update on table public.intelligence_briefs to intel_g_scheduler;
grant select, insert, update on table public.intelligence_delivery_attempts to intel_g_scheduler;
grant select, insert, update on table public.intelligence_events to intel_g_scheduler;
grant select, insert, update on table public.intelligence_product_refreshes to intel_g_scheduler;
grant select, insert, update on table public.intelligence_products to intel_g_scheduler;
grant select on table public.intelligence_products_current to intel_g_scheduler;
grant select, insert, update on table public.intelligence_source_health to intel_g_scheduler;
grant select on table public.intelligence_source_health_latest to intel_g_scheduler;
grant select, insert, update on table public.intelligence_source_registry to intel_g_scheduler;
grant select, insert, update on table public.ori_source_documents to intel_g_scheduler;
grant select, insert, update on table public.signal_corroboration to intel_g_scheduler;
grant select, insert, update on table public.signal_escalation_history to intel_g_scheduler;
grant select, insert, update on table public.source_reliability_snapshot to intel_g_scheduler;
grant select, insert, update on table public.watchlist_items to intel_g_scheduler;
grant select, insert, update on table public.watchlist_tracking to intel_g_scheduler;

-- group model-router (port 18442), role intel_g_model_router
grant select, insert, update on table public.alerts to intel_g_model_router;
grant select, insert, update on table public.captains_daily_briefs to intel_g_model_router;
grant select, insert, update on table public.downdetector_baseline_history to intel_g_model_router;
grant select, insert, update on table public.downdetector_learned_thresholds to intel_g_model_router;
grant select, insert, update on table public.intelligence_briefs to intel_g_model_router;
grant select, insert, update on table public.intelligence_delivery_attempts to intel_g_model_router;
grant select, insert, update on table public.intelligence_events to intel_g_model_router;
grant select, insert, update on table public.intelligence_product_refreshes to intel_g_model_router;
grant select, insert, update on table public.intelligence_products to intel_g_model_router;
grant select on table public.intelligence_products_current to intel_g_model_router;
grant select, insert, update on table public.intelligence_source_health to intel_g_model_router;
grant select on table public.intelligence_source_health_latest to intel_g_model_router;
grant select, insert, update on table public.intelligence_source_registry to intel_g_model_router;
grant select, insert, update on table public.ori_source_documents to intel_g_model_router;

-- group context (port 18443), role intel_g_context
grant select, insert, update on table public.alerts to intel_g_context;
grant select, insert, update on table public.downdetector_baseline_history to intel_g_context;
grant select, insert, update on table public.downdetector_learned_thresholds to intel_g_context;
grant select, insert, update on table public.intelligence_briefs to intel_g_context;
grant select, insert, update on table public.intelligence_events to intel_g_context;
grant select, insert, update on table public.intelligence_source_health to intel_g_context;
grant select, insert, update on table public.intelligence_source_registry to intel_g_context;
grant select, insert, update on table public.ori_source_documents to intel_g_context;

-- group ops (port 18444), role intel_g_ops
grant select, insert, update on table public.alerts to intel_g_ops;
grant select, insert, update on table public.intelligence_briefs to intel_g_ops;

-- group human-systems (port 18445), role intel_g_human_systems
-- 8 Dec: intelligence_events removed with its only consumer, human-systems-scheduler (B1a, retired). The group now serves
-- tg-capacitybot; its grant is in the 8 Dec monitoring-set amendment below.

-- group mission (port 18446), role intel_g_mission
grant select, insert, update on table public.alerts to intel_g_mission;

-- group tts (port 18447), role intel_g_tts
grant select, insert, update on table public.alerts to intel_g_tts;

-- Amendment 6 Dec (open items A1-A3 decided on call-site evidence; see 6dec-identity-spec.md section 7)
grant select, insert on table public.incident_alert_sends to intel_g_scheduler;
grant select, insert, update on table public.incident_alert_state to intel_g_scheduler;
grant select on table public.intelligence_products_current to intel_g_scheduler;
grant select on table public.intelligence_products_revisions to intel_g_scheduler, intel_g_model_router;
grant execute on function public.external_fetch_try_increment(text, date, date, integer) to intel_g_scheduler;
grant execute on function public.get_db_size_bytes() to intel_g_model_router;

-- Amendment 8 Dec (DB decision 3), monitoring set: domain_registry, domain_heartbeats, verification_state and the views
-- domain_heartbeats_latest / domain_heartbeat_latest are local (add_domain_registry.sql, add_domain_heartbeats.sql,
-- add_verification_state.sql create them; apply those first). Least privilege per call site; nothing may update or delete.
-- Both views are security_invoker, so a reader of a view also holds select on the tables beneath it.
--   scheduler     intelligence-scheduler: records heartbeats; morning_cycle reads domain_heartbeats; captains_brief reads
--                 domain_heartbeats_latest; infra_narrative reads verification_state, domain_registry, domain_heartbeat_latest
--   xo-bot        tg-xo, command-bus: record heartbeats; tg-xo also reads domain_heartbeats (morning_cycle.get_status)
--   context       context-service: records heartbeats (event_bus, insight_outcomes); never reads them
--   monitoring    verification-engine: reads domain_heartbeat_latest, records heartbeats, inserts verification_state;
--                 deadmans-switch: reads domain_registry and verification_state
--   mission       delivery-reconciler: records its engineering_handoff heartbeat
--   human-systems tg-capacitybot: records its capacity_checkins heartbeat
-- Kept here so a re-run of this file keeps every grant.
grant select, insert on table public.domain_heartbeats to intel_g_scheduler, intel_g_xo_bot, intel_g_monitoring;
grant insert on table public.domain_heartbeats to intel_g_context, intel_g_mission, intel_g_human_systems;
grant select on table public.domain_heartbeats_latest to intel_g_scheduler;
grant select on table public.domain_heartbeat_latest to intel_g_scheduler, intel_g_monitoring;
grant select on table public.domain_registry to intel_g_scheduler, intel_g_monitoring;
grant select on table public.verification_state to intel_g_scheduler;
grant select, insert on table public.verification_state to intel_g_monitoring;

-- Amendment 8 Dec (DB decision 3), core_events: local (add_core_events.sql creates it; apply that first). Every retained reader and
-- writer moves with it, each through its own identity. Kept here so a re-run of this file keeps the grants. No delete for any group.
-- prune_core_events() is owner-only (revoked from public, intel_app and intel_read in add_core_events.sql) and is granted to no identity.
--   scheduler: publish_event (insert; return=representation needs select), poll_events (select), mark_event_status and
--              record_dispatch_message_id (update; the event_id filter needs select)
--   xo-bot:    tg-xo mark_event_status on ack/dismiss (update + select for the filter and the returned row);
--              command-bus publish_event on a service-state transition (insert + select for the returned event_id)
--   context:   poll_events for /brief/full, /brief/domains and /brief/evolved (select only)
grant select, insert, update on table public.core_events to intel_g_scheduler;
grant select, insert, update on table public.core_events to intel_g_xo_bot;
grant select on table public.core_events to intel_g_context;

-- Verification (read-only), after every grant above, including all three amendments. The expected model is the complete final
-- privilege set of every intel_g_* role: table and view privileges, and function EXECUTE rights. The result set has one row per
-- discrepancy (kind = 'missing' or 'extra') and must be EMPTY, on the first run and on every re-run.
with expected_tables(role_name, table_name, privilege) as (values
  ('intel_g_xo_bot', 'alerts', 'SELECT'),
  ('intel_g_xo_bot', 'alerts', 'INSERT'),
  ('intel_g_xo_bot', 'alerts', 'UPDATE'),
  ('intel_g_xo_bot', 'core_events', 'SELECT'),
  ('intel_g_xo_bot', 'core_events', 'INSERT'),
  ('intel_g_xo_bot', 'core_events', 'UPDATE'),
  ('intel_g_xo_bot', 'domain_heartbeats', 'SELECT'),
  ('intel_g_xo_bot', 'domain_heartbeats', 'INSERT'),
  ('intel_g_xo_bot', 'downdetector_baseline_history', 'SELECT'),
  ('intel_g_xo_bot', 'downdetector_baseline_history', 'INSERT'),
  ('intel_g_xo_bot', 'downdetector_baseline_history', 'UPDATE'),
  ('intel_g_xo_bot', 'downdetector_learned_thresholds', 'SELECT'),
  ('intel_g_xo_bot', 'downdetector_learned_thresholds', 'INSERT'),
  ('intel_g_xo_bot', 'downdetector_learned_thresholds', 'UPDATE'),
  ('intel_g_xo_bot', 'intelligence_briefs', 'SELECT'),
  ('intel_g_xo_bot', 'intelligence_briefs', 'INSERT'),
  ('intel_g_xo_bot', 'intelligence_briefs', 'UPDATE'),
  ('intel_g_xo_bot', 'intelligence_events', 'SELECT'),
  ('intel_g_xo_bot', 'intelligence_events', 'INSERT'),
  ('intel_g_xo_bot', 'intelligence_events', 'UPDATE'),
  ('intel_g_xo_bot', 'intelligence_source_health', 'SELECT'),
  ('intel_g_xo_bot', 'intelligence_source_health', 'INSERT'),
  ('intel_g_xo_bot', 'intelligence_source_health', 'UPDATE'),
  ('intel_g_xo_bot', 'intelligence_source_registry', 'SELECT'),
  ('intel_g_xo_bot', 'intelligence_source_registry', 'INSERT'),
  ('intel_g_xo_bot', 'intelligence_source_registry', 'UPDATE'),
  ('intel_g_xo_bot', 'ori_source_documents', 'SELECT'),
  ('intel_g_xo_bot', 'ori_source_documents', 'INSERT'),
  ('intel_g_xo_bot', 'ori_source_documents', 'UPDATE'),
  ('intel_g_scheduler', 'alert_silences', 'SELECT'),
  ('intel_g_scheduler', 'alert_silences', 'INSERT'),
  ('intel_g_scheduler', 'alert_silences', 'UPDATE'),
  ('intel_g_scheduler', 'alert_sources', 'SELECT'),
  ('intel_g_scheduler', 'alert_sources', 'INSERT'),
  ('intel_g_scheduler', 'alert_sources', 'UPDATE'),
  ('intel_g_scheduler', 'alerts', 'SELECT'),
  ('intel_g_scheduler', 'alerts', 'INSERT'),
  ('intel_g_scheduler', 'alerts', 'UPDATE'),
  ('intel_g_scheduler', 'brief_lessons_learned', 'SELECT'),
  ('intel_g_scheduler', 'brief_lessons_learned', 'INSERT'),
  ('intel_g_scheduler', 'brief_lessons_learned', 'UPDATE'),
  ('intel_g_scheduler', 'captains_daily_briefs', 'SELECT'),
  ('intel_g_scheduler', 'captains_daily_briefs', 'INSERT'),
  ('intel_g_scheduler', 'captains_daily_briefs', 'UPDATE'),
  ('intel_g_scheduler', 'content_signals', 'SELECT'),
  ('intel_g_scheduler', 'core_events', 'SELECT'),
  ('intel_g_scheduler', 'core_events', 'INSERT'),
  ('intel_g_scheduler', 'core_events', 'UPDATE'),
  ('intel_g_scheduler', 'domain_heartbeat_latest', 'SELECT'),
  ('intel_g_scheduler', 'domain_heartbeats', 'SELECT'),
  ('intel_g_scheduler', 'domain_heartbeats', 'INSERT'),
  ('intel_g_scheduler', 'domain_heartbeats_latest', 'SELECT'),
  ('intel_g_scheduler', 'domain_registry', 'SELECT'),
  ('intel_g_scheduler', 'downdetector_baseline_history', 'SELECT'),
  ('intel_g_scheduler', 'downdetector_baseline_history', 'INSERT'),
  ('intel_g_scheduler', 'downdetector_baseline_history', 'UPDATE'),
  ('intel_g_scheduler', 'downdetector_learned_thresholds', 'SELECT'),
  ('intel_g_scheduler', 'downdetector_learned_thresholds', 'INSERT'),
  ('intel_g_scheduler', 'downdetector_learned_thresholds', 'UPDATE'),
  ('intel_g_scheduler', 'emergency_alert_feed_state', 'SELECT'),
  ('intel_g_scheduler', 'emergency_alert_feed_state', 'INSERT'),
  ('intel_g_scheduler', 'emergency_alert_feed_state', 'UPDATE'),
  ('intel_g_scheduler', 'emergency_alert_source_integrity', 'SELECT'),
  ('intel_g_scheduler', 'emergency_alert_source_integrity', 'INSERT'),
  ('intel_g_scheduler', 'emergency_alert_source_integrity', 'UPDATE'),
  ('intel_g_scheduler', 'emergency_alert_summary_state', 'SELECT'),
  ('intel_g_scheduler', 'emergency_alert_summary_state', 'INSERT'),
  ('intel_g_scheduler', 'emergency_alert_summary_state', 'UPDATE'),
  ('intel_g_scheduler', 'external_fetch_usage', 'SELECT'),
  ('intel_g_scheduler', 'external_fetch_usage', 'INSERT'),
  ('intel_g_scheduler', 'external_fetch_usage', 'UPDATE'),
  ('intel_g_scheduler', 'incident_alert_sends', 'SELECT'),
  ('intel_g_scheduler', 'incident_alert_sends', 'INSERT'),
  ('intel_g_scheduler', 'incident_alert_state', 'SELECT'),
  ('intel_g_scheduler', 'incident_alert_state', 'INSERT'),
  ('intel_g_scheduler', 'incident_alert_state', 'UPDATE'),
  ('intel_g_scheduler', 'intelligence_briefs', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_briefs', 'INSERT'),
  ('intel_g_scheduler', 'intelligence_briefs', 'UPDATE'),
  ('intel_g_scheduler', 'intelligence_delivery_attempts', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_delivery_attempts', 'INSERT'),
  ('intel_g_scheduler', 'intelligence_delivery_attempts', 'UPDATE'),
  ('intel_g_scheduler', 'intelligence_events', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_events', 'INSERT'),
  ('intel_g_scheduler', 'intelligence_events', 'UPDATE'),
  ('intel_g_scheduler', 'intelligence_product_refreshes', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_product_refreshes', 'INSERT'),
  ('intel_g_scheduler', 'intelligence_product_refreshes', 'UPDATE'),
  ('intel_g_scheduler', 'intelligence_products', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_products', 'INSERT'),
  ('intel_g_scheduler', 'intelligence_products', 'UPDATE'),
  ('intel_g_scheduler', 'intelligence_products_current', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_products_revisions', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_source_health', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_source_health', 'INSERT'),
  ('intel_g_scheduler', 'intelligence_source_health', 'UPDATE'),
  ('intel_g_scheduler', 'intelligence_source_health_latest', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_source_registry', 'SELECT'),
  ('intel_g_scheduler', 'intelligence_source_registry', 'INSERT'),
  ('intel_g_scheduler', 'intelligence_source_registry', 'UPDATE'),
  ('intel_g_scheduler', 'ori_source_documents', 'SELECT'),
  ('intel_g_scheduler', 'ori_source_documents', 'INSERT'),
  ('intel_g_scheduler', 'ori_source_documents', 'UPDATE'),
  ('intel_g_scheduler', 'signal_corroboration', 'SELECT'),
  ('intel_g_scheduler', 'signal_corroboration', 'INSERT'),
  ('intel_g_scheduler', 'signal_corroboration', 'UPDATE'),
  ('intel_g_scheduler', 'signal_escalation_history', 'SELECT'),
  ('intel_g_scheduler', 'signal_escalation_history', 'INSERT'),
  ('intel_g_scheduler', 'signal_escalation_history', 'UPDATE'),
  ('intel_g_scheduler', 'source_reliability_snapshot', 'SELECT'),
  ('intel_g_scheduler', 'source_reliability_snapshot', 'INSERT'),
  ('intel_g_scheduler', 'source_reliability_snapshot', 'UPDATE'),
  ('intel_g_scheduler', 'verification_state', 'SELECT'),
  ('intel_g_scheduler', 'watchlist_items', 'SELECT'),
  ('intel_g_scheduler', 'watchlist_items', 'INSERT'),
  ('intel_g_scheduler', 'watchlist_items', 'UPDATE'),
  ('intel_g_scheduler', 'watchlist_tracking', 'SELECT'),
  ('intel_g_scheduler', 'watchlist_tracking', 'INSERT'),
  ('intel_g_scheduler', 'watchlist_tracking', 'UPDATE'),
  ('intel_g_model_router', 'alerts', 'SELECT'),
  ('intel_g_model_router', 'alerts', 'INSERT'),
  ('intel_g_model_router', 'alerts', 'UPDATE'),
  ('intel_g_model_router', 'captains_daily_briefs', 'SELECT'),
  ('intel_g_model_router', 'captains_daily_briefs', 'INSERT'),
  ('intel_g_model_router', 'captains_daily_briefs', 'UPDATE'),
  ('intel_g_model_router', 'downdetector_baseline_history', 'SELECT'),
  ('intel_g_model_router', 'downdetector_baseline_history', 'INSERT'),
  ('intel_g_model_router', 'downdetector_baseline_history', 'UPDATE'),
  ('intel_g_model_router', 'downdetector_learned_thresholds', 'SELECT'),
  ('intel_g_model_router', 'downdetector_learned_thresholds', 'INSERT'),
  ('intel_g_model_router', 'downdetector_learned_thresholds', 'UPDATE'),
  ('intel_g_model_router', 'intelligence_briefs', 'SELECT'),
  ('intel_g_model_router', 'intelligence_briefs', 'INSERT'),
  ('intel_g_model_router', 'intelligence_briefs', 'UPDATE'),
  ('intel_g_model_router', 'intelligence_delivery_attempts', 'SELECT'),
  ('intel_g_model_router', 'intelligence_delivery_attempts', 'INSERT'),
  ('intel_g_model_router', 'intelligence_delivery_attempts', 'UPDATE'),
  ('intel_g_model_router', 'intelligence_events', 'SELECT'),
  ('intel_g_model_router', 'intelligence_events', 'INSERT'),
  ('intel_g_model_router', 'intelligence_events', 'UPDATE'),
  ('intel_g_model_router', 'intelligence_product_refreshes', 'SELECT'),
  ('intel_g_model_router', 'intelligence_product_refreshes', 'INSERT'),
  ('intel_g_model_router', 'intelligence_product_refreshes', 'UPDATE'),
  ('intel_g_model_router', 'intelligence_products', 'SELECT'),
  ('intel_g_model_router', 'intelligence_products', 'INSERT'),
  ('intel_g_model_router', 'intelligence_products', 'UPDATE'),
  ('intel_g_model_router', 'intelligence_products_current', 'SELECT'),
  ('intel_g_model_router', 'intelligence_products_revisions', 'SELECT'),
  ('intel_g_model_router', 'intelligence_source_health', 'SELECT'),
  ('intel_g_model_router', 'intelligence_source_health', 'INSERT'),
  ('intel_g_model_router', 'intelligence_source_health', 'UPDATE'),
  ('intel_g_model_router', 'intelligence_source_health_latest', 'SELECT'),
  ('intel_g_model_router', 'intelligence_source_registry', 'SELECT'),
  ('intel_g_model_router', 'intelligence_source_registry', 'INSERT'),
  ('intel_g_model_router', 'intelligence_source_registry', 'UPDATE'),
  ('intel_g_model_router', 'ori_source_documents', 'SELECT'),
  ('intel_g_model_router', 'ori_source_documents', 'INSERT'),
  ('intel_g_model_router', 'ori_source_documents', 'UPDATE'),
  ('intel_g_context', 'alerts', 'SELECT'),
  ('intel_g_context', 'alerts', 'INSERT'),
  ('intel_g_context', 'alerts', 'UPDATE'),
  ('intel_g_context', 'core_events', 'SELECT'),
  ('intel_g_context', 'domain_heartbeats', 'INSERT'),
  ('intel_g_context', 'downdetector_baseline_history', 'SELECT'),
  ('intel_g_context', 'downdetector_baseline_history', 'INSERT'),
  ('intel_g_context', 'downdetector_baseline_history', 'UPDATE'),
  ('intel_g_context', 'downdetector_learned_thresholds', 'SELECT'),
  ('intel_g_context', 'downdetector_learned_thresholds', 'INSERT'),
  ('intel_g_context', 'downdetector_learned_thresholds', 'UPDATE'),
  ('intel_g_context', 'intelligence_briefs', 'SELECT'),
  ('intel_g_context', 'intelligence_briefs', 'INSERT'),
  ('intel_g_context', 'intelligence_briefs', 'UPDATE'),
  ('intel_g_context', 'intelligence_events', 'SELECT'),
  ('intel_g_context', 'intelligence_events', 'INSERT'),
  ('intel_g_context', 'intelligence_events', 'UPDATE'),
  ('intel_g_context', 'intelligence_source_health', 'SELECT'),
  ('intel_g_context', 'intelligence_source_health', 'INSERT'),
  ('intel_g_context', 'intelligence_source_health', 'UPDATE'),
  ('intel_g_context', 'intelligence_source_registry', 'SELECT'),
  ('intel_g_context', 'intelligence_source_registry', 'INSERT'),
  ('intel_g_context', 'intelligence_source_registry', 'UPDATE'),
  ('intel_g_context', 'ori_source_documents', 'SELECT'),
  ('intel_g_context', 'ori_source_documents', 'INSERT'),
  ('intel_g_context', 'ori_source_documents', 'UPDATE'),
  ('intel_g_ops', 'alerts', 'SELECT'),
  ('intel_g_ops', 'alerts', 'INSERT'),
  ('intel_g_ops', 'alerts', 'UPDATE'),
  ('intel_g_ops', 'intelligence_briefs', 'SELECT'),
  ('intel_g_ops', 'intelligence_briefs', 'INSERT'),
  ('intel_g_ops', 'intelligence_briefs', 'UPDATE'),
  ('intel_g_human_systems', 'domain_heartbeats', 'INSERT'),
  ('intel_g_mission', 'alerts', 'SELECT'),
  ('intel_g_mission', 'alerts', 'INSERT'),
  ('intel_g_mission', 'alerts', 'UPDATE'),
  ('intel_g_mission', 'domain_heartbeats', 'INSERT'),
  ('intel_g_tts', 'alerts', 'SELECT'),
  ('intel_g_tts', 'alerts', 'INSERT'),
  ('intel_g_tts', 'alerts', 'UPDATE'),
  ('intel_g_monitoring', 'domain_heartbeat_latest', 'SELECT'),
  ('intel_g_monitoring', 'domain_heartbeats', 'SELECT'),
  ('intel_g_monitoring', 'domain_heartbeats', 'INSERT'),
  ('intel_g_monitoring', 'domain_registry', 'SELECT'),
  ('intel_g_monitoring', 'verification_state', 'SELECT'),
  ('intel_g_monitoring', 'verification_state', 'INSERT')
),
expected_functions(role_name, function_signature) as (values
  ('intel_g_scheduler', 'public.external_fetch_try_increment(text, date, date, integer)'),
  ('intel_g_model_router', 'public.get_db_size_bytes()')
),
actual_tables as (
  select g.rolname as role_name, c.relname::text as table_name, a.privilege_type as privilege
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
  cross join lateral aclexplode(c.relacl) a
  join pg_roles g on g.oid = a.grantee
  where n.nspname = 'public' and g.rolname like 'intel\_g\_%'
),
actual_functions as (
  select g.rolname as role_name,
         format('%s.%s(%s)', n.nspname, p.proname, oidvectortypes(p.proargtypes)) as function_signature
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
  cross join lateral aclexplode(p.proacl) a
  join pg_roles g on g.oid = a.grantee
  where n.nspname = 'public' and a.privilege_type = 'EXECUTE' and g.rolname like 'intel\_g\_%'
)
select 'missing' as kind, 'table' as object_kind, e.role_name, e.table_name as object_name, e.privilege
  from expected_tables e
  where not exists (select 1 from actual_tables a where a.role_name = e.role_name and a.table_name = e.table_name and a.privilege = e.privilege)
union all
select 'extra', 'table', a.role_name, a.table_name, a.privilege
  from actual_tables a
  where not exists (select 1 from expected_tables e where e.role_name = a.role_name and e.table_name = a.table_name and e.privilege = a.privilege)
union all
select 'missing', 'function', e.role_name, e.function_signature, 'EXECUTE'
  from expected_functions e
  where not exists (select 1 from actual_functions a where a.role_name = e.role_name and a.function_signature = e.function_signature)
union all
select 'extra', 'function', a.role_name, a.function_signature, 'EXECUTE'
  from actual_functions a
  where not exists (select 1 from expected_functions e where e.role_name = a.role_name and e.function_signature = a.function_signature)
order by 1, 2, 3, 4, 5;

select rolname, rolcanlogin, rolinherit, rolcreatedb, rolcreaterole, rolsuper, rolbypassrls, rolreplication,
       pg_has_role('authenticator', rolname, 'member') as member_of_authenticator
from pg_roles where rolname like 'intel\_g\_%' order by rolname;

commit;
