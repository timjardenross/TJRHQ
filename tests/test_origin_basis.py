"""A judgement that states its own basis of support claims no count of independent origins. Made-up records; no database or network."""
import pytest

from intelligence import investigation_brief as ib

HIGH = ("high", "6 independent origin(s), official source present")
MODERATE = ("moderate", "1 independent origin(s), official source present")
STATED = {"origin_basis": "one rule-making origin;\ncarrier self-reports support no corroboration"}
SHOWN = ("no count of independent origins claimed; recorded basis: one rule-making origin; carrier self-reports support no corroboration; "
         "official source present")


def test_without_the_field_nothing_changes():
    assert ib._supported(*HIGH, {}) == HIGH


@pytest.mark.parametrize("computed", [HIGH, MODERATE])
def test_the_recorded_basis_replaces_the_count_at_no_more_than_moderate(computed):
    assert ib._supported(*computed, STATED) == ("moderate", SHOWN)


def test_it_never_raises_and_needs_an_official_source():
    assert ib._supported(None, "1 independent origin(s), no official source", STATED)[0] is None
    level, basis = ib._supported("moderate", "2 independent origin(s), no official source", STATED)
    assert level is None and "no count" in basis and basis.endswith("no official source")


@pytest.mark.parametrize("value", ["", "   ", None, 1, ["one"], {"refs": ["a"]}])
def test_an_unreadable_value_fails_closed(value):
    assert ib._supported(*HIGH, {"origin_basis": value}) == (None, "recorded basis of support not readable")


def test_an_analytical_limit_is_still_appended_and_still_only_lowers():
    record = {**STATED, "confidence_limit": "high", "confidence_limit_reason": "no outcome measure"}
    level, basis = ib._limited(*ib._supported(*HIGH, record), record)
    assert level == "moderate" and basis == f"{SHOWN}; analytical limit: no outcome measure"


def test_the_history_line_claims_no_count_either():
    events = {"e1": {"event_id": "e1", "raw_title": "Made-up notice", "canonical_url": "https://example.invalid/a", "published_at": "2026-11-30",
                     "intelligence_source_registry": {"source_name": "Made-up Regulator"}}}
    counted = ib._history_lines({"e1": "supports"}, events)[0]
    uncounted = ib._history_lines({"e1": "supports"}, events, counted=False)[0]
    assert "independent origin" in counted and uncounted == "- History: 1 linked report(s) held."


def test_the_whole_section_claims_no_count_when_the_accepted_record_states_its_basis(monkeypatch):
    from datetime import date

    record = {"type": "judgement", "id": "INV-X", "actor": "author", "run_date": "2026-11-30", "review_by": "2026-12-30", "assessment": "Made-up assessment text.",
              "origin_basis": STATED["origin_basis"], "confidence_limit": "moderate", "confidence_limit_reason": "made up",
              "evidence": [{"ref": "A", "source": "ACMA Media Releases", "url": "https://example.invalid/a"},
                           {"ref": "B", "source": "APRA Media Releases", "url": "https://example.invalid/b"}],
              "facts": [{"text": "Made-up fact one.", "refs": ["A"], "verified_by": "second reader", "check": "c"},
                        {"text": "Made-up fact two.", "refs": ["B"], "verified_by": "second reader", "check": "c"}],
              "reasoning": "r", "key_assumption": "k", "competing_explanation": "c", "uncertainty": "u"}
    lines = ib._judgement(date(2026, 11, 30), record, ib._evidence(record, {}))
    confidence = next(x for x in lines if x.startswith("- Confidence:"))
    assert confidence.startswith("- Confidence: moderate (no count of independent origins claimed; recorded basis:")
    assert "analytical limit: made up" in confidence and "independent origin(s)" not in "\n".join(lines)
