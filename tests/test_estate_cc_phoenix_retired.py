"""ER-G5 (migration C3): Phoenix (:6006) is not a runtime dependency; the Command Centre
(:5000) is still live (Caddy /api/*, portal, briefs) so its health probes are retained."""
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _telemetry():
    sys.path.insert(0, str(ROOT / "platform-runtime" / "lib"))
    import telemetry
    return importlib.reload(telemetry)


def test_tracing_off_without_flag(monkeypatch):
    monkeypatch.delenv("PHOENIX_TRACING", raising=False)
    t = _telemetry()
    t.configure_tracing("test")
    assert t._tracing_configured is False


def test_tracing_flag_must_be_exactly_one(monkeypatch):
    monkeypatch.setenv("PHOENIX_TRACING", "true")
    t = _telemetry()
    t.configure_tracing("test")
    assert t._tracing_configured is False


def test_command_centre_probes_retained():
    ve = (ROOT / "core/platform/verification_engine.py").read_text(encoding="utf-8")
    assert "_check_command_centre_backend()" in ve and "localhost:5000/health" in ve
    cb = (ROOT / "core/coordination/command_bus.py").read_text(encoding="utf-8")
    assert '_systemd_state("command-centre.service")' in cb
    assert "starfleet-backend" not in cb.split("def _rule_service_health")[1]


def test_command_bus_unit_orders_after_live_unit():
    unit = (ROOT / "deploy/command-bus.service").read_text(encoding="utf-8")
    assert "starfleet-backend" not in unit.split("[Service]")[0]
    assert "command-centre.service" in unit.split("[Service]")[0]


def test_command_bus_in_auto_deploy_services_conf():
    conf = (ROOT / "deploy/auto-deploy-services.conf").read_text(encoding="utf-8")
    units = {ln.split("#")[0].strip() for ln in conf.splitlines()}
    assert {"command-bus.service", "command-centre.service"} <= units


def _health_setup(monkeypatch, tmp_path, *, unit_state, healthy, age):
    import sqlite3

    from core.coordination import command_bus as cb

    monkeypatch.setattr(cb, "_SERVICES", {})
    monkeypatch.setattr(cb, "_systemd_state", lambda svc: unit_state)
    monkeypatch.setattr(cb, "_backend_healthy", lambda: healthy)
    monkeypatch.setattr(cb, "_unit_active_age_s", lambda svc: age)
    monkeypatch.setattr(cb, "_emit_service_state_event", lambda *a, **k: None)
    sent = []
    monkeypatch.setattr(cb, "_route", lambda sev, msg: sent.append((sev, msg)) or True)
    conn = sqlite3.connect(tmp_path / "bus.db")
    conn.row_factory = sqlite3.Row
    cb._init_db(conn)
    return cb, conn, sent


def test_probe_failure_just_after_restart_does_not_alert(monkeypatch, tmp_path):
    cb, conn, sent = _health_setup(monkeypatch, tmp_path, unit_state="active", healthy=False, age=10.0)
    cb._rule_service_health(conn)
    assert sent == []


def test_persistent_probe_failure_alerts_after_grace(monkeypatch, tmp_path):
    cb, conn, sent = _health_setup(monkeypatch, tmp_path, unit_state="active", healthy=False, age=10.0)
    cb._rule_service_health(conn)  # inside grace, silent
    monkeypatch.setattr(cb, "_unit_active_age_s", lambda svc: 310.0)  # next cycle, still failing
    cb._rule_service_health(conn)
    assert len(sent) == 1 and sent[0][0] == "CRITICAL" and "command-centre.service (HTTP)" in sent[0][1]


def test_unknown_unit_age_alerts(monkeypatch, tmp_path):
    cb, conn, sent = _health_setup(monkeypatch, tmp_path, unit_state="active", healthy=False, age=None)
    cb._rule_service_health(conn)
    assert len(sent) == 1


def test_healthy_probe_resolves_alert_and_resets(monkeypatch, tmp_path):
    cb, conn, sent = _health_setup(monkeypatch, tmp_path, unit_state="active", healthy=False, age=500.0)
    cb._rule_service_health(conn)
    assert len(sent) == 1
    monkeypatch.setattr(cb, "_backend_healthy", lambda: True)
    cb._rule_service_health(conn)
    row = conn.execute("SELECT resolved_at FROM bus_events WHERE event_key=?",
                       ("service_down:command-centre.service (HTTP)",)).fetchone()
    assert row["resolved_at"]
    # a fresh failure after a restart is again debounced
    monkeypatch.setattr(cb, "_backend_healthy", lambda: False)
    monkeypatch.setattr(cb, "_unit_active_age_s", lambda svc: 5.0)
    cb._rule_service_health(conn)
    assert len(sent) == 1


def test_inactive_unit_does_not_probe_or_alert(monkeypatch, tmp_path):
    cb, conn, sent = _health_setup(monkeypatch, tmp_path, unit_state="inactive", healthy=False, age=500.0)
    monkeypatch.setattr(cb, "_backend_healthy", lambda: (_ for _ in ()).throw(AssertionError("probed")))
    cb._rule_service_health(conn)
    assert sent == []
