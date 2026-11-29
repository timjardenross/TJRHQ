"""A date-only publication (no time zone) goes through the history and change-alert checks without stopping the run. SYNTHETIC; no network."""
from datetime import datetime, timedelta

import pytest

from intelligence.persistence import intelligence_store as store
from tests.test_intelligence_evidence_loss import (  # noqa: F401 - db is a fixture
    DAY1,
    _collect,
    _item,
    db,
)

URL = "https://catalogue.publisher.example/entry/1"
OLD = datetime(2026, 1, 5)  # noqa: DTZ001 - date only, long ago
NEW = datetime(DAY1.year, DAY1.month, DAY1.day)  # noqa: DTZ001 - date only, the day it is collected
DAY2 = DAY1 + timedelta(days=1)


@pytest.mark.parametrize("published", [OLD, NEW])
@pytest.mark.parametrize("alerts_from", [None, "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00"])
@pytest.mark.parametrize("impact", [None, "high"])
def test_a_changed_date_only_entry_is_kept_and_the_run_completes(db, monkeypatch, published, alerts_from, impact):  # noqa: F811
    if alerts_from:
        monkeypatch.setenv(store.ALERTS_FROM_ENV, alerts_from)
    else:
        monkeypatch.delenv(store.ALERTS_FROM_ENV, raising=False)
    _collect(_item("Made-up flaw in Example Product", "Added.", URL, published=published))
    later = _item("Made-up flaw in Example Product", "Added. Guidance changed.", URL, published=published, collected=DAY2)
    later.customer_impact = impact
    assert len(_collect(later)) == 1


def test_date_only_gives_the_same_answer_as_the_same_moment_with_a_zone():
    now = DAY1
    for when in (OLD, NEW, "2026-01-05", f"{DAY1:%Y-%m-%d}"):
        aware = store._utc(when) if isinstance(when, datetime) else datetime.fromisoformat(when).replace(tzinfo=DAY1.tzinfo)
        assert store._recent(when, now) is store._recent(aware, now)
    assert store._recent(NEW, now) is True and store._recent(OLD, now) is False
