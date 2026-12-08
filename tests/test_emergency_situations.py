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


def test_watch_and_act_count_alone_never_triggers_immediate():
    p = es.ImmediatePolicy()
    rows = [fire(k, "watch_and_act", -37 - i * 0.1, 145) for i, k in enumerate("abcdef")]
    assert p.step(T0, rows[:1]) == []
    assert p.step(T0 + timedelta(minutes=15), rows) == []


def test_emergency_warning_lifted_is_immediate():
    p = es.ImmediatePolicy()
    p.step(T0, [fire("a", "emergency_warning", -37, 145)])
    out = p.step(T0 + timedelta(minutes=15), [fire("a", "watch_and_act", -37, 145)])
    assert [d.rule for d in out] == ["I4"]
    p.step(T0 + timedelta(minutes=30), [fire("b", "emergency_warning", -30, 140)])
    assert [d.rule for d in p.step(T0 + timedelta(minutes=45), [])] == ["I4"]


def test_spread_across_border_is_material_escalation():
    p = es.ImmediatePolicy()
    assert p.step(T0, [fire("a", "watch_and_act", -36.0, 148.0, jur="NSW", src="nsw_rfs")]) == []
    rows = [fire("a", "watch_and_act", -36.0, 148.0, jur="NSW", src="nsw_rfs"), fire("b", "advice", -36.1, 148.1, jur="VIC")]
    assert [d.rule for d in p.step(T0 + timedelta(minutes=15), rows)] == ["I3"]


def test_exposure_rise_to_high_is_material_escalation_and_outranks_count():
    idx = es.ExposureIndex([es.RefPoint(-37.0, 145.05, "population", 25000, "Town")])
    p = es.ImmediatePolicy(idx)
    far = fire("a", "watch_and_act", -37.0, 145.6)
    assert p.step(T0, [far]) == []
    out = p.step(T0 + timedelta(minutes=15), [far, fire("b", "watch_and_act", -37.0, 145.4), fire("c", "watch_and_act", -37.0, 145.15)])
    assert [d.rule for d in out] == ["I3"]
    many = [fire(f"m{i}", "watch_and_act", -30.0 - i * 0.05, 120.0) for i in range(6)]
    sits = es.situations([fire("x", "watch_and_act", -37.0, 145.1)] + many, idx)
    assert sits[0].exposure.band == es.EXPOSURE_HIGH and len(sits[0].incidents) == 1


def test_hazard_specific_grouping():
    # fires 30 km apart stay separate (fire links at 25 km); storm reports 70 km apart are one storm (80 km)
    assert len(es.situations([fire("a", "advice", -37.0, 145.0), fire("b", "advice", -37.27, 145.0)])) == 2

    def storm(k, lat):
        return {**fire(k, "advice", lat, 145.0), "alert_type": "storm"}

    assert len(es.situations([storm("a", -37.0), storm("b", -37.63)])) == 1
    # a named cyclone is one situation across jurisdictions; BOM floods group by named catchment
    tc = [bom("IDQ1", "Tropical Cyclone Warning for Tropical Cyclone Zelia", "QLD"),
          bom("IDW1", "Tropical Cyclone Warning for Tropical Cyclone Zelia", "WA")]
    assert len(es.situations(tc)) == 1
    fl = [bom("IDN1", "Minor Flood Warning for the Namoi River", "NSW"), bom("IDN2", "Moderate Flood Warning for the Namoi River", "NSW"),
          bom("IDN3", "Minor Flood Warning for the Gwydir River", "NSW")]
    assert len(es.situations(fl)) == 2


def test_cowork_header_block_round_trips_with_required_fields():
    from core.platform import alert_email

    row = fire("a", "watch_and_act", -37, 145, id=7, headline="H", issued_at="2026-12-05T01:00:00+00:00")
    block = alert_email.fields_block(es.cowork_notice(row, "new"), row, es.cowork_extra("fire:x", "vic_emergency:a", "new", "sitrep"))
    parsed = es.parse_header_blocks("<p>intro</p>" + block + block.replace("Alert-ID: 7", "Alert-ID: 8"))
    assert len(parsed) == 2 and parsed[1]["Alert-ID"] == "8"
    assert all(k in parsed[0] for k in es.COWORK_REQUIRED + es.COWORK_EXTRA)
    assert parsed[0]["Notice"] == "WA" and es.cowork_notice(row, "lifted") == "LIFTED"


def test_bom_critical_product_immediate_once():
    p = es.ImmediatePolicy()
    rows = [bom("IDQ20018", "Tropical Cyclone Warning", "QLD")]
    assert [d.rule for d in p.step(T0, rows)] == ["I2"]
    assert p.step(T0 + timedelta(minutes=15), rows) == []


def test_describe_keeps_exposure_potential_and_impact_confirmed_only():
    sit = es.situations([fire("a", "watch_and_act", -37, 145)])[0]
    d = es.describe(sit)
    assert d["confirmed_impact"] == []
    assert d["potential_exposure"]["band"] == es.EXPOSURE_UNKNOWN
    assert "not reported disruption" in d["potential_exposure"]["note"]
    assert es.describe(sit, confirmed_impacts=["operator: line closed"])["confirmed_impact"] == ["operator: line closed"]
