"""TransLink service alerts. A made-up protocol-buffer feed; no network."""
from datetime import datetime, timedelta, timezone

import pytest

from intelligence import eod_assessment as ea
from intelligence.classification.classifier import classify
from intelligence.classification.filter import apply_filter
from intelligence.ingestion import translink_alerts as tl
from intelligence.models import IntelligenceItem

NOW = datetime.now(timezone.utc)


def varint(n):
    out = b""
    while True:
        out += bytes([(n & 0x7F) | (0x80 if n > 0x7F else 0)])
        n >>= 7
        if not n:
            return out


def field(number, value):
    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    value = value.encode() if isinstance(value, str) else value
    return varint(number << 3 | 2) + varint(len(value)) + value


def text(words):
    return field(1, field(1, words) + field(2, "en"))


def alert(ident, header, effect, start=-2, end=None):
    period = field(1, int((NOW + timedelta(hours=start)).timestamp()))
    if end is not None:
        period += field(2, int((NOW + timedelta(hours=end)).timestamp()))
    body = field(1, period) + field(7, effect) + field(10, text(header)) + field(11, text("A description that is not kept"))
    return field(2, field(1, ident) + field(5, body))


def feed(*alerts):
    return field(1, field(1, "2.0")) + b"".join(alerts)


FEED = feed(alert("a", "Made-up line trains suspended", 1), alert("b", "Made-up stop moved", 9),
            alert("c", "Made-up works next month", 1, start=240), alert("d", "Made-up closure now over", 1, start=-48, end=-24))


def test_current_alerts_only_disruption_first_with_the_period_start_and_no_description():
    found = tl.records(FEED, NOW, "https://translink.com.au/service-updates")
    assert [r["disruption"] for r in found] == [True, False]
    first = found[0]
    assert first["title"] == "South East Queensland transport service disruption (cancelled or suspended): Made-up line trains suspended"
    assert "not a publication date" in first["summary"] and "CC BY 4.0" in first["summary"] and "description" not in str(found)
    assert found[1]["summary"].startswith("[Impact: minor]")


@pytest.mark.parametrize("raw", [b"", b"<html>blocked</html>", b'{"error": 1}', FEED[:-3]])
def test_anything_that_is_not_a_whole_feed_raises(raw):
    with pytest.raises(ValueError):
        tl.records(raw, NOW, "https://example.invalid/")


def run(record):
    item = IntelligenceItem(source_id="x", source_name="TransLink SEQ service alerts", source_priority=3, source_confidence_weight=0.8,
                            source_category="transport", raw_title=record["title"], raw_summary=record["summary"], collected_at=NOW,
                            published_at=record["published_at"], canonical_url=record["url"] + "#1")
    return item, apply_filter([classify(item)])[0]


def test_a_disruption_reaches_the_morning_assessment_and_a_notice_is_stored_but_suppressed():
    major, minor = tl.records(FEED, NOW, "https://translink.com.au/service-updates")
    assert run(minor)[1].suppressed
    item, event = run(major)
    assert not event.suppressed and event.geography == "AU"
    row = {"id": "44444444-aaaa", "title": item.raw_title, "summary": item.raw_summary, "source": item.source_name, "geography": event.geography,
           "collected_at": NOW.isoformat(), "published_at": item.published_at.isoformat(), "url": item.canonical_url}
    sections = dict(ea.assess_morning([row], None, now=NOW, caveat=None, coverage=[], limitations=[], retained=[], judgements=None,
                                      evening_row=None))
    assert any("Queensland" in line for line in sections["3. NATIONAL AND SYSTEMIC RESILIENCE"])


# made-up headlines in the shapes the live feed carried on 30 Nov
@pytest.mark.parametrize("header,effect", [
    ("The 7:45am route 999 service from Made-up Street has been cancelled", 1),
    ("The 16:10 route N99 trip is cancelled", 1), ("Route 999 will run express past Made-up stops", 2),
    ("The 5.15pm train to Made-up will run express", 1), ("Route 999 delayed up to 15 minutes", 3),
    ("Made-up line weekend shuttle notice, 11 September", 2), ("Bus delays in Made-up, Otherplace and Thirdplace", 3),
    ("Route 999 buses suspended", 1), ("Made-up stop closed", 1), ("Made-up line trains no longer suspended", 1),
])
def test_trip_level_notices_and_delays_are_stored_but_suppressed(header, effect):
    (record,) = tl.records(feed(alert("a", header, effect)), NOW, "https://example.invalid/")
    assert not record["disruption"] and run(record)[1].suppressed


@pytest.mark.parametrize("header", [
    "Made-up line suspended", "All train services suspended", "Gold Coast trams not running", "Ferry services suspended",
    "Network-wide suspension of rail services", "Made-up line closed between Here and There, expect delays",
])
def test_line_mode_and_network_stoppages_are_reported(header):
    (record,) = tl.records(feed(alert("a", header, 1)), NOW, "https://example.invalid/")
    assert record["disruption"] and not run(record)[1].suppressed


TAIL = b"\x10\x80"
HEAD = field(1, field(1, "2.0"))


@pytest.mark.parametrize("raw", [
    field(1, field(1, "2.0") + TAIL), field(1, field(1, 1)), field(1, field(1, "")),
    HEAD + field(2, field(1, "a") + TAIL),                                   # damaged entity
    HEAD + field(2, field(1, "a") + field(5, field(7, 1) + TAIL)),           # damaged alert
    HEAD + field(2, field(1, "a") + field(5, field(1, field(1, 5) + TAIL) + field(10, text("x")))),   # damaged period
    HEAD + field(2, 7), HEAD + field(2, field(5, 7)),                         # wrong wire types
    HEAD + field(2, field(5, field(1, field(1, "soon")) + field(10, text("x")))),
])
def test_a_damaged_header_or_nested_message_raises(raw):
    with pytest.raises(ValueError):
        tl.records(raw, NOW, "https://example.invalid/")


def test_a_valid_empty_feed_is_quiet():
    assert tl.records(HEAD, NOW, "https://example.invalid/") == []


@pytest.mark.parametrize("header", [
    "Airport line suspension cancelled", "Rail services will not be suspended", "Made-up line suspension - cancelled",
    "Made-up line suspension has been withdrawn", "Ferry services won't be suspended", "Trains may be suspended",
    "Planned suspension of all train services called off",
])
def test_denied_or_called_off_stoppages_are_suppressed(header):
    (record,) = tl.records(feed(alert("a", header, 1)), NOW, "https://example.invalid/")
    assert not record["disruption"] and run(record)[1].suppressed


@pytest.mark.parametrize("header", ["Trams will not be running", "No train services on the Made-up line",
                                    "Ferry services suspended, no replacement buses"])
def test_stoppages_worded_with_a_negative_are_still_reported(header):
    (record,) = tl.records(feed(alert("a", header, 1)), NOW, "https://example.invalid/")
    assert record["disruption"]


@pytest.mark.parametrize("header", [
    "Airport line suspension - ruled out", "Ferry services suspension - called off", "Made-up line suspension: now averted",
    "Made-up line suspension, not proceeding", "Made-up line suspension - has been ruled out", "Made-up line suspension (not going ahead)",
])
def test_a_denial_in_its_own_clause_applies_to_the_stoppage(header):
    (record,) = tl.records(feed(alert("a", header, 1)), NOW, "https://example.invalid/")
    assert not record["disruption"] and run(record)[1].suppressed


@pytest.mark.parametrize("header", ["Airport line suspension - not necessary", "Made-up line suspension, no longer going to occur",
                                    "Made-up line suspension - false alarm", "Made-up line suspension: unnecessary after repairs"])
def test_a_denial_of_unknown_scope_reports_nothing(header):
    (record,) = tl.records(feed(alert("a", header, 1)), NOW, "https://example.invalid/")
    assert not record["disruption"] and run(record)[1].suppressed


@pytest.mark.parametrize("header", [
    "All train services suspended until 11pm", "Ferry network services suspended until 22:30", "Made-up line suspended from 9.15pm",
    "Made-up line trains suspended between 7pm and 9pm",
])
def test_a_timed_stoppage_of_a_line_or_mode_is_reported(header):
    (record,) = tl.records(feed(alert("a", header, 1)), NOW, "https://example.invalid/")
    assert record["disruption"] and not run(record)[1].suppressed


@pytest.mark.parametrize("header", ["The 7:45am train service is suspended until further notice", "Route 99 buses suspended until 11pm",
                                    "The 16:10 rail services trip suspended"])
def test_a_single_trip_or_route_with_a_time_stays_suppressed(header):
    (record,) = tl.records(feed(alert("a", header, 1)), NOW, "https://example.invalid/")
    assert not record["disruption"]
