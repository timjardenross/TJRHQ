"""Emergency WA: only the designated feeds, no more than once per five minutes."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from intelligence.ingestion.emergency_alert_adapters import wa_dfes

EMPTY = b'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title></channel></rss>'


def test_only_the_two_designated_feeds_are_requested_and_not_twice_within_five_minutes():
    wa_dfes._last.clear()
    with patch.object(wa_dfes, "http_get", return_value=EMPTY) as get:
        wa_dfes.fetch_with_ledger()
        wa_dfes.fetch_with_ledger()
    assert [c.args[0] for c in get.call_args_list] == [
        "https://api.emergency.wa.gov.au/v1/rss/warnings", "https://api.emergency.wa.gov.au/v1/rss/incidents"]
    wa_dfes._last.clear()


def test_a_failed_attempt_counts_and_is_never_a_quiet_feed():
    wa_dfes._last.clear()
    with patch.object(wa_dfes, "http_get", side_effect=OSError("down")) as get:
        with pytest.raises(OSError):
            wa_dfes._get(wa_dfes._WARNINGS_URL)
        with pytest.raises(RuntimeError, match="failed on the last attempt"):
            wa_dfes._get(wa_dfes._WARNINGS_URL)
        wa_dfes._last.clear()  # a restart, or another process
        with pytest.raises(RuntimeError, match="once|five minutes"):
            wa_dfes._get(wa_dfes._WARNINGS_URL)
    assert get.call_count == 1
    wa_dfes._last.clear()


def test_a_recorded_time_in_the_future_holds_for_five_minutes_only():
    url = wa_dfes._WARNINGS_URL
    wa_dfes._ATTEMPTS.write_text(json.dumps({url: 100000}))
    with patch.object(wa_dfes.time, "time", return_value=1000.0), pytest.raises(RuntimeError):
        wa_dfes._claim_attempt(url)
    with patch.object(wa_dfes.time, "time", return_value=1301.0):
        wa_dfes._claim_attempt(url)


def test_a_damaged_record_holds_every_feed():
    wa_dfes._ATTEMPTS.write_text("{bad")
    with patch.object(wa_dfes, "http_get") as get:
        for url in (wa_dfes._WARNINGS_URL, wa_dfes._INCIDENTS_URL):
            with pytest.raises(RuntimeError):
                wa_dfes._get(url)
    assert not get.called


@pytest.mark.parametrize("bad", ["NaN", "-Infinity", "Infinity"])
def test_a_non_finite_recorded_time_holds_the_request(bad):
    wa_dfes._ATTEMPTS.write_text('{"%s": %s}'.replace("%s", wa_dfes._WARNINGS_URL, 1).replace("%s", bad))
    with patch.object(wa_dfes, "http_get") as get, pytest.raises(RuntimeError):
        wa_dfes._get(wa_dfes._WARNINGS_URL)
    assert not get.called
