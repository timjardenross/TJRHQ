"""DB decision 3, monitoring set: domain_registry, domain_heartbeats and verification_state (and the views domain_heartbeats_latest,
domain_heartbeat_latest) move to the local store together with every retained reader and writer.

Supersedes the separate checks of PRs 930 (domain_heartbeats) and 931 (verification_state). Checks the repo's own routing files,
identity template, identity_roles.sql, schema files (registry rows replayed from the migrations), routing drop-ins, the
retention units, the routing helper, the cutover grace and the dead-man's fail-safe. Offline: no network, no database server
(the registry replay uses an in-memory SQLite table)."""
import base64
import json
import logging
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "deploy" / "intel-storage" / "operational"
UNITS = OPS / "units"
MIGRATIONS = ROOT / "core" / "infrastructure" / "supabase" / "migrations"
sys.path.insert(0, str(OPS))
sys.path.insert(0, str(ROOT / "core" / "platform"))
import domain_registry_replay as replay
import heartbeat as hb
import local_guard as g
import monitoring_cutover as mc

from core.platform import deadmans_switch as dm
from core.platform import infra_narrative as inn
from core.platform import verification_engine as ve

NAMES = ("domain_registry", "domain_heartbeats", "domain_heartbeats_latest", "domain_heartbeat_latest", "verification_state")
S, I = "select", "insert"
# Least privilege per call site (see the identity_roles.sql amendment). No identity may update or delete any of these.
EXPECTED = {
    "scheduler": {"domain_heartbeats": {S, I}, "domain_heartbeats_latest": {S}, "domain_heartbeat_latest": {S},
                  "domain_registry": {S}, "verification_state": {S}},
    "xo-bot": {"domain_heartbeats": {S, I}},
    "context": {"domain_heartbeats": {I}},
    "monitoring": {"domain_heartbeats": {S, I}, "domain_heartbeat_latest": {S}, "domain_registry": {S},
                   "verification_state": {S, I}},
    "mission": {"domain_heartbeats": {I}},
    "human-systems": {"domain_heartbeats": {I}},
}
ROLE = {"scheduler": "intel_g_scheduler", "xo-bot": "intel_g_xo_bot", "context": "intel_g_context",
        "monitoring": "intel_g_monitoring", "mission": "intel_g_mission", "human-systems": "intel_g_human_systems"}
CAPACITYBOT_TABLES = {"capacity_checkins", "capacity_interventions", "capacity_intervention_events", "capacity_preferences",
                      "capacity_experiments", "capacity_rescue_protocols", "capacity_protocol_steps"}
KEY, CALLER = "hosted-credential-test", "local-caller-test"
SECRET = b"intel-ops-move-test-secret-0123456789abcdef"


def _local_names():
    return frozenset((OPS / "local_names.txt").read_text().split())


def _routes():
    return g.load_hosted_routes((OPS / "hosted_routes.txt").read_text(), _local_names())   # refuses any overlap


def _template():
    return json.loads((OPS / "identities.template.json").read_text())


def _group(name):
    entry = _template()[name]
    entry["credential_digests"] = [g.credential_digest(KEY)]
    entry["local_caller_digest"] = g.credential_digest(CALLER)
    return g.load_identities(json.dumps({name: entry}), _local_names())[name]


def _role(token):
    body = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["role"]


# ── routing ─────────────────────────────────────────────────────────────────

def test_monitoring_names_are_local_and_not_hosted_pass_throughs():
    names, routes = _local_names(), _routes()
    for name in NAMES:
        assert name in names
        assert f"/rest/v1/{name}" not in routes
        assert g.route(f"/rest/v1/{name}?select=*&limit=1", "GET", names, routes)[0] == "local"


def test_hosted_tables_of_newly_routed_processes_stay_reachable_as_hosted():
    names, routes = _local_names(), _routes()
    for name in sorted(CAPACITYBOT_TABLES | {"missions", "build_request_inbox"}):
        assert g.route(f"/rest/v1/{name}?select=*", "GET", names, routes)[0] == "hosted", name


def test_capacitybot_uses_exactly_the_seven_hosted_capacity_tables():
    found = set()
    for path in (ROOT / "telegram-bots" / "capacitybot").glob("*.py"):
        if path.name.startswith(("test_", "conftest")) or path.name == "evidence_engine.py":   # evidence_engine: manual CLI
            continue
        text = path.read_text()
        found |= set(re.findall(r"""table\(\s*["']([a-z_]+)["']""", text))
        found |= set(re.findall(r"""^[A-Z_]*TABLE\s*=\s*["']([a-z_]+)["']""", text, re.MULTILINE))
    assert found == CAPACITYBOT_TABLES


# ── identities and grants ───────────────────────────────────────────────────

def test_whole_identity_template_still_loads():
    groups = g.load_identities((OPS / "identities.template.json").read_text(), _local_names())
    assert groups["monitoring"]["port"] == 18448 and groups["monitoring"]["role"] == "intel_g_monitoring"


def test_grants_on_the_monitoring_set_are_exactly_least_privilege():
    actual = {}
    for group, entry in _template().items():
        held = {t: set(ops) for t, ops in entry["tables"].items() if t in NAMES}
        if held:
            actual[group] = held
    assert actual == EXPECTED


def test_human_systems_keeps_nothing_of_its_retired_scheduler():
    assert _template()["human-systems"]["tables"] == {"domain_heartbeats": ["insert"]}


@pytest.mark.parametrize("group", sorted(EXPECTED))
def test_router_authorises_only_the_granted_operations(group):
    scope = _group(group)
    for name in NAMES:
        allowed = EXPECTED[group].get(name, set())
        for method, op in (("GET", S), ("POST", I), ("PATCH", "update"), ("DELETE", "delete")):
            if op in allowed:
                assert _role(g.authorise_identity(scope, f"Bearer {KEY}", None, name, method, SECRET, local_caller=CALLER)) == ROLE[group]
            else:
                with pytest.raises(g.Refused) as refused:
                    g.authorise_identity(scope, f"Bearer {KEY}", None, name, method, SECRET, local_caller=CALLER)
                assert refused.value.status == 403


def _sql_grants(sql):
    out = set()
    for privs, tables, roles in re.findall(r"^grant ([a-z, ]+) on table ([a-z_., ]+) to ([a-z_, ]+);", sql, re.MULTILINE):
        for t in tables.split(","):
            for r in roles.split(","):
                for p in privs.split(","):
                    out.add((r.strip(), t.strip().removeprefix("public."), p.strip()))
    return out


def test_identity_roles_sql_carries_exactly_the_template_grants_for_the_set():
    sql = (OPS / "identity_roles.sql").read_text()
    granted = {x for x in _sql_grants(sql) if x[1] in NAMES and x[0].startswith("intel_g_")}
    expected = {(ROLE[grp], t, op) for grp, tables in EXPECTED.items() for t, ops in tables.items() for op in ops}
    assert granted == expected
    assert "'intel_g_monitoring'] loop" in sql                    # the role is created and its attributes re-applied
    assert ("intel_g_human_systems", "intelligence_events", "select") not in _sql_grants(sql)
    assert "('intel_g_human_systems', 'intelligence_events'" not in sql


def _verification_split(sql):
    """(everything before the verification block, the verification block)."""
    i = sql.index("-- Verification (read-only)")
    return sql[:i], sql[i:]


def test_identity_roles_verification_runs_after_every_grant():
    before, verification = _verification_split((OPS / "identity_roles.sql").read_text())
    assert not re.search(r"^(grant|revoke) ", verification, re.MULTILINE)       # nothing is granted after the comparison
    for marker in ("-- Amendment 6 Dec", "-- Amendment 8 Dec (DB decision 3), monitoring set",
                   "-- Amendment 8 Dec (DB decision 3), core_events"):
        assert marker in before
    assert verification.rstrip().endswith("commit;")
    assert (OPS / "identity_roles.sql").read_text().count("-- Verification (read-only)") == 1


def test_identity_roles_expected_model_is_the_complete_grant_set():
    sql = (OPS / "identity_roles.sql").read_text()
    before, verification = _verification_split(sql)
    exp_tables = {(r, t, p.lower()) for r, t, p in re.findall(r"^  \('(intel_g_\w+)', '(\w+)', '([A-Z]+)'\)", verification, re.MULTILINE)}
    assert exp_tables == {x for x in _sql_grants(before) if x[0].startswith("intel_g_")}
    fn_grants = set()
    for sig, roles in re.findall(r"^grant execute on function ([^;]+?) to ([a-z_, ]+);", before, re.MULTILINE):
        for r in roles.split(","):
            fn_grants.add((r.strip(), sig.strip()))
    exp_fns = set(re.findall(r"^  \('(intel_g_\w+)', '(public\.\w+\([^']*\))'\)", verification, re.MULTILINE))
    assert exp_fns == fn_grants and exp_fns            # the amendment's EXECUTE rights are in the model, non-empty
    assert ("intel_g_scheduler", "public.external_fetch_try_increment(text, date, date, integer)") in exp_fns
    assert ("intel_g_model_router", "public.get_db_size_bytes()") in exp_fns


def test_identity_roles_verification_compares_tables_views_and_functions_both_ways():
    verification = _verification_split((OPS / "identity_roles.sql").read_text())[1]
    for needle in ("'missing'", "'extra'", "'table'", "'function'", "aclexplode(c.relacl)", "aclexplode(p.proacl)",
                   "oidvectortypes(p.proargtypes)"):
        assert needle in verification
    assert verification.count("select 'missing'") == 2 and verification.count("select 'extra'") == 2


def test_schema_files_grant_no_identity_role():
    for name in ("domain_registry", "domain_heartbeats", "verification_state"):
        assert "intel_g_" not in re.sub(r"--[^\n]*", "", (OPS / f"add_{name}.sql").read_text())


# ── schema and registry provenance ──────────────────────────────────────────

def _columns(sql, table):
    body = re.search(rf"create table if not exists public\.{table} \((.*?)\n\);", sql, re.DOTALL).group(1)
    return {line.split()[0] for line in body.splitlines() if line.strip()}, body


def test_registry_rows_are_the_migration_replay():
    assert replay.current_block() == replay.insert_block(replay.replay())


def test_registry_provenance_lists_every_migration_that_changes_it():
    touching = [p.name.split("_")[0] for p in sorted(MIGRATIONS.glob("*.sql")) if replay.registry_dml(p)]
    assert tuple(touching) == replay.PROVENANCE


def test_registry_replay_final_state_spot_checks():
    rows = {r[0]: dict(zip(replay.COLUMNS, r)) for r in replay.replay()}
    assert len(rows) == 74 and sum(1 for r in rows.values() if r["active"]) == 60
    assert rows["governance_records"]["active"] == 0                          # 0112
    assert rows["decision_review"]["active"] == 1                             # retired 0114, reactivated 0172
    assert rows["captured_items"]["grace_period_minutes"] == 10080            # 0170
    assert rows["pending_research_sweep"]["grace_period_minutes"] == 35       # 0227 widened 5+15 to 40
    assert rows["verification_engine"]["grace_period_minutes"] == 15          # 0227 excludes it
    assert rows["emergency_alert_vic"]["critical"] == 1                       # 0253
    assert rows["recovery_pulses"]["notes"].endswith("Re-activate only if recovery_pulses regains a real writer.")


def test_registry_seed_registers_content_scoring():
    """_content_scoring_job heartbeats under 'content_scoring'; unregistered, the foreign key would refuse every heartbeat."""
    rows = {r[0]: dict(zip(replay.COLUMNS, r)) for r in replay.replay()}
    assert rows["content_scoring"]["category"] == "job" and rows["content_scoring"]["active"] == 1
    assert (rows["content_scoring"]["expected_cadence_minutes"], rows["content_scoring"]["grace_period_minutes"]) == (1440, 240)
    assert "('content_scoring', 'Content Intelligence Scoring', 'job', 1440, 240," in (OPS / "add_domain_registry.sql").read_text()


def test_registry_table_has_the_hosted_final_columns():
    cols, body = _columns((OPS / "add_domain_registry.sql").read_text(), "domain_registry")
    assert cols == {"domain_key", "display_name", "category", "expected_cadence_minutes", "grace_period_minutes", "notes",
                    "created_at", "active", "critical"}
    assert "check (category in ('data', 'job', 'infra'))" in body


def test_heartbeats_keep_the_hosted_registry_reference_and_both_views():
    sql = (OPS / "add_domain_heartbeats.sql").read_text()
    cols, body = _columns(sql, "domain_heartbeats")
    assert cols == {"heartbeat_id", "domain_key", "checked_at", "status", "detail", "error_message", "latency_ms"}
    assert "references public.domain_registry (domain_key) on delete cascade" in body
    assert "check (status in ('ok', 'failed', 'skipped'))" in body
    assert "create or replace view public.domain_heartbeats_latest with (security_invoker = true)" in sql
    view = sql[sql.index("create or replace view public.domain_heartbeat_latest"):]
    view = view[:view.index(";")]
    assert "security_invoker = true" in view and "hb2.status in ('ok', 'skipped')" in view and view.rstrip().endswith("where r.active")
    for col in ("last_success_at", "never_succeeded", "is_stale", "expected_cadence_minutes", "grace_period_minutes"):
        assert col in view


def test_verification_state_has_the_hosted_columns():
    cols, body = _columns((OPS / "add_verification_state.sql").read_text(), "verification_state")
    assert cols == {"state_id", "computed_at", "state", "degraded_domains", "reason"}
    assert "check (state in ('sure', 'unsure'))" in body


def test_prune_functions_match_0231_and_are_owner_only():
    hb_sql, vs_sql = (OPS / "add_domain_heartbeats.sql").read_text(), (OPS / "add_verification_state.sql").read_text()
    norm = lambda s: re.sub(r"\s+", " ", s)
    m0231 = norm(next(MIGRATIONS.glob("0231_*.sql")).read_text())
    for sql, fn in ((hb_sql, "prune_domain_heartbeats"), (vs_sql, "prune_verification_state")):
        local = norm(sql[sql.index(f"create or replace function public.{fn}()"):])
        local_body = local[local.index("$$") + 2:local.index("$$", local.index("$$") + 2)]
        hosted = m0231[m0231.rindex(f"create or replace function public.{fn}()"):]   # last: the rollback comment quotes the old body first
        hosted_body = hosted[hosted.index("$$") + 2:hosted.index("$$", hosted.index("$$") + 2)]
        assert local_body == hosted_body
        assert f"revoke execute on function public.{fn}() from public;" in sql
        assert "security definer" not in local[:local.index("$$")]


def test_schema_files_copy_nothing_from_hosted():
    for name in ("domain_registry", "domain_heartbeats", "verification_state"):
        sql = (OPS / f"add_{name}.sql").read_text()
        assert "supabase.co" not in sql
        assert "insert into public.domain_heartbeats" not in sql and "insert into public.verification_state" not in sql


def test_every_literal_heartbeat_domain_of_retained_writers_is_registered():
    """The local foreign key refuses an unregistered domain (as hosted does). mood_chart (tg-xo) is the one literal domain no
    migration registers: an open question in the PR, pinned here so a new one is noticed."""
    registered = {r[0] for r in replay.replay()}
    found = set()
    for top in ("intelligence", "core", "telegram-bots", "platform-runtime", "scripts"):
        for path in (ROOT / top).rglob("*.py"):
            if "test" in path.name or "/tests/" in str(path):
                continue
            found |= set(re.findall(r"""(?<![\w])record_heartbeat(?:_ok|_failed)?\(\s*["']([a-z0-9_-]+)["']""", path.read_text(errors="replace")))
    assert found - registered == {"mood_chart"}


# ── routing drop-ins, helper and retention units ───────────────────────────

def _dropin(unit):
    return (UNITS / f"{unit}.service.d" / "zz-intel-routing.conf").read_text()


@pytest.mark.parametrize("unit,group", [("verification-engine", "monitoring"), ("deadmans-switch", "monitoring"),
                                        ("delivery-reconciler", "mission"), ("tg-capacitybot", "human-systems")])
def test_each_newly_routed_unit_has_its_routing_dropin(unit, group):
    text = _dropin(unit)
    assert f"Environment=INTEL_ROUTING_ENV=/etc/tjrhq/intel-routing-{group}.env" in text
    assert group in _template()


def test_cutover_instant_is_a_placeholder_until_installed():
    for unit in ("verification-engine", "deadmans-switch"):
        assert "Environment=MONITORING_CUTOVER_AT=@CUTOVER_AT_UTC@" in _dropin(unit)
    assert mc.cutover_at({mc.ENV: "@CUTOVER_AT_UTC@"}) is None             # left in place: no grace, never a hidden alarm


def test_delivery_reconciler_dropin_runs_the_units_own_commands_through_the_helper():
    base = [l.split("=", 1)[1] for l in (ROOT / "deploy" / "delivery-reconciler.service").read_text().splitlines()
            if l.startswith("ExecStart=")]
    lines = [l.split("=", 1)[1] for l in _dropin("delivery-reconciler").splitlines() if l.startswith("ExecStart=")]
    helper = "/opt/starship-endeavour/platform-runtime/run-with-intel-routing.sh "
    assert lines[0] == "" and len(base) == 2
    assert lines[1:] == [b.replace("/bin/sh -c '", "/bin/sh -c '" + helper, 1) for b in base]


def _helper(env, tmp_path):
    script = ROOT / "platform-runtime" / "run-with-intel-routing.sh"
    return subprocess.run(["bash", str(script), "/bin/sh", "-c", 'printf "%s|%s" "$SUPABASE_URL" "$PYTHONPATH"'],
                          capture_output=True, text=True, env={"PATH": os.environ["PATH"], **env}, cwd=tmp_path, check=False)


def test_routing_helper_applies_the_file_with_shell_expansion(tmp_path):
    routing = tmp_path / "intel-routing-mission.env"
    routing.write_text("SUPABASE_URL=http://127.0.0.1:18446\nTJRHQ_LOCAL_PORT=18446\nTJRHQ_LOCAL_CALLER=x\n"
                       "PYTHONPATH=/opt/tjrhq-local-rest/callershim${PYTHONPATH:+:$PYTHONPATH}\n")
    done = _helper({"INTEL_ROUTING_ENV": str(routing), "SUPABASE_URL": "https://hosted.invalid", "PYTHONPATH": "/x"}, tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "http://127.0.0.1:18446|/opt/tjrhq-local-rest/callershim:/x"


@pytest.mark.parametrize("env", [{}, {"INTEL_ROUTING_ENV": "/nonexistent/intel-routing-mission.env"}])
def test_routing_helper_refuses_to_start_unrouted(env, tmp_path):
    done = _helper(env, tmp_path)
    assert done.returncode == 1 and done.stdout == "" and "refusing to start unrouted" in done.stderr


def test_retention_unit_prunes_both_tables_as_owner_and_timer_targets_it():
    service = (UNITS / "tjrhq-intel-ops-retention.service").read_text()
    calls = re.findall(r'^ExecStart=/usr/bin/docker exec -u root tjrhq-intel-ops psql -U postgres -d intel .*"select public\.(\w+)\(\);"$',
                       service, re.MULTILINE)
    assert calls == ["prune_domain_heartbeats", "prune_verification_state"]
    assert "Type=oneshot" in service and "OnFailure=alert-on-failure@%n.service" in service
    assert "Unit=tjrhq-intel-ops-retention.service" in (UNITS / "tjrhq-intel-ops-retention.timer").read_text()


# ── heartbeat throttle (from PR 930) ────────────────────────────────────────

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
    monkeypatch.setattr(hb, "_URL", "http://127.0.0.1:18441")
    assert hb.record_heartbeat("core_events")
    monkeypatch.setattr(hb, "_URL", "https://example.supabase.co")
    clock["now"] += 60
    assert hb.record_heartbeat("core_events")
    assert len(posts) == 2
    monkeypatch.setattr(hb, "_URL", "http://127.0.0.1:18441")
    clock["now"] += 60
    assert hb.record_heartbeat("core_events")
    assert len(posts) == 2


def test_hosted_throttle_keys_are_unchanged(throttle):
    _clock, _posts, monkeypatch = throttle
    monkeypatch.setattr(hb, "_URL", "https://example.supabase.co")
    hb.record_heartbeat("pending_research_sweep")
    assert set(json.loads(hb._THROTTLE_STATE_PATH.read_text())) == {"pending_research_sweep"}
    monkeypatch.setattr(hb, "_URL", "http://127.0.0.1:18441")
    hb.record_heartbeat("pending_research_sweep")
    assert set(json.loads(hb._THROTTLE_STATE_PATH.read_text())) == {"pending_research_sweep", "local:pending_research_sweep"}


# ── infra_narrative (from PR 931) ───────────────────────────────────────────

def test_latest_verification_state_is_read_through_the_process_client(monkeypatch):
    calls, row = [], {"state": "sure", "degraded_domains": [], "computed_at": "2026-12-08T00:00:00Z"}
    monkeypatch.setattr(inn, "supabase_get", lambda path, *a, **k: calls.append(path) or [row])
    assert inn._latest_verification_state() == row
    assert calls == ["verification_state?order=computed_at.desc&limit=1&select=*"]


def test_no_verification_row_is_unknown_and_logged_once(monkeypatch, caplog):
    monkeypatch.setattr(inn, "_NO_ROW_WARNED", False)
    monkeypatch.setattr(inn, "supabase_get", lambda *a, **k: [])
    with caplog.at_level(logging.WARNING, logger="infra-narrative"):
        assert inn._latest_verification_state() is None
        assert inn._latest_verification_state() is None
    assert len([r for r in caplog.records if "verification state unknown" in r.getMessage()]) == 1


def test_failed_verification_read_is_logged_every_run(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("Supabase GET error 503")
    monkeypatch.setattr(inn, "supabase_get", boom)
    with caplog.at_level(logging.WARNING, logger="infra-narrative"):
        assert inn._latest_verification_state() is None
        assert inn._latest_verification_state() is None
    assert len([r for r in caplog.records if "failed to read verification_state" in r.getMessage()]) == 2


# ── cutover grace ───────────────────────────────────────────────────────────

CUT = datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc)


def _row(key="core_events", cadence=30, grace=30, never=True, stale=True):
    return {"domain_key": key, "display_name": key, "category": "job", "is_stale": stale, "never_succeeded": never,
            "last_status": None, "last_error_message": None, "expected_cadence_minutes": cadence, "grace_period_minutes": grace}


@pytest.mark.parametrize("raw", ["", "@CUTOVER_AT_UTC@", "2026-12-09T09:00:00", "yesterday"])
def test_no_grace_without_a_valid_zoned_instant(raw):
    assert mc.cutover_at({mc.ENV: raw}) is None


def test_cutover_instant_accepts_z_and_offsets():
    assert mc.cutover_at({mc.ENV: "2026-12-09T09:00:00Z"}) == CUT
    assert mc.cutover_at({mc.ENV: "2026-12-09T20:00:00+11:00"}) == CUT


def test_pending_only_inside_the_domains_own_window_and_only_without_local_proof_of_life():
    assert mc.is_pending(_row(), CUT, CUT + timedelta(minutes=59))
    assert not mc.is_pending(_row(), CUT, CUT + timedelta(minutes=60))                 # its cadence+grace has elapsed
    assert not mc.is_pending(_row(never=False), CUT, CUT + timedelta(minutes=1))      # reported locally: normal rules
    assert not mc.is_pending(_row(), None, CUT)                                        # no cutover configured
    assert not mc.is_pending(_row(), CUT, CUT - timedelta(minutes=1))                  # before the cutover
    assert not mc.is_pending({"never_succeeded": True}, CUT, CUT)                       # window unknown: no grace


@pytest.fixture
def engine(monkeypatch):
    inserted, beats = [], []
    monkeypatch.setattr(ve, "_check_command_centre_backend", lambda: True, raising=False)   # removed by PR 927
    monkeypatch.setattr(ve, "_delivery_alert_consumer_ok", lambda: True)
    monkeypatch.setattr(ve, "record_heartbeat", lambda key, **k: beats.append((key, k)) or True)
    monkeypatch.setattr(ve, "supabase_insert", lambda table, payload: inserted.append((table, payload)) or True)

    def run(rows, minutes_since_cutover=None):
        monkeypatch.setattr(ve, "supabase_get", lambda path: rows if "expected_cadence_minutes,grace_period_minutes" in path else [])
        if minutes_since_cutover is None:
            monkeypatch.delenv(mc.ENV, raising=False)
        else:
            cutover = datetime.now(timezone.utc) - timedelta(minutes=minutes_since_cutover)
            monkeypatch.setenv(mc.ENV, cutover.isoformat())
        return ve.run_verification_pass()
    return run, inserted, beats


def test_empty_local_history_is_pending_not_degraded_inside_the_window(engine):
    run, inserted, beats = engine
    rows = [_row("core_events", 30, 30), _row("ko_monthly_brief", 43200, 10080)]
    report = run(rows, minutes_since_cutover=10)
    assert report["state"] == "sure" and report["degraded_domains"] == [] and set(report["pending_domains"]) == {
        "core_events", "ko_monthly_brief"}
    assert inserted[-1] == ("verification_state", {"state": "sure", "degraded_domains": [], "reason": None})
    assert beats[-1][0] == "verification_engine" and "pending_since_cutover=2" in beats[-1][1]["detail"]


def test_a_domain_still_silent_after_its_own_window_is_degraded(engine):
    run, _inserted, _beats = engine
    report = run([_row("core_events", 30, 30), _row("ko_monthly_brief", 43200, 10080)], minutes_since_cutover=120)
    assert [d["domain_key"] for d in report["degraded_domains"]] == ["core_events"]
    assert report["pending_domains"] == ["ko_monthly_brief"] and report["state"] == "unsure"


def test_without_a_cutover_instant_behaviour_is_unchanged(engine):
    run, _inserted, _beats = engine
    report = run([_row("core_events")])
    assert report["state"] == "unsure" and report["pending_domains"] == []


def test_a_domain_that_reported_locally_and_went_stale_is_degraded_even_inside_the_window(engine):
    run, _inserted, _beats = engine
    report = run([_row("core_events", never=False, stale=True)], minutes_since_cutover=5)
    assert [d["domain_key"] for d in report["degraded_domains"]] == ["core_events"]


# ── dead-man's switch: fail safe ────────────────────────────────────────────

@pytest.fixture
def switch(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(dm, "_STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(dm, "_send_telegram", lambda text: sent.append(text) or (True, None))

    def reads(registry, states):
        def get(path, timeout=10):
            if isinstance(states, Exception):
                raise states
            return registry if path.startswith("domain_registry") else states
        monkeypatch.setattr(dm, "_supabase_get", get)
    return sent, reads, monkeypatch


REG = [{"expected_cadence_minutes": 5, "grace_period_minutes": 15}]


def test_a_failed_read_alerts_even_inside_the_cutover_window(switch):
    sent, reads, monkeypatch = switch
    monkeypatch.setenv("MONITORING_CUTOVER_AT", datetime.now(timezone.utc).isoformat())
    reads(REG, RuntimeError("router refused 502"))
    report = dm.check()
    assert report["blind"] is True and report["alerted"] is True and report["pending"] is False
    assert len(sent) == 1 and "could not read the monitoring store (RuntimeError)" in sent[0]


def test_a_failed_read_is_debounced_like_any_blind_verdict(switch):
    sent, reads, _monkeypatch = switch
    reads(REG, OSError("connection refused"))
    dm.check()
    dm.check()
    assert len(sent) == 1


def test_an_empty_state_inside_the_cutover_window_is_pending_not_an_alarm(switch):
    sent, reads, monkeypatch = switch
    monkeypatch.setenv("MONITORING_CUTOVER_AT", (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat())
    reads(REG, [])
    report = dm.check()
    assert report == {"blind": False, "reason": "no verification pass since the monitoring cutover yet", "alerted": False,
                      "pending": True}
    assert sent == []


@pytest.mark.parametrize("cutover", [None, "@CUTOVER_AT_UTC@", "AGO"])
def test_an_empty_state_outside_the_window_alerts(switch, cutover):
    sent, reads, monkeypatch = switch
    if cutover == "AGO":
        cutover = (datetime.now(timezone.utc) - timedelta(minutes=21)).isoformat()   # verification_engine window is 20 min
    if cutover is None:
        monkeypatch.delenv("MONITORING_CUTOVER_AT", raising=False)
    else:
        monkeypatch.setenv("MONITORING_CUTOVER_AT", cutover)
    reads(REG, [])
    report = dm.check()
    assert report["blind"] is True and report["alerted"] is True and "never been written" in report["reason"]
    assert len(sent) == 1


def test_a_recent_pass_is_not_blind(switch):
    sent, reads, _monkeypatch = switch
    reads(REG, [{"computed_at": (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()}])
    assert dm.check()["blind"] is False and sent == []
