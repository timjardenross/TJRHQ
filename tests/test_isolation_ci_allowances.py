"""Regression tests for the two narrow exceptions in the isolation guard, and for every refusal that must stay in force.

1. Loopback status socket: only pytest-rerunfailures' status client (ClientStatusDB.__init__) may connect, and only to a loopback
   port that a pytest master process (an ancestor of this process) listens on.
2. CI test database: only on CI (CI=true and GITHUB_ACTIONS=true), only the port in TEST_DATABASE_URL, and only after the container
   named ci-intel-test-pg is verified as provisioned by this run (its ci.run label equals GITHUB_RUN_ID and it publishes 5432).
   Docker is limited to that read-only inspect and `psql` inside the verified container.

Everything else stays refused: other loopback services, production containers, non-loopback addresses, other docker operations.
No test here runs docker or opens a connection.
"""
import socket
import urllib.parse
from types import MappingProxyType

import pytest

import test_isolation as guard

CI_ENV = {"CI": "true", "GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted"}
CI_DB_URL = "postgresql://postgres@127.0.0.1:54330/ci_test"
BOOT = float(1796536800)                       # the runner machine booted at 2026-12-06 06:00 UTC
GOOD_INSPECT = "2026-12-06T07:10:00.123456789Z|postgres:17|5432/tcp=127.0.0.1:54330 "   # created after boot, expected image, 5432 on loopback


def test_the_database_url_survives_the_secret_scrub(monkeypatch):
    """install() removes TEST_DATABASE_URL from the environment; the port must still be read from the value captured before."""
    monkeypatch.setattr(guard, "_PROVENANCE", MappingProxyType({"TEST_DATABASE_URL": CI_DB_URL, "TEST_DATABASE_PORT": "54330"}))
    assert guard._db_url() == CI_DB_URL


@pytest.fixture(autouse=True)
def _no_docker_and_fresh_cache(monkeypatch):
    def _must_not_run():
        raise AssertionError("a test reached docker")
    monkeypatch.setattr(guard, "_inspect_ci_container", _must_not_run)
    monkeypatch.setattr(guard, "_verified", {})
    monkeypatch.setattr(guard, "_PROVENANCE", MappingProxyType({}))   # no CI provenance unless a test sets it
    monkeypatch.setattr(guard, "_boot_time", lambda: BOOT)
    for name in ("CI", "GITHUB_ACTIONS", "TEST_DATABASE_URL", "INTEL_TEST_PG_CONTAINER"):
        monkeypatch.delenv(name, raising=False)


def _ci(monkeypatch, inspect=GOOD_INSPECT, **extra):
    """Sets the provenance snapshot as install() would capture it on a CI runner (not the live environment)."""
    url = extra.pop("TEST_DATABASE_URL", CI_DB_URL)
    keep = guard._passwordless_loopback(url)
    provenance = {**CI_ENV, "INTEL_TEST_PG_CONTAINER": "ci-intel-test-pg",
                  "TEST_DATABASE_URL": url if keep else "",
                  "TEST_DATABASE_PORT": str(urllib.parse.urlsplit(url).port) if keep else "", **extra}
    monkeypatch.setattr(guard, "_PROVENANCE", MappingProxyType(provenance))
    monkeypatch.setattr(guard, "_inspect_ci_container", lambda: inspect)


def _connect_check(address):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        guard._check_address(s, address)


def _status_client_connect(address, tmp_path):
    """Runs the check from a frame that is ClientStatusDB.__init__ in a module named pytest_rerunfailures.py, as the real call is."""
    import importlib.util

    module_file = tmp_path / "pytest_rerunfailures.py"
    module_file.write_text(
        "class ClientStatusDB:\n"
        "    def __init__(self, check, address):\n"
        "        check(address)\n"
    )
    spec = importlib.util.spec_from_file_location("pytest_rerunfailures", module_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ClientStatusDB(_connect_check_socketless, address)


def _connect_check_socketless(address):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        guard._check_address(s, address)


# ---- 1. pytest master status socket --------------------------------------------------------------------------------------

def test_status_client_may_reach_its_pytest_master_status_port(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", lambda: [4242])
    monkeypatch.setattr(guard, "_listening_own", lambda pid: {5555} if pid == 4242 else set())
    _status_client_connect(("127.0.0.1", 5555), tmp_path)


def test_the_same_port_is_refused_to_any_other_caller(monkeypatch):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", lambda: [4242])
    monkeypatch.setattr(guard, "_listening_own", lambda pid: {5555} if pid == 4242 else set())
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("127.0.0.1", 5555))


def test_status_client_is_refused_for_ports_the_pytest_master_does_not_own(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", lambda: [4242])
    monkeypatch.setattr(guard, "_listening_own", lambda pid: {5555} if pid == 4242 else set())
    for port in (8891, 11434, 6006, 5432):
        with pytest.raises(guard.BlockedInTests):
            _status_client_connect(("127.0.0.1", port), tmp_path)


def test_status_client_is_refused_when_no_pytest_master_is_an_ancestor(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    monkeypatch.setattr(guard, "_listening_own", lambda pid: {5555})
    with pytest.raises(guard.BlockedInTests):
        _status_client_connect(("127.0.0.1", 5555), tmp_path)


def test_status_client_is_refused_on_a_non_loopback_address(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", lambda: [4242])
    monkeypatch.setattr(guard, "_listening_own", lambda pid: {5555})
    with pytest.raises(guard.BlockedInTests):
        _status_client_connect(("192.0.2.1", 5555), tmp_path)


# ---- 2. CI test database ----------------------------------------------------------------------------------------------------

def test_ci_database_port_is_reachable_when_the_container_is_verified(monkeypatch):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    _connect_check(("127.0.0.1", 54330))


@pytest.mark.parametrize("inspect", [
    "2026-12-05T23:00:00Z|postgres:17|5432/tcp=127.0.0.1:54330 ",     # created before this runner machine booted
    "2026-12-06T07:10:00Z|postgres:16|5432/tcp=127.0.0.1:54330 ",     # not the expected image
    "2026-12-06T07:10:00Z|postgres:17|5432/tcp=0.0.0.0:54330 ",       # published on every interface
    "2026-12-06T07:10:00Z|postgres:17|5432/tcp=127.0.0.1:54399 ",     # a different port from TEST_DATABASE_URL
    "2026-12-06T07:10:00Z|postgres:17|",                          # no 5432 published
    "",                                                           # container not found
    None,                                                         # inspect failed
    "garbage",                                                    # unparseable
])
def test_ci_database_port_is_refused_when_the_container_is_not_verified(monkeypatch, inspect):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL, inspect=inspect)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("127.0.0.1", 54330))


def test_ci_database_port_is_refused_off_ci(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", CI_DB_URL)
    monkeypatch.setenv("INTEL_TEST_PG_CONTAINER", "ci-intel-test-pg")
    monkeypatch.setattr(guard, "_inspect_ci_container", lambda: GOOD_INSPECT)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("127.0.0.1", 54330))


def test_only_the_verified_database_port_is_allowed_on_ci(monkeypatch):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    for port in (8891, 11434, 6006, 5432):
        with pytest.raises(guard.BlockedInTests):
            _connect_check(("127.0.0.1", port))


def test_a_non_loopback_database_host_is_refused_on_ci(monkeypatch):
    _ci(monkeypatch, TEST_DATABASE_URL="postgresql://postgres@10.0.0.5:54330/ci_test")
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("10.0.0.5", 54330))


# ---- docker: the verified container only, and only the operations the database tests need -----------------------------

def _popen(argv):
    guard._hook("subprocess.Popen", (argv[0], argv, None, None))


INSPECT_ARGV = ["docker", "inspect", "--format", guard._INSPECT_FORMAT, "ci-intel-test-pg"]


def test_the_read_only_identity_inspect_is_permitted_on_ci(monkeypatch):
    _ci(monkeypatch)
    _popen(INSPECT_ARGV)


def test_psql_in_the_verified_container_is_permitted_on_ci(monkeypatch):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL)
    _popen(["/usr/bin/docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres", "-c", "select 1"])


@pytest.mark.parametrize("argv", [
    ["docker", "exec", "ci-intel-test-pg", "sh", "-c", "id"],                 # a shell, not psql
    ["docker", "exec", "ci-intel-test-pg", "bash"],
    ["docker", "run", "--rm", "ci-intel-test-pg"],
    ["docker", "rm", "-f", "ci-intel-test-pg"],
    ["docker", "ps"],
    ["docker", "inspect", "--format", "{{.Id}}", "ci-intel-test-pg"],        # inspect with another format
    ["docker", "inspect", "tjrhq-intel-ops"],                                 # inspect of a live container
    ["docker", "exec", "tjrhq-intel-ops", "psql", "-U", "postgres"],          # production container
    ["curl", "http://127.0.0.1:8891/"],
])
def test_other_docker_operations_and_containers_are_refused_on_ci(monkeypatch, argv):
    _ci(monkeypatch)
    with pytest.raises(guard.BlockedInTests):
        _popen(argv)


def test_production_container_named_in_the_env_is_refused_on_ci(monkeypatch):
    _ci(monkeypatch, INTEL_TEST_PG_CONTAINER="tjrhq-intel-ops")
    with pytest.raises(guard.BlockedInTests):
        _popen(["docker", "exec", "tjrhq-intel-ops", "psql", "-U", "postgres"])


def test_psql_is_refused_when_the_container_is_not_verified(monkeypatch):
    _ci(monkeypatch, inspect="2026-12-05T23:00:00Z|postgres:17|5432/tcp=127.0.0.1:54330 ")
    with pytest.raises(guard.BlockedInTests):
        _popen(["docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres"])


def test_provenance_is_refused_on_a_self_hosted_runner(monkeypatch):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL, RUNNER_ENVIRONMENT="self-hosted")
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("127.0.0.1", 54330))


def test_provenance_is_refused_without_a_database_url_port(monkeypatch):
    _ci(monkeypatch, TEST_DATABASE_URL="postgresql://postgres@127.0.0.1/ci_test")
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("127.0.0.1", 54330))


def test_the_pytest_master_ports_are_its_own_sockets_only():
    """A real listener of this process is returned by its own check; a listener of a process it does not own is not."""
    import os
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    try:
        port = listener.getsockname()[1]
        assert port in guard._listening_own(os.getpid())
        assert port not in guard._listening_own(1)             # init's sockets are not this process's
    finally:
        listener.close()


def test_docker_is_refused_off_ci_even_for_the_ci_container(monkeypatch):
    monkeypatch.setenv("INTEL_TEST_PG_CONTAINER", "ci-intel-test-pg")
    with pytest.raises(guard.BlockedInTests):
        _popen(["docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres"])
    with pytest.raises(guard.BlockedInTests):
        _popen(INSPECT_ARGV)


def test_a_refused_docker_call_on_ci_names_the_failed_provenance_check(monkeypatch):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL, inspect="2026-12-06T07:10:00Z|postgres:16|5432/tcp=127.0.0.1:54330 ")
    with pytest.raises(guard.BlockedInTests) as refused:
        _popen(["docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres"])
    assert "postgres:16" in str(refused.value) and "provenance" in str(refused.value)


# ---- the docker shapes the CI database tests actually use (fixdb, product history, WP11 cutover) ---------------------------

@pytest.mark.parametrize("argv", [
    ["docker", "exec", "-i", "ci-intel-test-pg", "psql", "-U", "postgres", "-d", "t_db", "-X", "-q", "-A", "-t"],
    ["docker", "exec", "-i", "ci-intel-test-pg", "psql", "-U", "postgres", "-d", "t_db", "-X", "-q", "-v", "ON_ERROR_STOP=1"],
    ["docker", "exec", "ci-intel-test-pg", "createdb", "-U", "postgres", "t_db"],
    ["docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres", "-c", "drop database if exists t_db"],
    ["docker", "exec", "-i", "ci-intel-test-pg", "sh", "-c",
     "psql -U postgres -d t_db -X -q -A -t -v ON_ERROR_STOP=1 -v VERBOSITY=verbose 2>&1"],
])
def test_the_database_test_shapes_are_permitted_on_ci_against_the_verified_container(monkeypatch, argv):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL)
    _popen(argv)


@pytest.mark.parametrize("argv", [
    ["docker", "exec", "-i", "ci-intel-test-pg", "sh", "-c", "id"],
    ["docker", "exec", "-i", "ci-intel-test-pg", "sh", "-c", "psql -U postgres -d t_db; rm -rf /"],
    ["docker", "exec", "-i", "ci-intel-test-pg", "sh", "-c", "psql -U postgres -d t_db $(id)"],
    ["docker", "exec", "-i", "ci-intel-test-pg", "sh", "-c", "curl http://127.0.0.1:8891/"],
    ["docker", "exec", "ci-intel-test-pg", "bash"],
    ["docker", "exec", "ci-intel-test-pg", "cat", "/etc/passwd"],
    ["docker", "exec", "-it", "ci-intel-test-pg", "psql"],
    ["docker", "exec", "tjrhq-intel-ops", "psql", "-U", "postgres"],
    ["docker", "exec", "-i", "tjrhq-intel-ops", "sh", "-c", "psql -U postgres -d intel"],
])
def test_dangerous_exec_shapes_stay_refused_on_ci(monkeypatch, argv):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL)
    with pytest.raises(guard.BlockedInTests):
        _popen(argv)


def test_the_database_test_shapes_stay_refused_when_the_container_is_not_verified(monkeypatch):
    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL, inspect="2026-12-05T23:00:00Z|postgres:17|5432/tcp=127.0.0.1:54330 ")
    with pytest.raises(guard.BlockedInTests):
        _popen(["docker", "exec", "-i", "ci-intel-test-pg", "psql", "-U", "postgres", "-d", "t_db"])


def test_a_cleared_environment_cannot_switch_the_ci_decision_off(monkeypatch):
    """mock.patch.dict(os.environ, {}, clear=True) runs some database tests. The markers captured at install still govern."""
    import os
    from unittest import mock

    _ci(monkeypatch, TEST_DATABASE_URL=CI_DB_URL)
    with mock.patch.dict(os.environ, {}, clear=True):
        assert "CI" not in os.environ
        assert guard._ci_docker_allowed(["docker", "exec", "-i", "ci-intel-test-pg", "psql", "-U", "postgres"])
        assert guard._ci_database_port() == 54330


def test_environment_set_after_install_cannot_establish_ci_authority(monkeypatch):
    """Without a CI snapshot from install, CI variables set later in the environment grant nothing: no docker, no database port."""
    import os

    for name, value in {**CI_ENV, "INTEL_TEST_PG_CONTAINER": "ci-intel-test-pg", "TEST_DATABASE_URL": CI_DB_URL,
                        "RUNNER_ENVIRONMENT": "github-hosted"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(guard, "_listening_here", lambda: set())
    monkeypatch.setattr(guard, "_pytest_ancestors", list)
    assert not guard._ci_docker_allowed(["docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres"])
    with pytest.raises(guard.BlockedInTests):
        _connect_check(("127.0.0.1", 54330))
    assert os.environ["CI"] == "true"


# ---- consolidated correction: one-shot snapshot, psql allowlist, host psql to the CI DSN, docker redirection --------------

def test_install_is_one_shot(monkeypatch):
    assert guard.install() is False


@pytest.mark.parametrize("extra", [
    ["-h", "10.0.0.5"], ["-p", "5433"], ["-f", "/etc/hostname"], ["-o", "out.txt"], ["-L", "log.txt"],
    ["-c", "\\! id"], ["-c", "\\o x.txt"], ["-v", "FOO=1"], ["-U", "-h"],
])
def test_psql_options_outside_the_allowlist_are_refused_on_ci(monkeypatch, extra):
    _ci(monkeypatch)
    with pytest.raises(guard.BlockedInTests):
        _popen(["docker", "exec", "ci-intel-test-pg", "psql", "-U", "postgres", *extra])


def test_docker_redirection_by_environment_is_refused(monkeypatch):
    _ci(monkeypatch)
    with pytest.raises(guard.BlockedInTests):
        guard._hook("subprocess.Popen", ("/usr/bin/docker", INSPECT_ARGV, None, {"DOCKER_HOST": "tcp://10.0.0.5:2375"}))
    with pytest.raises(guard.BlockedInTests):
        guard._hook("subprocess.Popen", ("/usr/bin/docker", INSPECT_ARGV, None, {"DOCKER_CONTEXT": "remote"}))


def _host_psql(sql_file):
    return ["psql", CI_DB_URL, "-v", "ON_ERROR_STOP=1", "-q", "-f", str(sql_file)]


def test_host_psql_to_the_ci_dsn_with_the_migration_flags_is_permitted(monkeypatch):
    _ci(monkeypatch)
    _popen(_host_psql(guard.__file__))          # a file inside this repository, the flags the migration test uses


@pytest.mark.parametrize("argv_factory", [
    lambda: _host_psql("/etc/hostname"),                                                  # outside the repository
    lambda: ["psql", "postgresql://postgres@10.0.0.5:54330/ci_test", "-v", "ON_ERROR_STOP=1", "-q", "-f", guard.__file__],
    lambda: ["psql", CI_DB_URL, "-h", "10.0.0.5", "-f", guard.__file__],                  # other flags
    lambda: ["psql", CI_DB_URL, "-c", "select 1"],                                        # other flags
])
def test_host_psql_outside_the_ci_dsn_and_flags_is_refused(monkeypatch, argv_factory):
    _ci(monkeypatch)
    with pytest.raises(guard.BlockedInTests):
        _popen(argv_factory())


def test_host_psql_is_refused_when_the_container_is_not_verified(monkeypatch):
    _ci(monkeypatch, inspect="2026-12-05T23:00:00Z|postgres:17|5432/tcp=127.0.0.1:54330 ")
    with pytest.raises(guard.BlockedInTests):
        _popen(_host_psql(guard.__file__))


def test_host_psql_is_refused_off_ci(monkeypatch):
    _clear = None
    monkeypatch.setattr(guard, "_PROVENANCE", MappingProxyType({"TEST_DATABASE_URL": CI_DB_URL, "TEST_DATABASE_PORT": "54330"}))
    with pytest.raises(guard.BlockedInTests):
        _popen(_host_psql(guard.__file__))
