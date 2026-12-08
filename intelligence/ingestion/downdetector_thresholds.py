"""
Downdetector Australia — LLM-learned per-source report-count threshold.

Captain's direction 2026-08-10, replacing downdetector_adapter.py's flat
`_REPORT_COUNT_FLOOR = 150` constant: "it needs to be learned on the LLM
... as it's hard to set a floor per provider" — see
.claude/skills/bot-reviews/fixes-2026-08-09/cadence-tiering-and-learned-threshold.md
for the full design writeup and
.claude/skills/bot-reviews/fixes-2026-08-09/chief-engineer-intelligence-pipeline-review.md
Finding 4 for why a single global constant was flagged as a real risk
(banking/government quiet-day baselines are 5-10x lower in absolute terms
than telecom's, so a telecom-derived floor may be too high to ever fire for
a genuine, proportionally severe bank/government outage).

Pipeline (see intelligence/scheduler.py::_downdetector_threshold_recompute_job,
nightly):
  1. Pull real observation history for a source from downdetector_baseline_history
     (every real Downdetector fetch logs there — see
     DowndetectorAdapter.collect()/_log_observation() — regardless of
     whether the push-alert gate passed).
  2. Cold-start / bootstrap: fewer than _MIN_HISTORY_DAYS distinct days of
     real observations -> use the sector bootstrap default, explicitly
     logged and persisted as such (threshold_source =
     'bootstrap_default_insufficient_history'). Nothing real to learn from
     yet.
  3. Otherwise: summarise the real history (quiet-day report-count
     distribution + any known 'problems'-tier spike events) and derive the
     threshold with a deterministic rule (_rule_threshold; 8 Dec 2026, it
     replaced an LLM call that never succeeded on this CPU-only host).
  4. Sanity-guard the result: reject <= 0, reject <= the highest real
     quiet-day count ever seen (would misfire on ordinary days), reject an
     absurdly high number relative to real historical evidence. A rejected
     value falls back to the bootstrap default, logged with why.
  5. Persist the result (bootstrap or learned, either way explicit about
     which) to downdetector_learned_thresholds — downdetector_adapter.py's
     get_report_count_floor() reads this table (short-TTL cached) instead
     of the old flat constant.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

# ─── Bootstrap defaults (cold-start, per sector) ───────────────────────────
# Judgment call, disclosed in the mission report: telecom keeps the one
# evidence-grounded number this platform actually has (Telstra's real
# 2026-07-07/08 outage — see downdetector_adapter.py's module docstring:
# 230-354 peak reports during the real event vs. a 1-42 quiet baseline).
# banking/government get a LOWER interim default than telecom's, not a copy
# of it — Chief Engineer's review (Finding 4) found live quiet-day
# baselines for these sectors are 5-10x lower in absolute terms (NAB/ANZ/
# Westpac ~3, Centrelink/myID ~1-2, vs. Telstra ~34), so a genuine bank/
# government outage producing the SAME *relative* spike Telstra's did
# (6-10x baseline) would plausibly peak around 20-70 reports — nowhere near
# 150. These interim defaults are not themselves evidence-grounded the way
# 150 is; they exist purely so day-one behaviour for these sectors isn't
# strictly worse than the old flat constant, until real accumulated history
# lets the LLM learn a proper per-source number (see _MIN_HISTORY_DAYS).
_BOOTSTRAP_DEFAULTS: dict[str, int] = {
    "telecom": 150,
    "banking": 30,
    "government": 20,
    # 2026-08-10 (coverage expansion round 2): energy retailers (Origin,
    # AGL, EnergyAustralia). Live quiet-baseline check at registration time
    # (all 3, single snapshot): 2 reports each — same low order of magnitude
    # as government's observed ~1-2, well below banking's ~3. Same
    # proportional-spike reasoning as banking/government (a genuine outage
    # producing Telstra's real ~6-10x baseline ratio would plausibly land
    # 12-20 on a baseline of 2) — set to match government's interim default
    # rather than inventing a fifth number from a single snapshot per
    # company. Same caveat as banking/government: not itself
    # evidence-grounded the way telecom's 150 is; exists so day-one
    # behaviour isn't worse than doing nothing, until real accumulated
    # history (downdetector_baseline_history) lets the LLM learn a proper
    # per-source number.
    "energy": 20,
    "other": 150,
}


def bootstrap_default(sector: str) -> int:
    return _BOOTSTRAP_DEFAULTS.get(sector, _BOOTSTRAP_DEFAULTS["other"])


# ─── Cold-start / history-sufficiency ──────────────────────────────────────
# Judgment call, disclosed: 21 distinct calendar days of real observations —
# the middle of the 14-30 day range the mission brief itself suggested as
# reasonable. Distinct DAYS, not raw observation rows: the 6 tiered-cadence
# priority sources (scheduler.py's _priority_tiered_collection_job) can
# accumulate 10+ rows in a single day, and a threshold learned from one
# unusually busy/quiet day's repeated samples would not be a real baseline.
_MIN_HISTORY_DAYS = 21

# Sanity-guard bounds (never trust the LLM's number blind for a gate that
# decides whether a real Telegram push fires). Judgment call, disclosed:
# with a real observed spike in history, allow up to 3x the highest real
# spike ever seen — generous margin for a genuinely bigger future event,
# without accepting an arbitrary LLM number. With NO real spike ever
# observed for this source (the common/expected case — real outages are
# rare), cap at 20x the higher of the real quiet-day max or the sector
# bootstrap default, so a source with a near-zero quiet baseline doesn't
# get an unreasonably tiny ceiling either.
_SANITY_SPIKE_MULTIPLIER = 3
_SANITY_NO_SPIKE_MULTIPLIER = 20

# How long a previously learned threshold may stand in for a calibration that
# cannot be redone. A retained row is left untouched, so its computed_at keeps
# the age of the last real calibration.
_RETAINED_MAX_AGE_DAYS = 30


# In-memory result marker only; never persisted (migration 0121 constrains the stored values).
RETAINED = "retained_previous"


@dataclass(frozen=True)
class HistorySummary:
    distinct_days: int
    quiet_count: int
    quiet_min: int | None
    quiet_max: int | None
    quiet_mean: float | None
    quiet_p95: int | None
    spike_events: list[dict]        # [{"observed_at": ..., "report_count": ...}]
    spike_max: int | None


@dataclass(frozen=True)
class ThresholdResult:
    source_name: str
    sector: str
    threshold_value: int
    threshold_source: str     # see migration 0121's CHECK constraint for the 4 legal values
    reasoning: str | None
    history_days_used: int
    llm_provider: str | None = None


def summarize_history(observations: list[dict]) -> HistorySummary:
    """Pure function — separated from I/O so it's directly unit-testable
    against synthetic data (no live Supabase/LLM call required). Splits
    observations into 'quiet' (status != 'problems', i.e. the vast majority
    — this is what a per-source baseline distribution actually is) and
    'spike' (status == 'problems', a genuine historical event this source's
    own gate would have fired on, given the threshold in force at the time)
    buckets. Each observation dict is expected to have 'status',
    'report_count' (nullable), and 'observed_at' (ISO-8601 string) keys —
    the shape of a downdetector_baseline_history row."""
    distinct_days = len({_date_key(o) for o in observations})

    quiet_counts = sorted(
        o["report_count"] for o in observations
        if o.get("status") != "problems" and o.get("report_count") is not None
    )
    spikes = [
        {"observed_at": o.get("observed_at"), "report_count": o.get("report_count")}
        for o in observations
        if o.get("status") == "problems" and o.get("report_count") is not None
    ]
    spike_counts = [s["report_count"] for s in spikes]

    return HistorySummary(
        distinct_days=distinct_days,
        quiet_count=len(quiet_counts),
        quiet_min=quiet_counts[0] if quiet_counts else None,
        quiet_max=quiet_counts[-1] if quiet_counts else None,
        quiet_mean=(sum(quiet_counts) / len(quiet_counts)) if quiet_counts else None,
        quiet_p95=_percentile(quiet_counts, 95) if quiet_counts else None,
        spike_events=spikes,
        spike_max=max(spike_counts) if spike_counts else None,
    )


def _date_key(observation: dict) -> str:
    raw = observation.get("observed_at") or ""
    return raw[:10] if len(raw) >= 10 else raw


def _percentile(sorted_values: list[int], pct: int) -> int:
    if not sorted_values:
        return 0
    k = (len(sorted_values) - 1) * (pct / 100)
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return sorted_values[f]
    return round(sorted_values[f] + (sorted_values[c] - sorted_values[f]) * (k - f))


# ─── LLM recommendation ─────────────────────────────────────────────────────

# 8 Dec 2026 (Principal: minimum viable AI estate): the threshold is derived by a deterministic rule from the
# statistics summarize_history() already computes. The former LLM call never succeeded on this CPU-only host (60 s
# timeouts, cool-downs) and only ever picked one integer from these same numbers; the sanity guard is unchanged.
RULE_LEARNED = "rule_learned"
RULE_PROVIDER = "deterministic-rule-v1"
_LEARNED_SOURCES = frozenset({"llm_learned", RULE_LEARNED})
_RULE_QUIET_MAX_FACTOR = 2      # at least double the busiest ordinary day
_RULE_QUIET_P95_FACTOR = 3      # and three times the typical high ordinary day
_RULE_MIN_MARGIN = 10           # and never within 10 reports of the busiest ordinary day
_RULE_SPIKE_FRACTION = 0.8      # with a real incident on record, sit at or below 80% of the largest one


def _rule_threshold(summary: HistorySummary) -> tuple[int | None, str | None, str | None]:
    """Deterministic threshold from the quiet-day distribution and any real incidents. Returns
    (threshold_or_None, provider, reasoning); None only when there is no quiet-day count to reason from."""
    if not summary.quiet_count or summary.quiet_max is None or summary.quiet_p95 is None:
        return None, None, None
    quiet_max, p95 = summary.quiet_max, summary.quiet_p95
    value = max(quiet_max * _RULE_QUIET_MAX_FACTOR, p95 * _RULE_QUIET_P95_FACTOR, quiet_max + _RULE_MIN_MARGIN)
    reasoning = (f"rule: max({_RULE_QUIET_MAX_FACTOR}x quiet max {quiet_max}, {_RULE_QUIET_P95_FACTOR}x quiet p95 {p95}, "
                 f"quiet max + {_RULE_MIN_MARGIN}) = {value}")
    if summary.spike_max:
        ceiling = int(summary.spike_max * _RULE_SPIKE_FRACTION)
        if value > ceiling:
            value = max(quiet_max + 1, ceiling)
            reasoning += f"; held at {value} (80% of the largest real incident {summary.spike_max}, above quiet max)"
    return value, RULE_PROVIDER, reasoning


# ─── Sanity guard ────────────────────────────────────────────────────────────

def sanity_check(
    candidate: int | None, summary: HistorySummary, bootstrap: int,
) -> tuple[bool, str]:
    """Never trust the LLM's recommendation blind for a gate that decides
    whether a real Telegram push fires. Returns (passes, reason) — reason
    is always populated (explains why it passed too, not just why it
    failed), for logging either way."""
    if candidate is None:
        return False, "no numeric threshold recovered from the LLM response"
    if candidate <= 0:
        return False, f"threshold ({candidate}) must be a positive integer"

    quiet_max = summary.quiet_max or 0
    if candidate <= quiet_max:
        return False, (
            f"threshold ({candidate}) is at or below the highest real "
            f"quiet-day count ever observed ({quiet_max}) -- would misfire "
            f"on an ordinary day"
        )

    if summary.spike_max:
        cap = summary.spike_max * _SANITY_SPIKE_MULTIPLIER
    else:
        cap = max(quiet_max, bootstrap) * _SANITY_NO_SPIKE_MULTIPLIER
    if candidate > cap:
        return False, (
            f"threshold ({candidate}) exceeds the sanity cap ({cap}) derived "
            f"from real historical evidence -- would make the gate "
            f"effectively impossible to trigger"
        )

    return True, (
        f"threshold ({candidate}) is above the highest quiet-day count "
        f"({quiet_max}) and within the historical-evidence sanity cap ({cap})"
    )


# ─── Retention of the last valid threshold ───────────────────────────────────

def retention_check(
    prior: dict | None, sector: str, summary: HistorySummary, bootstrap: int,
    now: datetime, *, max_age_days: int = _RETAINED_MAX_AGE_DAYS,
) -> tuple[bool, str]:
    """Whether the stored row may be kept when a new calibration fails. Only a
    learned value, for the same sector, young enough, that still passes the
    sanity guard against current history. Returns (keep, reason)."""
    if not prior or prior.get("threshold_source") not in _LEARNED_SOURCES:
        return False, "no previously learned threshold"
    if prior.get("sector") != sector:
        return False, "sector changed since it was learned"
    try:
        computed = datetime.fromisoformat(str(prior.get("computed_at")).replace("Z", "+00:00"))
        age = now - computed
        value = int(prior["threshold_value"])
    except (KeyError, TypeError, ValueError):
        return False, "stored value or date is unreadable"
    if age > timedelta(days=max_age_days):
        return False, f"older than {max_age_days} days"
    passed, reason = sanity_check(value, summary, bootstrap)
    if not passed:
        return False, reason
    return True, f"learned {age.days} day(s) ago and still within current history"


# ─── Orchestration ───────────────────────────────────────────────────────────

def recompute_threshold_for_source(
    source_name: str,
    sector: str,
    observations: list[dict],
    *,
    min_history_days: int = _MIN_HISTORY_DAYS,
) -> ThresholdResult:
    """Pure orchestration over already-fetched `observations` (list of dicts
    with 'status'/'report_count'/'observed_at' keys, e.g. rows from
    downdetector_baseline_history) — no I/O of its own beyond the LLM call,
    so the cold-start and sanity-guard-rejection paths are directly
    unit-testable with synthetic data (see
    tests/test_downdetector_thresholds.py), without needing 30 real days to
    accumulate or a real LLM call."""
    default = bootstrap_default(sector)
    summary = summarize_history(observations)

    if summary.distinct_days < min_history_days:
        log.info(
            "[downdetector-threshold] %s: insufficient history (%d/%d days) "
            "-- using sector '%s' bootstrap default (%d)",
            source_name, summary.distinct_days, min_history_days, sector, default,
        )
        return ThresholdResult(
            source_name=source_name, sector=sector, threshold_value=default,
            threshold_source="bootstrap_default_insufficient_history",
            reasoning=f"only {summary.distinct_days}/{min_history_days} days of "
                      f"real observation history -- nothing real to learn from yet",
            history_days_used=summary.distinct_days,
        )

    candidate, provider, llm_reasoning = _rule_threshold(summary)

    if candidate is None:
        log.warning(
            "[downdetector-threshold] %s: no quiet-day report counts to derive a threshold from "
            "-- using sector '%s' bootstrap default (%d)",
            source_name, sector, default,
        )
        return ThresholdResult(
            source_name=source_name, sector=sector, threshold_value=default,
            threshold_source="bootstrap_default_llm_unavailable",
            reasoning="no quiet-day report counts to derive a threshold from (stored label predates the rule)",
            history_days_used=summary.distinct_days,
        )

    passed, sanity_reason = sanity_check(candidate, summary, default)
    if not passed:
        log.warning(
            "[downdetector-threshold] %s: rule (%s) derived %s, REJECTED by "
            "sanity guard (%s) -- using sector '%s' bootstrap default (%d)",
            source_name, provider, candidate, sanity_reason, sector, default,
        )
        return ThresholdResult(
            source_name=source_name, sector=sector, threshold_value=default,
            threshold_source="bootstrap_default_after_llm_reject",
            reasoning=f"rule derived {candidate} ({llm_reasoning or 'no reasoning given'}), "
                      f"rejected by sanity guard: {sanity_reason}",
            history_days_used=summary.distinct_days,
            llm_provider=provider,
        )

    log.info(
        "[downdetector-threshold] %s: rule (%s) derived %s, PASSED sanity "
        "guard (%s) -- adopting as learned threshold",
        source_name, provider, candidate, sanity_reason,
    )
    return ThresholdResult(
        source_name=source_name, sector=sector, threshold_value=candidate,
        threshold_source=RULE_LEARNED,
        reasoning=llm_reasoning or sanity_reason,
        history_days_used=summary.distinct_days,
        llm_provider=provider,
    )


def recompute_all(
    *, days_lookback: int = 90, min_history_days: int = _MIN_HISTORY_DAYS,
) -> list[ThresholdResult]:
    """Nightly entry point (intelligence/scheduler.py::
    _downdetector_threshold_recompute_job). For every registered Downdetector
    source (active or not — an inactive source can still hold real history
    from before it was deactivated, and computing a threshold for it costs
    nothing extra), recompute and persist its current threshold. Never
    raises — logs and skips a source on any per-source failure, same
    discipline as the rest of this codebase's scheduled jobs."""
    from intelligence.ingestion.downdetector_adapter import (
        sector_for_slug,
        slug_from_url,
    )
    from intelligence.persistence import intelligence_store as store

    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=days_lookback)).isoformat()
    try:
        priors: dict | None = store.load_downdetector_thresholds_strict()
    except Exception as exc:  # noqa: BLE001 - without the stored rows, only a newly learned value is safe to write
        log.warning("[downdetector-threshold] stored thresholds unreadable, writing nothing this run: %s", exc)
        priors = None

    all_sources = [
        s for s in store.load_source_registry_all()
        if s.get("source_type") == "downdetector"
    ]
    # load_source_registry_all() is active-agnostic (unlike load_source_registry())
    # -- deliberate, see docstring above: recompute for inactive sources too.

    results: list[ThresholdResult] = []
    for source in all_sources:
        source_name = source["source_name"]
        try:
            sector = sector_for_slug(slug_from_url(source["url"]))
            observations = store.load_downdetector_history(source_name, since)
            result = recompute_threshold_for_source(
                source_name, sector, observations, min_history_days=min_history_days,
            )
            if priors is None:
                continue  # nothing written, learned or not: never overwrite a stored row that could not be read
            if result.threshold_source != RULE_LEARNED:
                prior = priors.get(source_name)
                keep, why = retention_check(
                    prior, sector, summarize_history(observations), bootstrap_default(sector), now,
                )
                if keep:
                    log.warning(
                        "[downdetector-threshold] %s: calibration failed (%s) -- retaining %d (%s)",
                        source_name, result.threshold_source, int(prior["threshold_value"]), why,
                    )
                    # Not saved, so computed_at still dates the last real calibration.
                    results.append(ThresholdResult(
                        source_name=source_name, sector=sector,
                        threshold_value=int(prior["threshold_value"]),
                        threshold_source=RETAINED, reasoning=why,
                        history_days_used=result.history_days_used,
                        llm_provider=prior.get("llm_provider"),
                    ))
                    continue
            store.save_downdetector_threshold(
                source_name=result.source_name,
                sector=result.sector,
                threshold_value=result.threshold_value,
                threshold_source=result.threshold_source,
                reasoning=result.reasoning,
                history_days_used=result.history_days_used,
                llm_provider=result.llm_provider,
            )
            results.append(result)
        except Exception as exc:  # noqa: BLE001 - per-source recompute inside a batch loop — one bad source must not abort the run; already logged
            log.error("[downdetector-threshold] recompute failed for %s: %s", source_name, exc)

    return results
