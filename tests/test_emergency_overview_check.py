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
    "Queensland has one Watch and Act bushfire warning, covering Millmerran.",
    "Advice-level warnings cover a bushfire near Bendigo in Victoria and flooding on the Meander River in Tasmania.",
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


def test_a_checker_error_fails_closed(monkeypatch):
    monkeypatch.setattr(check, "evidence_for", lambda alerts: 1 / 0)
    assert check.failures("anything", ALERTS)[0].startswith("checker_error")
