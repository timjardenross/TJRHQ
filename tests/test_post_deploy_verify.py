"""deploy/post-deploy-verify.sh against a fake systemctl: what it reports and when it exits non-zero. Nothing is restarted."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "post-deploy-verify.sh"

FAKE_SYSTEMCTL = """#!/bin/bash
# usage: systemctl show -p PROP --value UNIT ; answers from $FAKE_DIR/UNIT.PROP (missing file = empty)
[ "$1" = show ] || { echo "unexpected call: $*" >> "$FAKE_DIR/calls"; exit 1; }
cat "$FAKE_DIR/$5.$3" 2>/dev/null || true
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

    def unit(name, active="active", sub="running", load="loaded", since="2020-01-01 00:00:00 UTC"):
        for prop, value in (("ActiveState", active), ("SubState", sub), ("LoadState", load), ("ActiveEnterTimestamp", since)):
            (fake / f"{name}.{prop}").write_text(value + "\n")

    def head():
        return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    def commit(path, text):
        (repo / path).write_text(text)
        subprocess.run([*git, "commit", "-qam", "change"], check=True)

    def run(*args):
        env = {**os.environ, "AUTO_DEPLOY_REPO_ROOT": str(repo), "POST_DEPLOY_SYSTEMCTL": str(systemctl), "FAKE_DIR": str(fake),
               "AUTO_DEPLOY_STATE_DIR": str(state), "POST_DEPLOY_SETTLE_SECONDS": "1"}
        return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60, check=False)

    for name in ("lcars-portal.service", "alpha.service", "beta.service"):
        unit(name)
    return type("VM", (), {"unit": staticmethod(unit), "run": staticmethod(run), "head": staticmethod(head),
                           "commit": staticmethod(commit), "state": state, "fake": fake})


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
    for key in ("lcars-portal", "svc-alpha.service", "svc-beta.service"):
        (vm.state / f"{key}.sha").write_text(vm.head() + "\n")
    vm.commit("app.py", "v2\n")
    r = vm.run()
    assert r.returncode == 0
    assert "PENDING alpha.service" in r.stdout and "PENDING beta.service" in r.stdout
    assert "OK      lcars-portal.service" in r.stdout, "the portal is stale only when lcars-portal/ changed"
    assert vm.run("--strict").returncode == 1


def test_a_missing_services_list_fails(vm, tmp_path):
    os.remove(tmp_path / "repo" / "deploy" / "auto-deploy-services.conf")
    assert vm.run().returncode == 1
