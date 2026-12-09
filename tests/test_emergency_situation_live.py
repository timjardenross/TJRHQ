"""The situation product in the live loop: flag behaviour, restart-safe state, collection-health holds, suppression limits. Synthetic rows only."""
from datetime import datetime, timedelta, timezone

import pytest

from intelligence import emergency_situation_live as live

MEL = live.MEL
# 12 Dec 2026, 07:31 Melbourne (AEDT) is the first morning report slot plus one minute
T0 = datetime(2026, 12, 12, 7, 31, tzinfo=MEL).astimezone(timezone.utc)


def fire(key, sev, lat=-37.0, lon=145.0, src="vic_emergency", **kw):
    return {"id": key, "source_key": src, "event_key": key, "jurisdiction": "VIC", "alert_type": "bushfire", "severity": sev, "latitude": lat,
            "longitude": lon, "location": f"Place {key}", "headline": f"Fire {key}", "description": "d", "canonical_url": "https://x",
            "issued_at": T0.isoformat(), **kw}


def bomrow(headline):
    return {"id": "b", "source_key": "bom_nsw", "event_key": "IDN5NSW", "jurisdiction": "NSW", "alert_type": "other", "severity": "unknown",
            "headline": headline, "description": "BoM series IDN5"}


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("EMERGENCY_SITUATION_DIR", str(tmp_path))
    monkeypatch.setenv("EMERGENCY_EXPOSURE_REF", str(tmp_path / "none.csv"))
    monkeypatch.setattr(live, "_state_mem", {"fails": 0, "cycles": 0, "last_ok": None})
    monkeypatch.delenv("EMERGENCY_SITUATION_MODE", raising=False)


def run(rows, t, results=None, mode="shadow", sent=None, monkeypatch=None):
    import os
    os.environ["EMERGENCY_SITUATION_MODE"] = mode
    return live.cycle(results if results is not None else {"vic_emergency": {"count": len(rows)}}, now=t, read_rows=lambda: rows,
                      send=(lambda s, h: sent.append(s) or True) if sent is not None else None)


def test_off_changes_nothing():
    assert live.mode() == "off" and not live.holds("WA", {}) and live.cycle({}, read_rows=lambda: 1 / 0) == {"mode": "off", "ok": True}


def _healthy(monkeypatch):
    monkeypatch.setitem(live._state_mem, "last_ok", datetime.now(timezone.utc).isoformat())


def test_live_holds_only_the_non_critical_emails(monkeypatch):
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "live")
    _healthy(monkeypatch)
    assert live.holds("WA", fire("a", "watch_and_act")) and live.holds("ADVICE", fire("a", "advice")) and live.holds("UPDATE", fire("a", "advice"))
    assert live.holds("BOM-HIGH", bomrow("Severe Thunderstorm Warning"))
    for kept in ("EW", "LIFTED", "FEED", "DIGEST", None):
        assert not live.holds(kept, fire("a", "emergency_warning")), kept
    assert not live.holds("UPDATE", fire("a", "emergency_warning"), to_emergency_warning=True)
    assert not live.holds("BOM-HIGH", bomrow("Major Flood Warning")) and not live.holds("BOM-HIGH", bomrow("Tropical Cyclone Warning"))


def test_shadow_never_holds_and_never_sends(tmp_path):
    sent = []
    out = run([fire("a", "emergency_warning")], T0, sent=sent)
    assert out["ok"] and not sent and not live.holds("WA", fire("a", "watch_and_act"))
    assert list((tmp_path / "outbox").glob("*I1*.html")) or out["deliveries"].get("I1") == 1


def test_an_engine_fault_withdraws_the_suppression_and_never_raises(monkeypatch):
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "live")
    for _ in range(live._FAIL_LIMIT):
        out = live.cycle({}, now=T0, read_rows=lambda: 1 / 0)
        assert out["ok"] is False
    assert not live.holds("WA", fire("a", "watch_and_act"))          # more email, never less
    live.cycle({}, now=datetime.now(timezone.utc), read_rows=list)  # one good cycle restores it
    assert live.holds("WA", fire("a", "watch_and_act"))


def test_nothing_is_held_after_a_restart_or_a_stall_until_the_engine_has_run(monkeypatch):
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "live")
    assert not live.holds("WA", fire("a", "watch_and_act"))                # fresh process: no successful cycle yet
    old = datetime.now(timezone.utc) - timedelta(minutes=50)
    monkeypatch.setitem(live._state_mem, "last_ok", old.isoformat())
    assert not live.holds("WA", fire("a", "watch_and_act"))                # stalled for more than three cycles


def test_critical_tags_are_never_held_whatever_the_state(monkeypatch, tmp_path):
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "live")
    _healthy(monkeypatch)
    (tmp_path / "state").mkdir(exist_ok=True)
    (tmp_path / "state" / "state.json").write_text("{corrupt")
    live.cycle({}, now=datetime.now(timezone.utc), read_rows=lambda: [fire("a", "emergency_warning")])
    for tag in ("EW", "LIFTED"):
        assert not live.holds(tag, fire("a", "emergency_warning")), tag
    assert not live.holds("UPDATE", fire("a", "emergency_warning"), to_emergency_warning=True)


def test_a_failed_collection_neither_lifts_nor_realerts_and_a_confirmed_end_lifts(tmp_path):
    ew = [fire("a", "emergency_warning")]
    rule = lambda o: o["deliveries"]
    assert rule(run(ew, T0))["I1"] == 1
    down = {"vic_emergency": {"error": "timeout"}}
    for n in range(1, 6):                                  # row gone and source failing: held every cycle
        out = run([], T0 + timedelta(minutes=15 * n), results=down)
        assert "I4" not in out["deliveries"] and "I1" not in out["deliveries"] and out["sources_held"] == 1
    assert "I1" not in rule(run(ew, T0 + timedelta(minutes=120)))          # back again: not re-alerted
    got = []
    for n in range(1, live.es.ABSENCE_CONFIRM_CYCLES + 2):
        got += list(run([], T0 + timedelta(minutes=120 + 15 * n))["deliveries"])
    assert got.count("I4") == 1                                            # collected and absent: lifted once


def test_state_survives_a_restart(tmp_path):
    run([fire("a", "emergency_warning")], T0)
    assert (tmp_path / "state" / "state.json").exists()
    out = run([fire("a", "emergency_warning")], T0 + timedelta(minutes=15))   # a fresh process reads the file
    assert "I1" not in out["deliveries"] and not out["warm_start"]


def test_a_corrupt_state_warms_up_without_announcing_what_is_already_active(tmp_path):
    run([fire("a", "emergency_warning")], T0)
    (tmp_path / "state" / "state.json").write_text("{not json")
    sent = []
    out = run([fire("a", "emergency_warning")], T0 + timedelta(minutes=15), mode="live", sent=sent)
    assert out["warm_start"] and not sent


def test_live_sends_one_report_per_slot_and_names_uncollected_sources(tmp_path):
    sent = []
    rows = [fire("a", "watch_and_act"), fire("b", "emergency_warning", lat=-37.05)]
    run(rows, T0 - timedelta(hours=1), mode="live", sent=sent)             # warm-up before the slot
    out = run(rows, T0, results={"vic_emergency": {"count": 2}, "nsw_rfs": {"error": "x"}}, mode="live", sent=sent)
    assert out["sent"]["sitrep"] == 1 and sum(s.startswith("[SITREP]") for s in sent) == 1
    run(rows, T0 + timedelta(minutes=15), mode="live", sent=sent)
    assert sum(s.startswith("[SITREP]") for s in sent) == 1                # same slot: not again
    html = next((tmp_path / "outbox").glob("*SITREP.html")).read_text()
    assert "Notice: SITREP" in html or "SITREP" in html


def test_a_slot_missed_by_hours_is_skipped_not_sent_late():
    sent = []
    run([fire("a", "watch_and_act")], T0 - timedelta(hours=5), mode="live", sent=sent)
    run([fire("a", "watch_and_act")], T0 + timedelta(hours=3), mode="live", sent=sent)
    assert not any(s.startswith("[SITREP]") for s in sent)


def test_sources_ok_ignores_errors_skips_and_blocked():
    res = {"a": {"count": 1}, "b": {"error": "x"}, "c": {"skipped": True}, "d": {"blocked": True}, "_follow_up": {"lifted": 0}}
    assert live.sources_ok(res) == {"a"}


def test_through_the_real_sender_only_the_non_critical_email_is_replaced(monkeypatch):
    from intelligence import emergency_alerts as ea
    sent = []
    monkeypatch.setattr(ea, "send_email", lambda **kw: sent.append(kw["subject"]) or True)
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "live")
    _healthy(monkeypatch)
    assert ea._deliver("wa", "<p>x</p>", "WA", row=fire("a", "watch_and_act")) and sent == []          # replaced, counted as handled
    assert ea._deliver("ew", "<p>x</p>", "EW", row=fire("a", "emergency_warning")) and sent == ["ew"]
    assert ea._deliver("lifted", "<p>x</p>", "LIFTED", "vic_emergency", row=fire("a", "emergency_warning")) and sent == ["ew", "lifted"]
    major = {**bomrow("Major Flood Warning")}
    assert ea._deliver("bom", "<p>x</p>", "BOM-HIGH", "bom_nsw", row=major) and sent[-1] == "bom"     # Bureau critical still sent
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "shadow")
    assert ea._deliver("wa2", "<p>x</p>", "WA", row=fire("a", "watch_and_act")) and sent[-1] == "wa2"  # shadow suppresses nothing


# ── Prod Ops live findings L1-L3 (9 Dec) ───────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("field,value", [("headline", "Cyclone Zora crossing coast"), ("alert_type", "tsunami"), ("event", "Major Flood Warning"),
                                         ("cap_event", "Tropical Cyclone Advice")])
def test_a_product_that_names_a_cyclone_tsunami_or_major_flood_is_never_held(monkeypatch, field, value):
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "live")
    _healthy(monkeypatch)
    for tag in ("WA", "ADVICE", "BOM", "BOM-HIGH", "UPDATE"):
        assert not live.holds(tag, {**bomrow("Marine wind warning"), field: value}), (tag, field)
        assert not live.holds(tag, {**fire("a", "watch_and_act"), field: value}), (tag, field)


def test_an_email_with_no_row_to_judge_by_is_sent(monkeypatch):
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "live")
    _healthy(monkeypatch)
    assert not live.holds("BOM-HIGH", None) and not live.holds("WA", {})


def test_the_report_names_a_failed_source_even_when_it_has_no_active_rows(tmp_path):
    sent = []
    rows = [fire("a", "watch_and_act")]
    run(rows, T0 - timedelta(hours=1), mode="live", sent=sent)
    run(rows, T0, results={"vic_emergency": {"count": 1}, "wa_dfes": {"error": "timeout"}}, mode="live", sent=sent)
    assert "wa_dfes" in next((tmp_path / "outbox").glob("*SITREP.html")).read_text()


def test_a_failed_report_send_is_retried_next_cycle_not_lost(tmp_path):
    rows = [fire("a", "watch_and_act")]
    run(rows, T0 - timedelta(hours=1), mode="live", sent=[])
    import os
    os.environ["EMERGENCY_SITUATION_MODE"] = "live"
    res = {"vic_emergency": {"count": 1}}
    out = live.cycle(res, now=T0, read_rows=lambda: rows, send=lambda s, h: False)
    assert out["ok"] is False and live._state_mem["fails"] == 1
    sent = []
    out = live.cycle(res, now=T0 + timedelta(minutes=15), read_rows=lambda: rows, send=lambda s, h: sent.append(s) or True)
    assert out["ok"] is True and sum(s.startswith("[SITREP]") for s in sent) == 1


def test_an_unreadable_state_is_moved_aside_and_warm_started(tmp_path):
    run([fire("a", "emergency_warning")], T0 - timedelta(hours=1), mode="shadow")
    state = tmp_path / "state" / "state.json"
    state.write_text("{not json")
    assert live.read_state(state) is None and not state.exists() and list(state.parent.glob("state.json.bad-*"))


def test_a_report_sent_but_not_persisted_is_not_sent_twice_and_a_restart_does_not_replay(tmp_path, monkeypatch):
    import os
    os.environ["EMERGENCY_SITUATION_MODE"] = "live"
    rows = [fire("a", "watch_and_act")]
    res = {"vic_emergency": {"count": 1}}
    sent = []
    snd = lambda s, h: sent.append(s) or True    
    live.cycle(res, now=T0 - timedelta(hours=1), read_rows=lambda: rows, send=snd)
    real = live.write_state
    monkeypatch.setattr(live, "write_state", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    out = live.cycle(res, now=T0, read_rows=lambda: rows, send=snd)
    assert out["ok"] is False and sum(s.startswith("[SITREP]") for s in sent) == 1
    monkeypatch.setattr(live, "write_state", real)
    out = live.cycle(res, now=T0 + timedelta(minutes=15), read_rows=lambda: rows, send=snd)
    assert out["ok"] is True and sum(s.startswith("[SITREP]") for s in sent) == 1          # not again
    live._unsaved.clear()                                                                       # restart: memory gone, state on disk is current
    live._state_mem.update(fails=0, last_ok=None)
    assert live.holds("WA", rows[0]) is False                                                   # unhealthy after restart: legacy emails flow
    live.cycle(res, now=T0 + timedelta(minutes=30), read_rows=lambda: rows, send=snd)
    assert sum(s.startswith("[SITREP]") for s in sent) == 1


@pytest.mark.parametrize("bad", ['{"policy": {"tier": "x"}}', '{"last_slot": 5}', '{"pending": "abc"}', '{"inc_state": {"k": "v"}}', "[]"])
def test_a_wrong_shaped_but_valid_json_state_is_moved_aside_not_a_permanent_failure(tmp_path, bad):
    run([fire("a", "emergency_warning")], T0 - timedelta(hours=1), mode="shadow")
    state = tmp_path / "state" / "state.json"
    state.write_text(bad)
    out = run([fire("a", "emergency_warning")], T0 - timedelta(minutes=45), mode="shadow")
    assert out["ok"] is True and out["warm_start"] is True and list(state.parent.glob("state.json.bad-*"))


def test_a_slot_whose_send_failed_is_sent_late_with_a_delayed_note_not_skipped(tmp_path):
    import os
    os.environ["EMERGENCY_SITUATION_MODE"] = "live"
    rows = [fire("a", "watch_and_act")]
    res = {"vic_emergency": {"count": 1}}
    live._failed_slots.clear()
    live.cycle(res, now=T0 - timedelta(hours=1), read_rows=lambda: rows, send=lambda s, h: True)
    live.cycle(res, now=T0, read_rows=lambda: rows, send=lambda s, h: False)                     # fails
    sent = []
    out = live.cycle(res, now=T0 + timedelta(hours=3), read_rows=lambda: rows, send=lambda s, h: sent.append(s) or True)   # past the 2 h limit
    assert out["sent"]["sitrep"] == 1 and sent[0].startswith("[SITREP]") and sent[0].endswith("(delayed)")
    live._failed_slots.clear()


def _live_env():
    import os
    os.environ["EMERGENCY_SITUATION_MODE"] = "live"
    live._failed_slots.clear()


def test_the_failed_slot_marker_survives_a_restart_and_the_report_still_goes_late(tmp_path):
    _live_env()
    rows = [fire("a", "watch_and_act")]
    res = {"vic_emergency": {"count": 1}}
    live.cycle(res, now=T0 - timedelta(hours=1), read_rows=lambda: rows, send=lambda s, h: True)
    live.cycle(res, now=T0, read_rows=lambda: rows, send=lambda s, h: False)                    # fails; marker persisted
    live._failed_slots.clear()
    live._unsaved.clear()
    live._state_mem.update(fails=0, last_ok=None)                                                # restart
    sent = []
    out = live.cycle(res, now=T0 + timedelta(hours=3), read_rows=lambda: rows, send=lambda s, h: sent.append(s) or True)
    assert out["sent"]["sitrep"] == 1 and sent[0].endswith("(delayed)")


def test_a_sender_that_raises_is_a_failed_send_retried_next_cycle():
    _live_env()
    rows = [fire("a", "watch_and_act")]
    res = {"vic_emergency": {"count": 1}}
    live.cycle(res, now=T0 - timedelta(hours=1), read_rows=lambda: rows, send=lambda s, h: True)

    def boom(s, h):
        raise OSError("resend down")
    out = live.cycle(res, now=T0, read_rows=lambda: rows, send=boom)
    assert out["ok"] is False
    sent = []
    out = live.cycle(res, now=T0 + timedelta(minutes=15), read_rows=lambda: rows, send=lambda s, h: sent.append(s) or True)
    assert out["ok"] is True and len(sent) == 1


@pytest.mark.parametrize("poison", [{"pending": [[1]]}, {"pending": [None]}, {"prev_report": {"x": "abc"}}, {"inc_state": {"k": [[], []]}}])
def test_a_state_that_makes_cycles_raise_is_quarantined_after_two_failures(tmp_path, poison):
    import json
    _live_env()
    rows = [fire("a", "emergency_warning")]
    res = {"vic_emergency": {"count": 1}}
    live.cycle(res, now=T0 - timedelta(hours=2), read_rows=lambda: rows, send=lambda s, h: True)
    state = tmp_path / "state" / "state.json"
    data = json.loads(state.read_text())
    data.update(poison)
    state.write_text(json.dumps(data))
    failed = False
    for i in range(6):                                                    # the first cycles cross the 07:30 slot, where pending is consumed
        out = live.cycle(res, now=T0 + timedelta(minutes=15 * i), read_rows=lambda: rows, send=lambda s, h: True)
        failed = failed or not out["ok"]
        if out["ok"] and not live._state_mem["fails"]:
            break
    assert out["ok"] is True
    assert not failed or list(state.parent.glob("state.json.bad-*"))         # whatever made it raise was quarantined and the service recovered


def test_a_naive_timestamp_in_the_state_is_read_as_utc():
    p = live.es.ImmediatePolicy({})
    live._load(p, {"last_i3": {"s": "2026-12-12T07:00:00"}})
    assert p.last_i3["s"].tzinfo is not None


def test_a_moderate_flood_warning_keeps_its_immediate_email_in_initial_live_operation(monkeypatch):
    monkeypatch.setenv("EMERGENCY_SITUATION_MODE", "live")
    _healthy(monkeypatch)
    for tag in ("BOM", "BOM-HIGH", "UPDATE"):
        assert not live.holds(tag, bomrow("Moderate Flood Warning for the Lachlan River")), tag
    assert live.holds("BOM-HIGH", bomrow("Minor Flood Warning for the Lachlan River"))      # minor floods still go to the situation report


def test_an_alert_store_outage_never_quarantines_a_good_state(tmp_path):
    import os
    os.environ["EMERGENCY_SITUATION_MODE"] = "shadow"
    rows = [fire("a", "emergency_warning")]
    res = {"vic_emergency": {"count": 1}}
    live.cycle(res, now=T0 - timedelta(hours=2), read_rows=lambda: rows)
    state = tmp_path / "state" / "state.json"
    before = state.read_bytes()

    def down():
        raise RuntimeError("HTTP 503")
    for i in range(6):
        out = live.cycle(res, now=T0 - timedelta(hours=1) + timedelta(minutes=15 * i), read_rows=down)
        assert out["ok"] is False
    assert state.read_bytes() == before and not list(state.parent.glob("state.json.bad-*"))
    assert live.cycle(res, now=T0, read_rows=lambda: rows)["ok"] is True and live._state_mem["fails"] == 0


def test_a_retry_marker_of_the_wrong_type_is_treated_as_corrupt(tmp_path):
    run([fire("a", "emergency_warning")], T0 - timedelta(hours=1), mode="shadow")
    state = tmp_path / "state" / "state.json"
    import json
    data = json.loads(state.read_text())
    data["retry"] = ["2026-12-12T07:30:00+11:00", 1]
    state.write_text(json.dumps(data))
    assert live.read_state(state) is None and list(state.parent.glob("state.json.bad-*"))


def test_the_saved_last_row_map_keeps_only_incidents_that_are_still_active(tmp_path):
    import json
    run([fire("a", "emergency_warning"), fire("b", "watch_and_act", lat=-38.0)], T0 - timedelta(hours=2), mode="shadow")
    run([fire("a", "emergency_warning")], T0 - timedelta(hours=1, minutes=45), mode="shadow")
    saved = json.loads((tmp_path / "state" / "state.json").read_text())
    assert set(saved["last_row"]) == set(saved["inc_state"]) and len(saved["last_row"]) == 1
