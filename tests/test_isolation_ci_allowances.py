"""Regression tests for the two CI-only allowances in the isolation guard, and for every refusal that must stay in force.

Allowed only on CI (CI=true and GITHUB_ACTIONS=true):
  - connections to the loopback port of the CI test database named in TEST_DATABASE_URL;
  - `docker exec <name> ...` where <name> is the CI-named test container (ci-intel-test-pg), and nothing else in docker.
Allowed anywhere:
  - loopback connections to a port listening under a pytest ancestor process (the xdist controller that its workers connect to).
Everything else stays refused, including the production host and any other service or container.
"""
import socket

import pytest

import test_isolation as guard

CI_ENV = {"CI": "true", "GITHUB_ACTIONS": "true"}
CI_DB_URL = "postgresql://postgres@127.0.0.1:54330/ci_test"


def _clear_ci(monkeypatch):
    for name in ("CI", "GITHUB_ACTIONS", "TEST_DATABASE_URL", "INTEL_TEST_PG_CONTAINER"):
        monkeypatch.delenv(name, raising=False)


def _connect_check(address):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        guard._check_address(s, address)


# ---- xdist controller listeners ---------------------------------------------------------------------------------------

def test_worker_may_reach_a_listener_of_its_pytest_controller(monkeypatch):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", lambda: [4242])
    monkeypatch.setattr(guard, "_listening_under", lambda pid: {5555} if pid == 4242 else set())
    _connect_check(("127.0.0.1", 5555))


def test_a_listener_of_a_non_pytest_ancestor_is_refused(monkeypatch):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    monkeypatch.setattr(guard, "_listening_under", lambda pid: {5555})
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("127.0.0.1", 5555))


def test_an_unrelated_port_under_a_pytest_controller_is_refused(monkeypatch):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", lambda: [4242])
    monkeypatch.setattr(guard, "_listening_under", lambda pid: {5555})
    for port in (8891, 6006, 11434):
        with pytest.raises(guard.BlockedInTests):
            _connect_check(("127.0.0.1", port))


def test_a_pytest_ancestor_listener_on_a_non_loopback_address_is_refused(monkeypatch):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", lambda: [4242])
    monkeypatch.setattr(guard, "_listening_under", lambda pid: {5555})
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("192.0.2.1", 5555))


# ---- CI test database --------------------------------------------------------------------------------------------------

def test_ci_database_port_is_reachable_on_ci(monkeypatch):
    _clear_ci(monkeypatch)
    for name, value in {**CI_ENV, "TEST_DATABASE_URL": CI_DB_URL}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    _connect_check(("127.0.0.1", 54330))


def test_ci_database_port_is_refused_off_ci(monkeypatch):
    _clear_ci(monkeypatch)
    monkeypatch.setenv("TEST_DATABASE_URL", CI_DB_URL)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("127.0.0.1", 54330))


def test_only_the_ci_database_port_is_allowed_not_other_services_on_ci(monkeypatch):
    _clear_ci(monkeypatch)
    for name, value in {**CI_ENV, "TEST_DATABASE_URL": CI_DB_URL}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    for port in (8891, 11434, 6006, 5432):
        with pytest.raises(guard.BlockedInTests):
            _connect_check(("127.0.0.1", port))


def test_a_non_loopback_host_with_the_ci_port_is_refused_on_ci(monkeypatch):
    _clear_ci(monkeypatch)
    for name, value in {**CI_ENV, "TEST_DATABASE_URL": "postgresql://postgres@10.0.0.5:54330/ci_test"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("10.0.0.5", 54330))


# ---- docker exec into the CI container only ----------------------------------------------------------------------------

def _popen(argv):
    guard._hook("subprocess.Popen", (argv[0], argv, None, None))


def test_docker_exec_into_the_ci_container_is_allowed_on_ci(monkeypatch):
    _clear_ci(monkeypatch)
    for name, value in {**CI_ENV, "INTEL_TEST_PG_CONTAINER": "ci-intel-test-pg"}.items():
        monkeypatch.setenv(name, value)
    _popen(["/usr/bin/docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres", "-c", "select 1"])


@pytest.mark.parametrize("argv", [
    ["docker", "exec", "tjrhq-intel-ops", "psql", "-U", "postgres"],      # a live container, even if named in the env var
    ["docker", "run", "--rm", "ci-intel-test-pg"],                         # not exec
    ["docker", "exec", "ci-intel-test-pg-other", "psql"],                  # a different name
    ["docker", "ps"],
    ["curl", "http://127.0.0.1:8891/"],
])
def test_everything_else_in_docker_and_tools_stays_refused_on_ci(monkeypatch, argv):
    _clear_ci(monkeypatch)
    for name, value in {**CI_ENV, "INTEL_TEST_PG_CONTAINER": "ci-intel-test-pg"}.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(guard.BlockedInTests):
        _popen(argv)


def test_docker_exec_into_the_ci_container_is_refused_off_ci(monkeypatch):
    _clear_ci(monkeypatch)
    monkeypatch.setenv("INTEL_TEST_PG_CONTAINER", "ci-intel-test-pg")
    with pytest.raises(guard.BlockedInTests):
        _popen(["docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres"])


def test_docker_exec_into_a_live_container_is_refused_even_when_the_env_names_it(monkeypatch):
    _clear_ci(monkeypatch)
    for name, value in {**CI_ENV, "INTEL_TEST_PG_CONTAINER": "tjrhq-intel-ops"}.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(guard.BlockedInTests):
        _popen(["docker", "exec", "tjrhq-intel-ops", "psql", "-U", "postgres"])
