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
