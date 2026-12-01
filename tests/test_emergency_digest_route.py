"""The digest's model route sends public fields from permitted sources only, and the digest says what it left out."""

from __future__ import annotations

from unittest.mock import patch

import pytest

import intelligence.emergency_alert_summary as eas
from core.security import public_digest_route as route


def _alert(source, headline):
    return {"id": "x", "source_key": source, "jurisdiction": "QLD", "severity": "advice", "alert_type": "bushfire",
            "headline": headline, "location": "Town", "description": "d" * 900, "issued_at": None, "raw_text": "SECRET"}


def _reader(rows):
    return lambda table, query: rows


def test_prompt_is_built_from_stored_records_permitted_sources_and_listed_facts_only():
    rows = [{**_alert("qld_fire", "Kept"), "id": "a1"}, {**_alert("bom_vic", "Dropped"), "id": "b2"}]
    prompt = route.build_prompt({"ids": ["a1", "b2"], "prompt": "private words", "alerts": [{"headline": "injected"}]}, _reader(rows))
    assert "Kept" in prompt and "Town" in prompt
    for absent in ("Dropped", "SECRET", "ddd", "private words", "injected"):
        assert absent not in prompt


def test_nothing_permitted_is_refused():
    reader = _reader([{**_alert("bom_vic", "n"), "id": "a1"}])
    for body in ({}, {"ids": []}, {"ids": ["a1"]}, {"ids": ["1) or (1"]}, {"prompt": "free text"}):
        with pytest.raises(route.Rejected):
            route.build_prompt(body, reader)


def test_unreadable_record_store_sends_nothing():
    def broken(table, query):
        raise OSError("down")

    with pytest.raises(route.Rejected):
        route.build_prompt({"ids": ["a1"]}, broken)


def test_only_this_route_uses_its_key():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("router_app_keys", Path(__file__).resolve().parents[1] / "core/model-router/app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    assert [n for n, p in app.TASK_POLICY.items() if p.get("api_key_env") == route.KEY_ENV] == [route.TASK]


def test_digest_posts_identifiers_only_and_failure_means_count_only():
    with patch.object(eas.urllib.request, "urlopen", side_effect=OSError("down")) as call:
        assert eas._generate_summary([_alert("bom_vic", "Dropped")]) is None
        assert not call.called
        assert eas._generate_summary([{**_alert("qld_fire", "Kept"), "id": "a1"}, {**_alert("bom_vic", "Dropped"), "id": "b2"}]) is None
    sent = call.call_args.args[0]
    assert sent.full_url == "http://127.0.0.1:8891/api/model/emergency-alert-digest"
    assert sent.data == b'{"ids": ["a1"]}'


def test_coverage_note_says_what_the_overview_covers_and_leaves_out():
    note = eas._coverage_note([_alert("qld_fire", "a"), _alert("bom_vic", "b")])
    assert "only 1 alert(s) from qld_fire" in note and "does not cover 1 alert(s) from bom_vic" in note
    assert "Not a national picture" in note and "nt_securent" in eas._not_collected_section()


@pytest.mark.parametrize("text", ["Residents should leave now.", "Conditions are calm nationally.", "Evacuation is advised."])
def test_unsafe_wording_is_caught(text):
    assert eas._UNSAFE.search(text)


def test_preserved_types_are_ones_the_shared_redaction_allows_and_redacted_text_is_dropped():
    from core.security import llm_guardrails

    assert route.PRESERVE <= llm_guardrails._PRESERVABLE and "PERSON" not in route.PRESERVE
    assert eas._PLACEHOLDER.search("a warning for <PERSON> in Queensland")


def test_store_query_is_limited_to_permitted_sources():
    asked = []
    with pytest.raises(route.Rejected):
        route.build_prompt({"ids": ["a1"]}, lambda table, query: asked.append(query) or [])
    assert "source_key=in.(act_esa,nsw_rfs,qld_fire,sa_cfs,tas_fire,vic_emergency,wa_dfes)" in asked[0]


def test_official_wording_is_escaped_and_only_web_links_are_linked():
    section = eas._verbatim_urgent_section([{**_alert("qld_fire", "<b>x</b>"), "severity": "watch_and_act",
                                             "canonical_url": "javascript:alert(1)"}])
    assert "<b>x</b>" not in section and "&lt;b&gt;x&lt;/b&gt;" in section and "javascript:" not in section


def test_victoria_and_nsw_are_covered_and_a_capped_overview_says_so():
    assert {"vic_emergency", "nsw_rfs"} <= route.SOURCES and not {"bom_vic", "bom_wa"} & route.SOURCES
    note = eas._coverage_note([_alert("nsw_rfs", "n")] * (route.MAX_ALERTS + 3))
    assert f"only {route.MAX_ALERTS} alert(s)" in note and "3 further" in note and "Rural Fire Service" in note


def test_western_australia_is_covered_with_its_attribution_and_bom_never_is():
    assert "wa_dfes" in route.SOURCES and "Western Australia" in eas._coverage_note([_alert("wa_dfes", "w")])
    assert not any(k.startswith("bom_") for k in route.SOURCES)


def test_south_australia_is_covered_with_its_attribution():
    assert "sa_cfs" in route.SOURCES and "Alert SA" in eas._coverage_note([_alert("sa_cfs", "s")])


def test_a_long_overview_is_checked_in_pieces_not_refused_for_its_length():
    from intelligence import claim_gate

    text = "A sentence about a fire near a town. " * 150
    pieces = eas._pieces(text, claim_gate.MAX_STR_LEN)
    assert len(text) > claim_gate.MAX_STR_LEN and len(pieces) > 1
    assert all(len(p) <= claim_gate.MAX_STR_LEN for p in pieces) and " ".join(pieces).split() == text.split()


def test_the_overview_is_asked_to_stay_short():
    prompt = route.build_prompt({"ids": ["a1"]}, _reader([{**_alert("qld_fire", "Kept"), "id": "a1"}]))
    assert "180 words" in prompt and "no headings, lists or markdown" in prompt
