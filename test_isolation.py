"""Fail-closed isolation for tests: no test may reach a model router, a metered provider, a database or any other service.

Imported by the root conftest.py before collection. Added after tests made live metered model calls through a router
listening on the host (4 December 2026). Two layers:

1. Where the process may do so (root on Linux), it moves into a private network namespace with only its own loopback.
   This also covers child processes and native libraries.
2. Everywhere, an audit hook (which cannot be removed once added) refuses connections other than to a port this process
   or its children are listening on, Unix sockets outside the temporary directory, and tools that reach services.

3. The audit hook also refuses any file access under the host's live state directories. Added after a debug test wrote an
   offer into a live register (4 December 2026). Tests use temporary stores.

Credentials are removed from the environment and router addresses point at a closed port. There is no opt-out.
"""
from __future__ import annotations

import os
import re
import socket
import struct
import sys
import tempfile
import urllib.parse
from types import MappingProxyType

CLOSED = "http://127.0.0.1:9"
_SECRET = re.compile(r"(_KEY|_TOKEN|_SECRET|_PASSWORD|_DSN|DB_URL|DATABASE_URL|SERVICE_ROLE|CREDENTIALS?|_WEBHOOK_URL)", re.IGNORECASE)
_TOOLS = frozenset({"curl", "wget", "docker", "psql", "pg_dump", "pg_restore", "infisical", "run-with-infisical.sh", "systemctl", "rclone", "restic",
                    "ssh", "scp", "nc", "ncat", "telnet", "nsenter"})
_LIVE_STATE = ("/var/lib/tjrhq", "/var/lib/tjrhq-intel", "/var/lib/tjrhq-coordination")
_FILE_EVENTS = frozenset({"open", "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.truncate", "os.link", "os.symlink", "sqlite3.connect"})
_LOOPBACK = ("127.", "::1", "::ffff:127.", "localhost", "0.0.0.0")  # nosec B104 - addresses to match, nothing is bound
# The one database container the CI workflow starts (ci.yml: INTEL_TEST_PG_CONTAINER=ci-intel-test-pg). Only CI may reach it.
_CI_CONTAINER = re.compile(r"ci-intel-test-pg")


class BlockedInTests(PermissionError):
    """A test tried to reach something outside itself."""


def _listening_under(root: int) -> set[int]:
    """Ports in LISTEN state owned by process `root` or its descendants."""
    inodes: set[str] = set()
    pids, todo = set(), [root]
    while todo:
        pid = todo.pop()
        if pid in pids:
            continue
        pids.add(pid)
        try:
            tasks = os.listdir(f"/proc/{pid}/task")
        except OSError:
            continue
        for task in tasks:
            try:
                with open(f"/proc/{pid}/task/{task}/children") as fh:
                    todo += [int(c) for c in fh.read().split()]
            except OSError:
                continue                                          # a thread that has just exited must not hide the process's sockets
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                try:
                    target = os.readlink(f"/proc/{pid}/fd/{fd}")
                except OSError:
                    continue
                if target.startswith("socket:["):
                    inodes.add(target[8:-1])
        except OSError:
            continue
    ports: set[int] = set()
    for table in (f"/proc/{root}/net/tcp", f"/proc/{root}/net/tcp6"):   # the network namespace of `root`, not this process
        try:
            with open(table) as fh:
                for line in fh.read().splitlines()[1:]:
                    parts = line.split()
                    if parts[3] == "0A" and parts[9] in inodes:
                        ports.add(int(parts[1].rsplit(":", 1)[1], 16))
        except OSError:
            continue
    return ports


def _listening_here() -> set[int]:
    return _listening_under(os.getpid())


def _listening_own(pid: int) -> set[int]:
    """Ports in LISTEN state owned by process `pid` itself (its descendants are excluded)."""
    inodes: set[str] = set()
    try:
        fds = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return set()
    for fd in fds:
        try:
            target = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
            continue                                  # a descriptor that closed while listing (the listing's own, included)
        if target.startswith("socket:["):
            inodes.add(target[8:-1])
    ports: set[int] = set()
    for table in (f"/proc/{pid}/net/tcp", f"/proc/{pid}/net/tcp6"):
        try:
            with open(table) as fh:
                for line in fh.read().splitlines()[1:]:
                    parts = line.split()
                    if parts[3] == "0A" and parts[9] in inodes:
                        ports.add(int(parts[1].rsplit(":", 1)[1], 16))
        except OSError:
            continue
    return ports


def _pytest_ancestors() -> list[int]:
    """Ancestor processes that are pytest runs (the xdist controller, which starts status servers that its workers connect to)."""
    found, pid = [], os.getppid()
    while pid > 1 and pid not in found:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                argv = fh.read().split(b"\0")
            with open(f"/proc/{pid}/status") as fh:
                parent = next(int(line.split()[1]) for line in fh if line.startswith("PPid:"))
        except (OSError, StopIteration, ValueError):
            break
        if any(b"pytest" in arg for arg in argv):
            found.append(pid)
        pid = parent
    return found


def _ci_context() -> bool:
    """True only on a CI runner (GitHub Actions sets both). A developer host and the production host never match."""
    return _env("CI") == "true" and _env("GITHUB_ACTIONS") == "true"


_INSPECT_FORMAT = ('{{.Created}}|{{.Config.Image}}|{{range $p, $b := .NetworkSettings.Ports}}{{$p}}={{if $b}}'
                   '{{(index $b 0).HostIp}}:{{(index $b 0).HostPort}}{{end}} {{end}}')
_CI_IMAGE = "postgres:17"   # the image CI starts (ci.yml). Anything else is refused.


def _inspect_ci_container() -> str | None:
    """Read-only identity of the CI test container: its ci.run label and its published ports. Only this exact call is permitted."""
    import subprocess  # nosec B404 - the single permitted docker call, see _ci_docker_allowed
    name = _env("INTEL_TEST_PG_CONTAINER")
    try:
        done = subprocess.run(["docker", "inspect", "--format", _INSPECT_FORMAT, name],  # nosec B603 B607
                              capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


_verified: dict[str, bool] = {}


def _boot_time() -> float:
    """Epoch seconds at which this runner machine booted. A CI job runs on a machine booted for it, so anything created after this
    was created by this job (the runner is not shared with another run)."""
    with open("/proc/stat") as fh:
        for line in fh:
            if line.startswith("btime "):
                return float(line.split()[1])
    raise OSError("no btime")


def _docker_time(text: str) -> float | None:
    """Epoch seconds of a docker RFC 3339 timestamp (nanoseconds are truncated to microseconds)."""
    import datetime as _dt
    m = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?Z$", text)
    if not m:
        return None
    base = _dt.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=_dt.timezone.utc)
    frac = float("0." + (m.group(2) or "0")[:6])
    return base.timestamp() + frac


def _github_hosted() -> bool:
    """A GitHub-hosted runner is ephemeral and provisioned for one job. Self-hosted runners are refused."""
    return _env("RUNNER_ENVIRONMENT") == "github-hosted"


def _ci_container_verified() -> bool:
    """Provenance of the CI test database container, fail closed. Every check must hold:
      - CI on a GitHub-hosted runner (CI=true, GITHUB_ACTIONS=true, RUNNER_ENVIRONMENT=github-hosted; self-hosted refused);
      - the exact container name ci-intel-test-pg, and the expected image (postgres:17);
      - created after this runner machine booted (a per-job machine, so the container is this job's);
      - publishing 5432 on 127.0.0.1 at the port named in TEST_DATABASE_URL.
    Any failure, including an unavailable inspect or boot time, is a refusal. The failed check is recorded for the refusal message."""
    if "ci" in _verified:
        return _verified["ci"]
    reason = "not a github-hosted CI runner, or the container name is not ci-intel-test-pg"
    ok = False
    try:
        if _ci_context() and _github_hosted() and _env("INTEL_TEST_PG_CONTAINER") == "ci-intel-test-pg":
            text = _inspect_ci_container()
            url_port = int(_env("TEST_DATABASE_PORT") or 0) or None
            if not text:
                reason = "container inspect unavailable"
            elif not url_port:
                reason = "TEST_DATABASE_URL has no port"
            else:
                created, image, ports = (text.split("|", 2) + ["", ""])[:3]
                stamp = _docker_time(created)
                checks = [
                    (stamp is not None, f"created time {created!r} unreadable"),
                    (image == _CI_IMAGE, f"image {image!r} is not {_CI_IMAGE!r}"),
                    (stamp is not None and stamp >= _boot_time(), "container created before runner boot"),
                    (f"5432/tcp=127.0.0.1:{url_port} " in ports + " ",
                     f"published ports {ports!r} do not include 5432/tcp on 127.0.0.1:{url_port}"),
                ]
                reason = next((msg for passed, msg in checks if not passed), "")
                ok = reason == ""
    except (OSError, ValueError) as error:
        reason = f"provenance check raised {type(error).__name__}"
        ok = False
    _verified["ci"] = ok
    _verified["reason"] = reason
    return ok


def _ci_database_port() -> int | None:
    """The loopback port of the CI test database named in TEST_DATABASE_URL, on CI only, and only once the container is verified."""
    if not _ci_context() or not _ci_container_verified():
        return None
    return int(_env("TEST_DATABASE_PORT") or 0) or None


def _pytest_master_ports() -> set[int]:
    """Loopback ports the pytest master process itself listens on (its own sockets only, not its children's), for the master
    ancestors of this process. A worker's status client reaches the master's status server and nothing else of the master's."""
    ports: set[int] = set()
    for pid in _pytest_ancestors():
        ports |= _listening_own(pid)
    return ports


def _status_client_caller() -> bool:
    """True when the connect is made by pytest-rerunfailures' status client (ClientStatusDB.__init__), the only caller allowed
    to reach a pytest master's loopback status socket."""
    frame = sys._getframe()
    while frame is not None:
        code = frame.f_code
        if (code.co_name == "__init__" and os.path.basename(code.co_filename) == "pytest_rerunfailures.py"
                and type(frame.f_locals.get("self")).__name__ == "ClientStatusDB"):
            return True
        frame = frame.f_back
    return False


def _check_address(sock, address) -> None:
    family = getattr(sock, "family", None)
    if family == getattr(socket, "AF_UNIX", object()):
        path = os.fsdecode(address) if address else ""
        if path.startswith(tempfile.gettempdir() + os.sep):
            return
        raise BlockedInTests(f"test isolation: Unix socket {path!r} is outside the temporary directory")
    if family not in (socket.AF_INET, socket.AF_INET6):
        return
    host, port = str(address[0]), int(address[1])
    if host.startswith(_LOOPBACK):
        if port in _listening_here():
            return
        # The xdist worker's status client reaches its pytest master's status socket, and nothing else under a pytest process.
        if _status_client_caller() and port in _pytest_master_ports():
            return
        if port == _ci_database_port():
            return
    raise BlockedInTests(f"test isolation: connection to {host}:{port} is not a server started by this test run")


def _check_path(path) -> None:
    if not isinstance(path, (str, bytes, os.PathLike)):
        return
    full = os.path.abspath(os.fsdecode(path))
    if any(full == root or full.startswith(root + os.sep) for root in _LIVE_STATE):
        raise BlockedInTests(f"test isolation: {full} is live state on this host")


def _psql_script_ok(script: str) -> bool:
    """`sh -c` is allowed only for one psql command, as the WP11 harness runs it: no other command, no chaining, no substitution."""
    body = script.replace("2>&1", "")
    return script.startswith("psql -U postgres -d ") and not re.search(r"[;&|`$<>\\\n()]", body)


_PSQL_FLAGS = frozenset({"-X", "-q", "-A", "-t"})
_PSQL_VALUES = frozenset({"-U", "-d", "-c"})
_PSQL_SETTINGS = frozenset({"ON_ERROR_STOP=1", "VERBOSITY=verbose"})
_DB_NAME = re.compile(r"[A-Za-z0-9_]+")


def _psql_args_ok(args) -> bool:
    """psql options the database tests use, and nothing else: no -h, -p, -f, -o, -L; no psql meta-command in -c."""
    i = 0
    while i < len(args):
        token = args[i]
        if token in _PSQL_FLAGS:
            i += 1
        elif token == "-v" and i + 1 < len(args) and args[i + 1] in _PSQL_SETTINGS:
            i += 2
        elif token in _PSQL_VALUES and i + 1 < len(args):
            value = args[i + 1]
            if value.startswith("-") or (token == "-c" and value.lstrip().startswith("\\")):
                return False
            i += 2
        else:
            return False
    return True


def _ci_exec_allowed(argv, name) -> bool:
    """`docker exec [-i] <name> psql ...` with the allowed options, `docker exec [-i] <name> createdb -U postgres <db>`, and
    `docker exec [-i] <name> sh -c "psql ..."` (one psql command only)."""
    if argv[:2] != ["docker", "exec"]:
        return False
    rest = argv[2:]
    if rest[:1] == ["-i"]:
        rest = rest[1:]
    if not rest or rest[0] != name or len(rest) < 2:
        return False
    cmd = rest[1:]
    if cmd[0] == "psql":
        return _psql_args_ok(cmd[1:])
    if cmd[0] == "createdb":
        return len(cmd) == 4 and cmd[1:3] == ["-U", "postgres"] and _DB_NAME.fullmatch(cmd[3]) is not None
    return len(cmd) == 3 and cmd[0] == "sh" and cmd[1] == "-c" and _psql_script_ok(cmd[2])


def _ci_host_psql_allowed(words) -> bool:
    """Host psql against the CI test database only: the passwordless loopback DSN captured at install, the exact flags the
    migration test uses, and an SQL file inside this repository, with the container verified."""
    if not _ci_context() or not words:
        return False
    argv = [os.path.basename(os.fsdecode(words[0]))] + [os.fsdecode(w) for w in words[1:]]
    dsn = _db_url()
    if len(argv) != 7 or argv[0] != "psql" or not dsn or argv[1] != dsn:
        return False
    if argv[2:6] != ["-v", "ON_ERROR_STOP=1", "-q", "-f"]:
        return False
    path = os.path.realpath(argv[6])
    return path.startswith(_REPO_ROOT + os.sep) and os.path.isfile(path) and _ci_container_verified()


def _docker_redirected(env) -> bool:
    """A docker call that would talk to another daemon or context (DOCKER_HOST, DOCKER_CONTEXT) is refused."""
    names = ("DOCKER_HOST", "DOCKER_CONTEXT")
    if any(os.environ.get(n) for n in names):
        return True
    return bool(env) and any(n in env for n in names)


def _ci_docker_allowed(words) -> bool:
    """Docker operations the CI database tests need, on CI, against the one verified container: the read-only inspect that
    verifies it, and psql/createdb inside it (directly, or as one psql command under sh -c). Nothing else is permitted."""
    if not _ci_context() or not words:
        return False
    argv = [os.path.basename(os.fsdecode(words[0]))] + [os.fsdecode(w) for w in words[1:]]
    name = _env("INTEL_TEST_PG_CONTAINER")
    if _CI_CONTAINER.fullmatch(name) is None:
        return False
    if argv == ["docker", "inspect", "--format", _INSPECT_FORMAT, name]:
        return True
    return _ci_exec_allowed(argv, name) and _ci_container_verified()


def _hook(event: str, args) -> None:
    if event in _FILE_EVENTS:
        for path in args[:2] if event in ("os.rename", "os.link", "os.symlink") else args[:1]:
            _check_path(path)
        return
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        if args[1] is not None:
            _check_address(args[0], args[1])
    elif event == "subprocess.Popen":
        executable, argv = args[0], args[1]
        words = [argv] if isinstance(argv, (str, bytes)) else list(argv or [])
        first = os.path.basename(os.fsdecode(words[0]).split()[0]) if words else ""
        if first == "docker" and _docker_redirected(args[3] if len(args) > 3 else None):
            raise BlockedInTests("test isolation: docker is redirected to another daemon or context (refused)")
        if _ci_docker_allowed(words) or _ci_host_psql_allowed(words):
            return
        if first in _TOOLS or os.path.basename(os.fsdecode(executable or "")) in _TOOLS:
            detail = ""
            if first == "docker" and _ci_context():
                detail = f" (CI container provenance: {_verified.get('reason', 'not checked')})"
            raise BlockedInTests(f"test isolation: {first or executable} may reach a live service{detail}")
    elif event == "os.system":
        words = os.fsdecode(args[0]).split()
        if words and os.path.basename(words[0]) in _TOOLS:
            raise BlockedInTests(f"test isolation: {words[0]} may reach a live service")


def _private_network() -> bool:
    """Move into a new network namespace and bring its loopback up. False where not permitted (CI runs unprivileged)."""
    if not hasattr(os, "unshare") or os.geteuid() != 0:
        return False
    import fcntl
    try:
        os.unshare(os.CLONE_NEWNET)
    except OSError:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        request = struct.pack("16sH14x", b"lo", 0x1 | 0x40)          # IFF_UP | IFF_RUNNING
        fcntl.ioctl(s.fileno(), 0x8914, request)                     # SIOCSIFFLAGS
    return True


# Values the provenance checks need, captured before any test runs. install() removes TEST_DATABASE_URL (it matches the secret
# pattern), and some tests run inside os.environ cleared with mock.patch.dict(..., clear=True). A test cannot therefore switch the
# guard's CI decision off. Only these non-secret markers and the database URL's port are used; no credential is kept.
_CAPTURE_NAMES = ("CI", "GITHUB_ACTIONS", "RUNNER_ENVIRONMENT", "INTEL_TEST_PG_CONTAINER", "TEST_DATABASE_URL")
# Provenance is a read-only snapshot taken once, at install(). Nothing read from the environment later can establish or extend
# CI authority. Only non-secret markers are kept, and the database DSN only on CI, only when it is passwordless loopback.
_PROVENANCE = MappingProxyType({})
_INSTALLED = False
_CI_KEYS = ("CI", "GITHUB_ACTIONS", "RUNNER_ENVIRONMENT", "INTEL_TEST_PG_CONTAINER")
_REPO_ROOT = os.path.dirname(os.path.realpath(__file__))


def _passwordless_loopback(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme.startswith("postgres") and parts.hostname == "127.0.0.1" and parts.password is None and parts.port is not None


def _env(name: str) -> str:
    return _PROVENANCE.get(name, "")


def _db_url() -> str:
    return _env("TEST_DATABASE_URL")


def install() -> bool:
    global _PROVENANCE, _INSTALLED
    if _INSTALLED:
        return False                                  # one-shot: a later call cannot re-snapshot the environment
    _INSTALLED = True
    dsn = os.environ.get("TEST_DATABASE_URL", "")
    on_ci = os.environ.get("CI") == "true" and os.environ.get("GITHUB_ACTIONS") == "true"
    keep_dsn = on_ci and _passwordless_loopback(dsn)  # the CI test database's own DSN: no credential, so it stays readable
    values = {name: os.environ.get(name, "") for name in _CI_KEYS}
    values["TEST_DATABASE_URL"] = dsn if keep_dsn else ""
    values["TEST_DATABASE_PORT"] = str(urllib.parse.urlsplit(dsn).port) if keep_dsn else ""
    _PROVENANCE = MappingProxyType(values)
    for name in [n for n in os.environ if _SECRET.search(n) and not (n == "TEST_DATABASE_URL" and keep_dsn)]:
        del os.environ[name]
    os.environ["MODEL_ROUTER_URL"] = os.environ["ROUTER_URL"] = CLOSED
    isolated = _private_network()
    sys.addaudithook(_hook)
    return isolated


PRIVATE_NETWORK = install()
