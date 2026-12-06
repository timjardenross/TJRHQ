#!/usr/bin/env python3
"""Identity routing matrix: each service group's listener against its own credential, its own and foreign tables, read-only
tables, DELETE, an unknown credential, the anonymous credential, an unlisted route, and the hosted pass-through.
Run ONLY inside a wrapper child so the credential exists only in that process:
    run-with-infisical-bot.sh xo -- python3 -I routing_matrix.py /etc/tjrhq-local-rest/identities.json
Prints PASS/FAIL, case and status code only. Writes are empty batches ([]): no row changes. Exit 1 on any mismatch.
Store-down mode (local service stopped by the operator): routing_matrix.py <identities> store-down"""
import http.client
import json
import os
import sys
from pathlib import Path

IDENTITIES = Path(sys.argv[1] if len(sys.argv) > 1 else "/etc/tjrhq-local-rest/identities.json")
MODE = sys.argv[2] if len(sys.argv) > 2 else "matrix"
SERVICE = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
ANON = os.environ.get("SUPABASE_ANON_KEY", "")
UNKNOWN = "not-a-permitted-credential-for-matrix"


ROUTING_DIR = Path(os.environ.get("TJRHQ_ROUTING_DIR", "/etc/tjrhq"))


def local_token(group):
    """A group's own local caller token, read from its root-only routing file (values are never printed)."""
    path = ROUTING_DIR / f"intel-routing-{group}.env"
    for line in path.read_text().splitlines():
        if line.startswith("TJRHQ_LOCAL_CALLER="):
            return line.split("=", 1)[1]
    return None


def call(port, method, path, credential=None, body=None, local=None):
    headers = {"apikey": credential} if credential else {}
    if local is not None:
        headers["X-Intel-Caller"] = local
    payload = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        conn.request(method, path, body=payload, headers=headers)
        return conn.getresponse().status
    except OSError:
        return "conn-error"
    finally:
        conn.close()


def main() -> int:
    groups = json.loads(IDENTITIES.read_text())
    failures = total = 0

    def check(name, got, expected):
        nonlocal failures, total
        total += 1
        ok = got == expected if not callable(expected) else expected(got)
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'} | {name} | got {got} | expected {expected if not callable(expected) else 'not-refused'}")

    if MODE == "store-down":
        name, entry = next(iter(groups.items()))
        table = next(iter(entry["tables"]))
        check(f"{name}: authorised read while local store is down", call(entry["port"], "GET", f"/rest/v1/{table}?limit=1", SERVICE), 503)
        return 0 if failures == 0 else 1

    tables_of = {n: e["tables"] for n, e in groups.items()}
    for name, entry in groups.items():
        port, own = entry["port"], entry["tables"]
        token = local_token(name)
        other = next(n for n in groups if n != name)
        other_token = local_token(other)
        reads = sorted(t for t, ops in own.items() if "select" in ops)
        writes = sorted(t for t, ops in own.items() if "insert" in ops)
        read_only = sorted(t for t, ops in own.items() if "insert" not in ops and "update" not in ops)
        foreign = sorted({t for n2, t2 in tables_of.items() if n2 != name for t in t2 if t not in own})
        if reads:
            check(f"{name}: own table read", call(port, "GET", f"/rest/v1/{reads[0]}?limit=1", SERVICE, local=token), 200)
        if writes:
            check(f"{name}: own table write (empty batch)", call(port, "POST", f"/rest/v1/{writes[0]}", SERVICE, [], local=token), 201)
        if read_only:
            check(f"{name}: write to read-only own table refused", call(port, "POST", f"/rest/v1/{read_only[0]}", SERVICE, [], local=token), 403)
        if foreign:
            check(f"{name}: another group's table refused", call(port, "GET", f"/rest/v1/{foreign[0]}?limit=1", SERVICE, local=token), 403)
        check(f"{name}: DELETE refused", call(port, "DELETE", f"/rest/v1/{reads[0] if reads else foreign[0]}?id=eq.-1", SERVICE, local=token), 403)
        check(f"{name}: shared hosted credential alone refused (no local token)", call(port, "GET", f"/rest/v1/{reads[0]}?limit=1", SERVICE), 401)
        check(f"{name}: another group's local token refused at this listener", call(port, "GET", f"/rest/v1/{reads[0]}?limit=1", SERVICE, local=other_token), 401)
        check(f"{name}: anonymous credential refused (no anon identity)", call(port, "GET", f"/rest/v1/{reads[0]}?limit=1", ANON, local=token), 401)
        check(f"{name}: unknown credential refused", call(port, "GET", f"/rest/v1/{reads[0]}?limit=1", UNKNOWN, local=token), 401)
        check(f"{name}: no credential refused", call(port, "GET", f"/rest/v1/{reads[0]}?limit=1", None, local=token), 401)
        check(f"{name}: unlisted route refused", call(port, "GET", "/rest/v1/zz_matrix_unlisted?limit=1", SERVICE, local=token), 404)
        check(f"{name}: hosted pass-through reaches upstream", call(port, "GET", "/rest/v1/alert_sites?limit=1", SERVICE, local=token),
              lambda s: isinstance(s, int) and s not in (403, 404, 503))
    print(f"matrix: {total - failures}/{total} as expected")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
