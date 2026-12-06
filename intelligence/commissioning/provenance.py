"""Proof that an approval came through the approval channel (flag ``PDB_P3_APPROVAL_PROVENANCE``, default OFF).

An approval is signed with a key held in the file ``PDB_P3_APPROVAL_KEY_FILE`` names (owner-only, at least 32 bytes). With the flag on,
a mandate without a good signature confers no authority, however it was written.

What this does NOT stop: the signature is symmetric, so every process that verifies (router, agent, XO) can also sign, and anyone who is
root on this host can read the key, unset the flags, edit the configuration or the ledger, or delete a closure line. It stops a process
without the key from creating authority by writing records or running the command line, and any change to a signed mandate."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat

from intelligence.commissioning import config
from intelligence.commissioning.config import Refused

FLAG = "PDB_P3_APPROVAL_PROVENANCE"
KEY_ENV = "PDB_P3_APPROVAL_KEY_FILE"
_UNSIGNED = ("at", "proof")                      # ``at`` is stamped by the register when the line is written


def required() -> bool:
    return config.flag(FLAG)


def _key() -> bytes:
    path = os.environ.get(KEY_ENV, "").strip()
    if not path:
        raise Refused("no approval key is configured: approvals cannot be made or checked")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid not in (0, os.geteuid()):
                raise Refused("the approval key file is not private to its owner")
            key = handle.read(4096).strip()
    except OSError as exc:
        raise Refused(f"the approval key cannot be read ({type(exc).__name__})") from None
    if len(key) < 32:
        raise Refused("the approval key is too short")
    return key


def _canonical(record: dict, keys=None) -> bytes:
    body = {k: v for k, v in record.items() if (k in keys if keys else k not in _UNSIGNED)}
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")


def sign(record: dict) -> str:
    return hmac.new(_key(), _canonical(record), hashlib.sha256).hexdigest()


def verify(record: dict) -> None:
    if not hmac.compare_digest(str(record.get("proof") or "").encode(), sign(record).encode()):
        raise Refused("this approval cannot be proved to have come through the approval channel: it confers no authority")


def terms_digest(proposal: dict, terms: tuple) -> str:
    """Short digest of the terms shown, so an answer is bound to what was read."""
    return hashlib.sha256(_canonical(proposal, ("id", *terms))).hexdigest()[:12]
