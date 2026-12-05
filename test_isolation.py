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

CLOSED = "http://127.0.0.1:9"
_SECRET = re.compile(r"(_KEY|_TOKEN|_SECRET|_PASSWORD|_DSN|DB_URL|DATABASE_URL|SERVICE_ROLE|CREDENTIALS?|_WEBHOOK_URL)", re.IGNORECASE)
_TOOLS = frozenset({"curl", "wget", "docker", "psql", "pg_dump", "pg_restore", "infisical", "run-with-infisical.sh", "systemctl", "rclone", "restic",
                    "ssh", "scp", "nc", "ncat", "telnet", "nsenter"})
_LIVE_STATE = ("/var/lib/tjrhq", "/var/lib/tjrhq-intel", "/var/lib/tjrhq-coordination")
_FILE_EVENTS = frozenset({"open", "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.truncate", "os.link", "os.symlink", "sqlite3.connect"})
_LOOPBACK = ("127.", "::1", "::ffff:127.", "localhost", "0.0.0.0")  # nosec B104 - addresses to match, nothing is bound


class BlockedInTests(PermissionError):
    """A test tried to reach something outside itself."""


def _listening_here() -> set[int]:
    """Ports in LISTEN state owned by this process or its descendants."""
    inodes: set[str] = set()
    pids, todo = set(), [os.getpid()]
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
    for table in ("/proc/self/net/tcp", "/proc/self/net/tcp6"):
        try:
            with open(table) as fh:
                for line in fh.read().splitlines()[1:]:
                    parts = line.split()
                    if parts[3] == "0A" and parts[9] in inodes:
                        ports.add(int(parts[1].rsplit(":", 1)[1], 16))
        except OSError:
            continue
    return ports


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
    if host.startswith(_LOOPBACK) and port in _listening_here():
        return
    raise BlockedInTests(f"test isolation: connection to {host}:{port} is not a server started by this test run")


def _check_path(path) -> None:
    if not isinstance(path, (str, bytes, os.PathLike)):
        return
    full = os.path.abspath(os.fsdecode(path))
    if any(full == root or full.startswith(root + os.sep) for root in _LIVE_STATE):
        raise BlockedInTests(f"test isolation: {full} is live state on this host")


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
