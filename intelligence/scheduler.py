#!/usr/bin/env python3
"""
OR Intelligence Scheduler.

Modes:
  python -m intelligence.scheduler --once        Run one brief generation immediately
  python -m intelligence.scheduler --test        Run with a 3-day period (smoke test)
  python -m intelligence.scheduler               Start APScheduler daemon

Daily ORI brief generation ("or_intelligence_brief" job) is EVENT-DRIVEN, not
a blind clock trigger (Briefs canonical uplift, Section 4): it polls every 5
minutes (see _brief_readiness_job) for the 06:00 daily_source_collection
job's completion heartbeat (domain_heartbeats, domain_key=
'intelligence_collection', migration 0071) and generates as soon as it
lands. A missing/failed heartbeat cannot block the brief indefinitely — see
intelligence/brief/morning_cycle.py's bounded cutoff, derived from
OR_INTEL_SCHEDULE_CRON's configured time (default "30 6 * * *" -> 06:30
AEST) or overridden directly via OR_INTEL_MORNING_CUTOFF ("HH:MM"). Past
that cutoff the brief generates anyway with its coverage marked degraded.
The poll is idempotent — see intelligence_store.brief_exists_for_cycle().

DEPLOY WINDOW WARNING (2026-09-02): avoid `git pull` + `systemctl restart
intelligence-scheduler.service` between 06:00-07:00 AEST. The daily
collection job (_daily_collection_job, CronTrigger 06:00) is once-daily
with no retry — a restart mid-run silently strands the intelligence_collection
deadman's-switch heartbeat (migration 0071) on the previous day's timestamp
even when collection itself succeeded, firing a false Platform Health alert
~24h later AND leaving the ORI brief poll above waiting past its cutoff. If
you must deploy in this window, backfill the heartbeat afterward via
core/platform/heartbeat.record_heartbeat('intelligence_collection', 'ok').
"""

import argparse
import html
import json
import logging
import os
import sqlite3
import sys
import time

from core.platform import quiet_delivery
from intelligence.brief.brief_generator import BriefGenerator
from intelligence.config import (
    DAILY_BRIEF_AFTER_SYNC,
    GITHUB_SYNC_CRON,
    SCHEDULE_CRON,
    SCHEDULE_TZ,
)
from intelligence.models import ResilienceBrief

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("or-intelligence-scheduler")

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 2026-09-19: Issue 14 shadow-mode scoring (phase_a_enrichment.enrich_and_save)
# was hardcoded True at all 4 scheduled collection call sites below, firing a
# real LLM call (model-router intelligence-brief task) per ingested event on
# every job run — daily + intraday-status (every 180min) + intraday-media
# (every 90min) + priority-tiered (every 120min, 07-19 AEST) — ~300-430 calls/
# day (core/model-router/call_log.jsonl). Issue 15's own evaluation harness
# (intelligence/analysis/evaluate_shadow_mode_data.py) that this data exists
# for has never been run against it (no report.json / decision record found).
# That volume saturated the single-slot CPU-only Ollama guardrails rail
# (core/security/llm_guardrails.py) added ~2026-09-12, pushing intelligence-
# brief's failure rate to ~100% and starving other model-router tasks
# (including self-improving-system's own analysis call) of guardrail
# capacity. Defaulting OFF; set SHADOW_MODE_SCORING_ENABLED=1 to resume
# collecting comparison data once Issue 15 is actually going to consume it.
_SHADOW_MODE_SCORING = os.environ.get("SHADOW_MODE_SCORING_ENABLED", "").strip().lower() in ("1", "true", "yes")

# ── Telemetry ─────────────────────────────────────────────────────────────────
try:
    sys.path.insert(0, _REPO_ROOT)
    from platform_runtime.lib.telemetry import configure_tracing
    configure_tracing("intelligence-scheduler")
except Exception as exc:  # noqa: BLE001 - tracing is observability-only; must never block scheduler startup, but a break here is worth knowing about (see MSN-0109's silent-import-break history)
    log.warning("[scheduler] Telemetry tracing setup failed (non-fatal): %s", exc)


def _run_incident_alerts(source: str) -> None:
    """Post-collection hook for proactive incident alerting (Stream 3). Default OFF: with INCIDENT_ALERTS_V1 unset this is one env read and
    nothing else (no import, no network). Dry-run unless INCIDENT_ALERTS_SEND and INCIDENT_ALERT_DESTINATION are set. Never raises into
    the collection job and never adds a scheduler: it simply runs at the end of the existing collection batches."""
    if os.environ.get("INCIDENT_ALERTS_V1", "").strip().lower() not in ("1", "true", "yes", "on"):
        return
    try:
        from intelligence import alert_runner
        alert_runner.run_after_collection(source)
    except Exception as exc:  # noqa: BLE001 - alerting must never break a collection job
        log.warning("[incident-alert] hook failed (%s): %s", source, exc)


def _record_heartbeat(domain_key: str, status: str, detail: str | None = None, error_message: str | None = None) -> None:
    """STARSHIP-REDESIGN.md §4.1: internal jobs are domains too. Best-effort —
    a heartbeat write must never break the job it's attached to — but a
    silent failure here is exactly how a job can run correctly for weeks
    while Platform Health reports it as dead (found 2026-08-25: this
    except-pass was swallowing failures with zero log trace). Warn, don't
    raise."""
    try:
        sys.path.insert(0, os.path.join(_REPO_ROOT, "core", "platform"))
        from heartbeat import record_heartbeat
        if not record_heartbeat(domain_key, status=status, detail=detail, error_message=error_message):
            log.warning("[heartbeat] record_heartbeat(%s) returned False (see heartbeat.py logs)", domain_key)
    except Exception as exc:  # noqa: BLE001 - heartbeat recording is observability-only and must never crash the caller it's reporting on
        log.warning("[heartbeat] record_heartbeat(%s) raised: %s", domain_key, exc)


def _annotate_publisher_verification(ranked) -> None:
    """Original-publisher / original-date verification of eligible aggregator items, between rank() and persistence. Bounded (per-run,
    per-day, per-fetch and total wall-clock caps, Firecrawl budget breaker) and failure-safe: it only decorates events in memory, never
    raises and never drops or reorders them. Does nothing unless INTEL_ORIGINAL_PUBLISHER_VERIFY=1 and the provenance columns are on.
    See intelligence/ingestion/publisher_verification.py."""
    try:
        from intelligence.ingestion import publisher_verification
        publisher_verification.annotate_events(ranked)
    except Exception as exc:  # noqa: BLE001 - verification is additive; a failure here must never touch collection or persistence
        log.warning("[publisher-verification] skipped: %s", exc)
    _hold_unverified(ranked)


def _hold_unverified(ranked) -> None:
    """PDB_P3_CONTINUOUS_UNMETERED: remove, in place, events that need publisher verification and do not have it, before anything saves or
    uses them. With the flag off nothing is removed."""
    from intelligence.ingestion import publisher_verification
    ranked[:] = publisher_verification.release(ranked)


def _brief_to_stdout(brief: ResilienceBrief) -> None:
    """Print a brief summary to stdout as JSON (used by Node.js connector)."""
    import dataclasses
    from datetime import datetime

    def _default(obj):
        if dataclasses.is_dataclass(obj):
            return dataclasses.asdict(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        return str(obj)

    print(json.dumps(dataclasses.asdict(brief), default=_default, indent=2))


def run_once(period_days: int | None = None, trigger: str = "on_demand", collected=None) -> ResilienceBrief:
    from intelligence.config import BRIEF_PERIOD_DAYS
    days = period_days or BRIEF_PERIOD_DAYS
    log.info("Running single brief generation: %d-day period", days)
    generator = BriefGenerator(trigger_type=trigger)
    brief = generator.generate(period_days=days, **({"collected": collected} if collected is not None else {}))
    return brief


def _resolve_tz(name: str):
    """Return a tzinfo for APScheduler. Prefers pytz (APScheduler 3.x), falls
    back to zoneinfo, then None (scheduler default tz)."""
    try:
        import pytz
        return pytz.timezone(name)
    except Exception:  # noqa: BLE001 - best-effort tz-library probe (pytz) — falls through to the zoneinfo fallback below on any failure
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(name)
        except Exception:  # noqa: BLE001 - final tz-resolution fallback; already logged and returns None so callers use the scheduler default
            log.warning("Could not resolve timezone %s — using scheduler default", name)
            return None


def run_github_sync() -> dict:
    """Incremental daily sync of the GitHub OR Briefs source (WP7).

    Idempotent (dedup Gate 1 file_path+sha, Gate 2 dedup_hash); safe to re-run.
    """
    from intelligence.ingestion.github_markdown_adapter import DEFAULT_LOOKBACK_DAYS
    from tools.intelligence.github_brief_sync import run as _sync_run
    log.info("Daily ORI GitHub brief sync starting")
    stats = _sync_run(days=DEFAULT_LOOKBACK_DAYS, dry_run=False, backfill=False)
    log.info("Daily ORI GitHub sync complete: imported=%s events_saved=%s skipped=%s",
             stats.get("briefs_imported"), stats.get("events_saved"), stats.get("briefs_skipped"))
    return stats


def _seed_operational_patterns() -> None:
    """Seed the Operational Pattern Library on scheduler startup.

    Idempotent (upsert on pattern_name) — safe to call every startup.
    Non-blocking: a Supabase outage or missing table does not prevent the
    scheduler from starting or running its scheduled jobs.
    """
    try:
        sys.path.insert(0, os.path.join(_REPO_ROOT, "core", "platform"))
        from operational_pattern_library import seed_initial_patterns
        count = seed_initial_patterns()
        log.info("[pattern-library] Startup seed complete: %d pattern(s) written", count)
    except Exception as exc:  # noqa: BLE001 - best-effort startup seed, already logged as non-blocking
        log.warning("[pattern-library] Startup seed failed (non-blocking): %s", exc)


def _start_scheduler() -> None:
    _seed_operational_patterns()

    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        log.error("APScheduler not installed. Run: pip install apscheduler")
        sys.exit(1)

    from datetime import datetime, timezone

    from intelligence import brief_reliability as _brief_reliability

    scheduler = BlockingScheduler()
    tz = _resolve_tz(SCHEDULE_TZ)

    # ── Event-driven ORI brief generation (Briefs canonical uplift, Section 4) ──
    # Fires as soon as the 06:00 daily_source_collection job's completion
    # heartbeat lands (domain_heartbeats: intelligence_collection, migration
    # 0071) instead of an unconditional clock trigger — see this module's
    # docstring and intelligence/brief/morning_cycle.py. Polls every 5
    # minutes; idempotent (skips once today's cycle already has a persisted
    # brief); bounded — a missing/failed collection heartbeat cannot block
    # the brief past morning_cycle's cutoff (default derived from
    # SCHEDULE_CRON, historically 06:30 AEST), after which it proceeds with
    # coverage marked degraded rather than waiting forever.
    from apscheduler.triggers.interval import IntervalTrigger as _BriefPollInterval

    def _brief_readiness_job():
        from intelligence.brief.morning_cycle import get_status, in_morning_window
        from intelligence.persistence import intelligence_store as _store

        if not in_morning_window():
            return
        status = get_status()
        try:
            if _store.brief_exists_for_cycle(status.cycle_id):
                return
        except Exception as exc:  # noqa: BLE001 - best-effort existing-brief poll check, already logged; a check failure just skips this poll cycle
            log.warning("[morning-cycle %s] could not check for an existing brief this poll: %s",
                        status.cycle_id, exc)
            return
        if not status.ready:
            log.info("[morning-cycle %s] collection not yet ready — waiting (%s)",
                      status.cycle_id, status.reason)
            return
        reuse = {}
        from intelligence.brief import collection_handoff
        if collection_handoff.enabled():
            # the sweep reports its heartbeat before it has finished saving: wait for it, but never past the cutoff
            if collection_handoff.in_progress(status.cycle_id) and not status.cutoff_reached:
                log.info("[morning-cycle %s] waiting for the morning sweep to finish saving", status.cycle_id)
                return
            collected = collection_handoff.get(status.cycle_id)
            if collected is not None:
                reuse["collected"] = collected
            else:
                log.warning("[morning-cycle %s] no completed sweep to reuse — collecting for the brief (recovery)", status.cycle_id)
        log.info("[morning-cycle %s] ready (degraded=%s) — generating brief",
                  status.cycle_id, status.degraded)
        try:
            brief = run_once(trigger="scheduled", **reuse)
            log.info("ORI brief complete: %s risk=%s", brief.brief_id[:8], brief.overall_risk)
        except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged
            log.error("ORI brief generation failed: %s", exc)

    scheduler.add_job(
        _brief_readiness_job,
        _BriefPollInterval(minutes=5),
        id="or_intelligence_brief",
        replace_existing=True,
    )

    # ── Daily ORI GitHub brief sync (USS-TJR-MSN-0074, WP7) ────────────────────
    gparts = GITHUB_SYNC_CRON.split()
    github_trigger = CronTrigger(
        minute=gparts[0], hour=gparts[1],
        day=gparts[2],    month=gparts[3], day_of_week=gparts[4],
        timezone=tz,
    )

    def _github_job():
        log.info("Daily ORI GitHub sync triggered (%s)", SCHEDULE_TZ)
        try:
            run_github_sync()
            if DAILY_BRIEF_AFTER_SYNC:
                brief = run_once(trigger="scheduled")
                log.info("Post-sync brief: %s risk=%s", brief.brief_id[:8], brief.overall_risk)
        except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged
            log.error("ORI GitHub sync failed: %s", exc)

    scheduler.add_job(_github_job, github_trigger, id="ori_github_sync", replace_existing=True)

    # ── MSN-0200: Captain's Daily Briefs ─────────────────────────────────────────
    # Morning brief — 07:00 Melbourne daily unless BRIEF_MORNING_HOUR says later
    morning = _brief_reliability.MORNING_CRON_HOUR
    scheduler.add_job(
        _morning_brief_job,
        CronTrigger(hour=morning, minute=0, timezone=tz),
        id="captains_morning_brief",
        replace_existing=True,
        **_brief_reliability.job_kwargs(_brief_reliability.MORNING_GRACE_SECONDS),
    )

    # Missed-brief deadman: 08:00, one hour after the morning brief; alerts once if no morning row exists for today.
    scheduler.add_job(
        _brief_deadman_job,
        CronTrigger(hour=morning + 1, minute=0, timezone=tz),
        id="captains_brief_deadman",
        replace_existing=True,
        **_brief_reliability.job_kwargs(_brief_reliability.DEADMAN_GRACE_SECONDS),
    )

    # Startup catch-up: a restart past 07:00 loses the in-memory cron run; send the missed morning brief once (before 12:00 only).
    from datetime import timedelta as _td

    from apscheduler.triggers.date import DateTrigger as _DateTrigger
    scheduler.add_job(
        _morning_catch_up_job,
        _DateTrigger(run_date=datetime.now(timezone.utc) + _td(seconds=30)),
        id="captains_morning_catchup",
        replace_existing=True,
        **_brief_reliability.job_kwargs(_brief_reliability.MORNING_GRACE_SECONDS),
    )

    # Midday check — 12:30 AEST daily (conditional: only delivers if new signals)
    scheduler.add_job(
        _midday_check_job,
        CronTrigger(hour=12, minute=30, timezone=tz),
        id="captains_midday_check",
        replace_existing=True,
        **_brief_reliability.job_kwargs(_brief_reliability.MIDDAY_GRACE_SECONDS),
    )

    # EOD summary — 18:00 AEST daily
    scheduler.add_job(
        _eod_brief_job,
        CronTrigger(hour=18, minute=0, timezone=tz),
        id="captains_eod_brief",
        replace_existing=True,
        **_brief_reliability.job_kwargs(_brief_reliability.EOD_GRACE_SECONDS),
    )

    # Weekly report — Monday 07:00 AEST (replaces morning brief that day)
    scheduler.add_job(
        _weekly_brief_job,
        CronTrigger(day_of_week="mon", hour=morning, minute=0, timezone=tz),
        id="captains_weekly_brief",
        replace_existing=True,
        **_brief_reliability.job_kwargs(_brief_reliability.WEEKLY_GRACE_SECONDS),
    )

    # ── USS-TJR-MSN-0207A: Knowledge Platform daily digest ──────────────────────
    # 08:00 AEST — after the morning brief, before midday. Telegram only per
    # Captain's explicit direction (no Slack routing for this pipeline).
    # Paused 2026-08-13 (Captain: review queue backlog isn't actionable daily
    # noise right now) — flip KNOWLEDGE_OPS_BRIEF_ENABLED=true to resume.
    if os.environ.get("KNOWLEDGE_OPS_BRIEF_ENABLED", "false").lower() in ("1", "true", "yes", "on"):
        scheduler.add_job(
            _knowledge_ops_brief_job,
            CronTrigger(hour=8, minute=0, timezone=tz),
            id="knowledge_ops_brief",
            replace_existing=True,
        )

    # ── Autonomous intelligence agent (principal, 1 Dec 2026): ahead of both briefs. PDB_AGENT_V1, default off. ──
    from intelligence import agent

    if agent.enabled():
        # two and a half hours ahead of the morning brief (06:30 for a 09:00 delivery, after the 06:00 collection), and mid-afternoon
        for job_id, hour, minute in (("pdb_agent_morning", _brief_reliability.MORNING_CRON_HOUR - 3, 30), ("pdb_agent_evening", 15, 0)):
            scheduler.add_job(agent.run_live, CronTrigger(hour=hour, minute=minute, timezone=tz), id=job_id,
                              replace_existing=True, misfire_grace_time=3600, coalesce=True, max_instances=1)

    # ── MSN-0200-P1F: Daily collection from all 30+ registered sources ──────────
    # 06:00 AEST daily — runs before morning brief (07:00) to pre-populate intelligence_events
    scheduler.add_job(
        _daily_collection_job,
        CronTrigger(hour=6, minute=0, timezone=tz),
        id="daily_source_collection",
        replace_existing=True,
        # APScheduler's default grace is 1s: a restart (auto-deploy) or a busy executor at 06:00 silently
        # dropped the whole day's sweep until the next 06:00. The job is idempotent (dedup), so run it late.
        misfire_grace_time=_DAILY_COLLECTION_MISFIRE_GRACE_SECONDS,
        coalesce=True,
    )

    # ── HEALTH_OSINT_IMPLEMENTATION.md Phase 4: weekly auto-fetch ───────────────
    # Sunday 02:00 — pulls FDA/CDC/ClinicalTrials.gov/bioRxiv/WHO/NIH into
    # health_signals (suppressed), then immediately auto-curates (2026-08-22
    # — see health_signal_curation.py): the clear publish/reject calls are
    # made automatically, only genuinely ambiguous signals still wait at
    # /health-osint-curation for a human. Separate table/pipeline from
    # intelligence_events — see health_signal_ingestion.py's own docstring.
    scheduler.add_job(
        _health_osint_weekly_fetch_job,
        CronTrigger(day_of_week="sun", hour=2, minute=0, timezone=tz),
        id="health_osint_weekly_fetch",
        replace_existing=True,
    )

    # ── 2026-08-09 gap-closure: intraday status/outage polling ──────────────────
    # The 06:00 daily sweep alone gave up to ~24h lag even for wire-covered
    # breaking stories. Re-polls the already-registered fast-moving
    # cloud/critical-infrastructure status feeds (Cloudflare, AWS, GitHub,
    # Telstra, TPG, etc. — see _INTRADAY_STATUS_CATEGORIES) every few hours
    # instead of once a day. Same dedup keys as the daily job, so this can
    # never double-save an event the 06:00 run already collected.
    from apscheduler.triggers.interval import IntervalTrigger as _IntervalTrigger

    from intelligence.ingestion import continuous

    intraday_interval = int(os.environ.get("INTRADAY_STATUS_INTERVAL_MINUTES", "180"))
    if continuous.enabled():
        # Per-source intervals, persisted: one tick replaces the status and media interval jobs and covers the once-a-day sources too.
        scheduler.add_job(
            _continuous_collection_job,
            _IntervalTrigger(minutes=continuous.TICK_MINUTES),
            id="continuous_collection",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            next_run_time=(datetime.now(tz) if tz else datetime.now(timezone.utc)) + _td(minutes=2),
        )
    else:
        scheduler.add_job(
            _intraday_status_collection_job,
            _IntervalTrigger(minutes=intraday_interval),
            id="intraday_status_collection",
            replace_existing=True,
            next_run_time=datetime.now(tz) if tz else datetime.now(timezone.utc),
        )

    # 2026-09-06 gap-closure (OSINT Ingestion Quality & Relevance Mission):
    # found live via a user-requested spot-check against a real curated
    # brief — a Telstra-outage-review followup and an Origin-breach-update
    # article never reached intelligence_events at all. Root cause: ABC
    # News's general RSS feed (source_type=rss, category=media) carries
    # only ~25 items per fetch, and the 06:00 daily sweep is the only thing
    # that ever polls it — any story published between fetches that scrolls
    # off the feed's 25-item window before the next 06:00 run is silently
    # never seen (an upstream collection/coverage gap, not a filter/
    # relevance one). All 6 active `media`-category sources are plain RSS
    # (live-checked 2026-09-06, zero Firecrawl-fetch-path sources in this
    # category) — unlike _INTRADAY_STATUS_CATEGORIES, there is no credit-
    # budget reason to poll this category only once a day.
    media_interval = int(os.environ.get("INTRADAY_MEDIA_INTERVAL_MINUTES", "90"))
    if not continuous.enabled():
        scheduler.add_job(
            _intraday_media_collection_job,
            _IntervalTrigger(minutes=media_interval),
            id="intraday_media_collection",
            replace_existing=True,
            next_run_time=datetime.now(tz) if tz else datetime.now(timezone.utc),
        )

    # ── Emergency Alert Hub (migration 0174) ─────────────────────────────────
    # 15 minutes: the tightest realistic cadence across the 5 live-feed
    # sources (ACT's own feed updates every 60s, but a shared interval this
    # low is plenty for a public-safety poll — see alert_sources.notes for
    # per-source detail). Each adapter records its own heartbeat regardless
    # of this shared trigger interval, so per-source staleness is still
    # accurate on the Agent/Job dashboard.
    emergency_alert_interval = int(os.environ.get("EMERGENCY_ALERT_INTERVAL_MINUTES", "15"))
    scheduler.add_job(
        _emergency_alert_hub_job,
        _IntervalTrigger(minutes=emergency_alert_interval),
        id="emergency_alert_hub",
        replace_existing=True,
        next_run_time=datetime.now(tz) if tz else datetime.now(timezone.utc),
    )

    # ── Emergency Alert Hub hourly summary email (migration 0177) ───────────
    # Captain-directed 2026-08-27. Separate cadence from the 15min ingestion
    # job above — checks hourly, only calls the LLM/sends when the active
    # alert set actually changed since the last send (cheap DB diff covers
    # the common no-change hour, see intelligence/emergency_alert_summary.py).
    scheduler.add_job(
        _emergency_alert_summary_job,
        _IntervalTrigger(minutes=60),
        id="emergency_alert_hourly_summary",
        replace_existing=True,
        next_run_time=datetime.now(tz) if tz else datetime.now(timezone.utc),
    )

    # ── MSN-0202: Content Intelligence scoring (opt-in) ──────────────────────
    # Runs at 06:15 AEST (15 min after daily collection) to score new events.
    # Gated by CONTENT_INTEL_PUSH_ENABLED=1 env var.
    if os.environ.get("CONTENT_INTEL_PUSH_ENABLED") == "1":
        scheduler.add_job(
            _content_scoring_job,
            CronTrigger(hour=6, minute=15, timezone=tz),
            id="content_intelligence_scoring",
            replace_existing=True,
        )
        log.info("Content intelligence scoring job registered (06:15 %s)", SCHEDULE_TZ)
    else:
        log.info("Content intelligence scoring disabled (set CONTENT_INTEL_PUSH_ENABLED=1 to enable)")

    # ── 2026-08-22 gap-closure: Technical OSINT suppression audit ───────────────
    # 06:40 AEST daily — after collection (06:00) and content scoring (06:15).
    # Read-only LLM second-opinion QA pass over should_suppress()'s two
    # content-judgment reasons (media_no_or_signal, media_source_low_relevance)
    # for events the pipeline's own operational_relevance still rated >=0.5.
    # See tools/intelligence/suppression_audit.py's docstring for the full
    # investigation and rationale. Never mutates intelligence_events; logs
    # verdicts to audit_events (category='intelligence_suppression_audit').
    scheduler.add_job(
        _suppression_audit_job,
        CronTrigger(hour=6, minute=40, timezone=tz),
        id="intelligence_suppression_audit",
        replace_existing=True,
    )

    # ── USS-TJR-MSN-0339 WP3: continuous Attention Engine evaluation ──────────
    # MSN-0338 Gap #5 — evaluate_batch() was only ever invoked from a manual
    # LCARS/Slack '/brief' click, never autonomously. Reuses this already-live
    # scheduler daemon rather than standing up a third one (Gap #7 already
    # flags two uncoordinated schedulers as a problem, not a pattern to grow).
    from apscheduler.triggers.interval import IntervalTrigger

    eval_interval = int(os.environ.get("ATTENTION_EVAL_INTERVAL_MINUTES", "10"))
    scheduler.add_job(
        _attention_evaluation_job,
        IntervalTrigger(minutes=eval_interval),
        id="continuous_attention_evaluation",
        replace_existing=True,
        next_run_time=datetime.now(tz) if tz else datetime.now(timezone.utc),
    )

    # ── 2026-08-10: Evolved Captain Intelligence insight generation ──────────
    # Captain directive — Cognitive Core (MSN-0329 Phase 5) was manual-only
    # (a Captain's Chair button), so insight_outcomes had accumulated only 3
    # rows ever, nowhere near the >=20-row observation-period gate. Reuses
    # this already-live daemon rather than a new systemd timer or a 6th
    # apscheduler instance — same reasoning as continuous_attention_evaluation
    # just above. Real LLM synthesis per run (50-260s observed), so a much
    # longer interval than the 10-minute attention-evaluation job.
    insight_interval = int(os.environ.get("CAPTAIN_INSIGHT_INTERVAL_MINUTES", "240"))
    scheduler.add_job(
        _evolved_insight_generation_job,
        IntervalTrigger(minutes=insight_interval),
        id="evolved_captain_insight_generation",
        replace_existing=True,
        next_run_time=datetime.now(tz) if tz else datetime.now(timezone.utc),
    )

    # ── 2026-08-22: Attention Engine weekly drill (health-check, NOT a real
    # intelligence job) ────────────────────────────────────────────────────
    # interrupt_now (core/platform/attention_engine.py) has never fired on
    # real data — a correct, deliberately conservative threshold design, but
    # one the real event stream (continuous_attention_evaluation above) has
    # simply never crossed. That leaves the interrupt_now -> WP2's
    # interrupt_dispatcher -> Telegram pipeline completely unexercised, so a
    # silent break in it would go unnoticed indefinitely. This fires one
    # synthetic, unmistakably [DRILL]-labelled event through the REAL
    # pipeline weekly (core/platform/attention_drill.py) — a real Telegram
    # send to the Captain's configured chat is the intended effect, not a
    # bug. It never touches core_events (no publish_event() call) and is
    # fully separate from continuous_attention_evaluation's real-data poll,
    # so it cannot pollute the real event stream.
    scheduler.add_job(
        _attention_drill_job,
        CronTrigger(day_of_week="mon", hour=8, minute=0, timezone=tz),
        id="attention_engine_weekly_drill",
        replace_existing=True,
    )

    # ── USS-TJR-MSN-0339 WP5: Operational Intelligence Validation Suite ───────
    # Runs daily, 30 min after collection so it sees fresh data and well
    # before the 07:00 morning brief — per the suite's own design doc §4
    # ("runs on a schedule... not just at code-commit time, since MSN-0338's
    # failures were both live drift invisible to any CI-only test suite").
    scheduler.add_job(
        _validation_suite_job,
        CronTrigger(hour=6, minute=30, timezone=tz),
        id="operational_intelligence_validation_suite",
        replace_existing=True,
    )

    # ── Credential expiry monitor (2026-11-25) ────────────────────────────────
    # Daily 10:15, clear of the 06:55-07:10 / 12:25-12:40 / 17:55-18:10 brief windows. Warns at
    # 30/14/7/1 days and on expiry via notification_service; registry is non-secret metadata
    # (core/platform/credential_expiry.py).
    scheduler.add_job(
        _credential_expiry_job,
        CronTrigger(hour=10, minute=15, timezone=tz),
        id="credential_expiry_monitor",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
    )

    # ── Brief QA Pre-screen (automated review) ────────────────────────────────
    # Runs daily at 02:00 AEST (before morning brief at 07:00). Scores every
    # brief in IN_REVIEW and automatically advances passing briefs to QA_PASSED.
    # RED briefs always require human review regardless of score.
    scheduler.add_job(
        _brief_qa_nightly_job,
        CronTrigger(hour=2, minute=0, timezone=tz),
        id="brief_qa_agent_nightly",
        replace_existing=True,
    )

    # ── 2026-08-10: Downdetector tiered cadence, priority sources (Captain
    # decision 1) ────────────────────────────────────────────────────────────
    # Every 120 min; the job itself no-ops outside 07:00-19:00 AEST (see
    # _within_priority_tiered_window) — registered as an interval so it
    # self-corrects across restarts the same way intraday_status_collection/
    # continuous_attention_evaluation do, rather than 12 separate CronTrigger
    # entries for one job.
    scheduler.add_job(
        _priority_tiered_collection_job,
        _IntervalTrigger(minutes=_PRIORITY_TIERED_INTERVAL_MINUTES),
        id="downdetector_priority_tiered_collection",
        replace_existing=True,
        next_run_time=datetime.now(tz) if tz else datetime.now(timezone.utc),
    )

    # ── 2026-08-10: Downdetector learned-threshold nightly recompute (Captain
    # decision 2) ────────────────────────────────────────────────────────────
    # 05:00 AEST — before daily_source_collection (06:00) so a freshly
    # recomputed threshold is in force for the next real collection cycle.
    scheduler.add_job(
        _downdetector_threshold_recompute_job,
        CronTrigger(hour=5, minute=0, timezone=tz),
        id="downdetector_threshold_recompute",
        replace_existing=True,
    )

    # ── Source Fidelity Audit ──────────────────────────────────────────────────
    # Runs daily at 06:45 AEST (after collection at 06:00 and validation at 06:30).
    # Measures signal-to-noise ratio across all intelligence sources and flags
    # degraded or stale sources for visibility in the Workbench.
    scheduler.add_job(
        _source_fidelity_audit_job,
        CronTrigger(hour=6, minute=45, timezone=tz),
        id="source_fidelity_audit",
        replace_existing=True,
    )

    # ── Issue 17: Daily health-mission correlation job ──────────────────────
    # Runs at 07:30 AEST daily (after daily collection, independent of briefs)
    # Pure statistics — correlates health metrics vs mission activity
    scheduler.add_job(
        _health_mission_correlation_job,
        CronTrigger(hour=7, minute=30, timezone=tz),
        id="health_mission_correlation",
        replace_existing=True,
    )

    # ── Issue 26: ADHD task nudge scheduler ──────────────────────────────────
    # Originally wired into platform-runtime/app.py's startup (the Slack
    # Commander bot process) — moved here since that process is currently
    # shut down and this daemon is the live one. Both wirings can coexist
    # safely if Slack comes back later: NudgeRateLimiter's SQLite dedup is
    # shared across processes, so no duplicate Telegram sends either way.
    adhd_nudge_interval = int(os.environ.get("ADHD_NUDGE_INTERVAL_MINUTES", "60"))
    if os.environ.get("ADHD_NUDGE_ENABLED", "true").lower() in ("1", "true", "yes", "on"):
        scheduler.add_job(
            _adhd_nudge_job,
            IntervalTrigger(minutes=adhd_nudge_interval),
            id="adhd_task_nudge",
            replace_existing=True,
        )
        log.info("ADHD task nudge scheduler enabled (every %d min)", adhd_nudge_interval)
    else:
        log.info("ADHD task nudge scheduler disabled (set ADHD_NUDGE_ENABLED=true to enable)")

    # ── Google Tasks two-way sync (2026-09-05) ───────────────────────────────
    # Design: this session's conversation — personal_tasks stays the real
    # follow-through engine (task_nudge_scheduler.py/follow_through_engine.py
    # above both keep reading it unchanged); Google Tasks is just another
    # capture surface so tasks added on the phone still get nudged. Same
    # server-to-server auth XO's Telegram bot already uses against the
    # portal (X-Bot-Secret header, checked in lcars-portal/src/middleware.ts
    # against BOT_API_SECRET). 2026-09-05: reads BOT_API_SECRET/
    # LCARS_PORTAL_URL from this process's env — both live in Infisical
    # (project USSTJR, prod env), pulled in via `infisical run` wrapping
    # this service's ExecStart, not a raw .env file.
    google_tasks_sync_interval = int(os.environ.get("GOOGLE_TASKS_SYNC_INTERVAL_MINUTES", "15"))
    if os.environ.get("GOOGLE_TASKS_SYNC_ENABLED", "true").lower() in ("1", "true", "yes", "on"):
        scheduler.add_job(
            _google_tasks_sync_job,
            IntervalTrigger(minutes=google_tasks_sync_interval),
            id="google_tasks_sync",
            replace_existing=True,
        )
        log.info("Google Tasks sync scheduler enabled (every %d min)", google_tasks_sync_interval)
    else:
        log.info("Google Tasks sync scheduler disabled (set GOOGLE_TASKS_SYNC_ENABLED=true to enable)")

    # 2026-08-13: wellness-coaching automation (D-055 Recovery Officer)
    # retired — recovery_officer/engagement_dispatcher.py's compliance-toned
    # reminders/escalations duplicated and contradicted
    # human_systems_scheduler.py's push.py pulses (same recovery_confidence_today
    # data, independently read by two live schedulers). Captain designated
    # human_systems_scheduler.py + push.py the sole automated recovery
    # messenger. The former manual `/dispatch` Telegram command is no longer registered in
    # telegram-bots/xo/app.py (see DEPLOY.md); this
    # automatic timer is also removed.

    # ── Episodic Memory Decay (migration 0162) ────────────────────────────────
    # Prune zero-reuse research memories older than 90 days. Runs weekly on
    # Sunday at 03:00 AEST — low-traffic window, after any Saturday briefs.
    # Only rows with execution_status='success' and reuse_count=0 are removed;
    # any memory that has been recalled at least once is preserved regardless
    # of age. See core/platform/episodic_memory.py for the write path.
    scheduler.add_job(
        _episodic_memory_decay_job,
        CronTrigger(day_of_week="sun", hour=3, minute=0, timezone=tz),
        id="episodic_memory_decay",
        replace_existing=True,
    )

    # ── Proactive cadence jobs (migrated from platform-runtime/proactive_scheduler.py
    # 2026-08-23: Slack bot decommissioned, all cadences moved to Telegram delivery) ──
    try:
        from intelligence.proactive_cadences import register_jobs as _register_proactive
        _register_proactive(scheduler, tz)
    except Exception as exc:  # noqa: BLE001 - best-effort sub-registrar call, already logged as non-blocking
        log.warning("Proactive cadences failed to register (non-blocking): %s", exc)

    # ── Intelligence products (recurring provider / systemic / forward watch): default OFF,
    # registers only when INTEL_PRODUCTS_ENABLED=1. Reuses this scheduler; no new instance.
    try:
        from intelligence.intel_products_job import (
            register_jobs as _register_intel_products,
        )
        _register_intel_products(scheduler, tz)
    except Exception as exc:  # noqa: BLE001 - best-effort sub-registrar call, non-blocking
        log.warning("Intel products job failed to register (non-blocking): %s", exc)

    log.info(
        "Scheduler started. ORI brief: event-driven, polls every 5min for collection-ready "
        "(target ~%s AEST, bounded cutoff — see morning_cycle.py) | GitHub sync: %s (%s) | "
        "Captain's briefs: morning 07:00, midday 12:30, EOD 18:00, weekly Mon 07:00 (%s) | "
        "Daily collection: 06:00 (%s) | Brief QA pre-screen: 02:00 (%s) | "
        "Validation suite: 06:30 (%s) | Source fidelity audit: 06:45 (%s) | "
        "Health-mission correlation: 07:30 (%s) | Attention evaluation: every %d min | "
        "Downdetector priority tiered collection: every %d min, 07:00-19:00 (Australia/Melbourne) | "
        "Downdetector threshold recompute: 05:00 (%s) | "
        "Episodic memory decay: Sunday 03:00 (%s)",
        SCHEDULE_CRON, GITHUB_SYNC_CRON, SCHEDULE_TZ, SCHEDULE_TZ, SCHEDULE_TZ, SCHEDULE_TZ, SCHEDULE_TZ, SCHEDULE_TZ, SCHEDULE_TZ, eval_interval,
        _PRIORITY_TIERED_INTERVAL_MINUTES, SCHEDULE_TZ, SCHEDULE_TZ,
    )

    # ── PDB judgements (evaluation product): default OFF, registers only when PDB_JUDGEMENTS_V1 is set. After the 07:00 brief.
    try:
        from intelligence import judgements as _judgements

        if _judgements.enabled():
            scheduler.add_job(
                _judgements_job,
                CronTrigger(hour=7, minute=12, timezone=tz),
                id="pdb_judgements_daily",
                replace_existing=True,
                misfire_grace_time=3600,
                coalesce=True,
            )
    except Exception as exc:  # noqa: BLE001 - optional job; registration failure is non-blocking
        log.warning("PDB judgements failed to register (non-blocking): %s", exc)

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Scheduler stopped")


# ── Captain's Brief jobs (MSN-0200) ──────────────────────────────────────────

# Shared state for midday conditional check
_morning_brief_sent_at: str | None = None


def _layered_audio_on() -> bool:
    return os.environ.get("BRIEF_LAYERED_V1_AUDIO", "").strip().lower() in ("1", "true", "yes", "on")


def _pregenerate_brief_audio(brief_type: str) -> None:
    """Fire-and-forget: pre-generate + cache the just-sent brief's audio, so
    the Hub/Captain's Chair "read brief aloud" button plays instantly
    instead of paying cold-generation latency live. Best-effort — brief
    delivery has already succeeded by the time this runs; a TTS failure
    here must never surface as a brief-delivery failure.

    2026-09-12 (USS-TJR-MSN-0366 Stream 7): routed to the Kokoro TTS
    service (core/voice/tts_kokoro.py) instead of Chatterbox
    (core/voice/tts_chatterbox.py). This call has never set `voice_ref` —
    it is plain narration of brief text, exactly the niche Chatterbox
    measured 0.08x realtime on (~35s for one ~90-char sentence) and
    Kokoro measured 2.63x realtime on in the same sandbox. Chatterbox is
    kept running for voice-cloning requests only; this caller was never
    one of those, so nothing here loses capability by moving. Falls back
    to KOKORO_SERVICE_URL/KOKORO_SERVICE_SECRET, then to the old
    TTS_SERVICE_URL/TTS_SERVICE_SECRET names (Chatterbox's) if the
    Kokoro-specific ones aren't set, so an existing deployment that only
    ever configured the old env vars keeps working without a deploy-time
    env change — it will just be pointed at whichever service those URLs
    resolve to."""
    try:
        import re

        import requests
        sys.path.insert(0, os.path.join(_REPO_ROOT, "core", "platform"))
        from heartbeat import supabase_get

        rows = supabase_get(
            f"captains_daily_briefs?brief_type=eq.{brief_type}&order=generated_at.desc&limit=1&select=id,brief_text"
            + (",health_snapshot" if _layered_audio_on() else "")
        )
        if not rows:
            return
        row = rows[0]
        from intelligence import brief_compact
        clean_text = re.sub(r"<[^>]+>", " ", brief_compact.delivered_part(row["brief_text"]))
        # captains_brief escapes dynamic text (&lt; &amp; ...); the tags are gone, so restore the
        # characters before the text is spoken.
        clean_text = html.unescape(clean_text)
        clean_text = re.sub(r"\s+", " ", clean_text).strip()
        if _layered_audio_on():          # BRIEF_LAYERED_V1_AUDIO (default off): spoken L1/L2/L6 script from the stored shadow, else the text above
            from intelligence.brief import layered_shadow
            clean_text = layered_shadow.audio_text_from_row(row) or clean_text

        tts_url = os.environ.get("KOKORO_SERVICE_URL") or os.environ.get("TTS_SERVICE_URL", "")
        tts_secret = os.environ.get("KOKORO_SERVICE_SECRET") or os.environ.get("TTS_SERVICE_SECRET", "")
        if not tts_url or not tts_secret:
            log.info("Brief audio pre-generation skipped — KOKORO_SERVICE_URL/KOKORO_SERVICE_SECRET (or TTS_SERVICE_URL/TTS_SERVICE_SECRET) not configured")
            return

        if quiet_delivery.is_quiet():
            quiet_delivery.record_suppressed("tts-kokoro", len(clean_text), detail=f"brief_type={brief_type}")
            return

        resp = requests.post(
            f"{tts_url.rstrip('/')}/api/tts/generate",
            headers={"X-TTS-Secret": tts_secret},
            json={"text": clean_text, "cache_key": f"brief-{row['id']}"},
            timeout=120,
        )
        resp.raise_for_status()
        log.info("Brief audio pre-generated and cached: brief_type=%s id=%s", brief_type, row["id"])
    except Exception as exc:  # noqa: BLE001 - best-effort audio pre-generation, already logged as non-blocking
        log.warning("Brief audio pre-generation failed (non-blocking): %s", exc)


def _morning_brief_job() -> None:
    global _morning_brief_sent_at
    from datetime import datetime, timezone

    from intelligence.captains_brief import send_brief

    log.info("Captain's morning brief job triggered")
    try:
        ok = send_brief("morning")
        _record_brief_delivery("morning", ok)
        if ok:
            _morning_brief_sent_at = datetime.now(timezone.utc).isoformat()
            log.info("Morning brief delivered")
            _record_heartbeat("captains_daily_briefs", "ok", detail="morning brief delivered")
            # Chief Engineer follow-up (.claude/skills/bot-reviews/fixes-2026-08-09/
            # monitoring-fixes.md): the "morning_brief" domain was seeded against
            # platform-runtime/proactive_scheduler.py's Slack-bot job, which has
            # been disabled (superseded) for 5+ weeks — this Telegram-based job is
            # the actual live morning-brief send today, so it also heartbeats the
            # legacy domain_key rather than leaving it permanently "never succeeded".
            _record_heartbeat("morning_brief", "ok", detail="morning brief delivered (via captains_brief/XO Telegram)")
            _pregenerate_brief_audio("morning")
        else:
            log.warning("Morning brief delivery failed")
            _record_heartbeat("captains_daily_briefs", "failed", error_message="morning brief delivery failed")
            _record_heartbeat("morning_brief", "failed", error_message="morning brief delivery failed")
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Morning brief job failed: %s", exc)
        _record_brief_delivery("morning", False)
        _record_heartbeat("captains_daily_briefs", "failed", error_message=str(exc))
        _record_heartbeat("morning_brief", "failed", error_message=str(exc))


def _record_brief_delivery(brief_type: str, ok: bool) -> None:
    """Tell the deadman whether this brief reached Telegram (the row is stored before the send). Never raises."""
    try:
        from intelligence import brief_reliability as br
        br.record_delivery(brief_type, br.brief_date_aest(), ok)
    except Exception as exc:  # noqa: BLE001 - observability only; must never affect the brief job
        log.warning("[brief-deadman] could not record delivery outcome: %s", exc)


def _brief_deadman_job() -> None:
    from intelligence import brief_reliability as br
    from intelligence import captains_brief as cb

    try:
        result = br.check_missed_brief(cb._sb_request, cb._send_telegram, br.brief_date_aest(), "morning")
        log.info("Brief deadman: %s", result)
    except Exception as exc:  # noqa: BLE001 - scheduled-job boundary; must never crash the shared scheduler
        log.error("Brief deadman job failed: %s", exc)


def _catch_up_send(cb) -> bool:
    ok = cb.send_brief("morning", catch_up=True)
    _record_brief_delivery("morning", ok)
    return ok


def _morning_catch_up_job() -> None:
    from intelligence import brief_reliability as br
    from intelligence import captains_brief as cb

    try:
        result = br.catch_up_morning(cb._sb_request, lambda: _catch_up_send(cb))
        log.info("Morning brief catch-up: %s", result)
        if result == "sent":
            _record_heartbeat("captains_daily_briefs", "ok", detail="morning brief delivered (startup catch-up)")
    except Exception as exc:  # noqa: BLE001 - scheduled-job boundary; must never crash the shared scheduler
        log.error("Morning brief catch-up failed: %s", exc)


def _midday_check_job() -> None:
    from intelligence.captains_brief import check_midday_signals, send_brief

    log.info("Midday signal check triggered")
    try:
        since = _morning_brief_sent_at
        if not since:
            # If morning brief timestamp unknown, use 06:00 UTC as baseline
            from datetime import datetime, timezone
            today = datetime.now(timezone.utc).strftime("%Y-%m-%dT06:00:00Z")
            since = today
        signals = check_midday_signals(since)
        if signals:
            log.info("Midday check: %d new signals — delivering update", len(signals))
            send_brief("midday", signals=signals)
            _pregenerate_brief_audio("midday")
        else:
            log.info("Midday check: no new significant signals — suppressing brief")
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged
        log.error("Midday check job failed: %s", exc)


def _eod_brief_job() -> None:
    from intelligence.captains_brief import send_brief

    log.info("EOD brief job triggered")
    try:
        ok = send_brief("eod")
        log.info("EOD brief %s", "delivered" if ok else "delivery failed")
        _record_heartbeat("captains_daily_briefs", "ok" if ok else "failed",
                           detail="eod brief" if ok else None,
                           error_message=None if ok else "eod brief delivery failed")
        if ok:
            _pregenerate_brief_audio("eod")
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("EOD brief job failed: %s", exc)
        _record_heartbeat("captains_daily_briefs", "failed", error_message=str(exc))


def _weekly_brief_job() -> None:
    from intelligence.captains_brief import send_brief

    log.info("Weekly brief job triggered")
    try:
        ok = send_brief("weekly")
        log.info("Weekly brief %s", "delivered" if ok else "delivery failed")
        _record_heartbeat("captains_daily_briefs", "ok" if ok else "failed",
                           detail="weekly brief" if ok else None,
                           error_message=None if ok else "weekly brief delivery failed")
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Weekly brief job failed: %s", exc)
        _record_heartbeat("captains_daily_briefs", "failed", error_message=str(exc))


def _knowledge_ops_brief_job() -> None:
    """USS-TJR-MSN-0207A: daily Knowledge Platform digest (review queue,
    failed/permanently-failed documents needing intervention, exclusions).
    Telegram only — no Slack routing for this pipeline's notifications."""
    from intelligence.captains_brief import send_brief

    log.info("Knowledge Platform brief job triggered")
    try:
        ok = send_brief("knowledge_ops")
        log.info("Knowledge Platform brief %s", "delivered" if ok else "delivery failed")
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged
        log.error("Knowledge Platform brief job failed: %s", exc)


def _daily_collection_job() -> None:
    """MSN-0200-P1F: Daily collection from all active sources in intelligence_source_registry.

    Runs at 06:00 AEST — collects from all 30+ registered sources (ACSC, BOM/Weatherzone,
    VicEmergency, Azure, AWS, ABC News, regulatory feeds, etc.), classifies + ranks each
    item, and writes new events to intelligence_events. Deduplication (by dedup_hash,
    canonical_url, and title+date) mirrors BriefGenerator.generate()'s pipeline — this
    job intentionally reuses that same collect -> classify -> filter -> rank -> save_event
    sequence rather than a bespoke one, since intelligence_store has no IntelligenceStore
    class / save_item() method (that combination never existed and silently crashed this
    job on every run since it was introduced).
    No LLM synthesis — that runs fortnightly via _brief_job().
    """
    from intelligence.brief import collection_handoff

    # PDB_P3_SINGLE_MORNING_COLLECTION: what this sweep collected and saved is handed to the morning brief. Off: does nothing.
    sweep = collection_handoff.Sweep()
    try:
        _run_daily_collection(sweep)
    finally:
        sweep.close()


def _run_daily_collection(sweep) -> None:
    log.info("Daily source collection triggered")
    from datetime import datetime, timedelta, timezone

    from intelligence.ingestion.collection_engine import collect_all, process_collected
    from intelligence.persistence import intelligence_store as store

    store = sweep.recording(store)
    try:
        items, health_records = collect_all()
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Daily collection job failed: %s", exc)
        _record_heartbeat("intelligence_collection", "failed", error_message=str(exc))
        return

    # 2026-09-02: heartbeat now fires as soon as per-source collection itself
    # succeeds, not after the slower downstream enrich/dedup/save pipeline
    # below. Deploys that restart this service mid-run (git pull + systemctl
    # restart during the 06:00-07:00 window) were killing the process before
    # it reached the old post-save heartbeat call, stranding the deadman's
    # switch (migration 0071, domain_key=intelligence_collection) on
    # yesterday's timestamp even though sources were collected fine.
    _record_heartbeat(
        "intelligence_collection", "ok",
        detail=f"sources={len(health_records)} items={len(items)}",
    )

    try:
        classified, ranked = process_collected(items, store, datetime.now(timezone.utc) - timedelta(days=1))
        _annotate_publisher_verification(ranked)

        # Phase A enrichment: source-tier + fuzzy near-dup clustering + 10-dim
        # heuristic scoring, persisted via save_event(..., phase_a=). Guarded —
        # falls back to the original plain-save loop so this critical job can
        # never be broken by Phase A logic.
        saved = 0
        try:
            from intelligence.ingestion.phase_a_enrichment import enrich_and_save
            _stats = enrich_and_save(ranked, store, shadow_mode=_SHADOW_MODE_SCORING)
            saved = _stats["canonical"] + _stats["duplicate"]
            log.info("Phase A enrichment: canonical=%d duplicate=%d failed=%d",
                     _stats["canonical"], _stats["duplicate"], _stats["failed"])
        except Exception as exc:  # noqa: BLE001 - best-effort enrichment path with an explicit plain-save fallback loop right below; already logged
            log.warning("Phase A enrichment failed; plain-save fallback: %s", exc)
            for event in ranked:
                try:
                    if store.save_event(event):
                        saved += 1
                except Exception as exc2:  # noqa: BLE001 - per-event save failure inside a fallback loop — one bad event must not abort the batch; already logged
                    log.warning("Event save failed (%s): %s", event.raw_title[:60], exc2)

        log.info(
            "Daily collection complete: sources_checked=%d items_collected=%d "
            "events_classified=%d events_saved=%d",
            len(health_records), len(items), len(classified), saved,
        )
        sweep.completed(items, health_records, classified, ranked)
    except Exception as exc:  # noqa: BLE001 - post-processing stage catch, collection heartbeat already recorded above (see comment); already logged
        # Collection heartbeat already recorded above — this stage is
        # classify/dedup/save, logged but not deadman's-switch-gated.
        log.error("Daily collection post-processing failed: %s", exc)
    _run_incident_alerts("daily_collection")


def _health_osint_weekly_fetch_job() -> None:
    """HEALTH_OSINT_IMPLEMENTATION.md Phase 4: Sunday 02:00 automated health
    signal fetch. Runs `tools/health-osint/health_signal_ingestion.py` as a
    subprocess rather than importing it directly — that directory has a
    hyphen in its name, which Python's import system can't resolve as a
    package segment (`import tools.health-osint...` is a syntax error), and
    the script already has a clean `main()` CLI entrypoint designed for
    exactly this invocation shape.

    Every signal this inserts lands suppressed + auto_ingest_reviewed=false
    (migrations 0141, 0143). 2026-08-22: the documented "Sunday 8-10pm human
    review window" never actually happened in practice — confirmed live,
    141 signals sat pending with 1 published and 3 rejected since this
    launched. Auto-curation now runs immediately after a successful fetch
    (same job, sequential — not a separate fixed-offset cron trigger, which
    could race if ingestion ran long) so the queue doesn't silently
    accumulate again. See health_signal_curation.py's own docstring: it
    only auto-decides the clear PUBLISH/REJECT cases and leaves genuinely
    ambiguous signals for a human at /health-osint-curation, never guesses.
    """
    log.info("Health OSINT weekly fetch triggered")
    try:
        import subprocess

        health_osint_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tools", "health-osint")
        ingest_script = os.path.join(health_osint_dir, "health_signal_ingestion.py")
        result = subprocess.run(
            [sys.executable, ingest_script],
            capture_output=True, text=True, check=False, timeout=600,
        )
        if result.returncode != 0:
            log.error("Health OSINT weekly fetch failed (exit %d): %s", result.returncode, result.stderr[-2000:])
            _record_heartbeat("health_osint_weekly_fetch", "failed", error_message=result.stderr[-500:])
            return  # don't curate off a fetch that failed
        log.info("Health OSINT weekly fetch: %s", result.stdout[-2000:])
        _record_heartbeat("health_osint_weekly_fetch", "ok", detail=result.stdout[-500:])

        # 8 Dec 2026 health incident: AI curation is suspended by Principal direction while collection continues. A
        # suspended step is recorded as skipped with an explicit reason, never as a successful curation run, and the
        # subprocess is not started. core/security/suspensions.py fails closed (unknown state = suspended).
        try:
            from core.security import suspensions
            curation_suspended = suspensions.is_suspended("health-signal-curation")
        except Exception:  # noqa: BLE001 - cannot establish the suspension state: treat as suspended
            curation_suspended = True
        if curation_suspended:
            log.info("Health OSINT auto-curation: suspended by Principal direction; not run")
            _record_heartbeat("health_osint_auto_curation", "skipped", detail="suspended by Principal direction (8 Dec 2026); collection completed, curation not run")
            return

        curation_script = os.path.join(health_osint_dir, "health_signal_curation.py")
        # --limit 100 (2026-09-06): tools/health/collect_health_signals.py was
        # just wired to set auto_ingested=true too (previously it never did,
        # so its output silently never reached this queue at all — see that
        # script's own comment). That surfaced a 2141-row backlog dating back
        # to 2025-09-02 sitting behind this same _pending() query. Unbounded,
        # a single run would try to LLM-classify the whole backlog inside
        # this 900s subprocess timeout — real risk of a timeout/failed
        # heartbeat or an LLM cost spike, and no human ever reviewed any of
        # it. Oldest-first ordering (health_signal_curation.py fix, same
        # commit) means this drains the backlog gradually across subsequent
        # weekly runs rather than starving it behind new arrivals.
        #
        # 2026-10-08: the 09-19 and 09-26 runs hit this 900s timeout, and the
        # TimeoutExpired fell through to the outer except below, which wrote
        # it as a health_osint_weekly_fetch failure — the fetch had already
        # succeeded and heartbeated ok. HQ Status maps that key to the Health
        # Discovery stage, so a supporting-job overrun read as Health
        # Intelligence "unavailable". Curation now has its own try and only
        # ever heartbeats its own key. --time-budget makes the script stop
        # cleanly (exit 0, partial counts) before this hard timeout; the hard
        # timeout stays as a backstop for a hung provider call.
        try:
            curation_result = subprocess.run(
                [sys.executable, curation_script, "--limit", "10", "--time-budget", "600"],
                capture_output=True, text=True, check=False, timeout=900,
            )
            if curation_result.returncode != 0:
                log.error("Health OSINT auto-curation failed (exit %d): %s", curation_result.returncode, curation_result.stderr[-2000:])
                _record_heartbeat("health_osint_auto_curation", "failed", error_message=curation_result.stderr[-500:])
            else:
                log.info("Health OSINT auto-curation: %s", curation_result.stdout[-2000:])
                _record_heartbeat("health_osint_auto_curation", "ok", detail=curation_result.stdout[-500:])
        except Exception as exc:  # noqa: BLE001 - curation is a supporting step after a fetch that already heartbeated ok; record against its own key only; already logged
            log.error("Health OSINT auto-curation failed: %s", exc)
            _record_heartbeat("health_osint_auto_curation", "failed", error_message=str(exc)[-500:])
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Health OSINT weekly fetch job failed: %s", exc)
        _record_heartbeat("health_osint_weekly_fetch", "failed", error_message=str(exc))


def _suppression_audit_job() -> None:
    """2026-08-22 gap-closure (Technical OSINT suppression audit — see
    tools/intelligence/suppression_audit.py's own docstring for the full
    investigation this came out of).

    Technical OSINT's intelligence_events has no human review queue for
    suppressed=true rows at all (unlike Health OSINT's health_signals /
    /health-osint-curation) — should_suppress() (intelligence/classification/
    filter.py) is fire-and-forget: it decides at classification time and
    nothing ever revisits that decision. A full curation UI+backend would
    not be a quick win (no existing queue to hook into). What's quick and
    real: a small daily LLM second-opinion pass over the two suppression
    reasons that involve actual content judgment (media_no_or_signal,
    media_source_low_relevance), restricted to events the pipeline's own
    operational_relevance score still rated >=0.5 — live-checked 2026-08-22,
    this sizes at ~24/day and surfaced genuine misses (e.g. a
    operational_relevance=1.0 data-breach story suppressed anyway).

    READ-ONLY against intelligence_events — never writes suppressed/
    suppression_reason. Logs AGREE/DISAGREE/UNCERTAIN verdicts to the
    existing audit_events table (category='intelligence_suppression_audit')
    for a human to review; never auto-unsuppresses anything.

    Run as a subprocess for the same reason as
    _health_osint_weekly_fetch_job (clean argparse CLI entrypoint, isolates
    this job's failures from the scheduler process) — 06:40 AEST, after
    daily collection (06:00) and content scoring (06:15) so the day's fresh
    suppressions are already written.
    """
    log.info("Suppression audit triggered")
    try:
        import subprocess

        script = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "tools", "intelligence", "suppression_audit.py"
        )
        result = subprocess.run(
            [sys.executable, script, "--days", "1"],
            capture_output=True, text=True, check=False, timeout=900,
        )
        if result.returncode != 0:
            log.error("Suppression audit failed (exit %d): %s", result.returncode, result.stderr[-2000:])
            _record_heartbeat("intelligence_suppression_audit", "failed", error_message=result.stderr[-500:])
            return
        log.info("Suppression audit: %s", result.stdout[-2000:])
        _record_heartbeat("intelligence_suppression_audit", "ok", detail=result.stdout[-500:])
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Suppression audit job failed: %s", exc)
        _record_heartbeat("intelligence_suppression_audit", "failed", error_message=str(exc))


# Categories treated as "critical status" for the intraday tier below —
# fast-moving status-page/outage-style feeds (statuspage.io-pattern RSS/Atom:
# Cloudflare, AWS, GitHub, Slack, Zoom, Telstra, TPG, NBN, etc.), not the
# slower editorial/regulatory sources the 06:00 daily sweep already covers.
_INTRADAY_STATUS_CATEGORIES = {"cloud_technology", "critical_infrastructure"}

# 2026-08-10 (Firecrawl production provisioning): sources kept to one fetch a
# day. Some render a client-side list through Firecrawl (credit-costing,
# scrape_adapter._FIRECRAWL_RENDER_SOURCE_NAMES). None is refetched after a
# 401/403/429 refusal. See
# intelligence/ingestion/firecrawl_client.py and
# .claude/skills/bot-reviews/fixes-2026-08-09/firecrawl-production-provisioning.md.
# These all sit in _INTRADAY_STATUS_CATEGORIES (critical_infrastructure /
# cloud_technology) and would otherwise get swept by THIS job every
# INTRADAY_STATUS_INTERVAL_MINUTES (default 180 -> ~8x/day) on top of the
# once-daily 06:00 _daily_collection_job sweep — 7 sources x 8x/day x 30
# would alone burn ~1,680 Firecrawl credits/month against a 1,000/month
# Free-plan hard cap. Explicitly excluded here so these sources are fetched
# ONLY once/day via _daily_collection_job's all-active-sources run — the
# cadence this mission's cost math was actually built against.
_FIRECRAWL_FETCH_SOURCE_NAMES = frozenset({
    "AEMO Market Notices",
    "Fastly Status",
    # 2026-11-24: ASIC's list is client-rendered and is read through Firecrawl (scrape_adapter._FIRECRAWL_RENDER_SOURCE_NAMES)
    "ASIC News Centre",
    "ASIC Enforcement Activity",
    "ASIC Consultations",               # forward-dated closing dates; client-rendered, 1 credit/day when activated
    "Optus National Outage Register",   # statutory register, client-rendered; 1 credit/day
    # 2026-11-24: oaic.gov.au 403s the production host's plain fetch; a refusal is final, so these fail until it changes
    "OAIC Breach Notifications",
    "OAIC Privacy Determinations & News",
    # 2026-11-24 (forward-sources-maint-2kq): planned-maintenance pages (inactive rows); once a day = ~30 credits/month each
    "ATO System Maintenance",
    "ATO ABR Scheduled Site Maintenance",
    "DVS Status Scheduled Outages",
})


# Seconds a missed 06:00 sweep may still start late (restart/deploy at the fire time). 3h: a restart at the fire
# time must be covered; after 09:00 the intraday sweeps have long covered the same feeds.
_DAILY_COLLECTION_MISFIRE_GRACE_SECONDS = 3 * 3600

# 2026-11-24: plain-RSS publishers outside category "media" that belong in the 90-minute media sweep. iTnews is
# category "cybersecurity", so only the 06:00 sweep fetched it (24h gap, items up to 33h late, e.g. the Vocus
# cable break). Zero cost: plain RSS, no Firecrawl. Matched by exact name (the registry row is not changed).
_INTRADAY_MEDIA_EXTRA_SOURCE_NAMES = frozenset({"iTnews"})


def _select_intraday_media_sources(sources: list) -> list:
    """Sources for the 90-minute media sweep: category 'media' plus the named extra RSS publishers."""
    return [
        s for s in sources
        if s.category == "media"
        or (s.source_name in _INTRADAY_MEDIA_EXTRA_SOURCE_NAMES and s.source_type == "rss")
    ]


def _excluding_firecrawl_fetch_sources(sources: list) -> list:
    return [
        s for s in sources
        if s.source_type != "downdetector" and s.source_name not in _FIRECRAWL_FETCH_SOURCE_NAMES
    ]


# ── 2026-08-10 tiered cadence (Captain decision 1, see
# .claude/skills/bot-reviews/fixes-2026-08-09/cadence-tiering-and-learned-threshold.md):
# the Big 4 Australian banks (NOT Bendigo/UBank) and the top 2 telcos (NOT
# TPG/Vodafone/NBN/small-ISPs) get checked more often during core business
# hours (07:00-19:00 AEST) — real-world outages matter most while people are
# actually trying to use these services. Exact names, confirmed live against
# intelligence_source_registry 2026-08-10 (see mission report for the query).
_PRIORITY_TIERED_SOURCE_NAMES = frozenset({
    "Downdetector AU — NAB",
    "Downdetector AU — ANZ Bank",
    "Downdetector AU — Commonwealth Bank",
    "Downdetector AU — Westpac",
    "Downdetector AU — Telstra",
    "Downdetector AU — Optus",
})

# Real quota math (see mission report for the full breakdown) — every 120
# minutes during the 12h business-hours window is 6 extra checks/day per
# source (7,9,11,13,15,17 relative to job start), NOT once/day like the
# other 13 Downdetector sources. Hourly was computed and rejected: it would
# add ~720 Firecrawl calls/month for Telstra+Optus alone on top of the
# ~224/month already committed, blowing past the 850 safe ceiling. 120 min
# leaves genuine headroom on both providers' budgets — this constant is the
# real, math-checked interval, not a placeholder.
# 2026-11-01: widened 120 -> 240 to cut Firecrawl spend (Telstra+Optus ticks
# 6/day -> 3/day inside the 12h window; ~360 -> ~180 credits/month).
_PRIORITY_TIERED_INTERVAL_MINUTES = 240
_PRIORITY_TIERED_WINDOW_START_HOUR = 7   # inclusive, Melbourne local time (Australia/Melbourne, DST-aware)
_PRIORITY_TIERED_WINDOW_END_HOUR = 19    # exclusive, Melbourne local time


def _within_priority_tiered_window(hour: int) -> bool:
    """Pure, directly-testable time-gate — see
    tests/test_downdetector_priority_cadence.py. 07:00-19:00 Melbourne local
    time (Australia/Melbourne — this platform's standard timezone since
    2026-10, DST-aware, same tz pulse_time.py uses). The window is the same
    12 hours as before, so the call budget is unchanged; it shifts by an
    hour in UTC terms when daylight saving starts or ends."""
    return _PRIORITY_TIERED_WINDOW_START_HOUR <= hour < _PRIORITY_TIERED_WINDOW_END_HOUR


def _priority_tiered_collection_job() -> None:
    """2026-08-10 (Captain decision 1): extra intraday checks for the 6
    priority Downdetector sources, ONLY during 07:00-19:00 AEST — outside
    that window they still get their existing once-daily check via
    _daily_collection_job, unchanged. Distinct from
    _intraday_status_collection_job (which explicitly excludes ALL
    downdetector-type sources, see _excluding_firecrawl_fetch_sources) —
    this job is scoped by exact source NAME to just these 6, not by
    category, so it has zero effect on the other 13 Downdetector sources or
    on any non-Downdetector source.

    Same collect -> classify -> dedup -> filter -> rank -> save_event
    pipeline every other collection job in this module uses (same dedup
    keys, so this can never double-save an event another job already
    collected today)."""
    from datetime import datetime as _datetime
    try:
        from zoneinfo import ZoneInfo
        hour = _datetime.now(ZoneInfo("Australia/Melbourne")).hour
    except Exception:  # noqa: BLE001 - defensive-only fallback, see comment above; already handled by falling back to host-local time
        # Defensive only — ZoneInfo("Australia/Melbourne") should never fail on a
        # supported Python; if it somehow does, fall back to host local time
        # rather than guessing UTC (this host is deployed/configured for
        # Melbourne time, so host-local is the closer approximation).
        hour = _datetime.now().hour  # noqa: DTZ005 - deliberate host-local-time fallback, see comment above
    if not _within_priority_tiered_window(hour):
        log.info(
            "Priority tiered collection skipped (outside 07:00-19:00 Melbourne, hour=%d)",
            hour,
        )
        return

    log.info("Priority tiered Downdetector collection triggered (hour=%d)", hour)
    try:
        from datetime import datetime, timedelta, timezone

        from intelligence.ingestion.collection_engine import (
            collect_all,
            process_collected,
        )
        from intelligence.persistence import intelligence_store as store

        all_sources = store.load_source_registry()
        sources = [s for s in all_sources if s.source_name in _PRIORITY_TIERED_SOURCE_NAMES]
        if not sources:
            log.warning(
                "Priority tiered collection: none of the 6 named sources are "
                "currently active in the registry"
            )
            return

        items, health_records = collect_all(sources=sources)

        classified, ranked = process_collected(items, store, datetime.now(timezone.utc) - timedelta(days=1))
        _annotate_publisher_verification(ranked)

        saved = 0
        try:
            from intelligence.ingestion.phase_a_enrichment import enrich_and_save
            _stats = enrich_and_save(ranked, store, shadow_mode=_SHADOW_MODE_SCORING)
            saved = _stats["canonical"] + _stats["duplicate"]
        except Exception as exc:  # noqa: BLE001 - best-effort enrichment path with an explicit plain-save fallback loop right below; already logged
            log.warning("Phase A enrichment failed on priority-tiered run; plain-save fallback: %s", exc)
            for event in ranked:
                try:
                    if store.save_event(event):
                        saved += 1
                except Exception as exc2:  # noqa: BLE001 - per-event save failure inside a fallback loop — one bad event must not abort the batch; already logged
                    log.warning("Event save failed (%s): %s", event.raw_title[:60], exc2)

        log.info(
            "Priority tiered collection complete: sources_checked=%d items_collected=%d "
            "events_classified=%d events_saved=%d",
            len(health_records), len(items), len(classified), saved,
        )
        _record_heartbeat(
            "downdetector_priority_tiered_collection", "ok",
            detail=f"sources={len(health_records)} items={len(items)} saved={saved}",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Priority tiered collection job failed: %s", exc)
        _record_heartbeat("downdetector_priority_tiered_collection", "failed", error_message=str(exc))
    _run_incident_alerts("priority_tiered_collection")


def _downdetector_threshold_recompute_job() -> None:
    """2026-08-10 (Captain decision 2): nightly recompute of the per-source
    Downdetector report-count threshold, replacing the old flat
    _REPORT_COUNT_FLOOR=150 constant. See
    intelligence/ingestion/downdetector_thresholds.py for the full
    bootstrap -> LLM-learned pipeline and its sanity guard. Runs at 05:00
    AEST — before _daily_collection_job (06:00) so the freshly recomputed
    thresholds are in force for the very next real collection cycle, and
    well clear of the 06:00-06:45 cluster of other daily jobs."""
    log.info("Downdetector threshold recompute job triggered")
    try:
        from intelligence.ingestion.downdetector_thresholds import recompute_all

        results = recompute_all()
        learned = sum(1 for r in results if r.threshold_source == "llm_learned")
        retained = sum(1 for r in results if r.threshold_source == "retained_previous")
        bootstrap = len(results) - learned - retained
        log.info(
            "Downdetector threshold recompute complete: %d source(s), %d LLM-learned, "
            "%d retained, %d on bootstrap/fallback default",
            len(results), learned, retained, bootstrap,
        )
        _record_heartbeat(
            "downdetector_threshold_recompute", "ok",
            detail=f"sources={len(results)} learned={learned} retained={retained} bootstrap={bootstrap}",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Downdetector threshold recompute job failed: %s", exc)
        _record_heartbeat("downdetector_threshold_recompute", "failed", error_message=str(exc))


def _emergency_alert_hub_job() -> None:
    """Emergency Alert Hub (migration 0174, intelligence/emergency_alerts.py)
    — polls the Tier 1 AU state/territory/national alert sources registered
    in alert_sources. Own module, own dedupe/lifecycle, own per-source
    heartbeats (not routed through collect_all/classify/rank — that pipeline
    is shaped for the ORI resilience-brief product, see the scope doc's §3
    for why this is a dedicated table+pipeline rather than reusing it)."""
    log.info("Emergency Alert Hub collection triggered")
    try:
        from intelligence.emergency_alerts import run_all
        results = run_all()
        log.info("Emergency Alert Hub collection complete: %s", results)
    except Exception:
        log.exception("Emergency Alert Hub collection failed")


def _emergency_alert_summary_job() -> None:
    """Emergency Alert Hub hourly summary email (migration 0177,
    intelligence/emergency_alert_summary.py) — LLM-synthesized summary of
    all currently active alerts, emailed via Resend. Only actually
    generates/sends when the active-alert set changed since the last run;
    see that module's docstring for the dedupe mechanism."""
    log.info("Emergency Alert Hub summary check triggered")
    try:
        from intelligence.emergency_alert_summary import run
        result = run()
        log.info("Emergency Alert Hub summary check complete: %s", result)
    except Exception:
        log.exception("Emergency Alert Hub summary job failed")


_continuous_paused_until: float | None = None
_CONTINUOUS_RETRY_SECONDS = 90 * 60


def _continuous_collection_job() -> None:
    """One tick of continuous collection (intelligence.ingestion.continuous): the sources that are due, through the same pipeline as every
    other collection job. Replaces the interval jobs for status and media sources while COLLECTION_CONTINUOUS_V1 is set."""
    global _continuous_paused_until
    if _continuous_paused_until is not None and time.monotonic() < _continuous_paused_until:
        return
    try:
        from intelligence import config
        from intelligence.ingestion import continuous
        from intelligence.persistence import intelligence_store as store

        # Downdetector keeps its own windowed job; Firecrawl-path sources keep their once-a-day budget.
        sources = _excluding_firecrawl_fetch_sources(store.load_source_registry())
        sources = [s for s in sources if s.source_name not in config.paused_source_names()]
        if not sources:                  # the registry read failed or returned nothing: say so rather than report a quiet tick
            raise RuntimeError("no sources from the registry")

        def save(ranked, target) -> tuple[int, int]:
            # publisher verification renders pages through Firecrawl; PDB_P3_CONTINUOUS_UNMETERED keeps it out of continuous ticks,
            # and what needed it is then not saved: a later sweep that can verify collects it again
            if os.environ.get("PDB_P3_CONTINUOUS_UNMETERED", "").strip().lower() not in ("1", "true", "yes", "on"):
                _annotate_publisher_verification(ranked)
            else:
                _hold_unverified(ranked)
            try:
                from intelligence.ingestion.phase_a_enrichment import enrich_and_save
                result = enrich_and_save(ranked, target, shadow_mode=_SHADOW_MODE_SCORING)
                return result["canonical"] + result["duplicate"], result["failed"]
            except Exception as exc:  # noqa: BLE001 - same plain-save fallback as the other collection jobs; already logged
                log.warning("Phase A enrichment failed on continuous tick; plain-save fallback: %s", exc)
            saved = lost = 0
            for event in ranked:
                try:
                    if target.save_event(event):
                        saved += 1
                    else:
                        lost += 1
                except Exception as exc:  # noqa: BLE001 - one bad event must not abort the batch; counted so its source is retried
                    log.warning("Event save failed (%s): %s", event.raw_title[:60], exc)
                    lost += 1
            return saved, lost

        try:
            stats = continuous.run_tick(store, sources, save)
        except (sqlite3.Error, OSError) as exc:
            # Without usable state a tick would refetch the same sources every time. Stand down for a while; the interval jobs it
            # replaced cover status and media meanwhile.
            log.exception("Continuous collection state unusable; running the interval jobs instead")
            continuous.set_aside_if_damaged(exc)
            _continuous_paused_until = time.monotonic() + _CONTINUOUS_RETRY_SECONDS
            _record_heartbeat("intraday_status_collection", "failed", error_message=f"continuous collection state: {exc}")
            _intraday_status_collection_job()
            _intraday_media_collection_job()
            return
        if not stats["due"]:
            return                       # nothing was due: leave the last real result standing
        log.info("Continuous collection tick: %s", stats)
        detail = (f"due={stats['due']} new={stats.get('new', 0)} stored={stats.get('stored', 0)} failed={stats.get('failed', 0)}"
                  f" unsaved_sources={stats.get('unsaved_sources', 0)}")
        broken = (stats.get("failed") == stats["due"] or (stats.get("unsaved_sources") and not stats.get("stored")))
        for key in ("intraday_status_collection", "intraday_media_collection"):
            _record_heartbeat(key, "failed" if broken else "ok", detail=detail, error_message=detail if broken else None)
        if stats.get("stored"):
            _run_incident_alerts("continuous_collection")
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Continuous collection tick failed: %s", exc)
        _record_heartbeat("intraday_status_collection", "failed", error_message=str(exc))


def _intraday_status_collection_job() -> None:
    """2026-08-09 gap-closure (real-time pickup): the 06:00 daily sweep gave
    up to ~24h lag even for wire-covered breaking stories, and nothing
    polled outage/status feeds more than once a day. No public
    unauthenticated Verizon/AT&T-class carrier feed could be found by
    live-checking obvious URL patterns (see migration/notes on the
    Telstra source) — this doesn't add new sources, it polls the ones
    already registered under the fast-moving categories far more often,
    using the exact same collect -> classify -> dedup -> filter -> rank ->
    save_event pipeline _daily_collection_job uses (same dedup keys, so
    running both on the same day never double-saves an event)."""
    log.info("Intraday status collection triggered")
    try:
        from datetime import datetime, timedelta, timezone

        from intelligence.ingestion.collection_engine import (
            collect_all,
            process_collected,
        )
        from intelligence.persistence import intelligence_store as store

        all_sources = store.load_source_registry()
        sources = [s for s in all_sources if s.category in _INTRADAY_STATUS_CATEGORIES]
        # Firecrawl-fetch-path sources are deliberately NOT in this sweep —
        # see _FIRECRAWL_FETCH_SOURCE_NAMES above (budget, not an oversight).
        excluded_count = len(sources)
        sources = _excluding_firecrawl_fetch_sources(sources)
        excluded_count -= len(sources)
        if excluded_count:
            log.info(
                "Intraday status collection: excluded %d Firecrawl-fetch-path source(s) "
                "(once-daily only, see _FIRECRAWL_FETCH_SOURCE_NAMES)", excluded_count,
            )
        if not sources:
            log.warning("Intraday status collection: no active sources in %s", _INTRADAY_STATUS_CATEGORIES)
            return

        items, health_records = collect_all(sources=sources)

        classified, ranked = process_collected(items, store, datetime.now(timezone.utc) - timedelta(days=1))
        _annotate_publisher_verification(ranked)

        saved = 0
        try:
            from intelligence.ingestion.phase_a_enrichment import enrich_and_save
            _stats = enrich_and_save(ranked, store, shadow_mode=_SHADOW_MODE_SCORING)
            saved = _stats["canonical"] + _stats["duplicate"]
        except Exception as exc:  # noqa: BLE001 - best-effort enrichment path with an explicit plain-save fallback loop right below; already logged
            log.warning("Phase A enrichment failed on intraday run; plain-save fallback: %s", exc)
            for event in ranked:
                try:
                    if store.save_event(event):
                        saved += 1
                except Exception as exc2:  # noqa: BLE001 - per-event save failure inside a fallback loop — one bad event must not abort the batch; already logged
                    log.warning("Event save failed (%s): %s", event.raw_title[:60], exc2)

        log.info(
            "Intraday status collection complete: sources_checked=%d items_collected=%d "
            "events_classified=%d events_saved=%d",
            len(health_records), len(items), len(classified), saved,
        )
        _record_heartbeat(
            "intraday_status_collection", "ok",
            detail=f"sources={len(health_records)} items={len(items)} saved={saved}",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Intraday status collection job failed: %s", exc)
        _record_heartbeat("intraday_status_collection", "failed", error_message=str(exc))
    _run_incident_alerts("intraday_status_collection")


def _intraday_media_collection_job() -> None:
    """2026-09-06 gap-closure (see registration comment above for the real
    coverage-gap finding this closes). Polls `media`-category (plain-RSS,
    zero Firecrawl cost) sources more often than the once-daily 06:00
    sweep, so a story that scrolls off a general news feed's item window
    between daily fetches still gets caught by a later intraday poll. Same
    collect -> classify -> dedup -> filter -> rank -> save_event pipeline
    every other collection job in this module uses (same dedup keys, so
    this can never double-save an event another job already collected
    today) — identical structure to _intraday_status_collection_job,
    scoped to a different category with no cost-budget exclusion needed."""
    log.info("Intraday media collection triggered")
    try:
        from datetime import datetime, timedelta, timezone

        from intelligence.ingestion.collection_engine import (
            collect_all,
            process_collected,
        )
        from intelligence.persistence import intelligence_store as store

        all_sources = store.load_source_registry()
        sources = _select_intraday_media_sources(all_sources)
        if not sources:
            log.warning("Intraday media collection: no active sources in category 'media'")
            return

        items, health_records = collect_all(sources=sources)

        classified, ranked = process_collected(items, store, datetime.now(timezone.utc) - timedelta(days=1))
        _annotate_publisher_verification(ranked)

        saved = 0
        try:
            from intelligence.ingestion.phase_a_enrichment import enrich_and_save
            _stats = enrich_and_save(ranked, store, shadow_mode=_SHADOW_MODE_SCORING)
            saved = _stats["canonical"] + _stats["duplicate"]
        except Exception as exc:  # noqa: BLE001 - best-effort enrichment path with an explicit plain-save fallback loop right below; already logged
            log.warning("Phase A enrichment failed on intraday media run; plain-save fallback: %s", exc)
            for event in ranked:
                try:
                    if store.save_event(event):
                        saved += 1
                except Exception as exc2:  # noqa: BLE001 - per-event save failure inside a fallback loop — one bad event must not abort the batch; already logged
                    log.warning("Event save failed (%s): %s", event.raw_title[:60], exc2)

        log.info(
            "Intraday media collection complete: sources_checked=%d items_collected=%d "
            "events_classified=%d events_saved=%d",
            len(health_records), len(items), len(classified), saved,
        )
        _record_heartbeat(
            "intraday_media_collection", "ok",
            detail=f"sources={len(health_records)} items={len(items)} saved={saved}",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Intraday media collection job failed: %s", exc)
        _record_heartbeat("intraday_media_collection", "failed", error_message=str(exc))
    _run_incident_alerts("intraday_media_collection")


def _health_mission_correlation_job() -> None:
    """Issue 17: Daily health-mission correlation computation.

    Correlates health metrics (pain, energy, sleep, CPAP, mood) with
    mission activity. Pure statistics, no LLM required. Results persisted
    to intelligence_health_correlations table.
    """
    log.info("Health-mission correlation job triggered")
    try:
        from intelligence.workflow.health_mission_correlation_workflow import (
            run_health_mission_correlation_job,
        )
        result = run_health_mission_correlation_job()
        log.info("Health-mission correlation complete: status=%s n_health=%d n_missions=%d",
                 result.get('status'), result.get('n_health_entries', 0), result.get('n_mission_days', 0))
        _record_heartbeat("health_mission_correlation", "ok", detail=result.get('status'))
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Health-mission correlation job failed: %s", exc)
        _record_heartbeat("health_mission_correlation", "failed", error_message=str(exc))


def _adhd_nudge_job() -> None:
    """Adaptive Follow-Through Engine: mode-aware (gentle/normal/persistent/
    deadline/waiting) resurfacing of personal_tasks via Telegram, gated by
    capacity state, quiet hours, and a daily send cap. Replaces
    task_nudge_scheduler.py's SQLite-rate-limited fixed rule (Issue 26) —
    that module is left in place, unused, for rollback; see
    intelligence/adhd/follow_through_engine.py's module docstring."""
    log.info("ADHD task nudge job triggered")
    try:
        from intelligence.adhd.follow_through_engine import run_follow_through_pass
        result = run_follow_through_pass()
        log.info("ADHD task nudge complete: checked=%d nudged=%d errors=%d",
                 result.get('checked', 0), result.get('nudged', 0), len(result.get('errors', [])))
        _record_heartbeat("adhd_task_nudge", "ok", detail=f"nudged={result.get('nudged', 0)}")
        _record_heartbeat("follow_through_engine", "ok", detail=f"nudged={result.get('nudged', 0)}")
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("ADHD task nudge job failed: %s", exc)
        _record_heartbeat("adhd_task_nudge", "failed", error_message=str(exc))
        _record_heartbeat("follow_through_engine", "failed", error_message=str(exc))


def _google_tasks_sync_job() -> None:
    """Calls the portal's /api/google-tasks/sync — pushes locally-changed
    personal_tasks rows to Google Tasks, pulls new/completed tasks back.
    Skipped cleanly (not an error) if LCARS_PORTAL_URL/BOT_API_SECRET
    aren't configured yet, or if Google isn't connected (409 from the
    route) — both are expected states before the Captain finishes setup,
    not failures worth a heartbeat 'failed' entry."""
    portal_url = os.environ.get("LCARS_PORTAL_URL", "").rstrip("/")
    secret = os.environ.get("BOT_API_SECRET", "")
    if not portal_url or not secret:
        log.info("Google Tasks sync skipped — LCARS_PORTAL_URL/BOT_API_SECRET not configured")
        _record_heartbeat(
            "google_tasks_sync", "skipped",
            detail="LCARS_PORTAL_URL/BOT_API_SECRET not configured",
        )
        return

    if quiet_delivery.is_quiet():
        quiet_delivery.record_suppressed("google-tasks-sync", 0, detail="POST /api/google-tasks/sync")
        return

    log.info("Google Tasks sync job triggered")
    try:
        import requests
        resp = requests.post(
            f"{portal_url}/api/google-tasks/sync",
            headers={"X-Bot-Secret": secret},
            timeout=30,
        )
        if resp.status_code == 409:
            log.info("Google Tasks sync skipped — Google not connected yet")
            _record_heartbeat("google_tasks_sync", "skipped", detail="Google not connected")
            return
        resp.raise_for_status()
        body = resp.json()
        log.info(
            "Google Tasks sync complete: pushed=%d pulled=%d completions_synced=%d errors=%d",
            body.get("pushed", 0), body.get("pulled", 0),
            body.get("completionsSynced", 0), len(body.get("errors", [])),
        )
        _record_heartbeat(
            "google_tasks_sync", "ok",
            detail=f"pushed={body.get('pushed', 0)} pulled={body.get('pulled', 0)}",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Google Tasks sync job failed: %s", exc)
        _record_heartbeat("google_tasks_sync", "failed", error_message=str(exc))


def _content_scoring_job() -> None:
    """MSN-0202: Score recent intelligence_events for content relevance.

    Runs at 06:15 AEST daily (after daily collection at 06:00).
    Idempotent — safe to re-run; upserts on event_id_text.
    Gated by CONTENT_INTEL_PUSH_ENABLED=1.
    """
    log.info("Content intelligence scoring job triggered")
    try:
        from intelligence.content_intelligence_service import ContentIntelligenceService
        svc = ContentIntelligenceService()
        written = svc.score_and_persist(days=7)
        log.info("Content intelligence scoring complete: %d signals written", written)
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged
        log.error("Content intelligence scoring failed: %s", exc)


def _evolved_insight_generation_job() -> None:
    """USS-TJR-MSN-0329 Phase 5 follow-up (2026-08-10): schedule Cognitive
    Core insight generation instead of leaving it manual-only.

    assemble_evolved_captain_brief() previously only ran when a human
    clicked "Generate New Insights" on Captain's Chair (lcars-portal
    CaptainIntelligencePanel.tsx) — insight_outcomes sat at 3 rows total
    after weeks, nowhere near MSN-0329's >=20-row observation-period gate,
    purely because nothing prompted anyone to click it. Calls the same
    function in-process — no HTTP hop through context-service.py, which
    exists so Vercel's Node runtime can fetch() it, not for this daemon —
    mirroring _attention_evaluation_job's poll_events() reuse above.
    Persistence to insight_outcomes happens inside
    assemble_evolved_captain_brief() itself via record_insight().

    Interval via CAPTAIN_INSIGHT_INTERVAL_MINUTES (default 240 = 4x/day):
    conservative given each run is a real LLM synthesis (model router
    call), observed 50-260s per the manual-button path's own comments.
    Clears the 20-row gate in under a week without the runaway cost of
    running it at the same 10-minute cadence as the much cheaper
    continuous_attention_evaluation job above.
    """
    log.info("Evolved Captain Intelligence insight generation triggered")
    try:
        from core.platform.captain_brief_evolution import assemble_evolved_captain_brief
        from core.platform.event_bus import poll_events

        events = poll_events(limit=200)
        doc = assemble_evolved_captain_brief(events)
        insight_count = len(doc.insights or [])
        log.info(
            "Evolved insight generation: %d event(s) evaluated, %d insight(s) persisted",
            len(events), insight_count,
        )
        _record_heartbeat(
            "evolved_captain_insight_generation", "ok",
            detail=f"{insight_count} insight(s) from {len(events)} events",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Evolved insight generation job failed: %s", exc)
        _record_heartbeat("evolved_captain_insight_generation", "failed", error_message=str(exc))


def _attention_evaluation_job() -> None:
    """USS-TJR-MSN-0339 WP3: autonomous Attention Engine evaluation.

    MSN-0338 Gap #5 — evaluate_batch()/evaluate_event() were only ever
    invoked from inside a manual LCARS/Slack '/brief' click, so a signal
    only ever got classified if a human happened to ask. This job removes
    that dependency: it runs unattended on ATTENTION_EVAL_INTERVAL_MINUTES.

    Polls the same core_events Event Bus WP2's dispatcher reads and
    dispatches anything reaching INTERRUPT_NOW. Safe to poll the same
    recent window every run without re-notifying — dispatch_interrupt_now()
    only acts on events still core_events.status="new"; anything already
    "acknowledged" (by this job or a manual /brief run) is silently
    skipped, which is also what keeps duplicate-evaluation harmless:
    evaluate_batch()/evaluate_event() are pure functions with no side
    effects, so re-evaluating an already-seen event produces the same
    AttentionDecision and writes nothing.

    Lower categories (can_be_delayed/should_be_summarised/should_be_
    aggregated) are deliberately not pushed here — WP3's scope is
    autonomous *evaluation*, not a second push channel for non-urgent
    categories. They stay visible whenever a brief is next composed,
    which WP2 already made lossless for interrupt-worthy items via
    daily_brief.py's render fix.

    Threshold values (AttentionThresholds) are untouched — this only
    changes *when* evaluation runs, per this mission's own governing rule;
    MSN-0329's Operational Observation Period still gates any future
    tuning.
    """
    log.info("Autonomous Attention Engine evaluation triggered")
    try:
        from core.platform.captain_brief_orchestrator import (
            assemble_captain_brief_document,
        )
        from core.platform.event_bus import CAPTAIN_BRIEF_COLUMNS, poll_events
        from core.platform.interrupt_dispatcher import dispatch_interrupt_now

        # Runs every ATTENTION_EVAL_INTERVAL_MINUTES (default 10 = 144x/day).
        # assemble_captain_brief_document()/attention_engine/interrupt_dispatcher
        # only ever read these columns from each event — never the
        # linked_entities/linked_missions/linked_documents jsonb arrays
        # (those only matter to the evolved-brief path below, which reuses
        # understanding_engine). At this cadence, select("*") re-transfers
        # those arrays on every one of 144 runs/day for zero benefit.
        #
        # `recommended_action` MUST stay in this list: it's how
        # captain_brief_contract.recommendation_from_event() gives every
        # INTERRUPT_NOW item real content. Omitting it (as this list
        # previously did) doesn't just drop a nice-to-have — it silently
        # breaks interrupt_dispatcher.py's own `item.recommendation.description
        # if item.recommendation else item.reason` fallback, so every push
        # this job sends falls through to `item.reason`, the Attention
        # Engine's bare threshold formula ("importance=90 >= 75 AND
        # confidence=80 >= 70") — a real Telegram symptom this job alone
        # produces every ATTENTION_EVAL_INTERVAL_MINUTES, since commands/
        # brief.py's manual '/brief' path polls with columns="*" and never
        # hit this gap.
        events = poll_events(limit=200, columns=CAPTAIN_BRIEF_COLUMNS)
        doc = assemble_captain_brief_document(events)
        if not doc.interrupt_now:
            log.info("Attention evaluation: %d event(s) evaluated, 0 interrupt_now", len(events))
            return
        results = dispatch_interrupt_now(events, doc.interrupt_now)
        dispatched = sum(1 for r in results if r.ok)
        log.info(
            "Attention evaluation: %d event(s) evaluated, %d interrupt_now, %d dispatched",
            len(events), len(doc.interrupt_now), dispatched,
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged
        log.error("Attention evaluation job failed: %s", exc)


def _attention_drill_job() -> None:
    """2026-08-22: weekly Attention Engine drill — a health-check, NOT a real
    intelligence job. See core/platform/attention_drill.py's module docstring
    for the full diagnosis: `interrupt_now`'s thresholds are correct and have
    simply never been crossed by real data, which means the
    interrupt_dispatcher -> Telegram pipeline built for it (WP2, above) has
    never once been exercised end to end. Runs `attention_drill.run_drill()`
    with real dispatch — this sends one real, clearly [DRILL]-labelled
    Telegram message to the Captain each week; that is the intended
    behaviour, confirming the pipe is still alive, not a bug to suppress.
    """
    log.info("Attention Engine weekly drill triggered (pipeline health-check, not real intelligence)")
    try:
        from core.platform.attention_drill import run_drill

        result = run_drill(dispatch=True)
        dispatched_ok = any(r.ok for r in result["dispatch_results"])
        log.info(
            "Attention drill: category=%s dispatched_ok=%s",
            result["category"], dispatched_ok,
        )
        _record_heartbeat(
            "attention_engine_drill",
            "ok" if dispatched_ok else "failed",
            detail=f"category={result['category']}",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Attention drill job failed: %s", exc)
        _record_heartbeat("attention_engine_drill", "failed", error_message=str(exc))


def _judgements_job() -> None:
    """Daily PDB judgement cycle (evaluation product only). Never raises into the scheduler."""
    try:
        from intelligence.judgements import run_live

        run_live()
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary - a job must never crash the shared APScheduler process
        log.error("PDB judgements job failed: %s", exc)


def _credential_expiry_job() -> None:
    """Daily credential expiry check (30/14/7/1-day warnings). Never raises into the scheduler."""
    try:
        from core.platform.credential_expiry import run_check

        run_check()
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary - a job must never crash the shared APScheduler process
        log.error("credential expiry job failed: %s", exc)


def _validation_suite_job() -> None:
    """USS-TJR-MSN-0339 WP5: daily run of the Operational Intelligence
    Validation Suite (intelligence/validation_suite.py). A failed case is
    itself an INTERRUPT_NOW-class event about the pipeline's own health —
    dispatched via WP2's notification_service.notify() (the same delivery
    path WP2 restored), not a sixth notification mechanism, per the
    suite's own design doc §4.
    """
    log.info("Operational Intelligence Validation Suite triggered")
    try:
        from core.platform.notification_service import Severity, Transport, notify
        from intelligence.validation_suite import run_suite

        report = run_suite()
        passed = sum(r.passed for r in report.results)
        log.info("Validation suite: %d/%d cases passed", passed, len(report.results))
        if report.all_passed:
            return
        failed_names = ", ".join(r.case_name for r in report.failed)
        log.error("Validation suite regression: %s", failed_names)
        notify(
            report.render(),
            title=f"Validation suite regression — {len(report.failed)} case(s) failed",
            severity=Severity.CRITICAL,
            template="alert",
            transport=Transport.TELEGRAM,
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged
        log.error("Validation suite job failed: %s", exc)


def _brief_qa_nightly_job() -> None:
    """Nightly QA pre-screen for briefs sitting in IN_REVIEW status.

    Runs at 02:00 AEST daily. Scores every brief in IN_REVIEW and automatically
    advances passing briefs to QA_PASSED. RED briefs always require human review
    regardless of score.
    """
    log.info("Brief QA pre-screen job triggered")
    try:
        from intelligence.audit.brief_qa_agent import run_nightly
        from intelligence.workflow.repository import SupabaseRepository

        repo = SupabaseRepository()
        results = run_nightly(repo, dry_run=False, actor="system")

        passed = sum(1 for r in results if r.get("passed"))
        failed = sum(1 for r in results if not r.get("passed") and "error" not in r)
        errors = sum(1 for r in results if "error" in r)

        log.info("Brief QA nightly: %d passed, %d failed, %d errors", passed, failed, errors)
        _record_heartbeat("brief_qa_agent_nightly", "ok",
                         detail=f"passed={passed} failed={failed} errors={errors}")
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Brief QA nightly job failed: %s", exc)
        _record_heartbeat("brief_qa_agent_nightly", "failed", error_message=str(exc))


def _source_fidelity_audit_job() -> None:
    """Daily source fidelity audit — measure signal-to-noise across all sources.

    Runs at 06:45 AEST daily (after collection at 06:00 and validation at 06:30).
    Generates metrics on source health and flags degraded or stale sources.
    Results are recorded in heartbeat for visibility in the Workbench.
    """
    log.info("Source fidelity audit job triggered")
    try:
        from intelligence.audit.source_fidelity import source_fidelity_report

        report = source_fidelity_report(days=30)
        summary = report.get("summary", {})

        total_sources = report.get("total_sources", 0)
        high_value = len(summary.get("high_value_sources", []))
        low_value = len(summary.get("low_value_sources", []))
        degraded = len(summary.get("degraded_sources", []))

        log.info(
            "Source fidelity audit complete: %d total sources, %d high-value, "
            "%d low-value, %d degraded",
            total_sources, high_value, low_value, degraded,
        )
        _record_heartbeat(
            "source_fidelity_audit", "ok",
            detail=f"sources={total_sources} high={high_value} low={low_value} degraded={degraded}",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Source fidelity audit job failed: %s", exc)
        _record_heartbeat("source_fidelity_audit", "failed", error_message=str(exc))


def _episodic_memory_decay_job() -> None:
    """Weekly decay pass for episodic memory (research_memory table).

    Deletes research_memory rows that:
    - were created more than 90 days ago
    - have never been reused (reuse_count = 0)
    - completed successfully (execution_status = 'success')

    Any memory that has been recalled at least once is preserved regardless of
    age. The intent is to shed low-signal research noise while retaining any
    insight that proved useful enough to recall.

    Runs Sunday 03:00 AEST — registered in _start_scheduler() via CronTrigger.
    Logs the count of deleted rows for observability.
    """
    log.info("Episodic memory decay job triggered")
    try:
        from tools.supabase.client import CommanderSupabaseClient

        client = CommanderSupabaseClient()
        raw = client.raw_client
        if raw is None:
            log.info("Episodic memory decay: Supabase unavailable, skipping")
            _record_heartbeat("episodic_memory_decay", "skipped", detail="Supabase unavailable")
            return

        # PostgREST filter: created_at < now() - interval '90 days', reuse_count = 0,
        # execution_status = 'success'. lt() with an ISO timestamp achieves the
        # interval comparison; PostgreSQL coerces the string to timestamptz.
        from datetime import datetime, timedelta
        from datetime import timezone as _tz

        cutoff = (datetime.now(_tz.utc) - timedelta(days=90)).isoformat()
        delete_result = (
            raw.table("research_memory")
            .delete()
            .lt("created_at", cutoff)
            .eq("reuse_count", 0)
            .eq("execution_status", "success")
            .execute()
        )
        deleted_count = len(delete_result.data or [])
        log.info("Episodic memory decay: deleted %d zero-reuse rows older than 90 days", deleted_count)
        _record_heartbeat(
            "episodic_memory_decay", "ok",
            detail=f"deleted={deleted_count} cutoff={cutoff[:10]}",
        )
    except Exception as exc:  # noqa: BLE001 - top-level scheduled-job boundary — a job must never crash the shared APScheduler process; already logged + heartbeat-recorded
        log.error("Episodic memory decay job failed: %s", exc)
        _record_heartbeat("episodic_memory_decay", "failed", error_message=str(exc))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OR Intelligence Scheduler")
    parser.add_argument("--once",  action="store_true", help="Run one brief now and exit")
    parser.add_argument("--sync-once", action="store_true",
                        help="Run one incremental ORI GitHub brief sync now and exit")
    parser.add_argument("--test",  action="store_true", help="Run with 3-day period (smoke test)")
    parser.add_argument("--json",  action="store_true", help="Output brief as JSON to stdout")
    parser.add_argument("--days",  type=int, default=None, help="Override period in days")
    args = parser.parse_args()

    if args.test:
        brief = run_once(period_days=args.days or 3, trigger="test")
        if args.json:
            _brief_to_stdout(brief)
        else:
            log.info("Test brief complete: risk=%s events=%d narrative=%s",
                     brief.overall_risk, brief.events_included, brief.narrative_available)
        sys.exit(0)

    if args.sync_once:
        stats = run_github_sync()
        log.info("ORI GitHub sync done: imported=%s events_saved=%s",
                 stats.get("briefs_imported"), stats.get("events_saved"))
        sys.exit(0)

    if args.once:
        brief = run_once(period_days=args.days, trigger="on_demand")
        if args.json:
            _brief_to_stdout(brief)
        else:
            log.info("Brief complete: risk=%s events=%d narrative=%s provider=%s",
                     brief.overall_risk, brief.events_included,
                     brief.narrative_available, brief.provider_used)
        sys.exit(0)

    # Default: run scheduler daemon
    _start_scheduler()
