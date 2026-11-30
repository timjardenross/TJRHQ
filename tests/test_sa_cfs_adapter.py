"""SA CFS adapter: parses the CAP-AU Atom feed, and refuses a retirement
notice so a dead feed fails the heartbeat instead of looking like an alert."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from intelligence.ingestion.emergency_alert_adapters import sa_cfs


def _feed(entry_inner: str) -> bytes:
    return (
        "<?xml version='1.0'?><feed xmlns='http://www.w3.org/2005/Atom'><entry><content type='text/xml'>"
        "<alert xmlns='urn:oasis:names:tc:emergency:cap:1.2'><identifier>id-1</identifier>"
        f"<sent>2026-11-02T06:05:40+10:30</sent><info>{entry_inner}</info></alert></content></entry></feed>"
    ).encode()


def _info(headline="TAILEM BEND : GRASS FIRE", warning="Incident", status="Going", event="Fire") -> str:
    return (
        f"<category>Fire</category><event>{event}</event>"
        f"<headline>{headline}</headline><description>Not Available</description>"
        f"<parameter><valueName>WarningLevel</valueName><value>{warning}</value></parameter>"
        f"<parameter><valueName>Status</valueName><value>{status}</value></parameter>"
        "<area><areaDesc>15 TREVENA RD TAILEM BEND</areaDesc><circle>-35.255825,139.459285 0.0</circle></area>"
    )


def test_incident_parses_with_coordinates_and_unknown_severity():
    [a] = sa_cfs.parse(_feed(_info()))
    assert (a.source_key, a.jurisdiction, a.severity, a.closed) == ("sa_cfs", "SA", "unknown", False)
    assert (a.latitude, a.longitude) == (-35.255825, 139.459285)
    assert a.location == "15 TREVENA RD TAILEM BEND"


@pytest.mark.parametrize("level,expected", [
    ("Advice", "advice"), ("Watch and Act", "watch_and_act"), ("Emergency Warning", "emergency_warning"),
])
def test_warning_level_maps_to_tier(level, expected):
    [a] = sa_cfs.parse(_feed(_info(warning=level)))
    assert a.severity == expected


def test_complete_status_marks_closed():
    [a] = sa_cfs.parse(_feed(_info(status="COMPLETE")))
    assert a.closed is True


def test_feed_retirement_notice_raises():
    with pytest.raises(RuntimeError, match="feed retired"):
        sa_cfs.parse(_feed(_info(headline="Feed Retirement Notice")))


def test_uses_the_official_cap_au_url_not_the_retired_one():
    assert sa_cfs._FEED_URL == "https://combined-feed.alert.sa.gov.au/majorIncidentsCAP.xml"


def test_planned_burn_off_is_dropped_but_other_fires_stay():
    assert sa_cfs.parse(_feed(_info(headline="MOUNT BARKER : BURN OFF"))) == []
    assert len(sa_cfs.parse(_feed(_info(headline="NORWOOD : STRUCTURE FIRE")))) == 1


def test_structure_fires_are_dropped_like_vic_and_wa():
    assert sa_cfs.parse(_feed(_info(headline="NORWOOD : STRUCTURE FIRE", event="Structure Fire"))) == []
    assert len(sa_cfs.parse(_feed(_info()))) == 1


def _entries(*items):
    body = "".join(
        "<entry><content type='text/xml'><alert xmlns='urn:oasis:names:tc:emergency:cap:1.2'>"
        f"<identifier>{ident}</identifier><sent>{sent}</sent><status>{status}</status><msgType>{msg}</msgType>"
        f"<info>{_info(warning=level)}</info></alert></content></entry>"
        for ident, sent, status, msg, level in items)
    return f"<?xml version='1.0'?><feed xmlns='http://www.w3.org/2005/Atom'>{body}</feed>".encode()


def test_revisions_of_one_incident_share_an_identity_and_make_one_row():
    old = ("F1-2026-11-30T10:00:00+10:30", "2026-11-30T10:00:00+10:30", "Actual", "Alert", "Emergency Warning")
    new = ("F1-2026-11-30T11:00:00+10:30-20261130110500", "2026-11-30T11:00:00+10:30", "Actual", "Update", "Incident")
    [alert] = sa_cfs.parse(_entries(old, new))
    assert alert.event_key == "F1" and alert.severity == "emergency_warning"
    assert sa_cfs.parse(_entries(new))[0].event_key == "F1"


def test_test_messages_are_dropped_and_a_cancel_is_closed():
    assert sa_cfs.parse(_entries(("F2-2026-11-30T10:00:00+10:30", "s", "Test", "Alert", "Emergency Warning"))) == []
    [alert] = sa_cfs.parse(_entries(("F3-2026-11-30T10:00:00+10:30", "s", "Actual", "Cancel", "Emergency Warning")))
    assert alert.closed is True


def test_a_newer_cancel_or_downgrade_is_never_outranked_by_an_older_warning():
    old = ("F7-2026-11-30T10:00:00+10:30", "2026-11-30T10:00:00+10:30", "Actual", "Alert", "Emergency Warning")
    cancel = ("F7-2026-11-30T11:00:00+10:30", "2026-11-30T11:00:00+10:30", "Actual", "Cancel", "Advice")
    lower = ("F7-2026-11-30T11:00:00+10:30", "2026-11-30T11:00:00+10:30", "Actual", "Update", "Advice")
    for pair in ((old, cancel), (cancel, old)):
        assert sa_cfs.parse(_entries(*pair))[0].closed is True
    for pair in ((old, lower), (lower, old)):
        assert sa_cfs.parse(_entries(*pair))[0].severity == "advice"


def test_a_cancel_without_a_level_still_ends_a_flood_warning():
    old = ("F9-2026-11-30T10:00:00+10:30", "2026-11-30T10:00:00+10:30", "Actual", "Alert", "Emergency Warning")
    new = ("F9-2026-11-30T12:00:00+10:30", "2026-11-30T12:00:00+10:30", "Actual", "Cancel", "Incident")
    for pair in ((old, new), (new, old)):
        raw = _entries(*pair).replace(b"<event>Fire</event>", b"<event>Flood</event>")
        [alert] = sa_cfs.parse(raw)
        assert alert.closed is True
