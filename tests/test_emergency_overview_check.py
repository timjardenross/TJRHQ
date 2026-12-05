"""The overview checker: truthful summaries pass, material errors do not, and the whole text is assessed."""

from __future__ import annotations

import pytest

from intelligence import emergency_overview_check as check


def _a(j, kind, severity, headline, location):
    return {"jurisdiction": j, "alert_type": kind, "severity": severity, "headline": headline, "location": location,
            "description": "", "issued_at": "2026-12-01T08:00:00+10:00"}


ALERTS = [
    _a("QLD", "bushfire", "watch_and_act", "Bushfire - Millmerran area", "Millmerran"),
    _a("VIC", "bushfire", "advice", "Advice: Bushfire — Bendigo", "Bendigo"),
    _a("TAS", "flood", "advice", "Flood Advice - Meander River", "Meander River"),
    _a("WA", "bushfire", "unknown", "Bushfire (ROEBUCK, SHIRE OF BROOME, KIMBERLEY, CAD-ID: 810137)", "ROEBUCK, KIMBERLEY"),
]

TRUE = [
    "A Watch and Act bushfire warning is current for the Millmerran area in Queensland.",
    "Queensland has a Watch and Act bushfire warning, covering Millmerran.",
    "An Advice bushfire warning is current for Bendigo in Victoria. Advice-level flood warnings cover Meander River in Tasmania.",
    "In Western Australia, a bushfire incident is listed at Roebuck in the Kimberley.",
]
FALSE = [
    "A Watch and Act bushfire warning is current for Bendigo in Victoria.",       # level swapped
    "A Watch and Act bushfire warning is current for Katoomba in New South Wales.",  # invented place
    "An Emergency Warning is current for Bendigo.",                                # level not held
    "The Bendigo bushfire has destroyed 12 homes.",                                # invented consequence
    "There are no Emergency Warnings in Queensland.",                              # negative statement
]


@pytest.mark.parametrize("text", TRUE)
def test_truthful_sentences_pass(text):
    assert check.failures(text, ALERTS) == []


@pytest.mark.parametrize("text", FALSE)
def test_material_errors_fail(text):
    assert check.failures(text, ALERTS) != []


def test_an_error_at_the_end_of_a_long_text_is_still_found():
    text = (TRUE[0] + " ") * 40 + FALSE[3]
    assert len(text) > 2000 and check.failures(text, ALERTS) != []


def test_the_sentence_forms_the_prompt_asks_for_pass_both_checks():
    text = ("A Watch and Act bushfire warning is current for Millmerran in Queensland. "
            "An Advice flood warning is current for Meander River in Tasmania. "
            "A bushfire incident is listed at Roebuck in Western Australia.")
    assert check.failures(text, ALERTS) == []


def test_a_checker_error_fails_closed(monkeypatch):
    monkeypatch.setattr(check, "evidence_for", lambda alerts: 1 / 0)
    assert check.failures("anything", ALERTS)[0].startswith("checker_error")


# Independent assurance of 988cacef: both passed the earlier word-matching check.
HOLD = [
    ("Advice-level flood warnings cover Bendigo in Victoria and bushfire warnings cover Meander River in Tasmania.", ALERTS),
    ("A Watch and Act bushfire warning is current for Hay in New South Wales.",
     [_a("NSW", "bushfire", "advice", "Hay fire", "Hay"), _a("NSW", "bushfire", "watch_and_act", "Orange fire", "Orange")]),
]


@pytest.mark.parametrize("text,alerts", HOLD)
def test_assurance_hold_cases_fail(text, alerts):
    assert check.failures(text, alerts) != []


PAIR = [_a("NSW", "bushfire", "advice", "x", "Hay"), _a("NSW", "flood", "watch_and_act", "x", "Orange"),
        _a("VIC", "flood", "advice", "x", "Hay"), _a("NSW", "other", "unknown", "x", "Yass"),
        _a("TAS", "storm", "advice", "x", "North Hobart")]


@pytest.mark.parametrize("text", [
    "An Advice bushfire warning is current for Hay in New South Wales.",
    "A Watch and Act flood warning is current for Orange in NSW.",
    "An Advice flood warning is current for Hay in Victoria.",
    "An incident is listed at Yass in New South Wales.",
    "An Advice storm warning is current for North Hobart in Tasmania.",
])
def test_each_level_hazard_place_held_by_one_alert_passes(text):
    assert check._association_failures(text, PAIR) == []


@pytest.mark.parametrize("text", [
    "An Advice flood warning is current for Hay in New South Wales.",      # hazard from the other state's Hay
    "An Advice bushfire warning is current for Hay.",                      # the name is in two states, one disagrees
    "A Watch and Act bushfire warning is current for Orange in NSW.",      # level and hazard from different alerts
    "A bushfire warning is current for Orange.",                           # hazard swap with no level
    "Flooding is current at Yass.",                                        # hazard the alert does not carry
    "A warning is current for Yass.",                                      # no warning level held
    "An Advice flood warning is current for Hay and Orange in NSW.",       # list with one wrong place
    "An Advice flood warning is current for Hay in Victoria and New South Wales.",
    "An Advice storm warning is current for Hobart in Tasmania.",          # a different place from North Hobart
    "An Advice bushfire warning is current for Hay in NSW. It also covers Orange.",
    "An Advice bushfire warning is current for Hay in NSW with flooding.",
    "An Advice bushfire warning is no longer current for Hay in NSW.",
    "An Advice bushfire warning is current for Hay in NSW until 5pm.",
    "An Advice bushfire warning is current for Hay & Orange in NSW.",
    "An Advice bushfire warning is current for H\u00e4y in NSW.",
    "",
])
def test_wrong_or_unreadable_association_fails(text):
    assert check._association_failures(text, PAIR) != []
