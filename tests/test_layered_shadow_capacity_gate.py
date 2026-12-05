"""The layered shadow (BRIEF_LAYERED_V1) must not carry capacity or personal content. Synthetic incidents only.

Gap found 2026-12-05: layered_shadow.incident_input() sets domain "health" only, so SHADOW_BLOCKED_DOMAINS ("health", "capacity",
"personal", "wellbeing") excludes health-typed events only. Capacity- and personal-typed events pass into shadow_v1. Strict xfail
documents the gap until the gate is fixed; the control case must keep passing.
"""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from intelligence.brief import layered_shadow as ls

NOW = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc)
MARK = "SYNTHMARK"


def _shadow_for(event_type: str, headline: str) -> str:
    inc = {"incident_id": "INC-T", "headline": headline, "event_type": event_type, "priority": "WATCH", "materiality": "low",
           "last_seen": NOW, "impact_status": "unconfirmed", "evidence_status": "reported", "independent_publishers": 1,
           "provisional": True, "record": {},
           "reports": [{"report_id": "r1", "role": "original", "summary": "Synthetic summary.", "source_name": "Synthetic Wire",
                        "url": "https://example.test/a"}]}
    ev = SimpleNamespace(incidents=[inc], n_events=1, generated_at=NOW, window_hours=72, method_version="t")
    result, pir_items, meta = ls.build_from_evidence(ev, text="", ori_brief=None, collection_caveat=None, pirs=[], now=NOW,
                                                     fields_by_event={}, registry=None, source_health=None, criticality_enabled=False)
    return json.dumps(ls.attach_shadow(None, result, pir_items=pir_items, meta=meta, now=NOW), default=str)


def test_public_event_reaches_shadow_control():
    assert MARK in _shadow_for("outage", f"{MARK} public outage headline")


def test_health_typed_event_is_excluded():
    assert MARK not in _shadow_for("health", f"{MARK} health advisory")


@pytest.mark.xfail(strict=True, reason="gap: only domain 'health' is ever derived; capacity is not gated (layered_shadow.incident_input)")
def test_capacity_typed_event_is_excluded_from_shadow():
    assert MARK not in _shadow_for("capacity", f"{MARK} capacity check-in pain 7/10")


@pytest.mark.xfail(strict=True, reason="gap: only domain 'health' is ever derived; personal is not gated (layered_shadow.incident_input)")
def test_personal_typed_event_is_excluded_from_shadow():
    assert MARK not in _shadow_for("personal", f"{MARK} personal health note")
