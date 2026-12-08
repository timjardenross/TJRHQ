"""ER-G5 (migration C3): Command Centre (:5000) and Phoenix (:6006) are not runtime dependencies."""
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


def test_no_command_centre_probe_left():
    for rel in ("core/platform/verification_engine.py", "core/coordination/command_bus.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "localhost:5000" not in src, rel
        assert "urlopen" not in src, rel
