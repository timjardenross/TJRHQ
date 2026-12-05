"""The guard itself: if these fail, no other test result can be trusted not to have touched a live service."""
import os
import socket
import subprocess  # nosec B404
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import test_isolation as guard


@pytest.mark.parametrize("address", [("127.0.0.1", 8891), ("localhost", 8891), ("127.0.0.1", 5432), ("192.0.2.1", 443)])
def test_no_connection_to_anything_the_run_did_not_start(address):
    with socket.socket() as s, pytest.raises(guard.BlockedInTests):
        s.connect(address)


def test_a_server_started_by_the_test_is_reachable():
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with socket.create_connection(server.server_address, timeout=5):
            pass
    finally:
        server.shutdown()
        server.server_close()


def test_unix_sockets_and_service_tools_are_refused():
    with socket.socket(socket.AF_UNIX) as s, pytest.raises(guard.BlockedInTests):
        s.connect("/var/run/docker.sock")
    with pytest.raises(guard.BlockedInTests):
        subprocess.run(["curl", "-s", "http://127.0.0.1:8891/"], check=False)  # nosec B603 B607


def test_credentials_removed_and_router_closed():
    assert os.environ["MODEL_ROUTER_URL"] == guard.CLOSED
    assert not [n for n in os.environ if n.endswith(("_API_KEY", "_BOT_TOKEN", "DB_URL")) and "test" not in os.environ[n].lower() and len(os.environ[n]) > 24]


def test_a_child_process_cannot_reach_the_host_where_the_namespace_is_available():
    if not guard.PRIVATE_NETWORK:
        pytest.skip("no private network namespace here (unprivileged runner)")
    code = "import socket\ntry:\n socket.create_connection(('127.0.0.1', 8891), timeout=3)\n print('REACHED')\nexcept OSError:\n print('blocked')"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "blocked"  # nosec B603


def test_a_local_server_stays_reachable_while_threads_come_and_go():
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stop = threading.Event()

    def churn():
        while not stop.is_set():
            worker = threading.Thread(target=int)
            worker.start()
            worker.join()
    noisy = threading.Thread(target=churn, daemon=True)
    noisy.start()
    try:
        for _ in range(200):
            assert server.server_address[1] in guard._listening_here()
    finally:
        stop.set()
        noisy.join()
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("path", ["/var/lib/tjrhq/agent/comparative/register.jsonl", "/var/lib/tjrhq/judgements/register.jsonl"])
def test_live_state_cannot_be_read_or_written(path):
    for mode in ("r", "a"):
        with pytest.raises(guard.BlockedInTests):
            open(path, mode).close()
