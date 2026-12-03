"""Standing resource policy: free-tier-first where approved and configured, the delegated monthly ceiling enforced before a paid call, every call booked."""
import importlib.util
import json
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("router_spend_under_test", ROOT / "core" / "model-router" / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_SPEND_FILE", tmp_path / "spend.json")
    monkeypatch.setattr(module._agent_route, "agent_dir", lambda: tmp_path / "agent")
    monkeypatch.delenv("GEMINI_MONTHLY_CEILING_USD", raising=False)
    monkeypatch.setattr(module, "_FREE_BLOCK", {})
    return module


TOKENS = {"prompt_eval_count": 100_000, "eval_count": 5_000, "thoughts_token_count": 15_000, "model_version": "gemini-3.8-flash"}


def test_cost_uses_the_served_model_and_counts_thinking_as_output(app):
    assert app._usd_for(TOKENS, "gemini-flash-latest") == pytest.approx((100_000 * 0.75 + 20_000 * 3.75) / 1e6)
    assert app._usd_for({**TOKENS, "model_version": "gemini-3.1-pro-preview"}, "x") == pytest.approx((100_000 * 2 + 20_000 * 12) / 1e6)
    assert app._usd_for({**TOKENS, "model_version": "mystery"}, "x") == pytest.approx((100_000 * 4 + 20_000 * 20) / 1e6)     # unknown: dearest


def test_every_call_is_booked_by_task_model_credential_and_tier_and_the_month_is_seeded_from_run_records(app, tmp_path):
    runs = tmp_path / "agent" / "runs"
    runs.mkdir(parents=True)
    month = app._spend_month().replace("-", "")
    (runs / f"{month}01T101010.json").write_text(json.dumps({"cost": {"usd": 3.5}}))
    (runs / "20200101T000000.json").write_text(json.dumps({"cost": {"usd": 99}}))                      # another month: ignored
    assert app.gemini_month_paid_usd() == pytest.approx(3.5)
    paid = app._spend_add("pdb-agent", "PDB_KEY", "paid", "gemini-flash-latest", TOKENS)
    free = app._spend_add("emergency-alert-digest", "FREE_KEY", "free", "gemini-flash-latest", TOKENS)
    data = json.loads(app._SPEND_FILE.read_text())
    assert data["paid_usd"] == pytest.approx(3.5 + paid) and data["free_usd"] == pytest.approx(free) and data["calls"] == 2
    assert set(data["by"]) == {"pdb-agent|gemini-flash-latest|PDB_KEY|paid", "emergency-alert-digest|gemini-flash-latest|FREE_KEY|free"}
    assert oct(app._SPEND_FILE.stat().st_mode & 0o777) == "0o600" and "sk-" not in app._SPEND_FILE.read_text()      # credential NAMES only


def test_no_paid_call_is_sent_once_the_monthly_ceiling_is_reached(app, monkeypatch):
    sent = []
    monkeypatch.setattr(app, "_gemini_generate", lambda *a, **k: sent.append(a) or {"ok": 1})
    policy = {"api_key_env": "PAID", "thinking_level": "low"}
    app._spend_add("pdb-agent", "PAID", "paid", "gemini-flash-latest", {"prompt_eval_count": 10_000_000, "model_version": "flash"})   # US$7.50
    assert app._gemini_call_tiered("m", "p", 5, policy)[1:] == ("paid", "PAID")
    app._spend_add("pdb-agent", "PAID", "paid", "gemini-flash-latest", {"prompt_eval_count": 10_000_000, "model_version": "flash"})   # US$15.00
    sent.clear()
    with pytest.raises(RuntimeError, match="monthly ceiling reached"):
        app._gemini_call_tiered("m", "p", 5, policy)
    assert not sent                                                                                       # nothing left the host
    monkeypatch.setenv("GEMINI_MONTHLY_CEILING_USD", "100")
    assert app._gemini_call_tiered("m", "p", 5, policy)[1] == "paid"                                       # prepaid credit or not, the ceiling is the setting


def test_free_key_is_used_first_only_when_approved_and_configured_and_a_429_falls_back_to_paid_once(app, monkeypatch):
    calls = []

    def generate(model, prompt, timeout, key_env, thinking, **kw):
        calls.append(key_env)
        if key_env == "FREE" and len(calls) == 1:
            raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
        return {"ok": key_env}
    monkeypatch.setattr(app, "_gemini_generate", generate)
    policy = {"api_key_env": "PAID", "free_ok": True, "free_api_key_env": "FREE", "thinking_level": "low"}
    assert app._gemini_call_tiered("m", "p", 5, policy)[1:] == ("paid", "PAID") and calls == ["PAID"]      # no free key configured: paid only
    calls.clear()
    monkeypatch.setenv("FREE", "configured")
    assert app._gemini_call_tiered("m", "p", 5, policy)[1:] == ("paid", "PAID") and calls == ["FREE", "PAID"]    # 429: one paid fallback
    assert app._FREE_BLOCK["FREE"] > 0
    calls.clear()
    assert app._gemini_call_tiered("m", "p", 5, policy)[1] == "paid" and calls == ["PAID"]                  # exhausted: no repeated call against it
    app._FREE_BLOCK.clear()
    assert app._gemini_call_tiered("m", "p", 5, policy)[1:] == ("free", "FREE")                             # limit reset: free again
    calls.clear()
    assert app._gemini_call_tiered("m", "p", 5, {**policy, "free_ok": False})[1] == "paid" and calls == ["PAID"]     # not approved: never free


def test_a_non_429_error_on_the_free_key_is_not_silently_rerouted_and_the_pdb_agent_is_not_free_eligible(app, monkeypatch):
    def broken(*a, **k):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
    monkeypatch.setattr(app, "_gemini_generate", broken)
    monkeypatch.setenv("FREE", "configured")
    with pytest.raises(urllib.error.HTTPError):
        app._gemini_call_tiered("m", "p", 5, {"api_key_env": "PAID", "free_ok": True, "free_api_key_env": "FREE"})
    assert app.TASK_POLICY["pdb-agent"]["free_ok"] is False and app.TASK_POLICY["emergency-alert-digest"]["free_ok"] is True


def test_the_agent_prompt_is_kept_owner_only_for_replay_and_pruned(app, tmp_path):
    sha = app._capture_agent_prompt("prompt one")
    folder = tmp_path / "agent" / "prompts"
    assert (folder / f"{sha}.txt").read_text() == "prompt one" and oct((folder / f"{sha}.txt").stat().st_mode & 0o777) == "0o600"
    for i in range(5):
        app._capture_agent_prompt(f"p{i}", keep=3)
    assert len(list(folder.glob("*.txt"))) == 3


def test_the_replay_endpoint_only_resends_a_kept_prompt_to_a_root_caller_while_enabled(app, tmp_path, monkeypatch):
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    sha = app._capture_agent_prompt("kept prompt")
    seen = []

    def fake(model, prompt, timeout, policy, search=False):
        seen.append((prompt, policy["thinking_level"]))
        return ({"usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 50, "thoughtsTokenCount": 500}, "modelVersion": "gemini-3.8-flash",
                 "candidates": [{"content": {"parts": [{"text": "reply"}]}}]}, "paid", "KEY")
    monkeypatch.setattr(app, "_gemini_call_tiered", fake)
    monkeypatch.setattr(app, "_AUTH_TOKEN", "")
    monkeypatch.setattr(app._judgement_route, "caller_uid", lambda *a: 0)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.RouterHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/api/model/pdb-agent-replay"

    def post(body):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:  # nosec B310 - local test server
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as exc:
            return exc.code, {}
    try:
        monkeypatch.delenv("PDB_AGENT_REPLAY_ENABLED", raising=False)
        assert post({"sha": sha, "thinking_level": "low"})[0] == 403 and not seen                       # off by default
        monkeypatch.setenv("PDB_AGENT_REPLAY_ENABLED", "1")
        assert post({"sha": "../../etc/passwd", "thinking_level": "low"})[0] == 400                      # only a kept prompt, by hash
        assert post({"sha": "0" * 64, "thinking_level": "low"})[0] == 400 and post({"sha": sha, "thinking_level": "extreme"})[0] == 400
        status, data = post({"sha": sha, "thinking_level": "low"})
        assert status == 200 and data["response"] == "reply" and seen == [("kept prompt", "low")] and data["usd_est"] > 0
        assert json.loads(app._SPEND_FILE.read_text())["calls"] == 1                                       # booked in the ledger
        monkeypatch.setattr(app._judgement_route, "caller_uid", lambda *a: 1000)
        assert post({"sha": sha, "thinking_level": "low"})[0] == 403                                       # not root
    finally:
        httpd.shutdown()


def test_the_ledger_separates_replay_shadow_and_routine_spend(app, monkeypatch):
    monkeypatch.delenv("PDB_AGENT_PUBLISH", raising=False)
    app._spend_add("pdb-agent", "K", "paid", "gemini-flash-latest", TOKENS)
    app._spend_add("pdb-agent-replay", "K", "paid", "gemini-flash-latest", TOKENS)
    app._spend_add("emergency-alert-digest", "K2", "paid", "gemini-flash-latest", TOKENS)
    data = json.loads(app._SPEND_FILE.read_text())
    assert set(data["by_purpose"]) == {"shadow", "replay", "routine"} and all(v["calls"] == 1 for v in data["by_purpose"].values())
    assert data["by"]["pdb-agent|gemini-flash-latest|K|paid"]["purpose"] == "shadow"
    monkeypatch.setenv("PDB_AGENT_PUBLISH", "1")
    assert app._spend_purpose("pdb-agent") == "routine"
