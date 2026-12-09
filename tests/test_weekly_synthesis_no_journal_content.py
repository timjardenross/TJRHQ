"""AI-16 logging defect (8 Dec 2026): the weekly synthesis CLI must not print health content to stdout (the journal)."""
import json

from core.health import weekly_synthesis as ws

SENSITIVE = {"narrative": "SENSITIVE-NARRATIVE-TEXT", "metrics": {"pain_avg": 7.25}, "flags": ["SENSITIVE-FLAG"]}


def test_cli_prints_only_a_content_free_summary(monkeypatch, capsys):
    monkeypatch.setattr(ws, "run_synthesis", lambda **kw: SENSITIVE)
    assert ws._cli(["--no-update-md"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out) == {"completed": True, "fields": 3}
    for needle in ("SENSITIVE", "7.25", "narrative", "metrics", "flags", "pain"):
        assert needle not in out


def test_empty_result_summary():
    assert ws._content_free_summary({}) == {"completed": False, "fields": 0}
    assert ws._content_free_summary(None) == {"completed": False, "fields": 0}


def test_warning_logs_carry_exception_type_only():
    """Exception text can echo model output or health values; the module logs only the exception type."""
    import inspect
    import re

    src = inspect.getsource(ws)
    calls = re.findall(r"\.(?:warning|error|info|exception|debug)\(([^\n]*)\)", src)
    assert calls, "expected the module's warning calls"
    for args in calls:
        if "%s" in args:
            assert "type(exc).__name__" in args, args
    assert re.search(r"print\((?!json\.dumps\(_content_free_summary)", src) is None
