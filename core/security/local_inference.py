"""Positive verification of local inference (8 Dec 2026, execution-boundary exceptions E2/E3).

A name or an address is not evidence of where a model runs: the local Ollama daemon forwards cloud models (any name,
including aliases made with `ollama cp`) to the provider's hosted service, and a private address can be another
machine. A target is verified local only when ALL hold:
- the base URL is plain http on a loopback host (127.0.0.0/8, ::1 or "localhost") with no path;
- the daemon's own /api/tags lists the model exactly once, with no remote_host/remote_model, and its weights are at
  least MIN_LOCAL_WEIGHTS_BYTES (cloud entries are a few hundred bytes);
- /api/show reports GGUF weights and no remote fields.
Anything else, including an unreachable daemon or unreadable metadata, is not verified local. Results are cached
briefly so a busy caller does not query the daemon per request; a refusal is never cached as success.
"""

from __future__ import annotations

import ipaddress
import json
import time
import urllib.request
from urllib.parse import urlparse

MIN_LOCAL_WEIGHTS_BYTES = 50_000_000
_CACHE_SECONDS = 300
_cache: dict[tuple[str, str], float] = {}


def loopback_url(base_url: str) -> bool:
    try:
        u = urlparse(base_url or "")
        host = (u.hostname or "").lower()
    except ValueError:
        return False
    if u.scheme != "http" or u.path not in ("", "/") or u.query or u.username or u.password:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _get(url: str, body: dict | None = None, timeout: float = 5.0) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - loopback-only URL checked by loopback_url()
        return json.load(resp)


def verified_local(base_url: str, model: str, *, fetch=_get, clock=time.monotonic) -> bool:
    model = (model or "").strip()
    if not model or "cloud" in model.lower() or not loopback_url(base_url):
        return False
    base = base_url.rstrip("/")
    key = (base, model)
    if clock() - _cache.get(key, -1e9) < _CACHE_SECONDS:
        return True
    try:
        entries = [m for m in fetch(f"{base}/api/tags").get("models", []) if m.get("name") == model or m.get("model") == model]
        if len(entries) != 1:
            return False
        e = entries[0]
        if e.get("remote_host") or e.get("remote_model") or int(e.get("size") or 0) < MIN_LOCAL_WEIGHTS_BYTES:
            return False
        show = fetch(f"{base}/api/show", {"model": model})
        if show.get("remote_host") or show.get("remote_model") or show.get("error"):
            return False
        if str((show.get("details") or {}).get("format", "")).lower() != "gguf":
            return False
    except Exception:  # noqa: BLE001 - unverifiable: not local
        return False
    _cache[key] = clock()
    return True
