"""The digest's model route sends public fields from permitted sources only, and the digest says what it left out."""

from __future__ import annotations

from unittest.mock import patch

import pytest

import intelligence.emergency_alert_summary as eas
from core.security import public_digest_route as route


def _alert(source, headline):
    return {"id": "x", "source_key": source, "jurisdiction": "QLD", "severity": "advice", "alert_type": "bushfire",
            "headline": headline, "location": "Town", "description": "d" * 900, "issued_at": None, "raw_text": "SECRET"}


def test_prompt_holds_only_permitted_sources_and_listed_fields():
    prompt = route.build_prompt({"alerts": [_alert("qld_fire", "Kept"), _alert("vic_emergency", "Dropped")]})
    assert "Kept" in prompt and "Dropped" not in prompt and "SECRET" not in prompt and "d" * 401 not in prompt


def test_nothing_permitted_is_refused():
    for body in ({}, {"alerts": []}, {"alerts": [_alert("nsw_rfs", "n")]}, {"prompt": "free text"}):
        with pytest.raises(route.Rejected):
            route.build_prompt(body)


def test_digest_never_posts_an_unpermitted_source_and_failure_means_count_only():
    with patch.object(eas.urllib.request, "urlopen", side_effect=OSError("down")) as call:
        assert eas._generate_summary([_alert("vic_emergency", "Dropped")]) is None
        assert not call.called
        assert eas._generate_summary([_alert("qld_fire", "Kept"), _alert("vic_emergency", "Dropped")]) is None
    sent = call.call_args.args[0]
    assert sent.full_url == "http://127.0.0.1:8891/api/model/emergency-alert-digest"
    assert b"Kept" in sent.data and b"Dropped" not in sent.data and b"SECRET" not in sent.data


def test_coverage_note_names_what_the_overview_leaves_out():
    note = eas._coverage_note([_alert("qld_fire", "a"), _alert("vic_emergency", "b")])
    assert "1 alert(s) from vic_emergency" in note and eas._coverage_note([_alert("qld_fire", "a")]) == ""
