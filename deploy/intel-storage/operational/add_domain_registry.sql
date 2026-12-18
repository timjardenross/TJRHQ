-- domain_registry moves to the local store (DB decision 3, 8 Dec 2026). LOCAL STORE ONLY: nothing here reads or writes hosted data.
-- Not applied by this change. Apply FIRST of the monitoring set (domain_heartbeats references it), through the owner route,
-- as postgres in database intel:
--   docker exec -i -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 -f add_domain_registry.sql
-- then add_domain_heartbeats.sql, add_verification_state.sql, and re-run identity_roles.sql (its amendment block carries the grants).
--
-- Definition: hosted core/infrastructure/supabase/migrations 0071 (table, category check), 0112 (active + index),
-- 0173 (critical).
-- Rows: built ONLY from the repo migrations, never from a hosted read. domain_registry_replay.py replays every insert into and
-- update of domain_registry in 0071, 0072, 0083, 0112, 0113, 0114, 0116, 0117, 0167, 0170-0174, 0176, 0177, 0180, 0181, 0182,
-- 0188, 0192, 0193, 0227, 0253 (in that order) and prints the final state below; `domain_registry_replay.py --check` and the test
-- suite fail if this block and the replay ever differ.
-- Known limits of a migration-only build (see the PR): a row added directly in the hosted database outside migrations is not
-- here (for example a 'mood_chart' domain, which tg-xo heartbeats but no migration registers); created_at is the load time, not
-- the hosted creation time. Hosted row level security and policies are not reproduced (README "What deliberately differs").
-- Idempotent: on conflict do nothing, so a re-run never overwrites a locally edited row.

begin;

create table if not exists public.domain_registry (
    domain_key                text        primary key,
    display_name              text        not null,
    category                  text        not null check (category in ('data', 'job', 'infra')),
    expected_cadence_minutes  int         not null,
    grace_period_minutes      int         not null,
    notes                     text,
    created_at                timestamptz not null default now(),
    active                    boolean     not null default true,
    critical                  boolean     not null default false
);

comment on table public.domain_registry is
  'Static config: one row per domain (data source, internal job, or infra/process signal). expected_cadence_minutes + '
  'grace_period_minutes define when a domain counts as missed. Local copy built from the repo migrations only (DB decision 3, '
  '8 Dec 2026; deploy/intel-storage/operational/domain_registry_replay.py).';

create index if not exists idx_domain_registry_active on public.domain_registry (active);

-- BEGIN replayed rows (domain_registry_replay.py)
insert into public.domain_registry (domain_key, display_name, category, expected_cadence_minutes, grace_period_minutes, notes, active, critical) values
  ('adhd_task_nudge', 'ADHD Task Nudge (legacy slot)', 'job', 60, 30, 'intelligence/scheduler.py IntervalTrigger, ADHD_NUDGE_INTERVAL_MINUTES (default 60). Backfilled 2026-08-23 — job has run and written heartbeats since Issue 26 but was never registered, so it was invisible to Agent & Job Status.', true, false),
  ('advisory_sessions', 'Advisory Council Sessions', 'data', 10080, 10080, 'On-demand, non-persistent process - low-alert domain', true, false),
  ('appointment_prep', 'Appointment Preparation Check', 'job', 1440, 240, 'platform-runtime/proactive_scheduler.py, daily 08:45 -- RETIRED 2026-08-10: no live write path anywhere in the repo, re-verified fresh at retirement time (repo-wide grep, not just carried forward from the prior investigation). Sole trigger was platform-runtime/proactive_scheduler.py / human_systems_scheduler.py, both only reachable via starfleet-slack-bot.service (disabled/inactive since MSN-0337, 2026-07-07). Removed from monitored/degraded-domain reporting per Chief Engineer review, Captain-confirmed. Re-activate if a real live writer is built.', false, false),
  ('attention_engine_drill', 'Attention Engine Weekly Drill', 'job', 10080, 2880, 'intelligence/scheduler.py, Mon 08:00 -- found unregistered 2026-08-25', true, false),
  ('brief_qa_agent_nightly', 'Brief QA Pre-screen', 'job', 1440, 240, 'intelligence/scheduler.py, daily 02:00 — found unregistered 2026-08-25, same FK-409 class', true, false),
  ('capacity_checkins', 'Capacity Check-ins', 'data', 480, 240, 'Sole health-capture path since the 2026-08-22 MY CAPACITY TODAY migration (replaces recovery_pulses, see this migration''s retirement above). Written via Telegram capacitybot + LCARS portal + Command Centre.', true, false),
  ('captains_daily_briefs', 'Captain''s Daily Briefs', 'job', 780, 180, 'intelligence/scheduler.py, 07:00/12:30/18:00 daily', true, true),
  ('captains_log', 'Captain''s Log', 'data', 1440, 720, 'Captain-authored daily reflection -- RETIRED 2026-08-29: no longer part of the workbenches, Captain confirmed not intended to be revived.', false, false),
  ('captured_items', 'Captured Items (Captain''s Inbox)', 'data', 1440, 10080, 'Event-driven on capture (voice message or /note via XO Telegram bot); async classification. Genuinely bursty — the Captain may go several days without capturing anything, which is normal idle behaviour, not a fault. Generous grace reflects that (loosened from 60/60 min 2026-08-25 — that cadence was never realistic for a usage-driven domain).', true, false),
  ('command_centre_backend', 'Command Centre Backend (port 5000)', 'infra', 5, 35, 'HTTP health check, same probe as core/coordination/command_bus.py _backend_healthy()', true, true),
  ('content_intelligence', 'Content Intelligence', 'job', 1440, 240, 'Part of the daily intelligence/ingestion/collection_engine.py run', true, false),
  ('content_pipeline', 'Content Signal-to-Draft Pipeline', 'job', 1440, 240, 'intelligence/proactive_cadences.py, daily 06:15 — found unregistered 2026-08-25, same FK-409 class', true, false),
  ('content_scoring', 'Content Intelligence Scoring', 'job', 1440, 240, 'intelligence/scheduler.py, daily 06:15 (CONTENT_INTEL_PUSH_ENABLED)', true, false),
  ('core_events', 'Core Event Bus', 'infra', 30, 30, 'Continuous, via core/platform/event_bus.py', true, true),
  ('decision_outcome_reminder', 'Decision Outcome Reminder', 'job', 10080, 2880, 'platform-runtime/proactive_scheduler.py, weekly -- RETIRED 2026-08-10: no live trigger anywhere in the repo. Its only schedule was platform-runtime/proactive_scheduler.py (Wed 09:15), reachable only via starfleet-slack-bot.service (disabled/inactive since MSN-0337, 2026-07-07) — same root cause as the 6 domains retired in migration 0114, missed in that pass because a heartbeat call had just been added the same night. Data source (knowledge/decisions/*.md captain_outcome_review markers) has no live consumer elsewhere. Removed from monitored/degraded-domain reporting per Chief Engineer review. Re-activate if a real live writer is built. -- REACTIVATED 2026-08-25: live writer confirmed (intelligence/proactive_cadences.py, owned by intelligence-scheduler.service, migrated from the dead Slack-bot scheduler 2026-08-23). Ad-hoc triggered tonight to verify the write path end-to-end.', true, false),
  ('decision_review', 'Pending Decision Review', 'job', 10080, 2880, 'platform-runtime/proactive_scheduler.py, Friday 16:00 -- RETIRED 2026-08-10: no live write path anywhere in the repo, re-verified fresh at retirement time (repo-wide grep, not just carried forward from the prior investigation). Sole trigger was platform-runtime/proactive_scheduler.py / human_systems_scheduler.py, both only reachable via starfleet-slack-bot.service (disabled/inactive since MSN-0337, 2026-07-07). Removed from monitored/degraded-domain reporting per Chief Engineer review, Captain-confirmed. Re-activate if a real live writer is built. -- REACTIVATED 2026-08-25: live writer confirmed (intelligence/proactive_cadences.py, owned by intelligence-scheduler.service, migrated from the dead Slack-bot scheduler 2026-08-23). Ad-hoc triggered tonight to verify the write path end-to-end.', true, false),
  ('decisions', 'Decisions Ledger', 'data', 10080, 2880, 'Event-driven; Friday 16:00 weekly review -- RETIRED 2026-08-10: all 3 heartbeat-wired writers (build_learning_loop.py, research_learning_loop.py, comms_learning_loop.py) trace to dead sources with no live replacement -- two to retired Slack-era events with no live equivalent, one to a function (lib/comms/pipeline.py::advance()) with zero live callers whose real functional replacement (lcars-portal/src/app/api/comms/[id]/advance/route.ts) does not write decision_records/commander_decisions/decision_outcomes/quality_scores at all. All 31 historical rows already trace to these dead sources. Removed from monitored/degraded-domain reporting per Chief Engineer review, Captain-confirmed. Heartbeat call sites left in place (harmless, same convention as migration 0114). Re-activate if a real live writer is built.', false, false),
  ('downdetector_priority_tiered_collection', 'Downdetector Priority Polling', 'job', 120, 60, 'intelligence/scheduler.py, interval _PRIORITY_TIERED_INTERVAL_MINUTES (120min) — found unregistered 2026-08-25, 409 confirmed live in journalctl at the 2026-08-25 18:38 restart', true, false),
  ('downdetector_threshold_recompute', 'Downdetector Threshold Recompute', 'job', 1440, 240, 'intelligence/scheduler.py, daily 05:00 — found unregistered 2026-08-25, same FK-409 class', true, false),
  ('emergency_alert_act', 'Emergency Alert Hub — ACT ESA', 'job', 5, 35, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_bom_act', 'Emergency Alert Hub — BOM ACT', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_bom_nsw', 'Emergency Alert Hub — BOM NSW/ACT', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_bom_nt', 'Emergency Alert Hub — BOM NT', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_bom_qld', 'Emergency Alert Hub — BOM QLD', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_bom_sa', 'Emergency Alert Hub — BOM SA', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_bom_tas', 'Emergency Alert Hub — BOM TAS', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_bom_vic', 'Emergency Alert Hub — BOM VIC', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_bom_wa', 'Emergency Alert Hub — BOM WA', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_hourly_summary', 'Emergency Alert Hub — Hourly Summary Email', 'job', 60, 30, 'intelligence/emergency_alert_summary.py — checks hourly, only calls LLM/sends email when the active-alert set changed since last send', true, true),
  ('emergency_alert_nsw_rfs', 'Emergency Alert Hub — NSW RFS', 'job', 15, 30, 'intelligence/emergency_alerts.py, per-source cadence from alert_sources.fetch_interval_minutes', true, true),
  ('emergency_alert_nt', 'Emergency Alert Hub — NT SecureNT', 'job', 30, 60, 'intelligence/emergency_alerts.py, scrape-tier (no public feed, see alert_sources.notes)', true, true),
  ('emergency_alert_qld', 'Emergency Alert Hub — QLD Fire', 'job', 30, 60, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_sa', 'Emergency Alert Hub — SA CFS', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_tas', 'Emergency Alert Hub — TAS Fire', 'job', 30, 60, 'intelligence/emergency_alerts.py, scrape-tier (no public feed, see alert_sources.notes)', true, true),
  ('emergency_alert_vic', 'Emergency Alert Hub — VicEmergency', 'job', 15, 30, 'intelligence/emergency_alerts.py', true, true),
  ('emergency_alert_wa', 'Emergency Alert Hub — WA DFES', 'job', 30, 60, 'intelligence/emergency_alerts.py, scrape-tier (no public feed, see alert_sources.notes)', true, true),
  ('engineering_handoff', 'Engineering Handoff / Delivery Ledger', 'job', 15, 30, 'deploy/delivery-reconciler.timer, every 15 min', true, false),
  ('episodic_memory_decay', 'Episodic Memory Decay', 'job', 10080, 1440, 'intelligence/scheduler.py, CronTrigger Sunday 03:00 — prunes zero-reuse research memories older than 90 days (migration 0162)', true, false),
  ('evolved_captain_insight_generation', 'Captain Insight Generation', 'job', 240, 60, 'intelligence/scheduler.py, interval CAPTAIN_INSIGHT_INTERVAL_MINUTES (240min) — found unregistered 2026-08-25, 409 confirmed live in journalctl at the 2026-08-25 18:37 restart', true, false),
  ('follow_through_engine', 'Adaptive Follow-Through Engine', 'job', 60, 30, 'intelligence/adhd/follow_through_engine.py, run via the adhd_task_nudge job slot in intelligence/scheduler.py. Scans personal_tasks for due follow-through and dispatches via XO.', true, false),
  ('forgotten_decisions', 'Forgotten Decisions Alert', 'job', 4320, 1440, 'intelligence/proactive_cadences.py, Mon+Thu 09:30 -- found unregistered 2026-08-25; also had a missing heartbeat call on its common "nothing to report" branch, fixed same commit', true, false),
  ('google_tasks_sync', 'Google Tasks Sync', 'job', 15, 30, 'intelligence/scheduler.py — bidirectional Ready Room/Google Tasks sync, ~every 15min', true, false),
  ('governance_records', 'Governance / Capability Records', 'data', 40320, 10080, 'Manual, mission-close-out driven - low-alert domain -- RETIRED 2026-08-10: no write path found anywhere in the repo (Python or TypeScript) beyond this seed row; removed from monitored/degraded-domain reporting per Chief Engineer review. Re-activate if/when a real governance_records writer is built.', false, false),
  ('health_daily_logs', 'Daily Health Log', 'data', 1440, 720, 'Captain-authored daily check-in -- RETIRED 2026-08-29: no longer part of the workbenches, Captain confirmed not intended to be revived.', false, false),
  ('health_mission_correlation', 'Health-Mission Correlation', 'job', 1440, 240, 'intelligence/scheduler.py, daily 07:30 — found unregistered 2026-08-25, same FK-409 class', true, false),
  ('health_osint_auto_curation', 'Health OSINT Auto-Curation', 'job', 10080, 2880, 'intelligence/scheduler.py, Sun 02:00 (same run as health_osint_weekly_fetch) -- found unregistered 2026-08-25', true, false),
  ('health_osint_weekly_fetch', 'Health OSINT Weekly Fetch', 'job', 10080, 2880, 'intelligence/scheduler.py, Sun 02:00 -- found unregistered 2026-08-25', true, false),
  ('hq_evolution_cycle', 'HQ Evolution Cycle', 'job', 1440, 240, 'scripts/self_improvement/evolution_orchestrator.py via hq-evolution.timer, daily ~03:00 Australia/Melbourne — overnight discovery/investigation only, never remediates or creates Missions', true, false),
  ('human_systems', 'Human Systems / Capacity Advisor', 'job', 1440, 360, 'platform-runtime/human_systems_scheduler.py, morning/evening/weekly/degradation jobs -- RETIRED 2026-08-10: no live write path anywhere in the repo, re-verified fresh at retirement time (repo-wide grep, not just carried forward from the prior investigation). Sole trigger was platform-runtime/proactive_scheduler.py / human_systems_scheduler.py, both only reachable via starfleet-slack-bot.service (disabled/inactive since MSN-0337, 2026-07-07). Removed from monitored/degraded-domain reporting per Chief Engineer review, Captain-confirmed. Re-activate if a real live writer is built.', false, false),
  ('insight_outcomes', 'Insight Outcomes', 'data', 10080, 4320, 'Event-driven, feeds confidence calibration', true, false),
  ('intelligence_collection', 'Intelligence Source Collection', 'job', 1440, 240, 'intelligence/scheduler.py daily collection 06:00; rolls up the existing intelligence_source_health per-source detail', true, true),
  ('intelligence_suppression_audit', 'Intelligence Suppression Audit', 'job', 1440, 240, 'intelligence/scheduler.py, daily 06:40 — found unregistered 2026-08-25, same FK-409 class as intraday_status_collection', true, false),
  ('intraday_media_collection', 'Intraday Media Collection', 'job', 90, 30, 'intelligence/scheduler.py, interval INTRADAY_MEDIA_INTERVAL_MINUTES (default 90min) — added 2026-09-06 to close a real coverage gap (ABC News general RSS feed only carries ~25 items/fetch, once-daily 06:00 sweep alone missed stories that scrolled off between fetches)', true, false),
  ('intraday_status_collection', 'Intraday Status Collection', 'job', 180, 60, 'intelligence/scheduler.py, interval INTRADAY_STATUS_INTERVAL_MINUTES (default 180min) — found unregistered 2026-08-25, job runs fine, heartbeat writes were 409ing on the domain_registry FK', true, false),
  ('knowledge_freshness', 'Knowledge Freshness Check', 'job', 10080, 2880, 'platform-runtime/proactive_scheduler.py, weekly -- RETIRED 2026-08-10: no live write path anywhere in the repo, re-verified fresh at retirement time (repo-wide grep, not just carried forward from the prior investigation). Sole trigger was platform-runtime/proactive_scheduler.py / human_systems_scheduler.py, both only reachable via starfleet-slack-bot.service (disabled/inactive since MSN-0337, 2026-07-07). Removed from monitored/degraded-domain reporting per Chief Engineer review, Captain-confirmed. Re-activate if a real live writer is built. -- REACTIVATED 2026-08-25: live writer confirmed (intelligence/proactive_cadences.py, owned by intelligence-scheduler.service, migrated from the dead Slack-bot scheduler 2026-08-23). Ad-hoc triggered tonight to verify the write path end-to-end.', true, false),
  ('knowledge_library', 'Knowledge Library Ingestion', 'job', 60, 60, 'core/infrastructure/vm-processing worker + healthcheck; already had a real per-pipeline healthcheck, now folded in here', true, false),
  ('ko_monthly_brief', 'KO Monthly Brief', 'job', 43200, 10080, 'intelligence/proactive_cadences.py, 1st of month 08:30 -- found unregistered AND missing its heartbeat call entirely 2026-08-25 (ad-hoc test confirmed zero heartbeat calls in the function); both fixed same commit', true, false),
  ('lessons_learned', 'Lessons Learned', 'data', 10080, 4320, 'Event-driven at mission/decision close -- RETIRED 2026-08-10: no live write path anywhere in the repo, re-verified fresh at retirement time (repo-wide grep, not just carried forward from the prior investigation). Sole trigger was platform-runtime/proactive_scheduler.py / human_systems_scheduler.py, both only reachable via starfleet-slack-bot.service (disabled/inactive since MSN-0337, 2026-07-07). Removed from monitored/degraded-domain reporting per Chief Engineer review, Captain-confirmed. Re-activate if a real live writer is built.', false, false),
  ('mission_registry_sync', 'Mission Registry Sync', 'job', 1440, 240, 'platform-runtime/proactive_scheduler.py, daily 06:45 (ADR-024 fix #3)', true, false),
  ('missions', 'Mission Registry', 'data', 1440, 720, 'Slack/Telegram-driven updates; daily stale-check in platform-runtime/proactive_scheduler.py -- RETIRED 2026-08-29: no longer part of the workbenches, Captain confirmed not intended to be revived.', false, false),
  ('monthly_lessons_digest', 'Monthly Lessons Digest', 'job', 43200, 10080, 'intelligence/proactive_cadences.py, 1st of month 08:00 -- found unregistered AND missing its heartbeat call entirely 2026-08-25 (ad-hoc test confirmed zero heartbeat calls in the function); both fixed same commit', true, false),
  ('morning_brief', 'Morning Brief Push', 'job', 1440, 240, 'platform-runtime/proactive_scheduler.py, daily at BRIEF_TIME (default 07:30)', true, false),
  ('pain_escalation', 'Pain Escalation Detection', 'job', 10080, 10080, 'platform-runtime/proactive_scheduler.py - RETIRED D-3C-04, not currently scheduled; registered for completeness if revived -- RETIRED 2026-08-10: confirmed superseded by core/command-centre/backend/services/notification-engine.js (checkHealthDecline/checkRecoveryGap), running live under pm2 (command-centre, notificationEngine.start()); job itself commented out in proactive_scheduler.py since D-3C-04. Removed from monitored/degraded-domain reporting per Chief Engineer review. Re-activate if a real pain-escalation scheduled job is rebuilt.', false, false),
  ('pending_research_sweep', 'Pending Research Sweep', 'job', 5, 35, 'intelligence/proactive_cadences.py, interval 5min — found unregistered AND missing its heartbeat call entirely 2026-08-25 (job runs successfully hundreds of times/day per journalctl); both fixed same commit', true, false),
  ('physical_readiness', 'Physical Readiness', 'data', 10080, 10080, 'Captain-paced, no fixed cadence expected - generous grace, low-alert domain -- RETIRED 2026-08-25: no write path found anywhere in the repo (Python or TypeScript); Captain-confirmed removal from Platform Health rather than building a placeholder writer. Re-activate if a real Physical Readiness capture path is ever built.', false, false),
  ('recovery_pulses', 'Recovery Pulses', 'data', 480, 240, 'Expected ~4x/day via Telegram recovery_officer bot - write point not yet wired, see Phase 1 report -- RETIRED 2026-08-29: superseded by capacity_checkins as the sole capture path per the 2026-08-22 MY CAPACITY TODAY migration; last real write 2026-08-22, confirmed via direct table query. Re-activate only if recovery_pulses regains a real writer.', false, false),
  ('self_improvement_cycle', 'Self-Improvement Cycle', 'job', 1440, 240, 'scripts/self_improvement/orchestrator.py via self-improving-system.timer, daily ~07:00 Australia/Melbourne', true, false),
  ('shakedown_digest', 'Shakedown Digest', 'job', 1440, 240, 'platform-runtime/proactive_scheduler.py, daily 20:00 -- RETIRED 2026-08-10: no live write path anywhere in the repo, re-verified fresh at retirement time (repo-wide grep, not just carried forward from the prior investigation). Sole trigger was platform-runtime/proactive_scheduler.py / human_systems_scheduler.py, both only reachable via starfleet-slack-bot.service (disabled/inactive since MSN-0337, 2026-07-07). Removed from monitored/degraded-domain reporting per Chief Engineer review, Captain-confirmed. Re-activate if a real live writer is built.', false, false),
  ('source_fidelity_audit', 'Source Fidelity Audit', 'job', 1440, 240, 'intelligence/scheduler.py, daily 06:45 — found unregistered 2026-08-25; same time slot as mission_registry_sync (registered, succeeds), this one was unregistered and 409ing', true, false),
  ('stale_missions_job', 'Stale Mission Alert Job', 'job', 10080, 10080, 'platform-runtime/proactive_scheduler.py - RETIRED D-3C-04, not currently scheduled; distinct from the "missions" data-freshness domain -- RETIRED 2026-08-10: confirmed superseded by core/command-centre/backend/services/notification-engine.js (checkStagnantMissions/checkRepeatedEscalations), running live under pm2 (command-centre, notificationEngine.start()); job itself commented out in proactive_scheduler.py since D-3C-04. Removed from monitored/degraded-domain reporting per Chief Engineer review. Re-activate if a real stale-missions scheduled job is rebuilt.', false, false),
  ('verification_engine', 'Verification Engine (self)', 'infra', 5, 15, 'Self-heartbeat - the pass reports its own successful completion here, per spec''s non-negotiable internal-self-health rule', true, true),
  ('weekly_health_synthesis', 'Weekly Health Synthesis', 'job', 10080, 1440, 'core/health/weekly_synthesis.py, Saturday 08:00', true, false),
  ('weekly_review', 'Weekly Review', 'job', 10080, 2880, 'intelligence/proactive_cadences.py, Fri 16:30 -- found unregistered 2026-08-25, same FK-409 class as migration 0171''s jobs', true, false),
  ('wellness-coaching', 'Wellness Coaching Signal', 'data', 1440, 480, 'RESIL-HUMAN escalation/push mirror into core_events — telegram-bots/recovery_officer/engagement_dispatcher.py and platform-runtime/human_systems_scheduler.py; Captain-paced, generous grace -- RETIRED 2026-08-25: automated writer (engagement_dispatcher.py) was retired 2026-08-13; its named successor, platform-runtime/human_systems_scheduler.py, has no live invoker either (start_in_process() is only called from platform-runtime/app.py, which exists solely in a backup directory, not the live repo; its sole live trigger, starfleet-slack-bot.service, has been disabled since 2026-07-07) -- confirmed by human_systems itself already being retired for this identical reason (migration 0114, 2026-08-10). No live automated writer exists for this signal under any domain key. Re-activate only if a real live writer is built.', false, false)
on conflict (domain_key) do nothing;
-- END replayed rows

-- Base roles, as roles.sql gives every local table
grant select, insert, update, delete on table public.domain_registry to intel_app;
grant select on table public.domain_registry to intel_read;

-- Identity grants (scheduler and monitoring: select only) are in identity_roles.sql, which is re-run after this file.

commit;

-- PostgREST picks up the new table without a restart
notify pgrst, 'reload schema';
