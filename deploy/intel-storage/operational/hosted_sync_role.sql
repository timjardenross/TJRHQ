-- Hosted database: the dedicated read-only role of intelligence shadow synchronisation. Approved 5 December 2026.
-- Purpose: let the shadow copy the approved intelligence tables from the hosted database, and nothing else.
-- Used by: the shadow synchronisation job on the server. Its connection address is the secret INTEL_SYNC_DB_URL in the secrets
-- manager folder /intel-sync, which no other service loads.
-- Not granted: personal, health, authentication or unrelated tables; brief text and health snapshot of the daily briefs (both can
-- carry capacity information); the free-text reason of alert silences; notes captured by the owner; the internal site list.
-- Row security applies (no bypass). Restrictive policies hide the excluded publisher's events and everything derived from them.
-- Revoke: run hosted_sync_role_revoke.sql, then delete the secret.
-- Run once with: psql -v ON_ERROR_STOP=1 -v verifier=<SCRAM-SHA-256 verifier> (a verifier, so the password never reaches the server).
begin;
create role intel_sync_ro with login nosuperuser nocreatedb nocreaterole noreplication nobypassrls noinherit connection limit 3
  password :'verifier';
comment on role intel_sync_ro is 'Read-only: intelligence shadow synchronisation. Approved 2026-12-05. See deploy/intel-storage/operational/hosted_sync_role.sql';
alter role intel_sync_ro set default_transaction_read_only = on;     -- a second guard; the grants are the control
alter role intel_sync_ro set statement_timeout = '120s';
alter role intel_sync_ro set idle_in_transaction_session_timeout = '60s';
alter role intel_sync_ro set search_path = public;
alter role intel_sync_ro set timezone = 'UTC';
grant usage on schema public to intel_sync_ro;

grant select on
  public.intelligence_source_registry,
  public.intelligence_events,
  public.intelligence_briefs,
  public.ori_source_documents,
  public.intelligence_source_health,
  public.intelligence_event_validation,
  public.source_reliability_snapshot,
  public.signal_corroboration,
  public.signal_escalation_history,
  public.content_signals,
  public.watchlist_items,
  public.watchlist_tracking,
  public.alerts,
  public.alert_sources,
  public.brief_lessons_learned,
  public.intelligence_products,
  public.intelligence_products_revisions,
  public.intelligence_product_refreshes,
  public.incident_alert_state,
  public.incident_alert_sends,
  public.intelligence_delivery_attempts,
  public.intelligence_incident_snapshots,
  public.downdetector_baseline_history,
  public.downdetector_learned_thresholds,
  public.emergency_alert_source_integrity,
  public.emergency_alert_summary_state,
  public.emergency_alert_feed_state,
  public.external_fetch_usage
  to intel_sync_ro;
grant select (id, brief_type, generated_at, brief_date, signals_count, created_at, evidence_window_hours, collection_caveat, production_status, production_status_reasons, telegram_status, telegram_at, delivery_disclosure) on public.captains_daily_briefs to intel_sync_ro;
grant select (id, starts_at, ends_at, match_jurisdiction, match_alert_type, match_severity, match_source_key, created_at) on public.alert_silences to intel_sync_ro;

-- Row security stays in force: the role sees only what these policies allow.
create policy intel_sync_select on public.intelligence_source_registry as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_events as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_briefs as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.ori_source_documents as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_source_health as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_event_validation as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.source_reliability_snapshot as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.signal_corroboration as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.signal_escalation_history as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.content_signals as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.watchlist_items as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.watchlist_tracking as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.alerts as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.alert_sources as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.alert_silences as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.captains_daily_briefs as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.brief_lessons_learned as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_products as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_products_revisions as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_product_refreshes as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.incident_alert_state as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.incident_alert_sends as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_delivery_attempts as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.intelligence_incident_snapshots as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.downdetector_baseline_history as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.downdetector_learned_thresholds as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.emergency_alert_source_integrity as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.emergency_alert_summary_state as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.emergency_alert_feed_state as permissive for select to intel_sync_ro using (true);
create policy intel_sync_select on public.external_fetch_usage as permissive for select to intel_sync_ro using (true);

-- Publisher exclusion, restrictive so that no other policy can widen it.
create policy intel_sync_exclude on public.intelligence_events as restrictive for select to intel_sync_ro using (
  coalesce(canonical_url, '') not ilike '%theguardian.com%'
  and not exists (select 1 from public.intelligence_source_registry s
                  where s.source_id = intelligence_events.source_id and s.source_name ilike '%guardian%'));
create policy intel_sync_exclude on public.content_signals as restrictive for select to intel_sync_ro using (
  coalesce(canonical_url, '') not ilike '%theguardian.com%'
  and (event_id is null or exists (select 1 from public.intelligence_events e where e.event_id = content_signals.event_id)));
create policy intel_sync_exclude on public.signal_corroboration as restrictive for select to intel_sync_ro using (
  exists (select 1 from public.intelligence_events e where e.event_id = signal_corroboration.signal_id)
  and (corroborating_signal_id is null or exists (select 1 from public.intelligence_events e where e.event_id = signal_corroboration.corroborating_signal_id)));
create policy intel_sync_exclude on public.signal_escalation_history as restrictive for select to intel_sync_ro using (
  exists (select 1 from public.intelligence_events e where e.event_id = signal_escalation_history.signal_id));
create policy intel_sync_exclude on public.intelligence_event_validation as restrictive for select to intel_sync_ro using (
  event_id is null or exists (select 1 from public.intelligence_events e where e.event_id = intelligence_event_validation.event_id));
create policy intel_sync_exclude on public.watchlist_tracking as restrictive for select to intel_sync_ro using (
  event_id is null or exists (select 1 from public.intelligence_events e where e.event_id = watchlist_tracking.event_id));
commit;
