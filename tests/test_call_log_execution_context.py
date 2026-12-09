"""8 Dec 2026 test-log isolation: test and development runs must never append to the production model-call ledger,
and a self-declared marker (INVOCATION_ID) alone must not make a process production."""

from __future__ import annotations

import json
from pathlib import Path

from core.llm import call_log, execution_context


def _cgroup(tmp_path: Path, path: str) -> str:
    f = tmp_path / "cgroup"
    f.write_text(f"0::{path}\n")
    return str(f)


def test_pytest_is_never_production(monkeypatch, tmp_path):
    monkeypatch.setenv("INVOCATION_ID", "0123")
    assert execution_context.context(_cgroup(tmp_path, "/system.slice/model-router.service")) == execution_context.NON_PRODUCTION


def test_self_declared_invocation_id_is_not_enough(monkeypatch, tmp_path):
    monkeypatch.setattr(execution_context, "under_test", lambda: False)
    monkeypatch.setenv("INVOCATION_ID", "0123")
    assert execution_context.context(_cgroup(tmp_path, "/user.slice/user-0.slice/session-8.scope")) == execution_context.NON_PRODUCTION


def test_service_cgroup_without_invocation_id_is_not_production(monkeypatch, tmp_path):
    monkeypatch.setattr(execution_context, "under_test", lambda: False)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    assert execution_context.context(_cgroup(tmp_path, "/system.slice/model-router.service")) == execution_context.NON_PRODUCTION


def test_systemd_service_with_invocation_id_is_production(monkeypatch, tmp_path):
    monkeypatch.setattr(execution_context, "under_test", lambda: False)
    monkeypatch.setenv("INVOCATION_ID", "0123")
    assert execution_context.context(_cgroup(tmp_path, "/system.slice/model-router.service")) == execution_context.PRODUCTION


def test_unreadable_cgroup_is_not_production(monkeypatch, tmp_path):
    monkeypatch.setattr(execution_context, "under_test", lambda: False)
    monkeypatch.setenv("INVOCATION_ID", "0123")
    assert execution_context.context(str(tmp_path / "missing")) == execution_context.NON_PRODUCTION


def test_direct_logger_under_test_writes_only_the_nonproduction_ledger(monkeypatch, tmp_path):
    prod = tmp_path / "call_log.jsonl"
    monkeypatch.setattr(call_log, "_DEFAULT_PATH", prod)
    monkeypatch.delenv("LLM_DIRECT_CALL_LOG", raising=False)
    call_log.log_direct_call(model="m", duration_ms=1, success=True, prompt_len=1)
    assert not prod.exists()
    rows = (tmp_path / "call_log.nonproduction.jsonl").read_text().splitlines()
    assert len(rows) == 1 and json.loads(rows[0])["model"] == "m"


def test_env_override_cannot_point_a_test_at_the_production_ledger(monkeypatch, tmp_path):
    prod = tmp_path / "call_log.jsonl"
    monkeypatch.setattr(call_log, "_DEFAULT_PATH", prod)
    monkeypatch.setenv("LLM_DIRECT_CALL_LOG", str(prod))
    call_log.log_direct_call(model="m", duration_ms=1, success=False, prompt_len=1, error="x")
    assert not prod.exists()
    row = json.loads((tmp_path / "call_log.nonproduction.jsonl").read_text())
    assert row["success"] is False and row["error"] == "x"  # outcome fields preserved unchanged
