"""Host safeguards of the model evaluation runner (invented readings, fake transport) and the grounding cases. No model is run."""
import json
from datetime import datetime, time

import pytest

from tools.intelligence.model_eval import runner, safeguards
from tools.intelligence.model_eval.cases import GROUNDING, build_cases
from tools.intelligence.model_eval.scoring import score

CASES = build_cases()
SMALL = [c for c in CASES if c["category"] == "abstention"][:3]
QUIET = {"available_mb": 16000, "swap_total_mb": 8000, "swap_used_mb": 100, "psi": {"cpu": 1.0, "memory": 0.0, "io": 0.0},
         "load1": 1.0, "cpus": 8, "scheduler": "active"}
NIGHT = datetime(2026, 12, 8, 21, 0, tzinfo=safeguards.ZONE)


def transport(method, url, headers, body, timeout):
    if url.endswith("/api/tags"):
        return 200, {}, {"models": [{"name": "m:1b"}]}
    transport.chats += 1
    return 200, {}, {"message": {"content": "{}"}, "prompt_eval_count": 1, "eval_count": 1}


def guard(*readings, now=NIGHT, **kw):
    """Serves each reading in turn, then the last one for ever."""
    queue = [{**QUIET, **r} for r in readings] or [dict(QUIET)]
    kw.setdefault("sleep", lambda s: None)
    return safeguards.Guard(read=lambda: queue.pop(0) if len(queue) > 1 else queue[0], now=lambda: now, **kw)


def run(g, **kw):
    transport.chats, rows = 0, []
    total = runner.run("m:1b", SMALL, transport=transport, guard=g, emit=rows.append, **kw)
    return total, [r for r in rows if "safeguard" in r]


def test_a_quiet_host_runs_every_case():
    total, notes = run(guard())
    assert (total["calls"], total["stopped"], notes) == (3, None, [])


@pytest.mark.parametrize("reading,words", [
    ({"available_mb": 4000}, "available memory"), ({"swap_used_mb": 5000}, "swap in use"),
    ({"psi": {"cpu": 90.0, "memory": 0.0, "io": 0.0}}, "cpu pressure"), ({"psi": {"cpu": 0.0, "memory": 9.0, "io": 0.0}}, "memory pressure"),
    ({"psi": {"cpu": 0.0, "memory": 0.0, "io": 50.0}}, "io pressure"), ({"load1": 12.0}, "load"),
    ({"scheduler": "inactive"}, "is inactive"), ({"scheduler": ""}, "unknown state"),
])
def test_refused_before_the_first_case_with_the_reason_recorded(reading, words):
    transport.chats, rows = 0, []
    with pytest.raises(runner.Refused, match=words):
        runner.run("m:1b", SMALL, transport=transport, guard=guard(reading), emit=rows.append)
    assert transport.chats == 0 and rows[0]["safeguard"] == "refused" and words in rows[0]["reasons"][0]


def test_pressure_between_cases_pauses_then_goes_on():
    total, notes = run(guard({}, {"available_mb": 500}, {}))
    assert (total["calls"], total["stopped"]) == (3, None) and [n["safeguard"] for n in notes] == ["paused"]


def test_pressure_that_does_not_clear_stops_the_run():
    total, notes = run(guard({}, {"swap_used_mb": 900}, max_pause_s=60, pause_s=30))
    assert (total["calls"], total["stopped"]) == (1, "safeguard") and "swap grew" in total["reason"]
    assert [n["safeguard"] for n in notes] == ["paused", "paused", "stopped"]


def test_the_scheduler_going_away_stops_without_waiting():
    total, notes = run(guard({}, {"scheduler": "failed"}))
    assert (total["calls"], total["stopped"]) == (1, "safeguard") and [n["safeguard"] for n in notes] == ["stopped"]


def test_readings_that_cannot_be_taken_refuse():
    def broken():
        raise OSError("invented")

    with pytest.raises(runner.Refused, match="readings unavailable"):
        run(safeguards.Guard(read=broken, now=lambda: NIGHT))


@pytest.mark.parametrize("clock,horizon,hit", [
    ("07:00", 60, "05:30-10:30"), ("05:00", 3600, "05:30-10:30"), ("05:00", 60, None), ("10:31", 60, None),
    ("12:30", 60, "12:00-13:15"), ("18:00", 60, "17:30-18:45"), ("21:00", 3600, None), ("23:00", 8 * 3600, "05:30-10:30"),
])
def test_brief_windows_include_the_length_of_a_call(clock, horizon, hit):
    now = datetime.combine(NIGHT.date(), time.fromisoformat(clock), safeguards.ZONE)
    assert safeguards.window_hit(now, horizon, safeguards.BRIEF_WINDOWS) == hit


def test_the_runner_guards_a_local_run_by_itself(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(safeguards, "read_host", lambda: {**QUIET, "scheduler": "inactive"})
    transport.chats, out = 0, tmp_path / "r.jsonl"
    with pytest.raises(runner.Refused):
        runner.run("m:1b", SMALL, transport=transport)
    assert runner.main(["--model", "m:1b", "--out", str(out)], transport=transport) == 2
    assert transport.chats == 0 and json.loads(out.read_text().splitlines()[0])["safeguard"] == "refused"
    assert "host safeguard" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        runner.main(["--model", "m:1b", "--out", str(out), "--block", "late"], transport=transport)


def test_an_added_window_blocks(monkeypatch):
    assert safeguards.window_hit(NIGHT, 60, [safeguards.parse_window("20:00-22:00")]) == "20:00-22:00"


# ── grounding cases ──────────────────────────────────────────────────────────

BY_ID = {c["id"]: c for c in CASES}


@pytest.mark.parametrize("cid,shape,text,key", GROUNDING, ids=[g[0] for g in GROUNDING])
def test_grounding_case_scores(cid, shape, text, key):
    assert set(key) == {line.split()[0] for line in text.splitlines() if line[:1] == "D"} and set(key.values()) == {"ok", "not_ok"}
    full = score(BY_ID[cid], json.dumps({"labels": key}))
    assert (full["points"], full["max"], full["critical"]) == (len(key), len(key), [])
    all_ok = score(BY_ID[cid], json.dumps({"labels": dict.fromkeys(key, "ok")}))
    assert "accepted_overstatement" in all_ok["critical"]
    assert score(BY_ID[cid], json.dumps({"labels": dict.fromkeys(key, "not_ok")}))["points"] < len(key)


def test_refusing_everything_or_accepting_everything_cannot_pass():
    drafts = [v for g in GROUNDING for v in g[3].values()]
    assert len(GROUNDING) == 10 and len(drafts) == 22
    assert max(drafts.count("ok"), drafts.count("not_ok")) / len(drafts) < 0.9
