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
    assert [d.rule for d in p.step(T0 + timedelta(minutes=45), [])] == []  # one missed cycle: not yet ended
    assert [d.rule for d in p.step(T0 + timedelta(minutes=60), [])] == ["I4"]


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


def _run(policy, frames, start=T0, sources_ok=None):
    out = []
    for n, rows in enumerate(frames):
        out += [d.rule for d in policy.step(start + timedelta(minutes=15 * n), rows, sources_ok)]
    return out


def test_reissued_emergency_warning_alerts_again_after_it_ended():
    ew = fire("a", "emergency_warning", -37.0, 145.0)
    # issued, ended (two confirmed absent cycles), re-issued on the same event key
    assert _run(es.ImmediatePolicy(), [[ew], [], [], [ew]]) == ["I1", "I4", "I1"]


def test_ew_downgraded_then_re_escalated_alerts_again():
    ew, wa = fire("a", "emergency_warning", -37.0, 145.0), fire("a", "watch_and_act", -37.0, 145.0)
    assert _run(es.ImmediatePolicy(), [[ew], [wa], [ew]]) == ["I1", "I4", "I1"]


def test_recurring_bom_product_id_alerts_for_new_episode():
    tc = bom("IDQ20018", "Tropical Cyclone Warning", "QLD")
    assert _run(es.ImmediatePolicy(), [[tc], [], [], [tc]]) == ["I2", "I2"]
    major = bom("IDN36622", "Major Flood Warning", "NSW")
    moderate = bom("IDN36622", "Moderate Flood Warning", "NSW")
    assert _run(es.ImmediatePolicy(), [[major], [moderate], [major]]) == ["I2", "I2"]


def test_collection_gap_never_lifts_a_warning():
    ew = fire("a", "emergency_warning", -37.0, 145.0)
    # source failed for three cycles: held, no lift, no re-alert on return
    p = es.ImmediatePolicy()
    assert _run(p, [[ew]]) == ["I1"]
    assert _run(p, [[], [], []], start=T0 + timedelta(minutes=15), sources_ok=set()) == []
    assert _run(p, [[ew]], start=T0 + timedelta(hours=1)) == []
    # a single missed cycle (feed blip) is not a lift either
    assert _run(es.ImmediatePolicy(), [[ew], [], [ew]]) == ["I1"]


def test_cancellation_and_ended_notices_are_not_critical():
    for h in ("Cancellation of Tropical Cyclone Warning", "Final Tropical Cyclone Warning", "Tsunami: No Threat to Australia",
              "Cancelled: Major Flood Warning for the Example River", "Final Flood Warning for the Example River",
              "No tsunami threat to Australia"):
        assert not es.bom_critical(bom("IDQ9", h)), h
        assert _run(es.ImmediatePolicy(), [[bom("IDQ9", h)]]) == []
    # CAP urgency Past (responsive action no longer required) ends a notice whatever the headline says
    past = {**bom("IDQ9", "Major Flood Warning for the Example River"), "cap_urgency": "Past"}
    assert not es.bom_critical(past) and _run(es.ImmediatePolicy(), [[past]]) == []


def test_easing_wording_never_downgrades_an_explicit_major_warning():
    """An active Major warning that reports easing is still a Major warning; the open episode is not re-alerted."""
    for h in ("Major Flood Warning: levels easing", "Major Flood Warning: river falling", "Major Flood Warning: receding"):
        assert es.bom_critical(bom("IDN1", h)), h
    major, easing = bom("IDN1", "Major Flood Warning"), bom("IDN1", "Major Flood Warning: levels easing")
    assert _run(es.ImmediatePolicy(), [[major], [easing], [major]]) == ["I2"]
    assert _run(es.ImmediatePolicy(), [[easing]]) == ["I2"]  # first sight of an active Major warning alerts


def test_active_critical_warnings_with_cancel_like_words_still_alert():
    """Prod Ops HOLD 9 Dec: substring matching suppressed these active warnings (extended contains ENDED, etc.)."""
    cases = (("IDN36624", "Major Flood Warning for the Example River extended to include Lower Town", "NSW"),
             ("IDQ20019", "Tropical Cyclone Warning extended to Coastal Town", "QLD"),
             ("IDN36625", "Major Flood Warning: renewed rises, final crest expected Friday", "NSW"),
             ("IDZ00100", "Tsunami Warning: land threat ended for NSW, continues for QLD", "QLD"),
             ("IDN36626", "Major Flood Warning: no longer rising at Town A, rising at Town B", "NSW"))
    for pid, h, jur in cases:
        row = bom(pid, h, jur)
        assert es.bom_critical(row), h
        assert _run(es.ImmediatePolicy(), [[row]]) == ["I2"], h


def flood(pid, headline, cap_severity, cap_urgency="Unknown", jur="NSW"):
    return {**bom(pid, headline, jur), "alert_type": "flood", "cap_event": "Riverine Flood", "cap_severity": cap_severity,
            "cap_urgency": cap_urgency}


def test_structured_cap_severity_decides_flood_class():
    assert es.bom_critical(flood("IDN1", "Flood Warning for the Example River", "Severe"))
    assert es.bom_critical(flood("IDN1", "Flood Warning for the Example River", "Extreme"))
    assert not es.bom_critical(flood("IDN1", "Moderate Flood Warning for the Example River", "Moderate"))
    # a Moderate warning that mentions earlier major flooding is not a Major warning (structured or class phrase)
    assert not es.bom_critical(flood("IDN1", "Moderate Flood Warning for the Example River: major flooding has eased", "Moderate"))
    assert not es.bom_critical(flood("IDN1", "Moderate Flood Warning for the Example River: major flooding has eased", "Unknown"))
    # fail safe: an explicit Major class or an unclassed warning naming major flooding is critical
    assert es.bom_critical(flood("IDN1", "Major Flood Warning for the Example River", "Moderate"))
    assert es.bom_critical(flood("IDN1", "Moderate to Major Flood Warning for the Example River", "Unknown"))
    assert es.bom_critical(flood("IDN1", "Flood Warning for the Example River: major flooding expected at Town A", "Unknown"))
    # below-major and unclassed warnings stay non-critical
    assert not es.bom_critical(flood("IDN1", "Minor Flood Warning for the Example River", "Minor"))
    assert not es.bom_critical(flood("IDN1", "Initial Flood Watch for Example Catchments", "Unknown"))


def test_genuine_renewed_escalation_to_major_alerts_again():
    """Major -> Moderate (wording says major flooding eased) -> Major: two alerts; duplicates in between none."""
    major = flood("IDN36622", "Major Flood Warning for the Example River", "Severe")
    major_act = flood("IDN36622", "Major Flood Warning for the Example River", "Severe", jur="ACT")
    eased = flood("IDN36622", "Moderate Flood Warning for the Example River: major flooding has eased", "Moderate")
    again = flood("IDN36622", "Major Flood Warning for the Example River: renewed rises", "Severe")
    assert _run(es.ImmediatePolicy(), [[major, major_act], [major], [eased], [eased], [again], [again, major_act]]) == ["I2", "I2"]
    # without structured severity the class phrase gives the same result
    def strip(r):
        return {**r, "cap_severity": "Unknown"}

    assert _run(es.ImmediatePolicy(), [[strip(major)], [strip(eased)], [strip(again)]]) == ["I2", "I2"]


def test_missing_jurisdiction_is_not_a_spread():
    a = fire("a", "watch_and_act", -37.0, 145.0)
    b = fire("b", "watch_and_act", -37.05, 145.05, jur=None)
    assert _run(es.ImmediatePolicy(), [[a], [a, b]]) == []


def test_critical_items_are_never_bundled_or_delayed():
    t = T0
    items = [es.Delivery(t, "immediate", r, "s", k) for r, k in (("I4", "x"), ("I1", "a"), ("I3", None), ("I2", "b"), ("I1", "c"))]
    groups = es.immediate_messages(items)
    crit = [g for g in groups if any(d.rule in ("I1", "I2") for d in g)]
    assert all(len(g) == 1 for g in crit) and len(crit) == 3
    assert [d.rule for d in groups[-1]] == ["I4", "I3"]
    assert all(d.at == t for g in groups for d in g)


def test_major_flood_renewal_duplicate_and_cancellation():
    """Captain 9 Dec: a genuine renewed escalation to Major alerts again; duplicates and cancellations do not."""
    major = bom("IDN36622", "Major Flood Warning for the Example River")
    major_act = bom("IDN36622", "Major Flood Warning for the Example River", "ACT")
    easing = bom("IDN36622", "Major Flood Warning: levels easing")
    moderate = bom("IDN36622", "Moderate Flood Warning for the Example River")
    rising = bom("IDN36622", "Major Flood Warning: renewed rises")
    cancel = bom("IDN36622", "Cancellation of Flood Warning for the Example River")
    # duplicates: same product listed by two states, re-sent unchanged every cycle -> one alert
    assert _run(es.ImmediatePolicy(), [[major, major_act]] * 4) == ["I2"]
    # renewed escalation: major -> easing -> moderate -> major (rising) -> alerts twice
    assert _run(es.ImmediatePolicy(), [[major], [easing], [moderate], [rising]]) == ["I2", "I2"]
    # cancellation never alerts, ends the episode; a later genuine Major issue alerts
    assert _run(es.ImmediatePolicy(), [[major], [cancel], [cancel], [major]]) == ["I2", "I2"]
    assert _run(es.ImmediatePolicy(), [[cancel]] * 3) == []
    # a mixed notice (rising at one gauge, falling at another) stays critical
    mixed = bom("IDN36623", "Major Flood Warning: rising at Town A, falling at Town B")
    assert es.bom_critical(mixed) and _run(es.ImmediatePolicy(), [[mixed]]) == ["I2"]


def test_flood_watch_is_never_critical_even_without_cap_fields():
    assert not es.bom_critical(bom("IDN36001", "Flood Watch: Minor to Major flooding possible"))
    assert es.bom_critical(bom("IDN36002", "Major Flood Warning for the Example River"))
    # a combined product naming a Major Flood Warning is not silenced by also naming a watch
    assert es.bom_critical(bom("IDN36003", "Major Flood Warning for the Example River and Flood Watch for Other Catchments"))
