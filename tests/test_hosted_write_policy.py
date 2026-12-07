"""Hosted pass-through write policy: default-deny writes, reads untouched, shadow vs enforce, records carry no payloads."""
import json
import sys
from pathlib import Path

import pytest

POLICY_DIR = Path(__file__).resolve().parents[1] / "deploy" / "local-intel"
sys.path.insert(0, str(POLICY_DIR))
import hosted_write_policy as hwp

POLICY_PATH = POLICY_DIR / "hosted_write_policy.json"


def base(mode="enforce"):
    p = json.loads(POLICY_PATH.read_text())
    p["mode"] = mode
    return p


def test_policy_file_loads_and_is_shadow_by_default():
    p = hwp.load(POLICY_PATH.read_text())
    assert p["mode"] == "shadow"


def test_reads_always_allowed():
    assert hwp.decide("unknown-group", "captured_items", "GET", base()) == (True, "read")


def test_listed_write_allowed_for_its_group_only():
    p = base("enforce")
    assert hwp.decide("scheduler", "research_memory", "DELETE", p) == (True, "allowed")
    assert hwp.decide("xo-bot", "research_memory", "DELETE", p) == (False, "denied")


def test_unlisted_write_is_denied_in_enforce():
    p = base("enforce")
    assert hwp.decide("scheduler", "research_memory", "POST", p) == (False, "denied")     # method not listed
    assert hwp.decide("scheduler", "core_events", "PATCH", p) == (False, "denied")        # route not listed


def test_shadow_lets_unlisted_write_through_but_records_it():
    p = base("shadow")
    assert hwp.decide("scheduler", "core_events", "PATCH", p) == (True, "would_deny")


def test_group_without_entry_falls_back_to_no_writes():
    assert hwp.decide("new-service", "mood_chart", "POST", base("enforce")) == (False, "denied")


def test_unknown_method_is_refused_in_both_modes():
    assert hwp.decide("scheduler", "captured_items", "TRACE", base("shadow")) == (False, "denied")


def test_bad_policy_is_rejected():
    with pytest.raises(ValueError):
        hwp.load(json.dumps({"mode": "off", "groups": {}}))
    with pytest.raises(ValueError):
        hwp.load(json.dumps({"mode": "shadow", "groups": {"g": {"writes": {"x": ["GET"]}}}}))


def test_accountability_record_has_no_payload_fields():
    rec = hwp.accountability_record("scheduler", "captured_items", "PATCH", "allowed", now=1)
    assert set(rec) == {"at", "group", "route", "method", "verdict"}
