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
