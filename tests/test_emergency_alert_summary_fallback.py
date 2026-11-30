"""The daily digest still sends when no model is available, and lists ended alerts."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import intelligence.emergency_alert_summary as eas


class _Morning(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 11, 30, 22, 30, tzinfo=timezone.utc)


def test_digest_sends_without_a_model_and_lists_ended_alerts():
    def get(path):
        if path.startswith("alerts?is_active=eq.false"):
            return [{"jurisdiction": "NSW", "headline": "Bushfire <Katoomba>", "source_key": "nsw_rfs",
                     "emergency_email_lifted_at": "2026-11-30T20:00:00+00:00"}]
        return []

    with patch("datetime.datetime", _Morning), \
         patch.object(eas, "supabase_get", side_effect=get), \
         patch.object(eas, "_get_state", return_value={"last_sent_at": None}), \
         patch.object(eas, "_set_state"), \
         patch.object(eas, "_generate_summary", return_value=None), \
         patch.object(eas, "record_heartbeat"), \
         patch.object(eas.alert_silences, "list_active_silences", return_value=[]), \
         patch.object(eas, "send_email", return_value=True) as send:
        out = eas.run()

    html = send.call_args.kwargs["html"]
    assert out["emailed"] and out["provider"] == "deterministic"
    assert "Count-only overview" in html
    assert "not an all-clear" in html and "Bushfire &lt;Katoomba&gt;" in html
