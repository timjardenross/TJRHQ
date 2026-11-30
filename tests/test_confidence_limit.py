"""An accepted analytical limit lowers the shown confidence and leaves the count of independent origins as computed."""
import pytest

from intelligence import investigation_brief as ib

BASIS = "2 independent origin(s), official source present"


def test_a_limit_lowers_and_says_why_without_changing_the_origin_count():
    record = {"confidence_limit": "moderate", "confidence_limit_reason": "the two regulators\ncoordinate"}
    assert ib._limited("high", BASIS, record) == ("moderate", f"{BASIS}; analytical limit: the two regulators coordinate")


def test_no_limit_changes_nothing():
    assert ib._limited("high", BASIS, {}) == ("high", BASIS)


@pytest.mark.parametrize("limit", ["moderate", "high", "certain"])
def test_a_limit_never_turns_insufficient_evidence_into_a_judgement(limit):
    assert ib._limited(None, "1 independent origin(s), no official source", {"confidence_limit": limit}) == (
        None, "1 independent origin(s), no official source")


def test_a_limit_never_raises():
    assert ib._limited("moderate", BASIS, {"confidence_limit": "high"})[0] == "moderate"


@pytest.mark.parametrize("limit", ["low", "Moderate", "", "certain", 1, ["moderate"]])
def test_an_unrecognised_limit_fails_closed(limit):
    assert ib._limited("high", BASIS, {"confidence_limit": limit}) == (None, f"{BASIS}; analytical limit not recognised")
