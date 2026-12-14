"""An incident that passes detection stays in the delivered edition for seven days, labelled, and leaves on day eight or on closure."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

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


def test_a_closing_report_is_shown_as_closure_and_nothing_vanishes():
    events = [event(INCIDENT, FIRST - timedelta(hours=30)),
              event("Hospital data breach: investigation closed, patient files", FIRST - timedelta(hours=2), "2")]
    text = "\n".join(on_day(3, events))
    assert "patient files" in text and "closure reported" in text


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


@pytest.mark.parametrize("title", [
    "How hospitals can respond when a data breach exposes patient files", "Study finds most hospital data breaches start with email",
    "Bank launches insurance cover for data breach victims", "Telco agrees class action settlement over data breach",
    "Regulator consults on new data breach reporting rules", "Hospital denies patient files were stolen in data breach",
])
def test_framed_reports_are_not_listed_as_incidents(title):
    assert on_day(1, [event(title, FIRST - timedelta(hours=2))]) == []


def test_a_report_the_edition_already_cites_is_not_repeated_under_another_headline():
    events = [event(INCIDENT, FIRST - timedelta(hours=2))]
    assert oi.lines(events, now=FIRST, already="- other wording [inc-0000000000; evidence: ABC News #10000000]") == []


def delivered(day, events):
    """The morning edition as the pipeline composes it: assessment sections, the block, then compaction to what is sent."""
    from intelligence import eod_assessment as ea

    now = FIRST + timedelta(days=day - 1)
    recent = [e for e in events if datetime.fromisoformat(e["collected_at"]) >= now - timedelta(hours=ea.WINDOW_HOURS)]
    lines = [f"<b>MORNING BRIEF — {now:%A %d %B %Y}</b>", ""]
    for heading, body in ea.assess_morning(recent, None, now=now):
        lines += [f"<b>{heading}</b>", *body, ""]
    block = oi.lines(events, now=now, already="\n".join(lines))
    if block:
        lines += [f"<b>{oi.HEADING}</b>", *block, ""]
    return brief_compact.delivered_part(brief_compact.compose("\n".join(lines)))


@pytest.mark.parametrize("title", [INCIDENT, "Cyber attack on energy retailer, customer bank details accessed"])
def test_the_delivered_edition_keeps_an_incident_for_seven_days(title):
    events = [event(title, FIRST - timedelta(hours=2))]
    stem = title[:30]
    for day in range(1, 8):
        text = delivered(day, events)
        assert text.count(stem) >= 1, (day, text)
        if day >= 5:                                                    # past the 72 h assessment window: one short line only
            assert text.count(stem) == 1 and "no new reporting since" in text, (day, text)
    assert stem not in delivered(8, events)


def test_a_denial_is_shown_beside_the_incident_and_does_not_remove_it(monkeypatch):
    monkeypatch.setenv(oi.FLAG, "1")
    events = [event(INCIDENT, FIRST - timedelta(hours=2)), event("Hospital says no patient files were stolen", FIRST + timedelta(hours=20), "2")]
    text = delivered(3, events)
    assert "link not established" in text and "says no patient files were stolen" in text and "patient files stolen" in text
    assert "disputed" not in text


def test_a_possible_restoration_is_shown_and_the_incident_stays(monkeypatch):
    monkeypatch.setenv(oi.FLAG, "1")
    events = [event("Cyber attack halts ambulance dispatch system", FIRST - timedelta(hours=2)),
              event("Ambulance dispatch system restored after cyber attack", FIRST + timedelta(hours=20), "2")]
    text = delivered(3, events)
    assert "halts ambulance dispatch" in text and "restored after cyber attack" in text and "no new reporting" not in text


def test_identity_stays_with_the_earliest_report_when_a_follow_up_arrives(monkeypatch):
    import re

    monkeypatch.setenv(oi.FLAG, "1")
    events = [event(INCIDENT, FIRST - timedelta(hours=2)),
              event("Hospital data breach: patient files now posted online", FIRST + timedelta(hours=44), "2")]
    seen = [set(re.findall(r"inc-[0-9a-f]{10}", delivered(day, events))) for day in (1, 3)]
    assert seen[0] == seen[1] or not seen[0] or not seen[1], seen


@pytest.mark.parametrize("later", ["Patient files were never stolen from hospital, chief insists", "Hospital patient files untouched after review",
                                   "Hospital systems and patient files back to normal"])
def test_an_unrecognised_later_report_is_shown_and_nothing_vanishes(monkeypatch, later):
    monkeypatch.setenv(oi.FLAG, "1")
    events = [event(INCIDENT, FIRST - timedelta(hours=2)), event(later, FIRST + timedelta(hours=20), "2")]
    for day in (2, 3, 6):
        text = delivered(day, events)
        assert "patient files" in text.lower() and "no new reporting" not in text, (day, text)
        assert later[:30] in text, (day, text)


@pytest.mark.parametrize("first,other,same", [
    ("Cedar Foods hit by ransomware attack", "Ransomware forces Birch Dairy to close warehouses", "Cedar Foods says stolen files are real"),
    ("St Anne Clinic patient files stolen in cyber attack", "Lakeside Clinic confirms patient files stolen", "St Anne Clinic denies patient files were taken"),
    ("Northern Rail ticket system breached, customer records stolen", "Harbour Ferries ticket system breached", "Northern Rail customers still waiting on records"),
    ("Riverton Council payroll files stolen in cyber attack", "Ashby Council payroll files stolen in cyber attack", "Riverton Council says payroll files untouched"),
])
def test_only_the_same_organisation_is_attached(first, other, same):
    events = [event(first, FIRST - timedelta(hours=2)), event(other, FIRST + timedelta(hours=10), "2"), event(same, FIRST + timedelta(hours=20), "3")]
    view = SimpleNamespace(report_ids=[str(events[0]["id"])])
    _first, later, maybe = oi.linked(view, events)
    assert [e["title"] for e in later + maybe] == [same]                  # the other organisation appears in neither


def _linked(first, *others):
    events = [event(first, FIRST - timedelta(hours=2))] + [event(t, FIRST + timedelta(hours=10 + n), str(n + 2)) for n, t in enumerate(others)]
    _f, later, maybe = oi.linked(SimpleNamespace(report_ids=[str(events[0]["id"])]), events)
    return [e["title"] for e in later], [e["title"] for e in maybe]


@pytest.mark.parametrize("unrelated", [
    "Birch Dairy payroll files stolen in ransomware attack",
    "Birch Dairy says supplier Cedar Foods was not involved in its ransomware attack",
])
def test_another_organisation_never_joins_the_history(unrelated):
    later, _maybe = _linked("Cedar Foods payroll files stolen in ransomware attack", unrelated)
    assert later == []


def test_the_same_organisation_alone_is_not_enough_and_unknown_wording_is_still_shown():
    later, maybe = _linked("Cedar Foods payroll files stolen in ransomware attack",
                           "Cedar Foods opens a second bakery", "Cedar Foods insists nothing ever left the building")
    assert later == [] and len(maybe) == 2
    words = oi.latest_words([], [event("Cedar Foods insists nothing ever left the building", FIRST, "9")])
    assert "link not established" in words and "insists nothing" in words


def test_the_same_organisations_restoration_is_labelled_and_does_not_close(monkeypatch):
    monkeypatch.setenv(oi.FLAG, "1")
    events = [event("Cedar Foods confirms data breach after payroll files stolen", FIRST - timedelta(hours=2)),
              event("Cedar Foods says payroll systems restored after data breach", FIRST + timedelta(hours=20), "2")]
    text = delivered(3, events)
    assert "restoration reported" in text and "payroll files stolen" in text


def _grouped(*titles):
    events = [event(t, FIRST + timedelta(hours=n * 6), str(n + 1)) for n, t in enumerate(titles)]
    _f, later, maybe = oi.linked(SimpleNamespace(report_ids=[str(e["id"]) for e in events]), events)
    return [e["title"] for e in later], [e["title"] for e in maybe]


@pytest.mark.parametrize("other", ["Lakeside Clinic confirms patient files stolen", "Regal Cinemas booking system restored after cyber attack"])
def test_a_grouped_report_from_another_organisation_is_left_out(other):
    assert _grouped("St Anne Clinic patient files stolen in cyber attack", other) == ([], [])


def test_the_short_form_of_a_name_is_the_same_organisation():
    later, maybe = _linked("Kestrel Group payroll files stolen in cyber attack", "Kestrel denies data breach", "Kestrel opens new warehouses")
    assert later == ["Kestrel denies data breach"] and maybe == ["Kestrel opens new warehouses"]


def test_a_shared_thing_without_the_same_kind_of_event_is_only_possible():
    later, maybe = _linked("Cedar Foods warehouses shut by ransomware attack", "Cedar Foods announces two new warehouses")
    assert later == [] and len(maybe) == 1


def test_an_excluded_report_is_not_counted_cited_or_dated(monkeypatch):
    events = [event("St Anne Clinic confirms data breach after patient files stolen", FIRST - timedelta(hours=60)),
              event("Lakeside Clinic confirms data breach after patient files stolen", FIRST - timedelta(hours=2), "2", "Other News")]
    build = oi.be.build_evidence

    def grouped(evs, **kw):                       # the detector wrongly grouping the two
        out = build(evs, **kw)
        if len(evs) == 2 and len(out.incidents) == 2:
            a, b = out.incidents[0], out.incidents[1]
            a.reports.extend(b.reports)
            out.incidents.remove(b)
        return out

    monkeypatch.setattr(oi.be, "build_evidence", grouped)
    line = next(x for x in oi.lines(events, now=FIRST) if "St Anne" in x.split(" (")[0])
    assert "1 report(s)" in line and "Other News" not in line and "Lakeside" not in line and "no new reporting since" in line


def test_a_closure_the_detector_grouped_is_shown_and_the_incident_stays(monkeypatch):
    events = [event("Harbour Bank confirms data breach after customer files stolen", FIRST - timedelta(hours=30)),
              event("Harbour Bank says data breach incident is closed", FIRST - timedelta(hours=2), "2")]
    build = oi.be.build_evidence

    def grouped(evs, **kw):
        out = build(evs, **kw)
        if len(evs) == 2 and len(out.incidents) == 2:
            a, b = sorted(out.incidents, key=lambda v: v.last_seen)
            a.reports.extend(b.reports)
            a.last_seen = b.last_seen
            out.incidents.remove(b)
        return out

    monkeypatch.setattr(oi.be, "build_evidence", grouped)
    found = oi.lines(events, now=FIRST)
    assert any("closure reported" in x and "customer files stolen" in x for x in found), found


def test_only_verified_whole_name_aliases_join_reports(monkeypatch, tmp_path):
    first, later_title = "National Harbour Bank confirms data breach after files stolen", "NHB denies data breach"
    assert _linked(first, later_title)[0] == []
    (tmp_path / "a.json").write_text('[["National Harbour Bank", "NHB"]]')
    monkeypatch.setenv(oi.ALIASES_ENV, str(tmp_path / "a.json"))
    assert _linked(first, later_title)[0] == [later_title]
    assert _linked(first, "Harbour Ferries denies data breach")[0] == []
