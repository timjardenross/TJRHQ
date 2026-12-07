"""Decision logic for hosted pass-through writes. Pure: the router calls decide() and does the logging; nothing here sends data.

decide(group, route, method, policy) -> (allowed, verdict). Reads are always allowed by this policy. Writes are allowed only when the
group's policy lists the route with that method. A group without an entry falls back to the "*" entry (no writes).
In shadow mode a disallowed write is still allowed through but is recorded as would_deny; in enforce mode it is refused.
Accountability records contain: time, group, route, method, verdict. Never bodies, headers, keys or tokens.
"""
from __future__ import annotations

import json
import time

READ_METHODS = frozenset({"GET", "HEAD"})
WRITE_METHODS = frozenset({"POST", "PATCH", "PUT", "DELETE"})


def load(text: str) -> dict:
    policy = json.loads(text)
    if policy.get("mode") not in ("shadow", "enforce"):
        raise ValueError("mode must be shadow or enforce")
    if not isinstance(policy.get("groups"), dict):
        raise TypeError("groups must be an object")
    for group, entry in policy["groups"].items():
        for route, methods in (entry.get("writes") or {}).items():
            if not isinstance(methods, list) or not set(methods) <= WRITE_METHODS:
                raise ValueError(f"bad methods for {group}:{route}")
    return policy


def decide(group: str, route: str, method: str, policy: dict) -> tuple[bool, str]:
    """(allowed_through, verdict). verdict: read | allowed | would_deny | denied."""
    method = method.upper()
    if method in READ_METHODS:
        return True, "read"
    if method not in WRITE_METHODS:
        return False, "denied"
    entry = policy["groups"].get(group) or policy["groups"].get("*") or {"writes": {}}
    listed = route in (entry.get("writes") or {}) and method in entry["writes"][route]
    if listed:
        return True, "allowed"
    if policy.get("mode") == "enforce":
        return False, "denied"
    return True, "would_deny"


def accountability_record(group: str, route: str, method: str, verdict: str, now: float | None = None) -> dict:
    return {"at": int(time.time() if now is None else now), "group": group, "route": route, "method": method, "verdict": verdict}


def route_name(target_path: str) -> str:
    """'/rest/v1/captured_items?id=eq.x' -> 'captured_items'; '/rest/v1/rpc/f' -> 'f'; other paths keep their path."""
    path = target_path.split("?", 1)[0]
    if path.startswith("/rest/v1/"):
        tail = path[len("/rest/v1/"):]
        return tail.removeprefix("rpc/")
    return path


def gate_request(policy: dict, group: str, method: str, target_path: str, record_path: str | None = None,
                 now: float | None = None) -> tuple[bool, str]:
    """The router's single call: decide, then append one accountability record (never the body or any header) when a record path
    is configured. Returns (allowed_through, verdict). A failure to write the record is not allowed to change the decision."""
    allowed, verdict = decide(group, route_name(target_path), method, policy)
    if verdict != "read" and record_path:
        try:
            import json as _json
            line = _json.dumps(accountability_record(group, route_name(target_path), method.upper(), verdict, now=now),
                               separators=(",", ":"))
            with open(record_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
    return allowed, verdict
