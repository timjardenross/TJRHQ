"""Material New Zealand hazards reach the morning assessment as international items. Made-up reports; no database or network."""
from datetime import datetime, timezone

import pytest

from intelligence import eod_assessment as ea

NOW = datetime.now(timezone.utc)
MET, GEO = "MetService NZ CAP Warnings", "GeoNet NZ Quake CAP"


def sections(title, source=MET):
    e = {"id": "33333333-aaaa", "title": title, "summary": "", "source": source, "geography": "APAC", "collected_at": NOW.isoformat(),
         "published_at": NOW.isoformat(), "url": "https://example.invalid/n"}
    return dict(ea.assess_morning([e], None, now=NOW, caveat=None, coverage=[], limitations=[], retained=[], judgements=None,
                                  evening_row=None))


def where(title, source=MET):
    head = title[:25]
    return [h for h, lines in sections(title, source).items() if any(head in line for line in lines)]


@pytest.mark.parametrize("source,title", [
    (MET, "Red Warning - Heavy Rain for Wellington"),
    (MET, "Orange Warning - Heavy Rain, power outages in Wellington"),
    (MET, "Heavy snow, state highway closed near Taupo"),
    (GEO, "Severe earthquake near Seddon"),
])
def test_material_warnings_are_international_and_labelled_new_zealand(source, title):
    found = where(title, source)
    assert "5. INTERNATIONAL LEADING INDICATORS" in found
    assert not {"3. NATIONAL AND SYSTEMIC RESILIENCE"} & set(found)
    text = "\n".join(sections(title, source)["5. INTERNATIONAL LEADING INDICATORS"])
    assert "New Zealand" in text


@pytest.mark.parametrize("source,title", [
    (MET, "Orange Warning - Heavy Rain for Wellington"),
    (MET, "Orange Warning - Severe Gale for Wellington"),
    (MET, "Severe Thunderstorm Watch for Auckland"),
    (MET, "Red Warning - Heavy Rain for Wellington lifted"),
    (GEO, "Minor earthquake near Seddon"),
    (GEO, "Strong earthquake near Seddon"),
    ("Some Other Weather Feed", "Red Warning - Heavy Rain for Wellington"),
])
def test_routine_notices_and_other_feeds_stay_out(source, title):
    assert "5. INTERNATIONAL LEADING INDICATORS" not in where(title, source)
    assert "3. NATIONAL AND SYSTEMIC RESILIENCE" not in where(title, source)


@pytest.mark.parametrize("title", [
    "Orange Warning - Heavy Rain, Wellington flights cancelled", "Orange Warning - Heavy Snow, ferry services have been cancelled",
    "Orange Warning - Heavy Rain, cancelled trains in Wellington", "Orange Warning - Heavy Rain, no end in sight, state highway closed",
])
def test_cancelled_travel_and_affirmed_disruption_are_kept(title):
    assert "5. INTERNATIONAL LEADING INDICATORS" in where(title)


@pytest.mark.parametrize("title", [
    "Orange Warning - Heavy Rain, no power outages expected", "Orange Warning - Heavy Rain, power outages unlikely",
    "Orange Warning - Heavy Rain, roads aren't closed", "Orange Warning - Gale, severe weather not expected",
    "Orange Warning - Heavy Rain cancelled", "Red Warning - Heavy Rain, flights cancelled, warning now lifted",
    "Heavy snow, state highway closure lifted", "Orange Warning - Heavy Rain, power restored after outages",
])
def test_negated_or_ended_disruption_is_not_material(title):
    assert "5. INTERNATIONAL LEADING INDICATORS" not in where(title)


@pytest.mark.parametrize("title", [
    "Orange Warning - Heavy Rain, power network operating without disruption", "Orange Warning - Heavy Rain, power outages ruled out",
    "Orange Warning - Heavy Rain, trains operating normally despite closures elsewhere", "Orange Warning - Heavy Rain, power outages possible",
    "Orange Warning - Heavy Rain, roads may be closed", "Orange Warning - Heavy Rain, outages averted, power unaffected",
])
def test_denied_or_forecast_disruption_is_not_material(title):
    assert "5. INTERNATIONAL LEADING INDICATORS" not in where(title)


def test_being_without_an_essential_service_is_still_disruption():
    assert "5. INTERNATIONAL LEADING INDICATORS" in where("Orange Warning - Heavy Rain, thousands without power")


@pytest.mark.parametrize("qualifiers", ["any significant", "any major", "any further", "any further major service", "significant reported"])
def test_stacked_qualifiers_still_deny_disruption(qualifiers):
    assert "5. INTERNATIONAL LEADING INDICATORS" not in where(f"Orange Warning - Heavy Rain, power network operating without {qualifiers} disruption")


def test_without_power_after_damage_is_still_disruption():
    assert "5. INTERNATIONAL LEADING INDICATORS" in where("Orange Warning - Heavy Rain, thousands without power after damage")
