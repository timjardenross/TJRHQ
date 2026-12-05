-- Hosted database: the rollback write role, for replaying local-only records and updates back to hosted (directive 13, 5 Dec 2026).
-- Purpose: `migrate.py rollback --apply` only. Not for reads by services, not for collection, not for routing.
-- Grants: the intelligence tables the rollback writes, and nothing else. No health, personal, authentication, secrets or unrelated tables.
-- Append-only history tables (products, revisions, refreshes) take INSERT only; history triggers stay in force for everyone.
-- Deletion is granted on intelligence_events and content_signals only, for takedowns recorded in the local takedown ledger.
-- Row security applies: the publisher's restrictive policies still hide its rows from this role (fails closed).
-- Stored in the secrets manager folder /intel-rollback. LOGIN is removed again after each rehearsal (NOLOGIN by default).
-- Run with: psql -v ON_ERROR_STOP=1 -v verifier=<SCRAM-SHA-256 verifier>; see set_rollback_secret.sh. The password never reaches the server.
begin;
create role intel_rollback with nologin nosuperuser nocreatedb nocreaterole noreplication nobypassrls noinherit connection limit 2
  password :'verifier';
comment on role intel_rollback is 'Rollback write path: local records back to hosted. Created 2026-12-05. See hosted_rollback_role.sql';
alter role intel_rollback set default_transaction_read_only = off;
alter role intel_rollback set statement_timeout = '300s';
alter role intel_rollback set idle_in_transaction_session_timeout = '60s';
alter role intel_rollback set search_path = public;
alter role intel_rollback set timezone = 'UTC';
grant usage on schema public to intel_rollback;
grant select, insert, update on
  public.intelligence_source_registry, public.intelligence_briefs, public.ori_source_documents, public.intelligence_source_health,
  public.intelligence_event_validation, public.source_reliability_snapshot, public.signal_corroboration, public.signal_escalation_history,
  public.watchlist_items, public.watchlist_tracking, public.alerts, public.alert_sources, public.brief_lessons_learned,
  public.incident_alert_state, public.intelligence_incident_snapshots, public.intelligence_events, public.content_signals
  to intel_rollback;
grant delete on public.intelligence_events, public.content_signals to intel_rollback;
grant select, insert on public.intelligence_products, public.intelligence_products_revisions, public.intelligence_product_refreshes to intel_rollback;
grant select on public.intelligence_events, public.content_signals to intel_rollback;

create policy intel_rollback_all on public.intelligence_source_registry for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.intelligence_briefs for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.ori_source_documents for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.intelligence_source_health for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.intelligence_event_validation for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.source_reliability_snapshot for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.signal_corroboration for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.signal_escalation_history for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.watchlist_items for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.watchlist_tracking for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.alerts for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.alert_sources for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.brief_lessons_learned for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.incident_alert_state for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.intelligence_incident_snapshots for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.intelligence_events for all to intel_rollback using (true) with check (true);
create policy intel_rollback_all on public.content_signals for all to intel_rollback using (true) with check (true);
create policy intel_rollback_insert on public.intelligence_products for insert to intel_rollback with check (true);
create policy intel_rollback_select on public.intelligence_products for select to intel_rollback using (true);
create policy intel_rollback_insert on public.intelligence_products_revisions for insert to intel_rollback with check (true);
create policy intel_rollback_select on public.intelligence_products_revisions for select to intel_rollback using (true);
create policy intel_rollback_insert on public.intelligence_product_refreshes for insert to intel_rollback with check (true);
create policy intel_rollback_select on public.intelligence_product_refreshes for select to intel_rollback using (true);
commit;
