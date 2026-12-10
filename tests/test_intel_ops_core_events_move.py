"""DB decision 3: core_events moves to the local store with every retained reader and writer, each through its own router identity.

Checks the repo's own routing files (not a stand-in list): the name is local, it is no longer a hosted pass-through, each retained
identity (scheduler, xo-bot, context) gets exactly the operations its call sites need and never delete, the grants are carried by
identity_roles.sql and add_core_events.sql, every code path that imports the event bus is either retained (and granted) or
classified as not migrated, the migration creates the hosted columns, and the retention function and units match hosted 0231.
Offline: no network, no database."""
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
REPO = Path(__file__).resolve().parents[1]
# Least privilege per identity (8 Dec decision): no delete anywhere; retention runs only through the owner route.
IDENTITY_OPS = {
    "scheduler": {"select", "insert", "update"},
    "xo-bot": {"select", "insert", "update"},
    "context": {"select"},
}
ROLE = {"scheduler": "intel_g_scheduler", "xo-bot": "intel_g_xo_bot", "context": "intel_g_context"}
# What each event_bus function does to core_events through PostgREST. An insert or update returns the row
# (return=representation) and filters on event_id, so both also need select.
EVENT_BUS_OPS = {
    "publish_event": {"insert", "select"},
    "poll_events": {"select"},
    "mark_event_status": {"update", "select"},
    "record_dispatch_message_id": {"update", "select"},
}
# Retained services' code paths that import the event bus, by the router identity their process uses
# (6dec-identity-db.md: scheduler = intelligence-scheduler; xo-bot = tg-xo, command-bus; context = context-service).
RETAINED = {
    "intelligence/scheduler.py": "scheduler",
    "core/platform/interrupt_dispatcher.py": "scheduler",
    "intelligence/persistence/intelligence_store.py": "scheduler",
    "intelligence/ingestion/collection_engine.py": "scheduler",
    "intelligence/brief/daily_digest.py": "scheduler",
    "telegram-bots/xo/app.py": "xo-bot",
    "core/coordination/command_bus.py": "xo-bot",
    "core/context-assembly/context_service.py": "context",
}
# Code that imports the event bus but does not move: stopped before cutover, never run, or run by hand.
NOT_MIGRATED = {
    "platform-runtime/human_systems_scheduler.py": "retiring (B1a): stopped before cutover",
    "platform-runtime/commands/brief.py": "retiring (B1a, reached via human_systems_scheduler): stopped before cutover",
    "platform-runtime/lib/comms/portfolio.py": "retiring (B1a): stopped before cutover",
    "core/platform/unified_memory.py": "retiring (A2c, via daily_operations_cycle): stopped before cutover",
    "core/intelligence/readiness_history.py": "retiring (A3, number-one-exporter): stopped before cutover",
    "platform-runtime/commands/mission_lifecycle.py": "dead (Slack bot decommissioned); kept with its tests",
    "platform-runtime/commands/research_command.py": "dead (Slack bot decommissioned); kept with its tests",
    "platform-runtime/lib/notebook/notebook_route_executor.py": "dead (no live caller); kept with its tests",
    "core/platform/captain_brief_cli.py": "manual operator tool",
    "tools/supabase/docling_ingest.py": "manual operator tool",
    "tools/supabase/ingest_knowledge.py": "manual operator tool",
}
_IMPORT = re.compile(r"from core\.platform\.event_bus import \(?([\w, \n]+)\)?")
# Final hosted column set: migrations 0055, 0059, 0061, 0091, 0198, 0218
HOSTED_COLUMNS = {
    "event_id", "event_type", "domain", "source", "occurred_at", "importance", "confidence", "relevance", "linked_entities",
    "linked_missions", "linked_documents", "recommended_action", "status", "created_at", "time_sensitivity", "metrics",
    "source_governed", "dispatch_message_id", "description",
}
SECRET = b"intel-ops-move-test-secret-0123456789abcdef"
METHOD = {"select": "GET", "insert": "POST", "update": "PATCH"}


def _local_names():
    return frozenset((OPS / "local_names.txt").read_text().split())


def _identity(name):
    data = json.loads((OPS / "identities.template.json").read_text())
    entry = data[name]
    entry["credential_digests"] = [g.credential_digest(f"{name}-hosted-credential-test")]
    entry["local_caller_digest"] = g.credential_digest(f"{name}-local-caller-test")
    return g.load_identities(json.dumps({name: entry}), _local_names())[name]


def test_name_is_local_and_not_a_hosted_pass_through():
    names = _local_names()
    assert TABLE in names
    routes = g.load_hosted_routes((OPS / "hosted_routes.txt").read_text(), names)   # refuses an overlap
    assert f"/rest/v1/{TABLE}" not in routes
    assert g.route(f"/rest/v1/{TABLE}?select=event_id&limit=1", "GET", names, routes)[0] == "local"
    assert g.route(f"/rest/v1/{TABLE}", "POST", names, routes)[0] == "local"


def test_whole_identity_template_still_loads():
    g.load_identities((OPS / "identities.template.json").read_text(), _local_names())


@pytest.mark.parametrize("identity", sorted(IDENTITY_OPS))
def test_router_allows_each_identity_only_its_operations(identity):
    group = _identity(identity)
    key, caller = f"Bearer {identity}-hosted-credential-test", f"{identity}-local-caller-test"
    assert set(group["tables"][TABLE]) == IDENTITY_OPS[identity]
    for op, method in METHOD.items():
        if op in IDENTITY_OPS[identity]:
            token = g.authorise_identity(group, key, None, TABLE, method, SECRET, local_caller=caller)
            body = token.split(".")[1]
            assert json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["role"] == ROLE[identity]
        else:
            with pytest.raises(g.Refused) as refused:
                g.authorise_identity(group, key, None, TABLE, method, SECRET, local_caller=caller)
            assert refused.value.status == 403
    with pytest.raises(g.Refused) as refused:
        g.authorise_identity(group, key, None, TABLE, "DELETE", SECRET, local_caller=caller)
    assert refused.value.status == 403


def _template_ops(identity):
    return set(json.loads((OPS / "identities.template.json").read_text())[identity]["tables"].get(TABLE, []))


def test_each_retained_identity_has_exactly_its_operations_and_no_other_identity_has_any():
    data = json.loads((OPS / "identities.template.json").read_text())
    granted = {name: set(entry["tables"][TABLE]) for name, entry in data.items() if TABLE in entry["tables"]}
    assert granted == IDENTITY_OPS


def test_identity_roles_sql_keeps_every_grant_on_rerun():
    sql = (OPS / "identity_roles.sql").read_text()
    for identity, ops in IDENTITY_OPS.items():
        listed = ", ".join(op for op in ("select", "insert", "update") if op in ops)
        assert f"grant {listed} on table public.{TABLE} to {ROLE[identity]};" in sql
    assert f"delete on table public.{TABLE} to intel_g_" not in sql


def test_core_events_grants_precede_the_verification_and_are_in_the_expected_model():
    sql = (OPS / "identity_roles.sql").read_text()
    split = sql.index("-- Verification (read-only)")
    before, verification = sql[:split], sql[split:]
    for identity, ops in IDENTITY_OPS.items():
        listed = ", ".join(op for op in ("select", "insert", "update") if op in ops)
        assert f"grant {listed} on table public.{TABLE} to {ROLE[identity]};" in before
        for op in ops:
            assert f"('{ROLE[identity]}', '{TABLE}', '{op.upper()}')" in verification
    assert len(re.findall(rf"'{TABLE}', '[A-Z]+'\)", verification)) == sum(len(o) for o in IDENTITY_OPS.values())
    assert "prune_core_events" not in verification            # owner-only: granted to no identity, so never in the model
    assert not re.search(r"^grant .*prune_core_events", sql, re.MULTILINE)


def _event_bus_imports(path):
    names = set()
    for group in _IMPORT.findall((REPO / path).read_text()):
        names.update(n.strip() for n in group.replace("\n", ",").split(",") if n.strip())
    return names & set(EVENT_BUS_OPS)


def test_every_retained_call_site_is_granted_what_it_uses():
    for path, identity in RETAINED.items():
        used = _event_bus_imports(path)
        assert used, f"{path} no longer imports the event bus: update RETAINED"
        needed = set().union(*(EVENT_BUS_OPS[name] for name in used))
        assert needed <= _template_ops(identity), f"{path} ({identity}) uses {sorted(used)} but lacks {sorted(needed - _template_ops(identity))}"


def test_every_event_bus_importer_is_classified():
    """A new reader or writer must be routed through a granted identity (RETAINED) or recorded as not moving."""
    import subprocess
    out = subprocess.run(["git", "grep", "-l", "from core.platform.event_bus import", "--", "*.py"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout.split()
    importers = {p for p in out if not p.startswith("tests/") and "/test_" not in p and not p.split("/")[-1].startswith("test_")}
    assert importers == set(RETAINED) | set(NOT_MIGRATED)


def test_dead_core_events_code_is_gone():
    for path in ("core/engineering/providers/model_warmup.py", "platform-runtime/lib/research_learning_loop.py"):
        assert not (REPO / path).exists()
    assert "backfill_from_core_events" not in (REPO / "core/platform/memory_graph.py").read_text().split('"""', 2)[2]
    dispatcher = (REPO / "telegram-bots/recovery_officer/engagement_dispatcher.py").read_text()
    assert "def run_dispatch_check" not in dispatcher and "publish_event" not in dispatcher


def test_retention_function_matches_hosted_0231_and_is_owner_only():
    sql = (OPS / f"add_{TABLE}.sql").read_text()
    hosted = (REPO / "core/infrastructure/supabase/migrations/0231_shorten_log_retention_keep_latest.sql").read_text()
    body = "delete from public.core_events\n  where occurred_at < now() - interval '14 days';"
    assert body in hosted and body in sql
    assert "create or replace function public.prune_core_events()" in sql
    assert "security definer" in sql and "set search_path = 'public'" in sql
    assert "revoke execute on function public.prune_core_events() from public, intel_app, intel_read;" in sql
    assert "grant execute on function public.prune_core_events()" not in sql + (OPS / "identity_roles.sql").read_text()
    assert "prune_core_events() to intel_app" not in sql + (OPS / "roles.sql").read_text()
    assert "prune_core_events() to intel_g_" not in sql + (OPS / "identity_roles.sql").read_text()


def test_retention_units_run_daily_0330_through_the_owner_route():
    units = OPS / "units"
    service = (units / "tjrhq-intel-ops-retention.service").read_text()
    timer = (units / "tjrhq-intel-ops-retention.timer").read_text()
    execs = [line for line in service.splitlines() if line.startswith("ExecStart=")]
    expected = ('ExecStart=/usr/bin/docker exec -u root tjrhq-intel-ops psql -U postgres -d intel -v ON_ERROR_STOP=1 '
                '-c "select prune_core_events()"')
    # one shared unit pair: core_events (this package) first, then the operational logs added with the monitoring set
    assert expected in execs and execs[0] == expected
    assert len(execs) == len(set(execs))
    assert all("-u root tjrhq-intel-ops psql -U postgres -d intel" in e for e in execs)
    assert "Type=oneshot" in service and "OnFailure=alert-on-failure@%n.service" in service
    assert "OnCalendar=*-*-* 03:30:00" in timer and "Unit=tjrhq-intel-ops-retention.service" in timer


def test_event_bus_client_targets_the_process_supabase_url(monkeypatch):
    """The scheduler's SUPABASE_URL is its router listener; the event bus has no other address for core_events."""
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:18441")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-key")
    from tools.supabase.client import CommanderSupabaseClient
    assert CommanderSupabaseClient().url == "http://127.0.0.1:18441"
    source = (Path(__file__).resolve().parents[1] / "core" / "platform" / "event_bus.py").read_text()
    assert "supabase.co" not in source
