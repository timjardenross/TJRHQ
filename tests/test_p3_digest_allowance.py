"""The one approved paid allowance (emergency alert summary, US$1.00 a month) and warning delivery without it. Invented fixtures, stubbed
providers and mail: nothing leaves the process."""
import io
import json
import threading
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

import intelligence.emergency_alert_summary as eas
from core.llm import paid_policy
from core.security import public_digest_route as route
from intelligence import commissioning
from tests.test_commissioning import home  # noqa: F401
from tests.test_commissioning_router import app as router_app  # noqa: F401
from tests.test_p3_paid_authority import (  # noqa: F401
    DIGEST_FREE,
    app,
    digest,
    refused,
    spend,
)

TEMPLATE = Path(__file__).resolve().parents[1] / "intelligence" / "commissioning" / "limits.digest-allowance.template.json"
TASK = "emergency-alert-digest"
# 4,000 in and 11,000 out on a flash price: US$0.04425 a call
DEAR = {"promptTokenCount": 4000, "candidatesTokenCount": 11000}


@pytest.fixture
def approved(app, home, monkeypatch):  # noqa: F811
    """The router with the template as its configuration and only the approved flag on."""
    (home / "config.json").write_text(TEMPLATE.read_text())
    monkeypatch.delenv(paid_policy.CAPS_FLAG, raising=False)
    monkeypatch.delenv(paid_policy.CLOSE_FLAG, raising=False)
    return app


def usage(app, monkeypatch, meta):  # noqa: F811
    generate = app._gemini_generate

    def reply(*a, **k):
        raw = generate(*a, **k)
        raw["usageMetadata"] = meta
        return raw
    monkeypatch.setattr(app, "_gemini_generate", reply)


def ledger(app):  # noqa: F811
    return json.loads(app._SPEND_FILE.read_text())


def restart(app):  # noqa: F811 - what a new process has: the ledger file, none of the in-memory figures
    app._PAID_IN_FLIGHT.clear()
    app._FREE_BLOCK.clear()
    app._LEDGER_BLOCKED[0] = ""


def exhaust(app):  # noqa: F811
    spend(app, 1.0, {f"{TASK}|gemini-flash|K|paid": {"calls": 20, "usd": 0.97}})


# ── the template ──────────────────────────────────────────────────────────────

def test_the_template_allows_the_digest_up_to_the_cap_across_restarts_and_resets_by_month(approved, monkeypatch):
    usage(approved, monkeypatch, DEAR)
    sent = 0
    while digest(approved)["success"]:
        sent += 1
        restart(approved)
        assert sent < 100
    total = ledger(approved)["paid_usd"]
    assert sent == 22 and 0.95 < total <= 1.0 and not ledger(approved)["held"]
    refused(digest(approved), f"allowance for {TASK} is used up")
    assert len(approved.calls) == sent
    monkeypatch.setattr(approved, "_spend_month", lambda: "2099-01")
    assert digest(approved)["success"] and ledger(approved)["paid_usd"] < 0.05


def test_the_template_has_no_reserve_and_the_platform_ceiling_still_applies(approved):
    assert paid_policy.limits(TASK) == (0.05, 0.0, 1.0)
    spend(approved, 14.94)
    assert digest(approved)["success"]
    spend(approved, 14.96)
    refused(digest(approved), "delegated limit US$15")


def test_the_template_refuses_every_other_paid_use(approved, home):  # noqa: F811
    others = [n for n, p in approved.TASK_POLICY.items() if p.get("provider") == "gemini" and n != TASK]
    assert {"intelligence-judgement", "pdb-agent"} <= set(others)
    for task in [*others, "pdb-agent-replay"]:
        assert paid_policy.limits(task)[2] == 0
        if task in approved.TASK_POLICY:
            refused(approved._run_task(task, "prompt", {"mandated": True, "mandate_units": 1}), "no mandate or operator allowance")
    with pytest.raises(paid_policy.PaidRefused, match="pdb-agent-replay"):
        approved._gemini_call_tiered("gemini-flash-latest", "p", 5, {**approved.TASK_POLICY["pdb-agent"], "task": "pdb-agent-replay"})
    refused(approved._run_task(TASK, "prompt", {"search": True}), "grounded search")
    refused(approved._run_task("pdb-agent", "q", {"search": True, "prepared": {"stage": "search"}}), "grounded search")
    with pytest.raises(commissioning.Refused):                    # no balance and a zero ceiling: no mandate can draw on it
        commissioning.ledger.draw("gemini", "paid")
    with pytest.raises(commissioning.Refused):
        commissioning.ledger.draw("tavily", "primary")
    assert not approved.calls


# ── cumulative, before the call, with only the approved flag on ───────────────

def test_a_process_death_mid_call_still_counts_after_a_restart(approved, monkeypatch):
    class Died(BaseException):
        pass

    def die(*a, **k):
        raise Died
    spend(approved, 0.92, {f"{TASK}|gemini-flash|K|paid": {"calls": 20, "usd": 0.92}})
    monkeypatch.setattr(approved, "_gemini_generate", die)
    with pytest.raises(Died):
        digest(approved)
    restart(approved)
    refused(digest(approved), "used up")


def test_an_answered_call_stays_counted_until_it_is_booked(approved, monkeypatch):
    spend(approved, 0.92, {f"{TASK}|gemini-flash|K|paid": {"calls": 20, "usd": 0.92}})
    add, during = approved._spend_add, []

    def second_call_arrives_first(*a, **k):
        monkeypatch.setattr(approved, "_spend_add", add)
        during.append(digest(approved))
        return add(*a, **k)
    monkeypatch.setattr(approved, "_spend_add", second_call_arrives_first)
    assert digest(approved)["success"]
    refused(during[0], "used up")
    assert len(approved.calls) == 1


def test_a_reply_without_usage_figures_books_the_worst_case(approved, monkeypatch):
    usage(approved, monkeypatch, {})
    assert digest(approved)["success"]
    assert ledger(approved)["paid_usd"] == 0.05


def test_concurrent_calls_cannot_exceed_the_allowance(approved, monkeypatch):
    spend(approved, 0.88, {f"{TASK}|gemini-flash|K|paid": {"calls": 20, "usd": 0.88}})       # room for two holds of 0.05
    gate, generate = threading.Event(), approved._gemini_generate
    monkeypatch.setattr(approved, "_gemini_generate", lambda *a, **k: gate.wait(10) and generate(*a, **k))
    results = []
    workers = [threading.Thread(target=lambda: results.append(digest(approved))) for _ in range(6)]
    for w in workers:
        w.start()
    for _ in range(200):
        if len(results) >= 4:
            break
        threading.Event().wait(0.05)
    gate.set()
    for w in workers:
        w.join(timeout=15)
    assert sum(r["success"] for r in results) == 2 and len(approved.calls) == 2


@pytest.mark.parametrize("code", [429, 500, 503])
def test_a_provider_error_is_one_request_with_no_retry_or_other_provider(approved, code):
    approved.state["error"] = urllib.error.HTTPError("u", code, "x", {}, None)
    assert not digest(approved)["success"]
    assert len(approved.calls) == 1 and not approved.ollama and not ledger(approved)["held"]
    assert ledger(approved)["paid_usd"] == (0 if code == 429 else 0.05)


# ── is per_call 0.05 enough ───────────────────────────────────────────────────

def digest_prompt(width):
    rows = [{"id": f"{i:x}", "source_key": "qld_fire", **{k: "x" * width for k in route.FIELDS}} for i in range(route.MAX_ALERTS)]
    return route.build_prompt({"ids": [r["id"] for r in rows]}, lambda *a: rows)


def test_per_call_covers_the_largest_ascii_digest_prompt(approved):
    prompt = digest_prompt(route._MAX_FIELD_CHARS)
    assert 120_000 < len(prompt) < 135_000
    assert approved._run_task(TASK, prompt, {})["success"]
    assert approved.calls[0][1] > 4000                            # output tokens still affordable inside US$0.05


# ── the warnings go out whatever the router does ──────────────────────────────

ALERT = {"id": "a1", "source_key": "qld_fire", "jurisdiction": "QLD", "alert_type": "bushfire", "severity": "emergency_warning",
         "status": "active", "headline": "Invented Ridge fire", "location": "Invented Ridge", "description": "d", "issued_at": None,
         "last_seen_at": "2026-12-06T00:00:00+00:00", "first_seen_at": "2026-12-06T00:00:00+00:00", "expiry": None, "canonical_url": None}


@pytest.fixture
def delivery(monkeypatch):
    sent = []
    monkeypatch.setenv("EMERGENCY_DIGEST_AI_OVERVIEW", "1")
    monkeypatch.delenv("MODEL_ROUTER_URL", raising=False)        # the default local address is checked by the caller; urlopen is replaced
    monkeypatch.setattr(eas, "_DIGEST_HOUR_UTC", 0)
    monkeypatch.setattr(eas, "supabase_get", lambda q: [dict(ALERT)] if q.startswith("alerts?is_active=eq.true") else [])
    monkeypatch.setattr(eas, "current_alerts", lambda rows: (rows, {}))
    monkeypatch.setattr(eas, "blocked_sources", lambda: set())
    monkeypatch.setattr(eas.alert_silences, "list_active_silences", list)
    monkeypatch.setattr(eas, "_get_state", lambda: {"last_fingerprint": None, "last_sent_at": None})
    monkeypatch.setattr(eas, "_set_state", lambda *a: None)
    monkeypatch.setattr(eas, "_save_snapshot", lambda a: None)
    monkeypatch.setattr(eas, "_load_snapshot", lambda: None)
    monkeypatch.setattr(eas, "record_heartbeat", lambda *a, **k: None)
    monkeypatch.setattr(eas, "send_email", lambda **k: sent.append(k) or True)
    return sent


def through_router(app, monkeypatch):  # noqa: F811 - the summary job's HTTP request, answered by the router's own handler
    answers = []
    monkeypatch.setattr(app._judgement_route, "read_rows", lambda *a: [dict(ALERT)])
    monkeypatch.setattr(app, "redact_pii", lambda text, **k: SimpleNamespace(redacted_text=text, findings=[]))

    def urlopen(request, timeout=0):
        assert request.full_url.endswith(f"/api/model/{TASK}")
        handler = app.RouterHandler.__new__(app.RouterHandler)
        handler.client_address, handler.connection = ("127.0.0.1", 1), SimpleNamespace(getsockname=lambda: ("127.0.0.1", 2))
        handler._read_body = lambda: json.loads(request.data)
        handler._send_json = lambda code, body: answers.append((code, body))
        handler._handle_emergency_digest()
        code, body = answers[-1]
        if code != 200:
            raise urllib.error.HTTPError(request.full_url, code, "refused", {}, None)
        return io.BytesIO(json.dumps(body).encode())
    monkeypatch.setattr(eas.urllib.request, "urlopen", urlopen)
    return answers


def delivered_count_only(result, sent):
    assert result["emailed"] and result["provider"] == "deterministic" and len(sent) == 1
    html = sent[0]["html"]
    assert "Count-only overview (no AI). 1 current alert(s): 1 Emergency Warning" in html
    assert "official wording (1)" in html and "Invented Ridge fire" in html


@pytest.mark.parametrize("why", ["used up", "no configuration", "no ledger", "provider failure", "free limit"])
def test_a_refused_or_failed_summary_call_still_delivers_the_warnings(approved, delivery, monkeypatch, why):
    answers = through_router(approved, monkeypatch)
    if why == "used up":
        exhaust(approved)
    elif why == "no configuration":
        monkeypatch.delenv("PDB_P3_COMMISSIONING_CONFIG")
    elif why == "no ledger":
        approved._SPEND_FILE.unlink()
    elif why == "provider failure":
        approved.state["error"] = TimeoutError("no answer")
    else:
        monkeypatch.setenv(DIGEST_FREE, "stub")
        approved.state["error"] = urllib.error.HTTPError("u", 429, "x", {}, None)
    delivered_count_only(eas.run(), delivery)
    assert answers[-1][0] == 500 and not approved.ollama
    assert len(approved.calls) == (1 if why in ("provider failure", "free limit") else 0)


def test_an_unreachable_router_still_delivers_the_warnings(delivery, monkeypatch):
    def down(*a, **k):
        raise OSError("connection refused")
    monkeypatch.setattr(eas.urllib.request, "urlopen", down)
    delivered_count_only(eas.run(), delivery)


def test_the_warning_senders_import_no_model_client():
    root = Path(__file__).resolve().parents[1]
    for name in ("intelligence/emergency_alerts.py", "intelligence/emergency_alert_summary.py",
                 "intelligence/emergency_overview_check.py", "core/notifications/resend_email.py"):
        imports = [line for line in (root / name).read_text().splitlines() if line.lstrip().startswith(("import ", "from "))]
        assert not [line for line in imports if "provider_chain" in line or "llm" in line or "genai" in line], name
