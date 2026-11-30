"""The sports-noise rule must not suppress transport or passport headlines. Made-up headlines."""
from datetime import datetime, timezone

import pytest

from intelligence.classification.classifier import classify
from intelligence.classification.filter import apply_filter
from intelligence.models import IntelligenceItem


def reason(title):
    item = IntelligenceItem(source_id="x", source_name="Made-up Source", source_priority=2, source_confidence_weight=0.8,
                            source_category="regulatory", raw_title=title, collected_at=datetime.now(timezone.utc))
    return apply_filter([classify(item)])[0].suppression_reason


@pytest.mark.parametrize("title", ["Made-up Transport Security Amendment Regulations 2026", "Transport outage disrupts Sydney trains",
                                   "Passport office system outage"])
def test_transport_and_passport_are_not_sport(title):
    assert reason(title) != "generic_news"


@pytest.mark.parametrize("title", ["Sport results for the weekend", "Sports funding announced today", "A sporting weekend ahead"])
def test_sport_is_still_noise(title):
    assert reason(title) == "generic_news"
