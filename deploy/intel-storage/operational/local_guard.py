#!/usr/bin/env python3
"""Shared request checks for the local REST front (rest_proxy.py) and router (router.py). Fail closed: anything not explicitly
permitted is refused.

check_method: only GET, HEAD, POST, PATCH and DELETE exist on this path; every other method (PUT, OPTIONS, TRACE, CONNECT, unknown
verbs) is refused with 405 before the body is read.

resolve(raw_target) decodes the request path ONCE, segment by segment (so an encoded slash cannot become a separator), lower-cases
the decoded names, and refuses anything ambiguous: a bad escape, a second layer of encoding (a '%' left after the one decode),
an encoded or literal dot segment, an empty segment, a control character or non-ASCII byte. Routing then uses only the canonical
path it produced; the raw path is never matched.

route(raw_target, method, local_names, hosted_routes) returns ('local', target) for a local /rest/v1 name, ('hosted', target) only
for a canonical path listed in hosted_routes (the explicit permitted list, hosted_routes.txt), and refuses everything else with
404. There is no fallback from an unknown name to hosted.

load_hosted_routes(text, local_names) parses hosted_routes.txt and refuses the configuration if an entry is malformed or names a
local table or function (the same name must never be owned by both stores).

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

from note_eligibility import NOTE_FIELDS, NOTES_ELIGIBLE_NAME, decide

PREFIX = ("rest", "v1")
ROLES = ("intel_app", "intel_read")
METHODS = frozenset({"GET", "HEAD", "POST", "PATCH", "DELETE"})
NAME = re.compile(r"^[a-z0-9_]{1,63}$")
OTHER_SEGMENT = re.compile(r"^[a-z0-9_\-]{1,63}$")
ROUTE_ENTRY = re.compile(r"^/[a-z0-9_\-]+(?:/[a-z0-9_\-]+)*$")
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
    """Return (kind, name, canonical_path, query). kind is 'rest' (a /rest/v1 table or rpc name) or 'other' (any other path,
    canonical as decoded and lower-cased, e.g. /auth/v1/token). Raises Refused for anything ambiguous or malformed."""
    path, _, query = raw_target.partition("?")
    if not path.startswith("/"):
        raise Refused(400, "not an origin-form path")
    raw_segments = path[1:].split("/")
    if raw_segments == [""]:
        raise Refused(404, "empty path")
    segments = [_decode_segment(s) for s in raw_segments]
    if tuple(segments[:2]) != PREFIX:
        if not all(OTHER_SEGMENT.match(s) for s in segments):
            raise Refused(400, "malformed path")
        return "other", None, "/" + "/".join(segments), query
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
    return "rest", name, canonical, query


def route(raw_target: str, method: str, local_names: frozenset, hosted_routes: frozenset = frozenset()):
    """Return ('local', target) or ('hosted', target). target is the canonical path plus the original query. Raises Refused."""
    if method not in METHODS:
        raise Refused(405, "method not allowed")
    kind, name, canonical, query = resolve(raw_target)
    target = canonical + (f"?{query}" if query else "")
    if kind == "rest" and name in local_names:
        return "local", target
    if canonical in hosted_routes:
        return "hosted", target
    raise Refused(404, "not a permitted route")


def load_hosted_routes(text: str, local_names: frozenset) -> frozenset:
    """Parse hosted_routes.txt: one canonical path per line (/rest/v1/<name>, /rest/v1/rpc/<name> or /auth/v1/...), '#' comments.
    Raises ValueError for a malformed entry or an entry that names a local table or function."""
    routes = set()
    for line in text.splitlines():
        entry = line.split("#", 1)[0].strip()
        if not entry:
            continue
        if not ROUTE_ENTRY.match(entry):
            raise ValueError(f"malformed hosted route entry: {entry!r}")
        if entry.startswith("/rest/v1/"):
            tail = entry[len("/rest/v1/"):].split("/")
            if tail[0] == "rpc":
                tail = tail[1:]
            if len(tail) != 1 or not NAME.match(tail[0]):
                raise ValueError(f"malformed hosted REST entry: {entry!r}")
            if tail[0] in local_names:
                raise ValueError(f"hosted route names a local table or function: {entry!r}")
        routes.add(entry)
    return frozenset(routes)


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


def refuses_note_write(name: str, method: str, body, prefer: str = "") -> bool:
    """Defence in depth for the local intelligence-notes interface (note_eligibility.py). Applies only to the eligible-notes name.

    DELETE is refused there (takedowns go through the ledger, not the front). POST must carry only eligible rows, and no upsert
    (merge-duplicates), because a partial upsert would keep the stored fields the body did not name. PATCH may not touch any field the
    eligibility rule reads. GET and HEAD are not writes. The database view's WITH CHECK OPTION is the backstop for anything missed.
    """
    if name != NOTES_ELIGIBLE_NAME or method in ("GET", "HEAD"):
        return False
    if method == "DELETE":
        return True
    if method not in ("POST", "PATCH"):
        return False
    try:
        doc = json.loads(body) if body else None
    except (ValueError, UnicodeDecodeError):
        return True
    if method == "PATCH":
        return not isinstance(doc, dict) or any(str(k).lower() in NOTE_FIELDS for k in doc)
    if "merge-duplicates" in (prefer or "").lower():
        return True
    rows = doc if isinstance(doc, list) else [doc]
    for row in rows:
        if not isinstance(row, dict):
            return True
        if decide({str(k).lower(): v for k, v in row.items()}) != "eligible":
            return True
    return not rows
