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


# --- caller authentication by credential digest (6 Dec decision, option A) -------------------------------------------------------
# The mixed units keep the hosted credential they already hold. The router never receives a hosted key as a secret it stores: it
# keeps only the SHA-256 digest of each permitted caller credential, with that caller's local scope. A matched caller is served
# locally with a freshly minted local token for the scoped role; its own credential is never sent to the local service.
# Hosted pass-through is unchanged: the caller's own credential goes to hosted, as before.

def credential_digest(credential: str) -> str:
    return hashlib.sha256(credential.encode("utf-8")).hexdigest()


def load_caller_scopes(text: str, local_names: frozenset) -> dict:
    """Parse caller-scopes.json: {"<sha256 hex>": {"name": str, "role": "intel_app"|"intel_read", "tables": [local names]}}.
    Raises ValueError for any malformed entry, an unknown role, or a table that is not a local name. Empty text means no callers."""
    if not text.strip():
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("caller scopes must be a JSON object")  # noqa: TRY004 - malformed config is a value error for callers
    scopes = {}
    for digest, entry in data.items():
        if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
            raise ValueError("caller digest must be 64 lowercase hex characters")
        if not isinstance(entry, dict) or entry.get("role") not in ROLES:
            raise ValueError("caller entry needs a role of intel_app or intel_read")
        tables = entry.get("tables")
        if not isinstance(tables, list) or not tables or not all(isinstance(t, str) for t in tables):
            raise ValueError("caller entry needs a non-empty list of table names")
        unknown = [t for t in tables if t not in local_names]
        if unknown:
            raise ValueError(f"caller scope names a non-local table: {unknown}")
        scopes[digest] = {"name": str(entry.get("name", "")), "role": entry["role"], "tables": frozenset(tables)}
    return scopes


def mint_local_token(role: str, secret: bytes, ttl: int = 300, now=None) -> str:
    """A short-lived local token for the router's own use (HS256, the same secret that PostgREST verifies)."""
    if role not in ROLES:
        raise TypeError("unknown role")
    b = lambda d: base64.urlsafe_b64encode(d).rstrip(b"=").decode()
    head = b(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    issued = int(time.time() if now is None else now)
    body = b(json.dumps({"role": role, "exp": issued + ttl}, separators=(",", ":")).encode())
    sig = hmac.new(secret, f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{b(sig)}"


def authorise_local(callers: dict, secret: bytes, authorization, apikey, table: str, method: str, now=None):
    """Return (role, token) for a LOCAL name, or raise Refused.
    1. A local token presented as the bearer is accepted as today (role from the token).
    2. Otherwise a credential (bearer or apikey) whose digest is in the caller map is matched; the table must be in its scope and
       a write needs intel_app. Unknown credentials are refused with 401. Nothing is forwarded to the local service but the token."""
    presented = bearer(authorization) or (apikey or "").strip()
    if not presented:
        raise Refused(401, "no credential")
    role = verify_local_token(bearer(authorization), secret, now)
    if role is not None:
        if refuses_write(role, method):
            raise Refused(403, "read role cannot write")
        return role, None
    entry = callers.get(credential_digest(presented))
    if entry is None:
        raise Refused(401, "unknown credential")
    if table not in entry["tables"]:
        raise Refused(403, "table outside this caller's scope")
    if refuses_write(entry["role"], method):
        raise Refused(403, "read scope cannot write")
    return entry["role"], mint_local_token(entry["role"], secret, now=now)
