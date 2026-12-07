-- OWNER-RUN PROCEDURE (one time). Not executed by automation.
-- Scope: INSERT on public.content_signals for the scheduler's local database role only.
-- Not granted: SELECT changes, UPDATE, DELETE, TRUNCATE, any other table, any new role.
-- Prerequisites (all must hold before running):
--   P1. Captain approval recorded for this grant (remediation register, section M).
--   P2. Executed by the local database OWNER through the approved owner route (see handover). Not by a service role.
--   P3. Role intel_g_scheduler exists (check: select rolname from pg_roles where rolname = 'intel_g_scheduler';).
--   P4. Commit of the insert-only writer is deployed first (otherwise the writer still requests merge and will fail on UPDATE).
-- Rollback: section R below.

-- 0. Pre-state (record output in the evidence pack)
select rolname from pg_roles where rolname = 'intel_g_scheduler';
select has_table_privilege('intel_g_scheduler', 'public.content_signals', 'INSERT') as ins,
       has_table_privilege('intel_g_scheduler', 'public.content_signals', 'UPDATE') as upd,
       has_table_privilege('intel_g_scheduler', 'public.content_signals', 'DELETE') as del,
       has_table_privilege('intel_g_scheduler', 'public.content_signals', 'SELECT') as sel;
-- expected before: ins=f, upd=f, del=f, sel=t

-- 1. Grant (single statement, one transaction)
begin;
grant insert on public.content_signals to intel_g_scheduler;
revoke update, delete, truncate on public.content_signals from intel_g_scheduler;
commit;

-- 2. Permission verification (expected after: ins=t, upd=f, del=f, sel=t)
select has_table_privilege('intel_g_scheduler', 'public.content_signals', 'INSERT') as ins,
       has_table_privilege('intel_g_scheduler', 'public.content_signals', 'UPDATE') as upd,
       has_table_privilege('intel_g_scheduler', 'public.content_signals', 'DELETE') as del,
       has_table_privilege('intel_g_scheduler', 'public.content_signals', 'SELECT') as sel;
-- Negative check on another table must remain false (expected f):
select has_table_privilege('intel_g_scheduler', 'public.intelligence_briefs', 'INSERT') as other_ins;

-- R. Rollback (owner): revoke insert on public.content_signals from intel_g_scheduler;
