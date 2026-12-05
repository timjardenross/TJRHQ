#!/usr/bin/env python3
"""Shared request checks for the local REST front (rest_proxy.py) and router (router.py).

resolve(raw_target) decodes the request path ONCE, segment by segment (so an encoded slash cannot become a separator), lower-cases
the decoded names, and refuses anything ambiguous: a bad escape, a second layer of encoding (a '%' left after the one decode),
an encoded or literal dot segment, an empty segment, a control character or non-ASCII byte. Routing then uses only the canonical
name it produced; the raw path is never matched.

verify_local_token(token, secret) accepts only a token minted by mint_token.py: HS256 over the local signing secret, a role of
intel_app or intel_read, and an unexpired exp. Nothing else (the platform's hosted key, anon, a portal user token) is accepted.
"""
import base64
import hashlib
import hmac
import json
import re
import time
import urllib.parse

PREFIX = ("rest", "v1")
ROLES = ("intel_app", "intel_read")
NAME = re.compile(r"^[a-z0-9_]{1,63}$")
ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
WRITE_METHODS = frozenset({"POST", "PATCH", "PUT", "DELETE"})


class Refused(Exception):
    def __init__(self, status: int, why: str):
        super().__init__(why)
        self.status, self.why = status, why


def _decode_segment(raw: str) -> str:
    if raw in ("", ".", ".."):
        raise Refused(400, "dot or empty segment")
    if ESCAPE.search(raw):
        raise Refused(400, "bad escape")
    if any(ord(c) < 0x21 or ord(c) > 0x7E for c in raw):
        raise Refused(400, "non-printable byte")
    try:
        text = urllib.parse.unquote(raw, errors="strict")
    except UnicodeDecodeError:
        raise Refused(400, "encoding")
    if "%" in text:
        raise Refused(400, "double encoding")
    if "/" in text or "\\" in text:
        raise Refused(400, "encoded separator")
    if text in (".", ".."):
        raise Refused(400, "encoded dot segment")
    if text == "":
        raise Refused(400, "empty segment")
    return text.lower()


def resolve(raw_target: str):
    """Return (kind, name, canonical_path, query). kind is 'local', 'hosted' or 'other'. Raises Refused."""
    path, _, query = raw_target.partition("?")
    if not path.startswith("/"):
        raise Refused(400, "not an origin-form path")
    raw_segments = path[1:].split("/")
    if raw_segments == [""]:
        raise Refused(404, "empty path")
    segments = [_decode_segment(s) for s in raw_segments]
    if tuple(segments[:2]) != PREFIX:
        # not a REST path: still checked above, forwarded to hosted unchanged by the router
        return "other", None, raw_target, query
    rest = segments[2:]
    if rest and rest[0] == "rpc":
        rest = rest[1:]
        kind_path = "rpc"
    else:
        kind_path = "table"
    if len(rest) != 1:
        raise Refused(400, "unexpected path depth")
    name = rest[0]
    if not NAME.match(name):
        raise Refused(400, "malformed name")
    canonical = "/rest/v1/" + ("rpc/" if kind_path == "rpc" else "") + name
    return None, name, canonical, query


def route(raw_target: str, local_names: frozenset):
    """Return ('local', canonical_target) or ('hosted', raw_target). Raises Refused for anything ambiguous."""
    kind, name, canonical, query = resolve(raw_target)
    if kind == "other":
        return "hosted", raw_target
    target = canonical + (f"?{query}" if query else "")
    return ("local", target) if name in local_names else ("hosted", raw_target)


def _b64d(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def verify_local_token(token: str, secret: bytes, now=None):
    """Return the role if token is a valid local service token, else None."""
    try:
        head_b64, body_b64, sig_b64 = token.split(".")
        header = json.loads(_b64d(head_b64))
        if header != {"alg": "HS256", "typ": "JWT"}:
            return None
        expected = hmac.new(secret, f"{head_b64}.{body_b64}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64d(sig_b64)):
            return None
        body = json.loads(_b64d(body_b64))
    except (ValueError, TypeError, UnicodeDecodeError):
        return None
    role = body.get("role")
    if role not in ROLES or not isinstance(body.get("exp"), int):
        return None
    if body["exp"] <= (time.time() if now is None else now):
        return None
    return role


def bearer(header_value) -> str:
    value = (header_value or "").strip()
    return value[7:].strip() if value[:7].lower() == "bearer " else ""


def refuses_write(role: str, method: str) -> bool:
    return role == "intel_read" and method in WRITE_METHODS
