"""An incident that passes detection stays in the delivered edition for seven days, labelled, and leaves on day eight or on closure."""

from datetime import datetime, timedelta, timezone

import pytest

from intelligence import brief_compact
from intelligence import open_incidents as oi

FIRST = datetime(2026, 12, 14, 7, tzinfo=timezone.utc)
INCIDENT = "Hospital confirms data breach after patient files stolen"


def event(title, at, n="1", source="ABC News"):
    return {"id": f"{n}0000000-0000-0000-0000-000000000000", "title": title, "source": source, "geography": "AU",
            "published_at": at.isoformat(), "collected_at": at.isoformat()}


def on_day(day, events):
    return oi.lines(events, now=FIRST + timedelta(days=day - 1))


def test_one_incident_is_shown_new_then_still_open_then_gone():
    events = [event(INCIDENT, FIRST - timedelta(hours=2))]
    first = on_day(1, events)
    assert len(first) == 1 and "single source, unverified; new reporting" in first[0]
    for day in range(2, 8):
        later = on_day(day, events)
        assert len(later) == 1 and ("no new reporting since" in later[0] or day == 2), (day, later)
    assert on_day(8, events) == []


def test_a_closing_report_removes_it():
    events = [event(INCIDENT, FIRST - timedelta(hours=30)),
              event("Hospital data breach: investigation closed, patient files", FIRST - timedelta(hours=2), "2")]
    assert not [x for x in on_day(1, events) if "stolen" in x]


@pytest.mark.parametrize("title", ["Government proposes new data breach penalties", "Man sentenced over 2019 exam website hack",
                                   "How courts could protect sensitive files from hackers", "Storm wipes out school sports carnival"])
def test_a_non_event_never_appears(title):
    assert on_day(1, [event(title, FIRST - timedelta(hours=2))]) == []


def test_what_the_edition_already_shows_is_not_repeated():
    events = [event(INCIDENT, FIRST - timedelta(hours=2))]
    assert oi.lines(events, now=FIRST, already=INCIDENT) == []


def test_the_block_survives_compaction_into_the_delivered_text(monkeypatch):
    monkeypatch.setattr(brief_compact, "_compose", lambda full, previous: "short")
    full = f"<b>{oi.HEADING}</b>\n- {INCIDENT} (single source, unverified; new reporting)\n"
    assert INCIDENT in brief_compact.delivered_part(brief_compact.compose(full))


def test_the_flag_is_off_by_default(monkeypatch):
    monkeypatch.delenv(oi.FLAG, raising=False)
    from intelligence import captains_brief
    assert captains_brief._open_incident_lines([]) == []


def test_with_the_flag_on_the_brief_adds_the_block(monkeypatch):
    from intelligence import brief_evidence, captains_brief

    recent = datetime.now(timezone.utc) - timedelta(hours=2)
    monkeypatch.setenv(oi.FLAG, "1")
    monkeypatch.setattr(brief_evidence, "load_events", lambda get, **kw: [event(INCIDENT, recent)])
    monkeypatch.setattr(brief_evidence, "retrieval_note", lambda events, hours: "")
    out = captains_brief._open_incident_lines([])
    assert out[0] == f"<b>{oi.HEADING}</b>" and "patient files" in out[1]
