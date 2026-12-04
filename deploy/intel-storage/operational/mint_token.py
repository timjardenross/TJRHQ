#!/usr/bin/env python3
"""Mint a local service token. mint_token.py <role> <file holding the signing secret> [days]. Prints the token only."""
import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def mint(role: str, secret: str, days: int = 365) -> str:
    if role not in ("intel_app", "intel_read"):
        raise SystemExit("only the two local service roles can be named")
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64(json.dumps({"role": role, "exp": int(time.time()) + days * 86400}).encode())
    return f"{head}.{body}." + b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())


if __name__ == "__main__":
    print(mint(sys.argv[1], Path(sys.argv[2]).read_text().strip(), int(sys.argv[3]) if len(sys.argv) > 3 else 365))
