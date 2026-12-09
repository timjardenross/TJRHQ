#!/usr/bin/env python3
"""
Unit tests for intelligence/ingestion/downdetector_thresholds.py — the
LLM-learned per-source Downdetector report-count threshold (Captain
decision 2, replacing the flat _REPORT_COUNT_FLOOR=150 constant).

Covers, all against synthetic data (no live Supabase or real LLM call
required, no 30-day wait):
- Cold-start: insufficient history -> sector bootstrap default, logged as such
- Sufficient history -> LLM recommendation adopted when it passes the sanity guard
- Sanity guard rejects an obviously-wrong LLM output (0, and an absurdly high
  number) -> falls back to the bootstrap default
- All-providers-unavailable -> falls back to the bootstrap default
- summarize_history()'s quiet/spike split and percentile math
"""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from intelligence.ingestion.downdetector_thresholds import (
    RETAINED,
    HistorySummary,
    bootstrap_default,
    recompute_all,
    recompute_threshold_for_source,
    retention_check,
    sanity_check,
    summarize_history,
)


def _obs(day: str, status: str, count):
    """Synthetic downdetector_baseline_history row."""
    return {"observed_at": f"{day}T06:00:00+00:00", "status": status, "report_count": count}


def _quiet_history(num_days: int, count: int = 3, sector_day_start: int = 1) -> list[dict]:
    return [
        _obs(f"2026-07-{sector_day_start + i:02d}" if sector_day_start + i <= 31
             else f"2026-08-{sector_day_start + i - 31:02d}", "no_problems", count)
        for i in range(num_days)
    ]


class TestBootstrapDefaults(unittest.TestCase):
    def test_telecom_keeps_evidence_grounded_150(self):
        self.assertEqual(bootstrap_default("telecom"), 150)

    def test_banking_and_government_lower_than_telecom(self):
        self.assertLess(bootstrap_default("banking"), bootstrap_default("telecom"))
        self.assertLess(bootstrap_default("government"), bootstrap_default("telecom"))

    def test_unknown_sector_falls_back_to_other(self):
        self.assertEqual(bootstrap_default("nonsense"), bootstrap_default("other"))


class TestSummarizeHistory(unittest.TestCase):
    def test_quiet_and_spike_split(self):
        observations = [
            _obs("2026-07-01", "no_problems", 2),
            _obs("2026-07-02", "possible_problems", 5),
            _obs("2026-07-03", "problems", 260),   # real spike
            _obs("2026-07-04", "no_problems", 4),
        ]
        summary = summarize_history(observations)
        self.assertEqual(summary.distinct_days, 4)
        self.assertEqual(summary.quiet_count, 3)  # no_problems + possible_problems
        self.assertEqual(summary.quiet_max, 5)
        self.assertEqual(summary.spike_max, 260)
        self.assertEqual(len(summary.spike_events), 1)

    def test_no_observations_is_all_none(self):
        summary = summarize_history([])
        self.assertEqual(summary.distinct_days, 0)
        self.assertIsNone(summary.quiet_max)
        self.assertIsNone(summary.spike_max)

    def test_null_report_count_excluded_from_distribution(self):
        # The prose-fallback parse path (page shape changed) logs status
        # with report_count=None — must never be fabricated into the
        # distribution.
        observations = [_obs("2026-07-01", "no_problems", None)]
        summary = summarize_history(observations)
        self.assertEqual(summary.quiet_count, 0)
        self.assertIsNone(summary.quiet_max)

    def test_distinct_days_counts_calendar_days_not_rows(self):
        # A tiered-cadence source can log many rows in one day — history
        # sufficiency must be measured in real days, not raw row count.
        observations = [_obs("2026-07-01", "no_problems", n) for n in (2, 3, 4, 5, 6, 7)]
        summary = summarize_history(observations)
        self.assertEqual(summary.distinct_days, 1)


class TestSanityGuard(unittest.TestCase):
    def setUp(self):
        self.summary = HistorySummary(
            distinct_days=25, quiet_count=25, quiet_min=1, quiet_max=5,
            quiet_mean=3.0, quiet_p95=5, spike_events=[], spike_max=None,
        )

    def test_rejects_zero(self):
        passed, reason = sanity_check(0, self.summary, bootstrap=30)
        self.assertFalse(passed)
        self.assertIn("positive integer", reason)

    def test_rejects_negative(self):
        passed, _reason = sanity_check(-10, self.summary, bootstrap=30)
        self.assertFalse(passed)

    def test_rejects_none(self):
        passed, _reason = sanity_check(None, self.summary, bootstrap=30)
        self.assertFalse(passed)

    def test_rejects_at_or_below_quiet_max(self):
        passed, reason = sanity_check(5, self.summary, bootstrap=30)
        self.assertFalse(passed)
        self.assertIn("quiet-day count", reason)

    def test_rejects_absurdly_high_with_no_spike_history(self):
        # No real spike ever observed -> cap is 20x max(quiet_max, bootstrap).
        # quiet_max=5, bootstrap=30 -> cap = 600. 100000 must be rejected.
        passed, reason = sanity_check(100000, self.summary, bootstrap=30)
        self.assertFalse(passed)
        self.assertIn("sanity cap", reason)

    def test_accepts_reasonable_value_above_quiet_max(self):
        passed, _reason = sanity_check(40, self.summary, bootstrap=30)
        self.assertTrue(passed)

    def test_rejects_above_spike_derived_cap(self):
        summary = HistorySummary(
            distinct_days=25, quiet_count=25, quiet_min=1, quiet_max=5,
            quiet_mean=3.0, quiet_p95=5,
            spike_events=[{"observed_at": "2026-07-07T00:00:00Z", "report_count": 300}],
            spike_max=300,
        )
        # Cap = 300 * 3 = 900
        self.assertTrue(sanity_check(500, summary, bootstrap=30)[0])
        self.assertFalse(sanity_check(1000, summary, bootstrap=30)[0])


class TestRecomputeThresholdForSource(unittest.TestCase):
    def test_cold_start_insufficient_history_uses_bootstrap(self):
        observations = _quiet_history(5)  # well under _MIN_HISTORY_DAYS
        result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", observations)
        self.assertEqual(result.threshold_source, "bootstrap_default_insufficient_history")
        self.assertEqual(result.threshold_value, bootstrap_default("banking"))
        self.assertEqual(result.history_days_used, 5)

    def test_empty_history_uses_bootstrap(self):
        result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", [])
        self.assertEqual(result.threshold_source, "bootstrap_default_insufficient_history")
        self.assertEqual(result.threshold_value, bootstrap_default("banking"))

    def test_sufficient_history_llm_recommendation_adopted(self):
        observations = _quiet_history(25, count=3)
        with mock.patch(
            "intelligence.ingestion.downdetector_thresholds._rule_threshold",
            return_value=(40, "gemini-2.5-flash", "40 sits well above the quiet baseline of 3."),
        ):
            result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", observations)
        self.assertEqual(result.threshold_source, "rule_learned")
        self.assertEqual(result.threshold_value, 40)
        self.assertEqual(result.llm_provider, "gemini-2.5-flash")
        self.assertEqual(result.history_days_used, 25)

    def test_sufficient_history_llm_bad_output_rejected_falls_back(self):
        observations = _quiet_history(25, count=3)
        # LLM recommends 0 — obviously wrong, must be rejected by the sanity guard.
        with mock.patch(
            "intelligence.ingestion.downdetector_thresholds._rule_threshold",
            return_value=(0, "mistral-small", "zero"),
        ):
            result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", observations)
        self.assertEqual(result.threshold_source, "bootstrap_default_after_llm_reject")
        self.assertEqual(result.threshold_value, bootstrap_default("banking"))
        self.assertIn("rejected by sanity guard", result.reasoning)

    def test_sufficient_history_llm_absurd_output_rejected_falls_back(self):
        observations = _quiet_history(25, count=3)
        with mock.patch(
            "intelligence.ingestion.downdetector_thresholds._rule_threshold",
            return_value=(999999, "ollama", "very high"),
        ):
            result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", observations)
        self.assertEqual(result.threshold_source, "bootstrap_default_after_llm_reject")
        self.assertEqual(result.threshold_value, bootstrap_default("banking"))

    def test_all_providers_unavailable_falls_back(self):
        observations = _quiet_history(25, count=3)
        with mock.patch(
            "intelligence.ingestion.downdetector_thresholds._rule_threshold",
            return_value=(None, None, None),
        ):
            result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", observations)
        self.assertEqual(result.threshold_source, "bootstrap_default_llm_unavailable")
        self.assertEqual(result.threshold_value, bootstrap_default("banking"))

    def test_never_raises_even_on_malformed_observations(self):
        # A production observation list could in principle have odd shapes;
        # recompute must never crash the nightly job over one source.
        try:
            recompute_threshold_for_source("X", "other", [{"observed_at": "bad", "status": "no_problems"}])
        except Exception as exc:  # noqa: BLE001 - test asserts the function never raises on malformed input, must catch any error type  # pragma: no cover
            self.fail(f"recompute_threshold_for_source raised: {exc}")


class TestRuleThreshold(unittest.TestCase):
    """8 Dec 2026: deterministic rule replaces the LLM call (no model, no network)."""

    def test_quiet_only_history(self):
        result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", _quiet_history(25, count=3))
        self.assertEqual((result.threshold_source, result.threshold_value, result.llm_provider),
                         ("rule_learned", 13, "deterministic-rule-v1"))       # max(6, 9, 3 + 10)
        self.assertIn("rule:", result.reasoning)

    def test_held_below_a_real_incident_but_above_quiet_max(self):
        history = _quiet_history(25, count=20) + [_obs("2026-08-30", "problems", 50)]
        result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", history)
        self.assertEqual((result.threshold_source, result.threshold_value), ("rule_learned", 40))   # 80% of 50; above 20
        history = _quiet_history(25, count=20) + [_obs("2026-08-30", "problems", 22)]
        result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", history)
        self.assertEqual(result.threshold_value, 21)                                                # quiet max + 1

    def test_no_counts_falls_back_to_bootstrap(self):
        history = [{**o, "report_count": None} for o in _quiet_history(25)]
        result = recompute_threshold_for_source("Downdetector AU — NAB", "banking", history)
        self.assertEqual((result.threshold_source, result.threshold_value),
                         ("bootstrap_default_llm_unavailable", bootstrap_default("banking")))

    def test_no_model_call(self):
        with mock.patch("core.llm.provider_chain.call_ollama", side_effect=AssertionError("model called")):
            recompute_threshold_for_source("Downdetector AU — NAB", "banking", _quiet_history(25, count=3))

    def test_rule_learned_value_is_retained_like_a_learned_one(self):
        summary = summarize_history(_quiet_history(25, count=3))
        prior = _prior(threshold_source="rule_learned", threshold_value=13)
        self.assertTrue(retention_check(prior, "banking", summary, bootstrap_default("banking"), _NOW)[0])


_NOW = datetime(2026, 8, 1, tzinfo=timezone.utc)
_NAME = "Downdetector AU — NAB"


def _prior(**over):
    row = {"source_name": _NAME, "sector": "banking", "threshold_value": 60, "threshold_source": "llm_learned",
           "computed_at": (_NOW - timedelta(days=1)).isoformat(), "llm_provider": "x"}
    row.update(over)
    return row


class TestRetentionCheck(unittest.TestCase):
    def _check(self, prior, history=None):
        summary = summarize_history(history or _quiet_history(25, count=3))
        return retention_check(prior, "banking", summary, bootstrap_default("banking"), _NOW)[0]

    def test_recent_learned_value_is_kept(self):
        self.assertTrue(self._check(_prior()))

    def test_not_kept_when_missing_generic_stale_unreadable_or_other_sector(self):
        self.assertFalse(self._check(None))
        self.assertFalse(self._check(_prior(threshold_source="bootstrap_default_llm_unavailable")))
        self.assertFalse(self._check(_prior(computed_at=(_NOW - timedelta(days=31)).isoformat())))
        self.assertFalse(self._check(_prior(computed_at=None)))
        self.assertFalse(self._check(_prior(sector="telecom")))

    def test_not_kept_when_quiet_days_have_reached_it(self):
        self.assertFalse(self._check(_prior(), _quiet_history(25, count=80)))


class TestRecomputeAllRetention(unittest.TestCase):
    def _run(self, priors, answer=(None, None, None), days=25):
        from intelligence.persistence import intelligence_store as store
        source = {"source_name": _NAME, "source_type": "downdetector",
                  "url": "https://downdetector.com.au/status/national-australia-bank/"}
        read = {"side_effect": priors} if isinstance(priors, Exception) else {"return_value": priors}
        with mock.patch.object(store, "load_source_registry_all", return_value=[source]), \
             mock.patch.object(store, "load_downdetector_history", return_value=_quiet_history(days, count=3)), \
             mock.patch.object(store, "load_downdetector_thresholds_strict", **read), \
             mock.patch.object(store, "save_downdetector_threshold") as save, \
             mock.patch("intelligence.ingestion.downdetector_thresholds._rule_threshold", return_value=answer):
            return recompute_all(), save

    def _fresh(self):
        return {_NAME: _prior(computed_at=(datetime.now(timezone.utc) - timedelta(days=2)).isoformat())}

    def test_failed_calibration_does_not_overwrite_a_valid_value(self):
        for answer, days in (((None, None, None), 25), ((999999, "ollama", "r"), 25), ((None, None, None), 0)):
            results, save = self._run(self._fresh(), answer, days)
            save.assert_not_called()
            self.assertEqual((results[0].threshold_source, results[0].threshold_value), (RETAINED, 60))

    def test_generic_value_written_when_nothing_suitable_is_stored(self):
        results, save = self._run({})
        self.assertEqual(save.call_args.kwargs["threshold_value"], bootstrap_default("banking"))
        self.assertEqual(results[0].threshold_source, "bootstrap_default_llm_unavailable")

    def test_new_learned_value_still_replaces_the_stored_one(self):
        _, save = self._run(self._fresh(), (45, "ollama", "r"))
        self.assertEqual(save.call_args.kwargs["threshold_value"], 45)

    def test_nothing_written_when_stored_values_cannot_be_read(self):
        for answer in ((None, None, None), (45, "ollama", "r"), (999999, "ollama", "r")):
            results, save = self._run(RuntimeError("down"), answer)
            save.assert_not_called()
            self.assertEqual(results, [])


if __name__ == "__main__":
    unittest.main()
