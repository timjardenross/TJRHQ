"""Priority 3, Increment 1: brief fixes and selection on stated consequence. Invented reports; no network, no send, no model."""
from __future__ import annotations

import json
import socket
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intelligence import brief_compact as bc
from intelligence import brief_editorial as editorial
from intelligence import captains_brief as cb
from intelligence import eod_assessment as ea

NOW = datetime(2026, 11, 26, 7, 0, tzinfo=timezone.utc)          # 18:00 Melbourne
MORNING = datetime(2026, 11, 25, 20, 0, tzinfo=timezone.utc)     # 07:00 Melbourne
P3 = (ea.FIXES_FLAG, ea.SELECTION_FLAG, cb.MIDDAY_BASELINE_FLAG)


@pytest.fixture(autouse=True)
def _isolation(monkeypatch, tmp_path):
    for flag in (*P3, "BRIEF_COLLECTION_NOTICE", "BRIEF_COVERAGE_V1", "DELIVERY_TIERS_V1"):
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setenv(bc.V2_FLAG, "1")
    monkeypatch.setenv("INTEL_INVESTIGATIONS_DIR", str(tmp_path / "inv"))
    monkeypatch.setenv("PDB_JUDGEMENTS_DIR", str(tmp_path / "judgements"))
    monkeypatch.setattr(cb, "_sb_request", lambda *a, **k: [])
    monkeypatch.setattr(cb, "_sb_get", lambda *a, **k: [])

    def boom(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket, "socket", boom)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(ea.FIXES_FLAG, "1")
    monkeypatch.setenv(ea.SELECTION_FLAG, "1")


def event(n, title, at, source="ABC News", geography="AU"):
    return {"id": f"{n:08x}-0000-4000-8000-000000000000", "title": title, "summary": "", "source": source, "geography": geography,
            "collected_at": at.isoformat(), "published_at": at.isoformat(), "url": f"https://example.org/{n}"}


def morning_row(text="- nothing carried"):
    return {"brief_text": text, "generated_at": MORNING.isoformat(), "collection_caveat": None}


def assess(events, row=None):
    return dict(ea.assess(events, row if row is not None else morning_row(), now=NOW))


LATE = NOW - timedelta(hours=3)
OUTAGE = event(1, "Telstra outage leaves thousands of customers without mobile service in Victoria", MORNING - timedelta(hours=2))
NEW_OUTAGE = event(2, "Westpac payments outage stops card transactions across New South Wales", LATE)
OPERATOR = event(3, "AEMO declares ‘Major incident’ with its API systems", LATE, "WattClarity")
FOREIGN = event(4, "Cyberattack on French bank Exemple exposes customer data, disrupts transactions", LATE,
                "The Record (Recorded Future News)", "GLOBAL")


def test_with_the_flags_unset_no_section_is_added_and_a_publication_keeps_the_old_wording():
    publication = event(5, "APRA releases notes on an industry roundtable", LATE, "APRA Media Releases")
    sections = ea.assess([OPERATOR, FOREIGN, publication], morning_row(), now=NOW)
    assert [h.split(".")[0] for h, _ in sections] == [str(n) for n in range(1, 9)]
    items = ea.policy_items([publication], MORNING, NOW)
    assert items[0].rank == 0 and items[0].reason == "" and items[0].line().startswith("- DECISION or enforcement action: APRA")


# ── direction and change ─────────────────────────────────────────────────────

def test_new_reporting_alone_is_not_a_deterioration(on):
    lines = assess([event(6, "CISA Adds One Known Exploited Vulnerability to Catalog", LATE, "CISA Alerts", "US")])[ea.CHANGE_ASSESSMENT_HEADING]
    assert lines[0].startswith("- Direction: cannot be assessed") and "deteriorated" not in lines[0]


def test_nothing_material_says_there_is_no_material_change(on):
    lines = assess([event(7, "Local council opens a new library", LATE)])[ea.CHANGE_ASSESSMENT_HEADING]
    assert any(x.startswith("- No material change in monitored events or regulator actions since 07:00") for x in lines)


def test_without_a_morning_record_change_cannot_be_assessed(on):
    lines = dict(ea.assess([NEW_OUTAGE], None, now=NOW))[ea.CHANGE_ASSESSMENT_HEADING]
    assert all("cannot be assessed" in x for x in lines)


def test_a_new_disruption_states_the_consequence_it_rests_on(on):
    lines = assess([NEW_OUTAGE])[ea.CHANGE_ASSESSMENT_HEADING]
    assert lines[0].startswith("- Direction: deteriorated: consequence: a service disruption not reported this morning")


def test_a_restoration_is_an_improvement_on_duration(on):
    restored = event(8, "Telstra restores mobile service in Victoria after outage", LATE, "iTnews")
    incident = ea.build_items([OUTAGE], None, MORNING)[0].view.incident_id
    row = morning_row(f"- {OUTAGE['title']} (ongoing; 1 reports; {incident})\n    NEW x [00000001]")
    assert assess([OUTAGE, restored], row)[ea.CHANGE_ASSESSMENT_HEADING][0].startswith("- Direction: improved: duration")


def test_the_change_list_is_capped(on):
    reports = [event(20 + n, f"{bank} payments outage stops card transactions across Queensland", LATE) for n, bank in
               enumerate(("Westpac", "ANZ", "Suncorp", "Medibank", "Telstra", "Optus", "Qantas"))]
    lines = assess(reports)[ea.CHANGE_ASSESSMENT_HEADING]
    assert len(lines) <= 2 + ea.EVENING_CHANGE_LIMIT


# ── classification ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("title,rank", [("APRA and ASIC release notes on Superannuation CEO Roundtables", 2),
                                        ("APRA releases quarterly insurance statistics", 2),
                                        ("APRA finalises prudential standard on operational risk", 0),
                                        ("ASIC sues Example Super over insurance report", 0),
                                        ("RBA keeps the cash rate unchanged", 0)])
def test_a_publication_is_not_a_decision_and_the_reason_is_stated(on, title, rank):
    item = ea.policy_items([event(9, title, LATE, "APRA Media Releases")], MORNING, NOW)[0]
    assert item.rank == rank and item.reason.startswith("classified")
    assert item.reason in item.line()


def test_one_publication_on_two_feeds_appears_once_and_is_not_counted_as_a_decision(on):
    title = "APRA and ASIC release notes on Superannuation CEO Roundtables"
    events = [event(10, title, LATE, "APRA Media Releases"), event(11, title, LATE, "APRA Publications")]
    sections = assess(events)
    lines = sections[ea.CHANGE_ASSESSMENT_HEADING]
    assert sum("Roundtables" in x for x in lines) == 1 and any("publication, not a decision" in x for x in lines)
    assert "decision(s) or action(s)" not in " ".join(sections["1. EXECUTIVE BOTTOM LINE"])


# ── selection on stated consequence ──────────────────────────────────────────

def test_the_two_omitted_kinds_are_added_without_changing_priority_or_relevance(on):
    items = ea.build_items([OPERATOR, FOREIGN], ea.parse_morning(morning_row()), NOW)
    assert not any(ea._material(i) for i in items)                      # the normal selection still leaves both out
    lines = assess([OPERATOR, FOREIGN])[ea.SELECTED_HEADING]
    assert len(lines) == 2 and lines[0].startswith("- AEMO declares") and "effect on services not established" in lines[0]
    assert "no Australian link established" in lines[1] and "single source" in lines[1]


@pytest.mark.parametrize("report", [
    event(12, "Grid operator may face a major incident with its systems", LATE, "WattClarity"),
    event(13, "AEMO exercise simulates a major incident with its API systems", LATE, "WattClarity"),
    event(14, "Cyberattack on a French museum exposes visitor data", LATE, "The Record (Recorded Future News)", "GLOBAL"),
    event(15, "Cyberattack on French bank Exemple under review by court", LATE, "The Record (Recorded Future News)", "GLOBAL"),
    event(16, "AEMO publishes its annual planning statement", LATE, "WattClarity"),
])
def test_hedged_exercise_off_sector_and_routine_reports_are_not_added(on, report):
    assert ea.SELECTED_HEADING not in assess([report])


def test_at_most_two_are_added_and_nothing_from_before_the_morning_brief(on):
    more = [event(30 + n, f"Cyberattack on {country} bank {name} exposes customer data", LATE, "The Record (Recorded Future News)", "GLOBAL")
            for n, (country, name) in enumerate((("Spanish", "Ejemplo"), ("German", "Beispiel"), ("Italian", "Esempio")))]
    assert len(assess([OPERATOR, FOREIGN, *more])[ea.SELECTED_HEADING]) == ea.SELECTION_LIMIT == 2
    early = {**OPERATOR, "collected_at": (MORNING - timedelta(hours=1)).isoformat()}
    assert ea.SELECTED_HEADING not in assess([early])


def test_shadow_mode_adds_nothing_and_logs_what_it_would_add(monkeypatch, caplog):
    monkeypatch.setenv(ea.SELECTION_FLAG, "shadow")
    caplog.set_level("INFO", logger="eod_assessment")
    assert ea.SELECTED_HEADING not in assess([OPERATOR])
    assert "shadow: 1 item(s)" in caplog.text


# ── delivered text ───────────────────────────────────────────────────────────

NOTICE = "COLLECTION INCOMPLETE. Collecting: regulators. Not collected: energy; water."


def full_evening(sections):
    lines = [f"⚠️ <b>{NOTICE}</b>", "", "<b>🌙 END-OF-DAY ASSESSMENT — Thursday 26 November 2026</b>", "<i>18:00 AEDT</i>", ""]
    for heading, body in sections:
        lines += [f"<b>{heading}</b>", *body, ""]
    return "\n".join(lines)


def delivered(events, warnings=()):
    sections = ea.assess(events, morning_row(), now=NOW, coverage=list(warnings))
    return bc.delivered_part(bc.compose(full_evening(sections), ""))


def test_the_evening_edition_states_change_once_coverage_once_and_no_portal(on):
    text = delivered([NEW_OUTAGE, OPERATOR, FOREIGN])
    assert "Operational resilience outlook since 07:00: deteriorated: consequence" in text
    assert text.count("• New: Westpac payments outage") == 1 and "NEW" not in text and "New event" not in text      # listed once
    assert "No Australian service disruption" not in text                                                          # never contradicted
    assert "Insufficient coverage" not in text and text.count("Collection is absent") == 1
    assert "portal" not in text and editorial.SELECTED_TITLE in text and "French bank Exemple" in text


def test_with_the_flags_unset_the_delivered_evening_keeps_the_old_wording():
    text = delivered([NEW_OUTAGE, OPERATOR])
    assert "Insufficient coverage" in text and "detail is in the portal." in text and editorial.SELECTED_TITLE not in text


def test_differing_warnings_are_never_merged_with_the_flags_on(on):
    warnings = [f"- Warning: {level}, {hazard}, {place}, {state}; source x; last seen 26 Nov 17:00 AEDT." for level, hazard, place, state in
                (("Emergency Warning", "bushfire", "Alpha", "WA"), ("Watch and Act", "flood", "Beta", "VIC"), ("Watch and Act", "bushfire", "Gamma", "TAS"))]
    text = delivered([NEW_OUTAGE], warnings)
    for expected in ("Emergency Warning: bushfire at Alpha (WA).", "Watch and Act: flood at Beta (VIC).", "Watch and Act: bushfire at Gamma (TAS)."):
        assert expected in text
    assert "bushfires at Alpha" not in text and "Emergency Warning bushfire warnings at Alpha, Beta" not in text


def test_portal_pointers_are_removed():
    assert editorial.without_portal("x; and 3 more in the dossier y (reason in the portal); detail is in the portal.") == "x; and 3 more y."


# ── research findings ────────────────────────────────────────────────────────

def register(tmp_path, *notes):
    path = tmp_path / "register.jsonl"
    path.write_text("\n".join(json.dumps({"type": "case_note", "id": "INV-X", "at": at, "research_findings": [
        {"claim": "A claim", "status": "reported_unverified", "finding": finding, "limits": "", "as_of": at[:10]}]}) for at, finding in notes))
    return path


def test_a_finding_repeats_only_when_it_changed_and_says_what(tmp_path):
    first = register(tmp_path, ("2026-11-26T01:00:00+00:00", "one"))
    key = ("INV-X", "A claim")
    assert editorial.finding_changes(date(2026, 11, 26), True, first) == {key: ""}             # first recorded today
    assert editorial.finding_changes(date(2026, 11, 27), True, first) == {}                    # not repeated the next day
    again = register(tmp_path, ("2026-11-26T01:00:00+00:00", "one"), ("2026-11-27T01:00:00+00:00", "one"))
    assert editorial.finding_changes(date(2026, 11, 27), True, again) == {}                    # recorded again, not changed
    revised = register(tmp_path, ("2026-11-26T01:00:00+00:00", "one"), ("2026-11-27T01:00:00+00:00", "two"))
    assert editorial.finding_changes(date(2026, 11, 27), True, revised) == {key: "what was found revised"}
    assert editorial.finding_changes(date(2026, 11, 27), True, tmp_path / "missing") is None   # unknown: nothing suppressed


def test_an_unchanged_finding_is_left_out_and_a_changed_one_says_what():
    finding = {"claim": "A claim", "status": "reported_unverified", "finding": "Seen.", "limits": "", "as_of": "2026-11-26"}
    run = lambda changed: editorial._priority_developments([], [], [], [], {"INV-X": [finding]}, [], date(2026, 11, 26), changed_findings=changed)
    assert run({}) == []
    assert run({("INV-X", "A claim"): "status revised"})[0].endswith("Changed since the last brief: status revised.")
    assert run(None) and "Changed since" not in run(None)[0]


# ── midday ───────────────────────────────────────────────────────────────────

def test_a_baseline_in_the_future_is_replaced_by_the_stored_morning_time(monkeypatch):
    noon = datetime(2026, 11, 26, 1, 30, tzinfo=timezone.utc)                  # 12:30 Melbourne
    monkeypatch.setattr(cb, "_get_todays_morning_record", lambda: {"generated_at": "2026-11-25T20:05:00+00:00"})
    assert cb._midday_since("2026-11-26T06:00:00Z", noon) == "2026-11-25T20:05:00+00:00"
    assert cb._midday_since("2026-11-25T20:05:08+00:00", noon) == "2026-11-25T20:05:08+00:00"
    monkeypatch.setattr(cb, "_get_todays_morning_record", lambda: None)
    assert cb._midday_since("2026-11-26T06:00:00Z", noon) == "2026-11-25T20:00:00+00:00"


def test_midday_is_unchanged_with_the_flags_unset_and_deduplicates_with_the_baseline_flag(monkeypatch):
    seen = []
    rows = [{"raw_title": "Same notes"}, {"raw_title": "Same  Notes"}]
    monkeypatch.setattr(cb, "_get_new_signals_since", lambda since: seen.append(since) or list(rows))
    assert cb.check_midday_signals("2099-01-01T00:00:00Z") == rows and seen == ["2099-01-01T00:00:00Z"]
    monkeypatch.setenv(cb.MIDDAY_BASELINE_FLAG, "1")
    assert cb.check_midday_signals("2099-01-01T00:00:00Z") == rows[:1] and not seen[-1].startswith("2099")


def test_selected_items_keep_a_place_at_midday_and_carry_their_label(monkeypatch):
    monkeypatch.setattr(cb, "_get_new_signals_since", lambda since: [{"raw_title": f"Ranked {n}"} for n in range(9)])
    monkeypatch.setattr(cb, "_midday_selected", lambda since: [{"raw_title": "Picked", "selection_note": "reported, single source"}])
    signals = cb.check_midday_signals("2026-11-25T20:00:00+00:00")
    assert len(signals) == cb.MIDDAY_LIMIT and signals[-1]["raw_title"] == "Picked"
    assert "reported, single source" in cb.generate_midday_update(signals)


def test_the_discovery_call_site_leaves_the_text_alone_when_nothing_is_there(monkeypatch):
    assert cb._discovery_additions("brief") == "brief"                              # flags unset: nothing is read
    monkeypatch.setenv("PDB_P3_WATCH_ITEMS", "1")
    monkeypatch.setitem(sys.modules, "intelligence.discovery_selection", None)       # import raises, as when the module is absent
    assert cb._discovery_additions("brief") == "brief"
