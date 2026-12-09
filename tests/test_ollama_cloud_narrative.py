"""Offline validation of the router-only Ollama Cloud narrative client (Captain directives, 7 Dec 2026).

No network: every transport is injected. Covers credential absence, internal session and weekly request limits, the
provider usage-limit back-off, one attempt with no retry, the request recorded before send, ledger faults failing
closed, prompt bounds, the single-flight lock, and the scheduler gate being off by default.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import threading
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("ollama_cloud", ROOT / "core" / "model-router" / "ollama_cloud.py")
oc = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(oc)

NOW = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("OLLAMA_CLOUD_LEDGER", str(tmp_path / "ledger.json"))
    monkeypatch.setenv("OLLAMA_CLOUD_API_KEY", "test-key-not-real")
    yield


def _ok(body, key):
    return {"message": {"content": "Narrative text."}, "model": "gpt-oss:20b",
            "prompt_eval_count": 120, "eval_count": 80}


def _ledger(tmp_path):
    return json.loads((tmp_path / "ledger.json").read_text())


def test_refuses_without_key_and_never_sends(monkeypatch):
    monkeypatch.delenv("OLLAMA_CLOUD_API_KEY")
    calls = []
    with pytest.raises(oc.CloudRefused) as exc:
        oc.generate("hello", transport=lambda b, k: calls.append(1) or _ok(b, k), now=NOW)
    assert exc.value.code == "credential"
    assert calls == []


def test_success_records_request_and_tokens(tmp_path):
    out = oc.generate("public events", transport=_ok, now=NOW)
    assert out["text"] == "Narrative text."
    led = _ledger(tmp_path)
    t = led["telemetry"]
    assert t["requests"] == 1 and t["in_tokens"] == 120 and t["out_tokens"] == 80 and t["failures"] == 0
    assert len(led["calls"]) == 1


def test_single_attempt_no_retry_on_transport_error(tmp_path):
    calls = []

    def boom(body, key):
        calls.append(1)
        raise OSError("connection reset")

    with pytest.raises(RuntimeError):
        oc.generate("public events", transport=boom, now=NOW)
    assert len(calls) == 1
    assert _ledger(tmp_path)["telemetry"]["failures"] == 1


def test_empty_reply_counts_as_failure_without_retry(tmp_path):
    calls = []
    with pytest.raises(RuntimeError):
        oc.generate("x", transport=lambda b, k: calls.append(1) or {"message": {"content": ""}}, now=NOW)
    assert len(calls) == 1 and _ledger(tmp_path)["telemetry"]["failures"] == 1


def test_request_is_recorded_before_the_call(tmp_path):
    seen = {}

    def inspect(body, key):
        seen["recorded"] = len(_ledger(tmp_path)["calls"])
        return _ok(body, key)

    oc.generate("x", transport=inspect, now=NOW)
    assert seen["recorded"] == 1


def test_session_window_limit_refuses_before_sending(tmp_path):
    for i in range(oc.SESSION_MAX_REQUESTS):
        oc.generate("x", transport=_ok, now=NOW + timedelta(minutes=i))
    calls = []
    with pytest.raises(oc.CloudRefused) as exc:
        oc.generate("x", transport=lambda b, k: calls.append(1) or _ok(b, k), now=NOW + timedelta(minutes=30))
    assert exc.value.code == "limit" and calls == []


def test_session_window_reopens_after_five_hours(tmp_path):
    for i in range(oc.SESSION_MAX_REQUESTS):
        oc.generate("x", transport=_ok, now=NOW + timedelta(minutes=i))
    out = oc.generate("x", transport=_ok, now=NOW + timedelta(hours=5, minutes=10))
    assert out["text"] == "Narrative text."


def test_weekly_window_limit_refuses_before_sending(tmp_path):
    # spread across the week so no five-hour window is full
    for i in range(oc.WEEK_MAX_REQUESTS):
        oc.generate("x", transport=_ok, now=NOW + timedelta(hours=6 * i))
    calls = []
    with pytest.raises(oc.CloudRefused) as exc:
        oc.generate("x", transport=lambda b, k: calls.append(1) or _ok(b, k), now=NOW + timedelta(hours=6 * oc.WEEK_MAX_REQUESTS))
    assert exc.value.code == "limit" and calls == []


def test_window_caps_are_conservative_for_two_narratives_a_day():
    assert oc.WEEK_MAX_REQUESTS >= 14
    assert oc.SESSION_MAX_REQUESTS >= 1


def test_usage_limit_response_opens_backoff_and_falls_back(tmp_path):
    def limited(body, key):
        raise oc.UsageLimited("provider usage limit (HTTP 429)")

    with pytest.raises(oc.CloudRefused) as exc:
        oc.generate("x", transport=limited, now=NOW)
    assert exc.value.code == "limit"
    led = _ledger(tmp_path)
    assert led["backoff_until"] is not None and led["telemetry"]["limit_refusals"] == 1
    calls = []
    with pytest.raises(oc.CloudRefused):
        oc.generate("x", transport=lambda b, k: calls.append(1) or _ok(b, k), now=NOW + timedelta(hours=1))
    assert calls == []                                             # back-off open: no request sent
    out = oc.generate("x", transport=_ok, now=NOW + timedelta(hours=5, minutes=1))
    assert out["text"] == "Narrative text."                        # back-off over


def test_http_429_and_limit_403_classified_as_usage_limit(monkeypatch):
    def http(code, text=b""):
        def opener(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, __import__("io").BytesIO(text))
        return opener

    for code, text in ((429, b""), (403, b'{"error":"usage limit reached"}')):
        monkeypatch.setattr(oc.urllib.request, "urlopen", http(code, text))
        with pytest.raises(oc.UsageLimited):
            oc._default_transport(b"{}", "k")
    monkeypatch.setattr(oc.urllib.request, "urlopen", http(403, b'{"error":"forbidden"}'))
    with pytest.raises(urllib.error.HTTPError):
        oc._default_transport(b"{}", "k")                        # a plain 403 is an error, not a limit


def test_corrupt_ledger_fails_closed_without_sending(tmp_path):
    (tmp_path / "ledger.json").write_text("{not json")
    calls = []
    with pytest.raises(oc.CloudRefused) as exc:
        oc.generate("x", transport=lambda b, k: calls.append(1) or _ok(b, k), now=NOW)
    assert exc.value.code == "ledger"
    assert calls == []


def test_unwritable_ledger_fails_closed_without_sending(tmp_path, monkeypatch):
    blocker = tmp_path / "file-not-dir"
    blocker.write_text("x")
    monkeypatch.setenv("OLLAMA_CLOUD_LEDGER", str(blocker / "ledger.json"))
    calls = []
    with pytest.raises(oc.CloudRefused):
        oc.generate("x", transport=lambda b, k: calls.append(1) or _ok(b, k), now=NOW)
    assert calls == []


def test_oversized_and_empty_prompts_refused():
    calls = []
    with pytest.raises(oc.CloudRefused) as big:
        oc.generate("a" * (oc.MAX_PROMPT_CHARS + 1), transport=lambda b, k: calls.append(1) or _ok(b, k), now=NOW)
    assert big.value.code == "input"
    with pytest.raises(oc.CloudRefused):
        oc.generate("   ", transport=lambda b, k: calls.append(1) or _ok(b, k), now=NOW)
    assert calls == []


def test_concurrent_call_refused_while_busy():
    started, release = threading.Event(), threading.Event()

    def slow(body, key):
        started.set()
        release.wait(5)
        return _ok(body, key)

    t = threading.Thread(target=lambda: oc.generate("x", transport=slow, now=NOW))
    t.start()
    assert started.wait(5)
    try:
        with pytest.raises(oc.CloudRefused) as exc:
            oc.generate("y", transport=_ok, now=NOW)
        assert exc.value.code == "busy"
    finally:
        release.set()
        t.join(5)


def test_status_reports_windows_and_telemetry_never_the_key(tmp_path):
    oc.generate("x", transport=_ok, now=NOW)
    status = oc.status(NOW)
    assert "test-key-not-real" not in json.dumps(status)
    assert status["key_loaded"] is True and status["session_requests_5h"] == 1 and status["week_requests_7d"] == 1
    assert status["telemetry"]["requests"] == 1


def test_scheduler_gate_is_off_by_default(monkeypatch):
    monkeypatch.delenv("OLLAMA_CLOUD_NARRATIVE", raising=False)
    spec = importlib.util.spec_from_file_location("llm_provider_gate", ROOT / "intelligence" / "brief" / "llm_provider.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod._ollama_cloud_enabled() is False
    monkeypatch.setenv("OLLAMA_CLOUD_NARRATIVE", "1")
    assert mod._ollama_cloud_enabled() is True


def test_only_router_and_scheduler_reference_the_cloud_route():
    hits = []
    for path in [q for d in ("core", "intelligence", "tools") for q in (ROOT / d).rglob("*.py")]:
        if any(part in {"venv", ".venv", "node_modules", ".git"} or part.endswith("venv") for part in path.parts):
            continue
        if path.name.startswith("test_ollama_cloud"):
            continue
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        if "intelligence-narrative-cloud" in text:
            hits.append(str(path.relative_to(ROOT)))
    assert set(hits) <= {"core/model-router/app.py", "core/model-router/ollama_cloud.py",
                         "intelligence/brief/llm_provider.py"}


@pytest.mark.usefixtures("verified_local_daemon")
def test_d04_failed_local_call_opens_cooldown_and_skips_send(monkeypatch):
    """D-04: after one failed local-model call, the same model at the same endpoint is not re-sent for the cool-down."""
    from core.llm import provider_chain as pc

    pc._OLLAMA_COOLDOWN_UNTIL.clear()
    sends = []

    def timeout(*a, **k):
        sends.append(1)
        raise TimeoutError("timed out")

    monkeypatch.setattr(pc.urllib.request, "urlopen", timeout)
    kw = {"base_url": "http://127.0.0.1:11434", "model": "gemma4:12b", "num_predict": 50, "cooldown": True}
    with pytest.raises(TimeoutError):
        pc.call_ollama("sys", "prompt", **kw)
    with pytest.raises(RuntimeError, match="cool-down"):
        pc.call_ollama("sys", "prompt", **kw)
    with pytest.raises(RuntimeError, match="cool-down"):
        pc.call_ollama("sys", "prompt", **kw)
    assert len(sends) == 1
    pc._OLLAMA_COOLDOWN_UNTIL.clear()


@pytest.mark.usefixtures("verified_local_daemon")
def test_d04_cooldown_is_opt_in_so_interactive_callers_are_unaffected(monkeypatch):
    from core.llm import provider_chain as pc

    pc._OLLAMA_COOLDOWN_UNTIL.clear()
    sends = []

    def timeout(*a, **k):
        sends.append(1)
        raise TimeoutError("timed out")

    monkeypatch.setattr(pc.urllib.request, "urlopen", timeout)
    kw = {"base_url": "http://127.0.0.1:11434", "model": "gemma4:12b", "num_predict": 50}
    for _ in range(2):
        with pytest.raises(TimeoutError):
            pc.call_ollama("sys", "prompt", **kw)
    assert len(sends) == 2 and pc._OLLAMA_COOLDOWN_UNTIL == {}
    pc._OLLAMA_COOLDOWN_UNTIL.clear()


def _proc(tmp_path, *, peer_port=50000, server_port=8891, inode="4242", state="01", holders=(("1234", "/system.slice/intelligence-scheduler.service"),), table_rows=1):
    """Build a fake /proc: a client socket row, processes holding it, and their cgroups."""
    proc = tmp_path / "proc"
    (proc / "net").mkdir(parents=True)
    hexpeer = f"0100007F:{peer_port:04X}"
    hexserver = f"0100007F:{server_port:04X}"
    rows = [f"   0: {hexpeer} {hexserver} {state} 00000000:00000000 00:00000000 00000000     0        0 {inode} 1 0000 0"]
    rows = rows * table_rows
    (proc / "net" / "tcp").write_text("  sl  local_address rem_address   st ...\n" + "\n".join(rows) + "\n")
    for pid, cgroup in holders:
        d = proc / pid
        (d / "fd").mkdir(parents=True)
        (d / "fd" / "7").symlink_to(f"socket:[{inode}]")
        (d / "cgroup").write_text(f"0::{cgroup}\n")
    return proc


def test_caller_unit_identifies_the_scheduler(tmp_path):
    proc = _proc(tmp_path)
    assert oc.caller_unit(("127.0.0.1", 50000), ("127.0.0.1", 8891), proc=proc) == "intelligence-scheduler.service"


def test_caller_unit_refuses_other_units_and_user_sessions(tmp_path):
    other = _proc(tmp_path / "a", holders=(("1234", "/system.slice/tg-xo.service"),))
    assert oc.caller_unit(("127.0.0.1", 50000), ("127.0.0.1", 8891), proc=other) == "tg-xo.service"
    assert oc.ALLOWED_CALLER_UNIT != "tg-xo.service"
    shell = _proc(tmp_path / "b", holders=(("1234", "/user.slice/user-0.slice/session-8.scope"),))
    assert oc.caller_unit(("127.0.0.1", 50000), ("127.0.0.1", 8891), proc=shell) is None


def test_caller_unit_fails_closed_on_doubt(tmp_path):
    split = _proc(tmp_path / "c", holders=(("1234", "/system.slice/intelligence-scheduler.service"), ("1235", "/system.slice/tg-xo.service")))
    assert oc.caller_unit(("127.0.0.1", 50000), ("127.0.0.1", 8891), proc=split) is None
    closed = _proc(tmp_path / "d", state="06")
    assert oc.caller_unit(("127.0.0.1", 50000), ("127.0.0.1", 8891), proc=closed) is None
    ambiguous = _proc(tmp_path / "e", table_rows=2)
    assert oc.caller_unit(("127.0.0.1", 50000), ("127.0.0.1", 8891), proc=ambiguous) is None
    nobody = _proc(tmp_path / "f", holders=())
    assert oc.caller_unit(("127.0.0.1", 50000), ("127.0.0.1", 8891), proc=nobody) is None
    remote = _proc(tmp_path / "g")
    assert oc.caller_unit(("10.0.0.5", 50000), ("127.0.0.1", 8891), proc=remote) is None


def test_cloud_eligibility_is_positive_and_fail_closed():
    import importlib
    from types import SimpleNamespace as NS
    bg = importlib.import_module("intelligence.brief.brief_generator")
    eligible = NS(source_name="__no_such_source__", title="t", summary="s", canonical_url="https://example.org/a")
    assert bg.cloud_eligible_event(eligible) is False          # not on the public allowlist: not eligible
    nothing = NS(source_name="", title="", summary="", canonical_url="")
    assert bg.cloud_eligible_event(nothing) is False
    broken = NS()                                              # missing fields: fails closed
    assert bg.cloud_eligible_event(broken) is False


def _authorised_brief(monkeypatch):
    from core.security import personal_data_policy as pdp
    monkeypatch.setattr(pdp, "is_authorised_workload", lambda w: True)
    monkeypatch.setattr(pdp, "external_ai_allowed", lambda: False)


def test_cloud_route_not_used_unless_caller_marks_eligible(monkeypatch):
    lp = importlib.import_module("intelligence.brief.llm_provider")
    _authorised_brief(monkeypatch)
    monkeypatch.setenv("OLLAMA_CLOUD_NARRATIVE", "1")
    provider = lp.LLMProvider()
    called = []
    monkeypatch.setattr(provider, "_ollama_cloud", lambda prompt: called.append(prompt) or "cloud text")
    monkeypatch.setattr(provider, "_model_router", lambda prompt: None)
    monkeypatch.setattr(provider, "_mistral_pipeline", lambda prompt: None)
    monkeypatch.setattr(provider, "_gemini", lambda prompt: None)
    monkeypatch.setattr(provider, "_mistral", lambda prompt: None)
    monkeypatch.setattr(provider, "_ollama", lambda prompt: None)
    text, name = provider.generate("public brief prompt", cloud_eligible=False)
    assert called == [] and text is None                       # ineligible: no cloud attempt, deterministic
    text, name = provider.generate("public brief prompt", cloud_eligible=True)
    assert called == ["public brief prompt"] and text == "cloud text" and name == "ollama-cloud"


def test_cloud_failure_stops_with_no_further_provider(monkeypatch):
    lp = importlib.import_module("intelligence.brief.llm_provider")
    _authorised_brief(monkeypatch)
    monkeypatch.setenv("OLLAMA_CLOUD_NARRATIVE", "1")
    provider = lp.LLMProvider()
    later = []
    monkeypatch.setattr(provider, "_ollama_cloud", lambda prompt: (_ for _ in ()).throw(RuntimeError("router refused")))
    for name in ("_model_router", "_mistral_pipeline", "_gemini", "_mistral", "_ollama"):
        monkeypatch.setattr(provider, name, lambda prompt, n=name: later.append(n))
    text, name = provider.generate("p", cloud_eligible=True)
    assert text is None and name is None and later == []      # one attempt, then deterministic


class _Resp:
    def __init__(self, payload):
        self._b = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._b

    def __iter__(self):
        return iter(())


def test_key_loader_off_unless_unit_enabled(monkeypatch):
    monkeypatch.delenv("OLLAMA_CLOUD_NARRATIVE_ENABLED", raising=False)
    monkeypatch.setenv("INFISICAL_TOKEN", "t")
    monkeypatch.delenv("OLLAMA_CLOUD_API_KEY", raising=False)
    called = []
    assert oc.load_key_from_held_path(opener=lambda *a, **k: called.append(1)) is False
    assert called == []


def test_key_loader_loads_into_process_from_held_path(monkeypatch):
    monkeypatch.setenv("OLLAMA_CLOUD_NARRATIVE_ENABLED", "1")
    monkeypatch.setenv("INFISICAL_TOKEN", "t")
    monkeypatch.delenv("OLLAMA_CLOUD_API_KEY", raising=False)
    seen = {}

    def opener(req, timeout=None):
        seen["url"] = req.full_url
        seen["auth"] = req.get_header("Authorization")
        return _Resp({"secret": {"secretValue": "value-from-infisical"}})

    assert oc.load_key_from_held_path(opener=opener) is True
    assert "/providers-held" in seen["url"] and "OLLAMA_API_KEY" in seen["url"]
    assert seen["auth"] == "Bearer t"
    assert os.environ["OLLAMA_CLOUD_API_KEY"] == "value-from-infisical"


def test_key_loader_failure_leaves_no_key_and_no_detail(monkeypatch, caplog):
    monkeypatch.setenv("OLLAMA_CLOUD_NARRATIVE_ENABLED", "1")
    monkeypatch.setenv("INFISICAL_TOKEN", "t")
    monkeypatch.setenv("OLLAMA_CLOUD_API_KEY", "stale")

    def bad(req, timeout=None):
        raise OSError("refused")

    assert oc.load_key_from_held_path(opener=bad) is False
    assert "OLLAMA_CLOUD_API_KEY" not in os.environ
    assert "stale" not in caplog.text
