#!/usr/bin/env python3
"""
Unit tests for intelligence/ingestion/phase_a_enrichment.py — the live-pipeline
seam (source-tier + fuzzy dedup + heuristic scoring) used by the daily job.
"""

import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from intelligence.ingestion.phase_a_enrichment import enrich_and_save, source_tier_for


def _event(title, summary, url, **extra):
    ns = types.SimpleNamespace(
        raw_title=title, raw_summary=summary, canonical_url=url,
        event_type=extra.get("event_type", "telecom_outage"),
        geography=extra.get("geography", "AU"),
        customer_impact=extra.get("customer_impact", "high"),
        banking_relevance=extra.get("banking_relevance", "medium"),
        cps230_relevance=extra.get("cps230_relevance", False),
        dependency_risk=extra.get("dependency_risk", False),
        operational_relevance=extra.get("operational_relevance", 0.7),
        sector=extra.get("sector", "telecom"),
        rank_score=extra.get("rank_score", 42.0),
    )
    return ns


class _FakeStore:
    def __init__(self):
        self.saved = []          # list of (event, phase_a)
        self._n = 0

    def save_event(self, event, ori=None, phase_a=None):
        self._n += 1
        eid = f"uuid-{self._n}"
        self.saved.append((event, phase_a, eid))
        return eid


class TestEnrichment(unittest.TestCase):
    def setUp(self):
        self.store = _FakeStore()
        self.events = [
            _event("Telstra network outage hits millions nationwide",
                   "A major Telstra mobile and internet outage disrupted services across Australia.",
                   "https://www.abc.net.au/news/telstra"),
            _event("Millions of Telstra customers hit by nationwide network outage",
                   "A widespread Telstra mobile network outage left millions without service.",
                   "https://www.afr.com/telstra"),
            _event("AEMO warns of Victorian electricity grid load shedding",
                   "AEMO warned electricity supply constraints could force load shedding.",
                   "https://reuters.com/aemo", event_type="energy_disruption"),
        ]

    def test_source_tier(self):
        self.assertEqual(source_tier_for(self.events[0]), 2)   # abc.net.au
        self.assertEqual(source_tier_for(self.events[2]), 1)   # reuters.com

    def test_enrich_partitions_and_scores(self):
        stats = enrich_and_save(self.events, self.store)
        # The Telstra pair is two differently worded reports: both stay visible, the second LINKED to the first, nothing hidden.
        self.assertEqual((stats["canonical"], stats["duplicate"], stats["failed"]), (3, 0, 0))
        self.assertEqual({pa["signal_status"] for _ev, pa, _eid in self.store.saved}, {"SCORED"})
        linked = [pa for _ev, pa, _eid in self.store.saved if pa.get("canonical_signal_id")]
        self.assertEqual(len(linked), 1)
        self.assertTrue(linked[0]["canonical_signal_id"].startswith("uuid-"))
        self.assertIsNotNone(linked[0]["cluster_similarity"])
        # every visible report carries score and tier, NOT an overriding rank_score.
        for _ev, pa, _eid in self.store.saved:
            self.assertIn("score_breakdown", pa)
            self.assertIn(pa["risk_rating"], ("HIGH", "MEDIUM", "LOW"))
            self.assertIn("source_tier", pa)
            self.assertNotIn("rank_score", pa)   # ranker stays authoritative

    def test_empty(self):
        # enrich_and_save() gained shadow_mode/selective_augmentation
        # fields in its result dict since this assertion was written.
        self.assertEqual(enrich_and_save([], self.store),
                         {"canonical": 0, "duplicate": 0, "failed": 0,
                          "shadow_mode": False, "selective_augmentation": False})


if __name__ == "__main__":
    unittest.main()
