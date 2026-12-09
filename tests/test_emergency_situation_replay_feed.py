"""Replay feed health: an alert missing while its source is not proven collected is held, never lifted (synthetic rows)."""

import json
from datetime import datetime, timedelta, timezone

from intelligence import emergency_situations as es
from tools.emergency_alerts import situation_replay as sr

T0 = datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc)
STEP = timedelta(minutes=15)


def row(key, sev, first, last, src="vic_emergency"):
    return {"source_key": src, "event_key": key, "jurisdiction": "VIC", "alert_type": "bushfire", "severity": sev,
            "latitude": -37.0, "longitude": 145.0, "first_seen_at": first.isoformat(), "last_seen_at": last.isoformat()}


def replay(rows, cycles=16, down=None):
    spans = [(*sr.window(r), r) for r in rows]
    evidence = sr.source_evidence(rows)
    policy, out = es.ImmediatePolicy(), []
    for n in range(cycles):
        t = T0 + STEP * n
        active = [r for a, b, r in spans if a <= t < b]
        out += [d.rule for d in policy.step(t, active, sr.sources_ok_at(t, evidence, down or {}))]
    return out


def test_source_that_stops_reporting_never_lifts():
    # the EW is the source's last sighting: collection stopped, nothing proves the warning ended
    assert replay([row("ew", "emergency_warning", T0, T0 + STEP * 2)]) == ["I1"]


def test_source_still_collected_confirms_the_lift():
    rows = [row("ew", "emergency_warning", T0, T0 + STEP * 2), row("adv", "advice", T0, T0 + STEP * 15)]
    assert replay(rows) == ["I1", "I4"]


def test_recorded_feed_problem_holds_the_warning():
    rows = [row("ew", "emergency_warning", T0, T0 + STEP * 2), row("adv", "advice", T0, T0 + STEP * 15)]
    assert replay(rows, down={"vic_emergency": T0 + STEP * 2}) == ["I1"]


def test_other_sources_do_not_prove_this_one(tmp_path):
    rows = [row("ew", "emergency_warning", T0, T0 + STEP * 2), row("x", "advice", T0, T0 + STEP * 15, src="nsw_rfs")]
    assert replay(rows) == ["I1"]
    f = tmp_path / "feed.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in (
        {"source_key": "vic_emergency", "problem": "failed", "since": (T0 + STEP).isoformat()},
        {"source_key": "nsw_rfs", "problem": None, "since": None})))
    assert sr.feed_down_since(str(f)) == {"vic_emergency": T0 + STEP}
