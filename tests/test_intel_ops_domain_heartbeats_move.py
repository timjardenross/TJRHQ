"""DB decision 3: domain_heartbeats (and its latest-row view) move to the local store for the scheduler's router identity.

Checks the repo's own routing files (not a stand-in list), the identity scope, the identity_roles.sql grants, the migration file
against the hosted columns, and that the shared heartbeat throttle keeps local and hosted writes apart. Offline: no network, no
database."""
import base64
import json
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "deploy" / "intel-storage" / "operational"
sys.path.insert(0, str(OPS))
sys.path.insert(0, str(ROOT / "core" / "platform"))
import heartbeat as hb
import local_guard as g

TABLE, VIEW = "domain_heartbeats", "domain_heartbeats_latest"
# Final hosted column set: migration 0071 (0222 adds an index only)
HOSTED_COLUMNS = {"heartbeat_id", "domain_key", "checked_at", "status", "detail", "error_message", "latency_ms"}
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


def _role(token):
    body = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["role"]


def test_names_are_local_and_not_hosted_pass_throughs():
    names = _local_names()
    routes = g.load_hosted_routes((OPS / "hosted_routes.txt").read_text(), names)   # refuses an overlap
    for name in (TABLE, VIEW):
        assert name in names
        assert f"/rest/v1/{name}" not in routes
        assert g.route(f"/rest/v1/{name}?select=status&limit=1", "GET", names, routes)[0] == "local"
    # the registry-joined view needs domain_registry, which does not move: it stays a hosted route
    assert "domain_heartbeat_latest" not in names
    assert "/rest/v1/domain_heartbeat_latest" in routes


def test_whole_identity_template_still_loads():
    g.load_identities((OPS / "identities.template.json").read_text(), _local_names())


def test_scheduler_may_record_and_read_but_never_update_or_delete():
    group = _scheduler()
    assert set(group["tables"][TABLE]) == {"select", "insert"}
    assert set(group["tables"][VIEW]) == {"select"}
    for method in ("GET", "POST"):
        token = g.authorise_identity(group, f"Bearer {SCHED_KEY}", None, TABLE, method, SECRET, local_caller=SCHED_CALLER)
        assert _role(token) == "intel_g_scheduler"
    assert _role(g.authorise_identity(group, None, SCHED_KEY, VIEW, "GET", SECRET, local_caller=SCHED_CALLER)) == "intel_g_scheduler"
    for name, method in ((TABLE, "PATCH"), (TABLE, "DELETE"), (VIEW, "POST")):
        with pytest.raises(g.Refused) as refused:
            g.authorise_identity(group, f"Bearer {SCHED_KEY}", None, name, method, SECRET, local_caller=SCHED_CALLER)
        assert refused.value.status == 403


def test_identity_roles_sql_keeps_the_scheduler_grants_on_rerun():
    sql = (OPS / "identity_roles.sql").read_text()
    assert f"grant select, insert on table public.{TABLE} to intel_g_scheduler;" in sql
    assert f"grant select on table public.{VIEW} to intel_g_scheduler;" in sql


def test_migration_creates_the_hosted_columns_without_the_registry_reference():
    sql = (OPS / f"add_{TABLE}.sql").read_text()
    body = re.search(rf"create table if not exists public\.{TABLE} \((.*?)\n\);", sql, re.DOTALL).group(1)
    columns = {line.split()[0] for line in body.splitlines() if line.strip()}
    assert columns == HOSTED_COLUMNS
    assert "check (status in ('ok', 'failed', 'skipped'))" in body
    assert "references" not in body.lower()
    assert f"create or replace view public.{VIEW} with (security_invoker = true)" in sql
    assert "insert into" not in sql.lower() and "supabase.co" not in sql


@pytest.fixture
def throttle(tmp_path, monkeypatch):
    monkeypatch.setattr(hb, "_KEY", "key")
    monkeypatch.setattr(hb, "_THROTTLE_STATE_PATH", tmp_path / "throttle.json")
    monkeypatch.setattr(hb, "_OK_MIN_INTERVAL_SECONDS", 1200)
    clock = {"now": 1_000_000.0}
    monkeypatch.setattr(hb.time, "time", lambda: clock["now"])
    posts = []

    def fake_urlopen(req, timeout=None):
        posts.append(req.full_url)
        return MagicMock(__enter__=lambda s: s, __exit__=lambda s, *a: False)

    monkeypatch.setattr(hb.urllib.request, "urlopen", fake_urlopen)
    return clock, posts, monkeypatch


def test_a_local_write_never_suppresses_a_hosted_write_and_back(throttle):
    clock, posts, monkeypatch = throttle
    monkeypatch.setattr(hb, "_URL", "http://127.0.0.1:18441")          # scheduler: its router listener, now local
    assert hb.record_heartbeat("core_events")
    monkeypatch.setattr(hb, "_URL", "https://example.supabase.co")     # a process that still writes hosted
    clock["now"] += 60
    assert hb.record_heartbeat("core_events")
    assert len(posts) == 2
    monkeypatch.setattr(hb, "_URL", "http://127.0.0.1:18441")
    clock["now"] += 60
    assert hb.record_heartbeat("core_events")                          # still throttled within its own store
    assert len(posts) == 2


def test_hosted_throttle_keys_are_unchanged(throttle):
    _clock, _posts, monkeypatch = throttle
    monkeypatch.setattr(hb, "_URL", "https://example.supabase.co")
    hb.record_heartbeat("pending_research_sweep")
    assert set(json.loads(hb._THROTTLE_STATE_PATH.read_text())) == {"pending_research_sweep"}
    monkeypatch.setattr(hb, "_URL", "http://127.0.0.1:18441")
    hb.record_heartbeat("pending_research_sweep")
    assert set(json.loads(hb._THROTTLE_STATE_PATH.read_text())) == {"pending_research_sweep", "local:pending_research_sweep"}
