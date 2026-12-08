"""DB decision 3: core_events moves to the local store for the scheduler's router identity (port 18441).

Checks the repo's own routing files (not a stand-in list): the name is local, it is no longer a hosted pass-through, the scheduler
identity may select/insert/update but not delete, the grant is carried by identity_roles.sql, and the migration file creates the
hosted columns. Offline: no network, no database."""
import base64
import json
import re
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1] / "deploy" / "intel-storage" / "operational"
sys.path.insert(0, str(OPS))
import local_guard as g

TABLE = "core_events"
SCHEDULER_OPS = {"select", "insert", "update"}
# Final hosted column set: migrations 0055, 0059, 0061, 0091, 0198, 0218
HOSTED_COLUMNS = {
    "event_id", "event_type", "domain", "source", "occurred_at", "importance", "confidence", "relevance", "linked_entities",
    "linked_missions", "linked_documents", "recommended_action", "status", "created_at", "time_sensitivity", "metrics",
    "source_governed", "dispatch_message_id", "description",
}
SCHED_KEY = "scheduler-hosted-credential-test"
SCHED_CALLER = "scheduler-local-caller-test"
SECRET = b"intel-ops-move-test-secret-0123456789abcdef"


def _local_names():
    return frozenset((OPS / "local_names.txt").read_text().split())


def _scheduler():
    data = json.loads((OPS / "identities.template.json").read_text())
    entry = data["scheduler"]
    entry["credential_digests"] = [g.credential_digest(SCHED_KEY)]
    entry["local_caller_digest"] = g.credential_digest(SCHED_CALLER)
    return g.load_identities(json.dumps({"scheduler": entry}), _local_names())["scheduler"]


def test_name_is_local_and_not_a_hosted_pass_through():
    names = _local_names()
    assert TABLE in names
    routes = g.load_hosted_routes((OPS / "hosted_routes.txt").read_text(), names)   # refuses an overlap
    assert f"/rest/v1/{TABLE}" not in routes
    assert g.route(f"/rest/v1/{TABLE}?select=event_id&limit=1", "GET", names, routes)[0] == "local"
    assert g.route(f"/rest/v1/{TABLE}", "POST", names, routes)[0] == "local"


def test_whole_identity_template_still_loads():
    g.load_identities((OPS / "identities.template.json").read_text(), _local_names())


def test_scheduler_scope_is_select_insert_update_only():
    group = _scheduler()
    assert set(group["tables"][TABLE]) == SCHEDULER_OPS
    for method in ("GET", "POST", "PATCH"):
        token = g.authorise_identity(group, f"Bearer {SCHED_KEY}", None, TABLE, method, SECRET, local_caller=SCHED_CALLER)
        body = token.split(".")[1]
        assert json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["role"] == "intel_g_scheduler"
    with pytest.raises(g.Refused) as refused:
        g.authorise_identity(group, f"Bearer {SCHED_KEY}", None, TABLE, "DELETE", SECRET, local_caller=SCHED_CALLER)
    assert refused.value.status == 403


def test_identity_roles_sql_keeps_the_scheduler_grant_on_rerun():
    sql = (OPS / "identity_roles.sql").read_text()
    assert f"grant select, insert, update on table public.{TABLE} to intel_g_scheduler;" in sql
    assert f"delete on table public.{TABLE} to intel_g_" not in sql


def test_migration_creates_the_hosted_columns_and_grants():
    sql = (OPS / f"add_{TABLE}.sql").read_text()
    body = re.search(rf"create table if not exists public\.{TABLE} \((.*?)\n\);", sql, re.DOTALL).group(1)
    columns = {line.split()[0] for line in body.splitlines() if line.strip() and not line.strip().startswith(("check", "--"))}
    assert columns == HOSTED_COLUMNS
    assert f"grant select, insert, update on table public.{TABLE} to intel_g_scheduler;" in sql
    assert "status in ('new', 'acknowledged', 'acted_on', 'dismissed', 'superseded')" in sql
    # file only: nothing copied from hosted, no hosted address
    assert "insert into" not in sql.lower() and "supabase.co" not in sql


def test_event_bus_client_targets_the_process_supabase_url(monkeypatch):
    """The scheduler's SUPABASE_URL is its router listener; the event bus has no other address for core_events."""
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:18441")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-key")
    from tools.supabase.client import CommanderSupabaseClient
    assert CommanderSupabaseClient().url == "http://127.0.0.1:18441"
    source = (Path(__file__).resolve().parents[1] / "core" / "platform" / "event_bus.py").read_text()
    assert "supabase.co" not in source
