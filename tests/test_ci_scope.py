"""CI tier selection (tools/ci/scope.py), the skip checker (tools/ci/skips.py) and the workflow that uses them.

The first half checks decisions for given changed-file lists. The second half holds the rules to the repository as it is: every
test file is run by some tier or listed as not run, every path the rules name exists, and the workflow's gate covers every job.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "ci"))

import scope
import skips

WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
UNREFERENCED_DOC = "unreferenced" + "_note" + ".md"


def names(result):
    return [e["name"] for e in result["matrix"]["include"]]


def decide(*paths, test_text=""):
    return scope.decide(list(paths), test_text=test_text)


# ── decisions ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_documentation_only_change_runs_no_tests():
    r = decide("docs/ops/CI.md", "Missions/Active/some-mission.md", "README.md")
    assert names(r) == [] and not r["regression"] and not r["database"] and not r["full"]


def test_a_document_a_test_reads_by_name_runs_the_root_suite():
    r = decide("docs/LIVE-WORKBENCHES.md", test_text='open("docs/LIVE-WORKBENCHES.md")')
    assert r["regression"]


def test_markdown_outside_the_documentation_trees_counts_as_code():
    # Prompts, knowledge packs and the regulatory corpus are markdown that code reads.
    assert decide("specialists/knowledge-packs/Code-Review-Checklist.md")["regression"]
    r = decide("knowledge/regulatory-corpus/cps230.md")
    assert r["regression"] and names(r) == ["telegram-bots-resiliencebot"]


def test_migration_drafts_under_docs_are_code_and_database():
    r = decide("docs/migration-drafts/0263a_intelligence_products_history_expand.DRAFT.sql")
    assert r["regression"] and r["database"]


def test_intelligence_change_runs_the_root_suite_and_what_imports_it():
    # intelligence/ has no component of its own: its tests are the root suite. The XO bot imports it.
    r = decide("intelligence/brief.py")
    assert names(r) == ["telegram-bots-xo"]
    assert r["regression"] and not r["database"]


def test_core_change_runs_core_and_its_dependants_but_not_the_isolated_infrastructure_suites():
    r = decide("core/health/capacity_score.py")
    assert names(r) == ["platform-runtime", "core", "telegram-bots-capacitybot", "telegram-bots-xo"]


def test_infrastructure_subsystem_change_runs_only_that_subsystem():
    # The old path filter listed "core/**" and "!core/infrastructure/mac-collector/**" as alternatives, so the core suite
    # ran for every change in the repository. A subsystem change must not select core, and core must not select it.
    r = decide("core/infrastructure/mac-collector/collector.py")
    assert names(r) == ["core-infrastructure-mac-collector"]
    assert "core-infrastructure-mac-collector" not in names(decide("core/health/capacity_score.py"))


def test_deploy_and_config_changes_run_the_root_suite():
    # tests/ reads deploy/*.service, config/*.json and .claude/ hooks. These once changed with the root suite skipped.
    for path in ("deploy/intelligence-scheduler.service", "config/osint_intelligence_missions.json", ".claude/hooks/supabase_ro_scope.py"):
        r = decide(path)
        assert r["regression"], path
        assert names(r) == [], path


def test_unknown_path_is_treated_as_code():
    assert decide("some-new-directory/thing.py")["regression"]


def test_database_tier_triggers():
    for path in (
        "core/infrastructure/supabase/migrations/0300_new.sql",
        "deploy/intel-storage/operational/roles.sql",
        "deploy/starship-backup.sh",
        ".claude/hooks/supabase_ro_scope.json",
        "tools/intelligence/ro_scope.py",
        "tests/test_supabase_ro_access.py",
        "anywhere/else/query.sql",
    ):
        assert decide(path)["database"], path
    assert not decide("intelligence/brief.py")["database"]


def test_shared_requirements_file_runs_everything_that_installs_it():
    r = decide("platform-runtime/requirements.txt")
    assert {"platform-runtime", "core"} <= set(names(r)) and r["regression"]


@pytest.mark.parametrize("path", [".github/workflows/ci.yml", ".github/actions/llmsec-venv/action.yml", "tools/ci/scope.py", "pytest.ini", "conftest.py"])
def test_a_change_to_ci_itself_selects_every_tier(path):
    r = decide(path)
    assert r["full"] and r["regression"] and r["database"] and names(r) == list(scope.COMPONENTS)


def test_no_file_list_selects_every_tier():
    r = scope.decide(None)
    assert r["full"] and r["regression"] and r["database"] and names(r) == list(scope.COMPONENTS)


def test_empty_file_list_still_runs_the_root_suite():
    assert scope.decide([], test_text="")["regression"]


def test_cli_writes_outputs_and_falls_back_to_everything_when_the_list_is_unreadable(tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    changed = tmp_path / "changed.txt"
    # The name is assembled at run time: a document's name written out in any test file marks it as read by tests.
    changed.write_text(f"docs/ops/{UNREFERENCED_DOC}\n", encoding="utf-8")
    assert scope.main(["--changed-files", str(changed)]) == 0
    written = dict(line.split("=", 1) for line in out.read_text().splitlines())
    assert written == {"matrix": '{"include":[]}', "components": "false", "regression": "false", "database": "false", "full": "false"}

    out.write_text("")
    assert scope.main(["--changed-files", str(tmp_path / "missing.txt")]) == 0
    written = dict(line.split("=", 1) for line in out.read_text().splitlines())
    assert written["full"] == "true" and written["regression"] == "true" and written["database"] == "true"


# ── the rules against the repository ─────────────────────────────────────────────────────────────────────────────────────

def _tracked(*patterns):
    out = subprocess.run(["git", "ls-files", "--", *patterns], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def _holds_tests(path):
    text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
    return bool(re.search(r"^\s*(async\s+)?def test_|^class Test", text, re.MULTILINE))


def _component_runs(path, only=None):
    for name, spec in scope.COMPONENTS.items():
        if only and name != only:
            continue
        args = spec["pytest"].split()
        target = args[0].rstrip("/") + "/"
        ignored = [a.split("=", 1)[1].rstrip("/") + "/" for a in args[1:] if a.startswith("--ignore=")]
        if path.startswith(target) and not any(path.startswith(i) for i in ignored):
            return True
    return False


def test_every_test_file_is_run_by_a_tier_or_listed_as_not_run():
    unplaced = []
    for path in _tracked("test_*.py", "*_test.py", "**/test_*.py", "**/*_test.py"):
        if path.startswith("tests/") or path in scope.DATABASE_TESTS or _component_runs(path):
            continue
        if any(path == p or path.startswith(p) for p in scope.NOT_RUN):
            continue
        if not _holds_tests(path):
            continue  # named like a test, holds none
        unplaced.append(path)
    assert not unplaced, f"no CI tier runs these; add a component in tools/ci/scope.py or list them in NOT_RUN with a reason: {unplaced}"


def test_every_path_the_rules_name_exists():
    missing = []
    for name, spec in scope.COMPONENTS.items():
        target = spec["pytest"].split()[0]
        if not (ROOT / target).is_dir():
            missing.append(f"{name}: pytest target {target}")
        if spec["req"] and not (ROOT / spec["req"]).is_file():
            missing.append(f"{name}: {spec['req']}")
        for after in spec.get("after", []):
            if after not in scope.COMPONENTS:
                missing.append(f"{name}: after {after}")
    missing += [t for t in scope.DATABASE_TESTS if not (ROOT / t).is_file()]
    assert not missing, missing


def test_every_component_has_tests_to_run():
    # A component whose directory holds no test functions is a job that installs dependencies and proves nothing
    # (the old `intelligence` matrix entry did exactly that on every intelligence change).
    tests = [p for p in _tracked("**/test_*.py", "**/*_test.py") if _holds_tests(p)]
    for name in scope.COMPONENTS:
        assert any(_component_runs(p, only=name) for p in tests), f"{name}: no test functions under its pytest target; remove it"


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_merge_gate_waits_for_every_other_job_and_always_runs():
    jobs = _workflow()["jobs"]
    gate = jobs["merge-gate"]
    assert sorted(gate["needs"]) == sorted(j for j in jobs if j != "merge-gate")
    assert gate["if"] == "always()"
    script = gate["steps"][0]["run"]
    for job in jobs:
        if job != "merge-gate":
            assert re.search(rf"^\s*(must_pass|conditional) {re.escape(job)} ", script, re.MULTILINE), f"merge-gate does not check {job}"


def test_conditional_jobs_are_checked_against_the_scope_output_that_gates_them():
    jobs = _workflow()["jobs"]
    env = jobs["merge-gate"]["steps"][0]["env"]
    for job, output in (("test", "components"), ("regression", "regression"), ("database", "database")):
        assert jobs[job]["if"] == f"needs.scope.outputs.{output} == 'true'"
        assert env[f"W_{job.upper()}"] == f"${{{{ needs.scope.outputs.{output} }}}}"
    for job in ("scope", "fast-checks", "merge-gate"):
        assert job == "merge-gate" or "if" not in jobs[job], f"{job} must run on every event"


def test_every_job_has_a_timeout_and_the_workflow_runs_for_every_pull_request():
    wf = _workflow()
    assert all("timeout-minutes" in job for job in wf["jobs"].values())
    triggers = wf.get("on") or wf.get(True)  # YAML reads a bare `on` key as the boolean true
    assert triggers["pull_request"] in ({}, None), "a path filter here would leave the required check pending"
    assert triggers["push"] == {"branches": ["main"]}


def test_gitleaks_version_matches_pre_commit():
    version = _workflow()["env"]["GITLEAKS_VERSION"]
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    rev = next(r["rev"] for r in config["repos"] if r["repo"].endswith("gitleaks/gitleaks"))
    assert rev == f"v{version}"


def test_only_one_workflow_reports_the_required_check():
    owners = [p.name for p in (ROOT / ".github" / "workflows").glob("*.y*ml") if re.search(r"^\s{2}merge-gate:", p.read_text(encoding="utf-8"), re.MULTILINE)]
    assert owners == ["ci.yml"]


# ── skip checker ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _report(tmp_path, body):
    p = tmp_path / "report.xml"
    p.write_text(f'<?xml version="1.0"?><testsuites><testsuite>{body}</testsuite></testsuites>', encoding="utf-8")
    return str(p)


PASS = '<testcase classname="t" name="ran"/>'
SKIP_DB = '<testcase classname="t" name="db"><skipped message="needs INTEL_TEST_PG_CONTAINER">x</skipped></testcase>'
SKIP_EVIDENCE = '<testcase classname="t" name="ev"><skipped message="needs INTEL_TEST_PG_CONTAINER and INTEL_PRODUCTS_EVIDENCE_DIR">x</skipped></testcase>'


def test_skip_checker_passes_when_only_accepted_skips_remain(tmp_path):
    assert skips.main([_report(tmp_path, PASS + SKIP_EVIDENCE), "--allow", "INTEL_PRODUCTS_EVIDENCE_DIR"]) == 0


def test_skip_checker_fails_on_a_skip_for_want_of_a_database(tmp_path):
    assert skips.main([_report(tmp_path, PASS + SKIP_DB + SKIP_EVIDENCE), "--allow", "INTEL_PRODUCTS_EVIDENCE_DIR"]) == 1


def test_skip_checker_fails_when_nothing_ran(tmp_path):
    assert skips.main([_report(tmp_path, SKIP_EVIDENCE), "--allow", "INTEL_PRODUCTS_EVIDENCE_DIR"]) == 1
