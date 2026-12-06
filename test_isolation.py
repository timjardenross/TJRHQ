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
    return os.environ.get("CI") == "true" and os.environ.get("GITHUB_ACTIONS") == "true"


def _ci_database_port() -> int | None:
    """The loopback port of the CI test database named in TEST_DATABASE_URL, on CI only."""
    if not _ci_context():
        return None
    url = urllib.parse.urlsplit(os.environ.get("TEST_DATABASE_URL", ""))
    return url.port if url.hostname == "127.0.0.1" else None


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
        # xdist workers connect to the controller pytest process that started them, and nothing else.
        if any(port in _listening_under(pid) for pid in _pytest_ancestors()):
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


def _ci_docker_exec_allowed(words) -> bool:
    """`docker exec <ci-intel-test-pg> ...` on CI, against the one CI-named container only. Everything else stays refused."""
    if not _ci_context() or not words:
        return False
    argv = [os.path.basename(os.fsdecode(words[0]))] + [os.fsdecode(w) for w in words[1:]]
    name = os.environ.get("INTEL_TEST_PG_CONTAINER", "")
    return (_CI_CONTAINER.fullmatch(name) is not None and len(argv) >= 3 and argv[:3] == ["docker", "exec", name])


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
        if _ci_docker_exec_allowed(words):
            return
        if first in _TOOLS or os.path.basename(os.fsdecode(executable or "")) in _TOOLS:
            raise BlockedInTests(f"test isolation: {first or executable} may reach a live service")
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


def install() -> bool:
    for name in [n for n in os.environ if _SECRET.search(n)]:
        del os.environ[name]
    os.environ["MODEL_ROUTER_URL"] = os.environ["ROUTER_URL"] = CLOSED
    isolated = _private_network()
    sys.addaudithook(_hook)
    return isolated


PRIVATE_NETWORK = install()
