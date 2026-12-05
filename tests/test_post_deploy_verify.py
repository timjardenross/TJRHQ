"""deploy/post-deploy-verify.sh against a fake systemctl: what it reports and when it exits non-zero. Nothing is restarted."""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parent.parent / "deploy"
SCRIPT = DEPLOY / "post-deploy-verify.sh"
KEYS = ("lcars-portal", "svc-alpha.service", "svc-beta.service")

FAKE_SYSTEMCTL = """#!/bin/bash
# usage: systemctl show -p PROP --value UNIT ; answers from $FAKE_DIR/UNIT.PROP (missing file = empty).
# If $FAKE_DIR/UNIT.PROP.later exists it answers every read of that property after the first.
[ "$1" = show ] || { echo "unexpected call: $*" >> "$FAKE_DIR/calls"; exit 1; }
f="$FAKE_DIR/$5.$3"
if [ -f "$f.later" ] && [ -f "$f.read" ]; then f="$f.later"; fi
touch "$FAKE_DIR/$5.$3.read"
cat "$f" 2>/dev/null || true
"""


@pytest.fixture
def vm(tmp_path):
    repo = tmp_path / "repo"
    (repo / "deploy").mkdir(parents=True)
    (repo / "lcars-portal").mkdir()
    (repo / "deploy" / "auto-deploy-services.conf").write_text("# managed services\nalpha.service\nbeta.service  # note\n")
    (repo / "app.py").write_text("v1\n")
    (repo / "lcars-portal" / "page.txt").write_text("v1\n")
    git = ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "-C", str(repo)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "one"], check=True)
    fake = tmp_path / "fake"
    fake.mkdir()
    systemctl = tmp_path / "systemctl"
    systemctl.write_text(FAKE_SYSTEMCTL)
    systemctl.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()

    def unit(name, active="active", sub="running", load="loaded", since="2020-01-01 00:00:00 UTC", restarts="0"):
        for prop, value in (("ActiveState", active), ("SubState", sub), ("LoadState", load), ("ActiveEnterTimestamp", since),
                            ("NRestarts", restarts)):
            (fake / f"{name}.{prop}").write_text(value + "\n")

    def later(name, prop, value):
        (fake / f"{name}.{prop}.later").write_text(value + "\n")

    def deployed(sha=None, keys=KEYS):
        for key in keys:
            (state / f"{key}.sha").write_text((sha or head()) + "\n")

    def head():
        return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    def commit(path, text):
        (repo / path).write_text(text)
        subprocess.run([*git, "commit", "-qam", "change"], check=True)

    def run(*args, **extra):
        for marker in fake.glob("*.read"):
            marker.unlink()
        env = {**os.environ, **extra, "AUTO_DEPLOY_REPO_ROOT": str(repo), "POST_DEPLOY_SYSTEMCTL": str(systemctl), "FAKE_DIR": str(fake),
               "AUTO_DEPLOY_STATE_DIR": str(state), "POST_DEPLOY_SETTLE_SECONDS": "1"}
        return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60, check=False)

    for name in ("lcars-portal.service", "alpha.service", "beta.service"):
        unit(name)
    deployed()
    return type("VM", (), {"unit": staticmethod(unit), "run": staticmethod(run), "head": staticmethod(head), "repo": repo,
                           "commit": staticmethod(commit), "state": state, "fake": fake, "later": staticmethod(later),
                           "deployed": staticmethod(deployed)})


def test_all_running_passes(vm):
    r = vm.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("OK ") == 3 and "passed" in r.stdout
    assert not (vm.fake / "calls").exists(), "only `systemctl show` may be called"


def test_a_stopped_service_fails_and_is_named(vm):
    vm.unit("beta.service", active="failed", sub="failed")
    r = vm.run()
    assert r.returncode == 1
    assert "FAIL    beta.service: failed/failed" in r.stdout and "OK      alpha.service" in r.stdout


def test_a_masked_service_is_reported_not_failed(vm):
    vm.unit("lcars-portal.service", active="inactive", sub="dead", load="masked")
    r = vm.run()
    assert r.returncode == 0 and "SKIP    lcars-portal.service: masked" in r.stdout


def test_a_service_on_an_older_commit_is_pending_and_fails_only_in_strict_mode(vm):
    vm.commit("app.py", "v2\n")
    r = vm.run()
    assert r.returncode == 0 and "passed, restarts pending" in r.stdout
    assert "PENDING alpha.service" in r.stdout and "PENDING beta.service" in r.stdout
    assert "OK      lcars-portal.service" in r.stdout, "the portal is stale only when lcars-portal/ changed"
    assert vm.run("--strict").returncode == 1


def test_a_missing_services_list_fails(vm, tmp_path):
    os.remove(tmp_path / "repo" / "deploy" / "auto-deploy-services.conf")
    assert vm.run().returncode == 1


def test_no_deployment_record_is_unknown_not_ok(vm):
    (vm.state / "svc-alpha.service.sha").unlink()
    r = vm.run()
    assert r.returncode == 2, r.stdout
    assert "UNKNOWN alpha.service" in r.stdout and "no deployment record" in r.stdout
    assert "OK      beta.service" in r.stdout and "unverified" in r.stdout
    assert vm.run("--strict").returncode == 1


def test_a_record_that_is_not_a_commit_here_is_unknown(vm):
    vm.deployed("0" * 40, keys=("svc-alpha.service",))
    (vm.state / "svc-beta.service.sha").write_text("not a sha\n")
    r = vm.run()
    assert r.returncode == 2
    assert r.stdout.count("does not have") == 2 and "PENDING" not in r.stdout


def test_a_git_comparison_error_is_unknown_not_pending(vm, tmp_path):
    """The record is a real commit but git cannot diff it: reported as a comparison error, never as a pending restart."""
    old = vm.head()
    vm.commit("app.py", "v2\n")
    git = ["git", "-C", str(vm.repo)]
    tree = subprocess.run([*git, "rev-parse", f"{old}^{{tree}}"], check=True, capture_output=True, text=True).stdout.strip()
    obj = vm.repo / ".git" / "objects" / tree[:2] / tree[2:]
    obj.chmod(0o644)
    obj.write_bytes(b"corrupt")
    r = vm.run()
    assert "PENDING" not in r.stdout and r.returncode == 2, r.stdout
    assert "git could not compare" in r.stdout


def test_a_restart_during_the_settling_period_fails(vm):
    """Up at both reads, but the restart counter moved in between: a crash loop, not a healthy service."""
    vm.later("alpha.service", "NRestarts", "4")
    r = vm.run()
    assert r.returncode == 1
    assert "FAIL    alpha.service: restarted during" in r.stdout and "0 -> 4" in r.stdout
    assert "OK      beta.service" in r.stdout


def test_a_new_start_time_during_the_settling_period_fails(vm):
    vm.later("beta.service", "ActiveEnterTimestamp", "2020-01-02 00:00:00 UTC")
    r = vm.run()
    assert r.returncode == 1 and "FAIL    beta.service: restarted during" in r.stdout


def test_a_service_that_stops_during_the_settling_period_fails(vm):
    vm.later("alpha.service", "ActiveState", "failed")
    r = vm.run()
    assert r.returncode == 1 and "FAIL    alpha.service: did not stay up" in r.stdout


def test_settling_is_waited_once_not_once_per_service(vm):
    recent = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    for name in ("lcars-portal.service", "alpha.service", "beta.service"):
        vm.unit(name, since=recent)
    began = time.monotonic()
    r = vm.run(POST_DEPLOY_SETTLE_SECONDS="2")
    took = time.monotonic() - began
    assert r.returncode == 0, r.stdout
    assert 1.0 < took < 5.0, f"three freshly started services must cost one settle period, took {took:.1f}s"


def test_long_running_services_cost_no_wait(vm):
    began = time.monotonic()
    assert vm.run(POST_DEPLOY_SETTLE_SECONDS="20").returncode == 0
    assert time.monotonic() - began < 10


def test_a_unit_that_is_not_installed_is_unknown(vm):
    vm.unit("beta.service", active="inactive", sub="dead", load="not-found")
    r = vm.run()
    assert r.returncode == 2 and "UNKNOWN beta.service: not installed" in r.stdout


def test_approved_maintenance_is_respected_for_named_units_only(vm):
    vm.unit("alpha.service", active="inactive", sub="dead")
    vm.unit("beta.service", active="failed", sub="failed")
    (vm.state / "maintenance").write_text("alpha.service\n")
    r = vm.run()
    assert "MAINT   alpha.service" in r.stdout and "FAIL    beta.service" in r.stdout and r.returncode == 1


def test_an_empty_maintenance_file_covers_every_unit(vm):
    vm.unit("beta.service", active="failed", sub="failed")
    (vm.state / "maintenance").write_text("")
    r = vm.run()
    assert r.returncode == 0 and r.stdout.count("MAINT ") == 3


def test_an_expired_maintenance_file_is_ignored(vm):
    vm.unit("beta.service", active="failed", sub="failed")
    f = vm.state / "maintenance"
    f.write_text("")
    os.utime(f, (0, 0))
    r = vm.run()
    assert r.returncode == 1 and "is ignored" in r.stdout and "FAIL    beta.service" in r.stdout


def test_the_service_path_map_decides_when_it_exists(vm):
    """With deploy/service_paths.py present (exit 1 = nothing this unit runs changed), a whole-repo difference is not pending."""
    vm.commit("app.py", "v2\n")
    mapper = vm.repo / "deploy" / "service_paths.py"
    mapper.write_text("import sys\nsys.exit(1 if sys.argv[2] == 'alpha.service' else 0)\n")
    r = vm.run(AUTO_DEPLOY_PYTHON="python3")
    assert "OK      alpha.service" in r.stdout and "PENDING beta.service" in r.stdout, r.stdout


def test_the_result_is_recorded_and_says_what_was_checked(vm, tmp_path):
    vm.unit("beta.service", active="failed", sub="failed")
    out = tmp_path / "status.json"
    r = vm.run("--record", str(out))
    data = json.loads(out.read_text())
    assert r.returncode == 1 and data["result"] == "failed" and data["exit_code"] == 1
    assert data["units"] == {"lcars-portal.service": "OK", "alpha.service": "OK", "beta.service": "FAIL"}
    assert "not application health" in data["scope"] and "not application health" in r.stdout


def test_the_prepared_unit_cannot_affect_deployment():
    """Prepared, not wired: nothing in the live auto-deploy unit or its drop-ins refers to it, and it runs non-strict."""
    unit = (DEPLOY / "post-deploy-verify.service").read_text()
    exec_line = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    assert "--strict" not in exec_line and "OnFailure=alert-on-failure@%n.service" in unit
    live = [DEPLOY / "auto-deploy.service", DEPLOY / "auto-deploy.sh", *sorted((DEPLOY / "auto-deploy.service.d").glob("*"))]
    for path in live:
        assert "post-deploy-verify" not in path.read_text(), f"{path.name} must not reference the verification yet"
    code = "\n".join(line for line in SCRIPT.read_text().splitlines() if not line.lstrip().startswith("#"))
    assert code.count('"$SYSTEMCTL"') == code.count('"$SYSTEMCTL" show ') == 1, "systemctl is only ever asked to show"
    for verb in ("merge", "pull", "reset", "checkout", "fetch", "stash", "commit"):
        assert f"git {verb}" not in code, f"the verification script must not git {verb}"
