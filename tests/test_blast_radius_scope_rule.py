"""Blast-radius scope rule: ambiguous or conflicting scope fails OPEN (allows the push). SYNTHETIC text; no network."""
from types import SimpleNamespace

import pytest

from intelligence.persistence import intelligence_store as store


def _event(title, summary="", geography=None):
    return SimpleNamespace(raw_title=title, raw_summary=summary, geography=geography, source_name="Example Wire",
                           event_type="outage")


def _allowed(title, **kw):
    return store._passes_blast_radius_check(_event(title, **kw), "e1")


@pytest.mark.parametrize("title", [
    "Some customers across NSW, Victoria and Queensland cannot access payments",
    "A subset of users in several states cannot log in",
    "Some customers nationwide cannot access payments",
    "Some customers in NSW and Victoria cannot access payments",
    "Payments degraded for some customers in multiple regions",
    "Payments service is slow",
])
def test_broad_conflicting_or_unstated_scope_is_allowed(title):
    assert _allowed(title) is True


@pytest.mark.parametrize("title", [
    "Some customers in one availability zone cannot access payments",
    "Some customers in Queensland cannot access payments",
    "Issue limited to a single region",
])
def test_true_narrow_scope_is_suppressed(title):
    assert _allowed(title) is False


def test_no_scope_statement_is_undecided():
    assert store._rule_blast_radius(_event("Payments service is slow"))[0] is None
