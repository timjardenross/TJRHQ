"""DB decision 3: verification_state moves to the local store; the scheduler reads it through its router identity.

Supersedes the approach of branch claude/verification-state-unknown (dd4f4f657, never read it in this process): the table is now
a local name the scheduler may select, so the read is restored through the router, and the unknown state (no row yet) is still
reported once per process rather than omitted silently. Offline: no network, no database."""
import base64
import json
import logging
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "deploy" / "intel-storage" / "operational"
sys.path.insert(0, str(OPS))
import local_guard as g

from core.platform import infra_narrative as inn

TABLE = "verification_state"
HOSTED_COLUMNS = {"state_id", "computed_at", "state", "degraded_domains", "reason"}   # migration 0071, unchanged since
SCHED_KEY = "scheduler-hosted-credential-test"
SCHED_CALLER = "scheduler-local-caller-test"
SECRET = b"intel-ops-move-test-secret-0123456789abcdef"


def _local_names():
    return frozenset((OPS / "local_names.txt").read_text().split())


def _scheduler():
    entry = json.loads((OPS / "identities.template.json").read_text())["scheduler"]
    entry["credential_digests"] = [g.credential_digest(SCHED_KEY)]
    entry["local_caller_digest"] = g.credential_digest(SCHED_CALLER)
    return g.load_identities(json.dumps({"scheduler": entry}), _local_names())["scheduler"]


def test_name_is_local_and_not_a_hosted_pass_through():
    names = _local_names()
    routes = g.load_hosted_routes((OPS / "hosted_routes.txt").read_text(), names)
    assert TABLE in names and f"/rest/v1/{TABLE}" not in routes
    assert g.route(f"/rest/v1/{TABLE}?order=computed_at.desc&limit=1&select=*", "GET", names, routes)[0] == "local"


def test_whole_identity_template_still_loads():
    g.load_identities((OPS / "identities.template.json").read_text(), _local_names())


def test_scheduler_may_only_read():
    group = _scheduler()
    assert set(group["tables"][TABLE]) == {"select"}
    token = g.authorise_identity(group, f"Bearer {SCHED_KEY}", None, TABLE, "GET", SECRET, local_caller=SCHED_CALLER)
    body = token.split(".")[1]
    assert json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["role"] == "intel_g_scheduler"
    for method in ("POST", "PATCH", "DELETE"):
        with pytest.raises(g.Refused) as refused:
            g.authorise_identity(group, f"Bearer {SCHED_KEY}", None, TABLE, method, SECRET, local_caller=SCHED_CALLER)
        assert refused.value.status == 403


def test_identity_roles_sql_keeps_the_scheduler_grant_on_rerun():
    assert f"grant select on table public.{TABLE} to intel_g_scheduler;" in (OPS / "identity_roles.sql").read_text()


def test_migration_creates_the_hosted_columns():
    sql = (OPS / f"add_{TABLE}.sql").read_text()
    body = re.search(rf"create table if not exists public\.{TABLE} \((.*?)\n\);", sql, re.DOTALL).group(1)
    assert {line.split()[0] for line in body.splitlines() if line.strip()} == HOSTED_COLUMNS
    assert "check (state in ('sure', 'unsure'))" in body
    assert "insert into" not in sql.lower() and "supabase.co" not in sql


def test_latest_row_is_read_through_the_process_client(monkeypatch):
    calls = []
    row = {"state": "sure", "degraded_domains": [], "computed_at": "2026-12-08T00:00:00Z"}
    monkeypatch.setattr(inn, "supabase_get", lambda path, *a, **k: calls.append(path) or [row])
    assert inn._latest_verification_state() == row
    assert calls == ["verification_state?order=computed_at.desc&limit=1&select=*"]


def test_no_row_is_unknown_and_logged_once(monkeypatch, caplog):
    monkeypatch.setattr(inn, "_NO_ROW_WARNED", False)
    monkeypatch.setattr(inn, "supabase_get", lambda *a, **k: [])
    with caplog.at_level(logging.WARNING, logger="infra-narrative"):
        assert inn._latest_verification_state() is None
        assert inn._latest_verification_state() is None
    assert len([r for r in caplog.records if "verification state unknown" in r.getMessage()]) == 1


def test_failed_read_is_still_logged_every_run(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("Supabase GET error 503")
    monkeypatch.setattr(inn, "supabase_get", boom)
    with caplog.at_level(logging.WARNING, logger="infra-narrative"):
        assert inn._latest_verification_state() is None
        assert inn._latest_verification_state() is None
    assert len([r for r in caplog.records if "failed to read verification_state" in r.getMessage()]) == 2


def test_generate_returns_none_so_section_is_omitted(monkeypatch):
    monkeypatch.setattr(inn, "_latest_verification_state", lambda: None)
    assert inn.generate_infra_narrative() is None
