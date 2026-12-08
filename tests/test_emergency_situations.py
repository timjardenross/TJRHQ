"""Deterministic incident/situation grouping and immediate-delivery rules (synthetic rows only)."""

from datetime import datetime, timedelta, timezone

from intelligence import emergency_situations as es

T0 = datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc)


def fire(key, sev, lat, lon, jur="VIC", src="vic_emergency", **kw):
    return {"source_key": src, "event_key": key, "jurisdiction": jur, "alert_type": "bushfire", "severity": sev,
            "latitude": lat, "longitude": lon, "location": f"Place {key}", **kw}


def bom(pid, headline, jur="NSW"):
    return {"source_key": f"bom_{jur.lower()}", "event_key": pid + jur, "jurisdiction": jur, "alert_type": "other",
            "severity": "unknown", "headline": headline, "description": f"BoM series {pid}"}


def test_nearby_fires_form_one_situation_distant_fire_another():
    rows = [fire("a", "advice", -37.0, 145.0), fire("b", "watch_and_act", -37.1, 145.1), fire("c", "advice", -38.5, 147.9)]
    sits = es.situations(rows)
    assert sorted(len(s.incidents) for s in sits) == [1, 2]
    assert sits[0].level == es.SERIOUS and len(sits[0].incidents) == 2


def test_bom_product_listed_by_two_states_is_one_incident():
    rows = [bom("IDN21033", "Severe Thunderstorm Warning", "NSW"), bom("IDN21033", "Severe Thunderstorm Warning", "ACT")]
    assert len(es.incidents(rows)) == 1


def test_bom_families_and_critical():
    assert es.family(bom("IDQ1", "Tropical Cyclone Warning")) == "cyclone"
    assert es.bom_critical(bom("IDQ1", "Tropical Cyclone Warning"))
    assert not es.bom_critical(bom("IDQ2", "Tropical Cyclone Watch"))
    assert es.warning_level(bom("IDN3", "Severe Thunderstorm Warning")) == es.SERIOUS
    assert es.warning_level(bom("IDN4", "Minor Flood Warning")) == es.MONITOR
    assert es.bom_critical(bom("IDN5", "Major Flood Warning"))


def test_new_emergency_warning_is_immediate_once():
    p = es.ImmediatePolicy()
    assert p.step(T0, [fire("a", "advice", -37, 145)]) == []
    out = p.step(T0 + timedelta(minutes=15), [fire("a", "emergency_warning", -37, 145)])
    assert [d.rule for d in out] == ["I1"]
    assert p.step(T0 + timedelta(minutes=30), [fire("a", "emergency_warning", -37, 145)]) == []


def test_routine_watch_and_act_goes_to_sitrep():
    p = es.ImmediatePolicy()
    assert p.step(T0, [fire("a", "watch_and_act", -37, 145)]) == []
    assert p.step(T0 + timedelta(minutes=15), [fire("a", "watch_and_act", -37, 145), fire("b", "watch_and_act", -37.05, 145)]) == []


def test_situation_growth_to_three_watch_and_act_is_one_immediate():
    p = es.ImmediatePolicy()
    rows = [fire(k, "watch_and_act", -37 - i * 0.1, 145) for i, k in enumerate("abc")]
    out = p.step(T0, rows)
    assert [d.rule for d in out] == ["I3"]
    rows.append(fire("d", "watch_and_act", -37.3, 145))
    assert p.step(T0 + timedelta(minutes=15), rows) == []


def test_bom_critical_product_immediate_once():
    p = es.ImmediatePolicy()
    rows = [bom("IDQ20018", "Tropical Cyclone Warning", "QLD")]
    assert [d.rule for d in p.step(T0, rows)] == ["I2"]
    assert p.step(T0 + timedelta(minutes=15), rows) == []


def test_describe_keeps_exposure_potential_and_impact_confirmed_only():
    sit = es.situations([fire("a", "watch_and_act", -37, 145)])[0]
    d = es.describe(sit)
    assert d["confirmed_impact"] == []
    assert d["potential_exposure"]["population"] is None
    assert "not reported disruption" in d["potential_exposure"]["note"]
    assert es.describe(sit, confirmed_impacts=["operator: line closed"])["confirmed_impact"] == ["operator: line closed"]
