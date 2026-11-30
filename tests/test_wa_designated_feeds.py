"""Emergency WA: only the designated feeds, no more than once per five minutes."""

from __future__ import annotations

from unittest.mock import patch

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
