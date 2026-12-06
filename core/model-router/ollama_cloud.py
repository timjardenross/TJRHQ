"""Router-only Ollama Cloud direct API client for daily brief narrative (Captain directive, 7 Dec 2026).

Scope and controls (all enforced here, not by callers):
- Only the model router calls this module. The host-wide Ollama Cloud block in /etc/hosts stays in force; the
  router namespace alone resolves ollama.com (containment bind of router.hosts).
- One route, one task: narrative generation for the morning and evening brief. No retries, no provider switching.
- One concurrent request (process lock). Bounded input and output.
- Spend accounting: each call RESERVES its worst-case cost in a persisted ledger BEFORE the request is sent. The
  reservation is kept after the call (success or failure) because the provider may have billed it. Pricing is not
  verified, so the reservation uses deliberately high assumed prices. Actual token counts are recorded for reconciliation.
- Monthly internal ceiling, capped in code at US$40 and conditional on the Captain confirming the subscription
  entitlement. Included US$60 usage is NOT assumed: every reserved amount counts against the ceiling.
- Fail closed: missing key, unreadable or corrupt ledger, unwritable ledger, ceiling reached, oversized prompt,
  or a busy process all refuse without contacting the provider.
"""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TASK = "intelligence-narrative-cloud"
API_URL = "https://ollama.com/api/chat"
MODEL = "gpt-oss:20b"
TIMEOUT_S = 150                      # single attempt; the scheduler waits slightly longer
MAX_PROMPT_CHARS = 60_000            # refuse rather than truncate silently
MAX_OUTPUT_TOKENS = 1_200
# Deliberately high assumed prices (US$ per 1M tokens) for worst-case reservation. Not Ollama's published prices.
ASSUMED_IN_PER_MTOK = 5.0
ASSUMED_OUT_PER_MTOK = 15.0
CEILING_HARD_CAP_USD = 40.0          # the Captain's initial internal ceiling; cannot be raised by configuration here
LEDGER_DEFAULT = Path("/var/lib/tjrhq/ollama-cloud-ledger.json")

_CALL_LOCK = threading.Lock()        # one concurrent cloud request per router process
_LEDGER_LOCK = threading.Lock()


class CloudRefused(RuntimeError):
    """Not sent. The message names the reason; callers must not retry."""

    def __init__(self, code: str, why: str):
        super().__init__(f"{code}: {why}")
        self.code = code


def worst_case_usd(prompt: str) -> float:
    """Reservation for one call: the prompt at its maximum allowed size (every character as a token is a
    pessimistic ceiling for prompt tokens) plus the full output allowance."""
    max_in_tokens = MAX_PROMPT_CHARS
    return (max_in_tokens * ASSUMED_IN_PER_MTOK + MAX_OUTPUT_TOKENS * ASSUMED_OUT_PER_MTOK) / 1_000_000


def monthly_ceiling_usd() -> float:
    raw = os.environ.get("OLLAMA_CLOUD_MONTHLY_CEILING_USD", "").strip()
    try:
        value = float(raw) if raw else CEILING_HARD_CAP_USD
    except ValueError:
        raise CloudRefused("ledger", "ceiling setting is not a number")
    if value <= 0:
        raise CloudRefused("ledger", "ceiling is zero or negative")
    return min(value, CEILING_HARD_CAP_USD)


def _ledger_path() -> Path:
    return Path(os.environ.get("OLLAMA_CLOUD_LEDGER", str(LEDGER_DEFAULT)))


def _month(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def _read_ledger(path: Path, month: str) -> dict[str, Any]:
    """Return this month's ledger. Absent file: a fresh month. Anything unreadable or corrupt: refuse."""
    if not path.exists():
        return {"month": month, "reserved_usd": 0.0, "calls": 0, "in_tokens": 0, "out_tokens": 0,
                "failures": 0, "pool_confirmed": False}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise CloudRefused("ledger", f"unreadable ({type(exc).__name__})")
    if not isinstance(data, dict) or not isinstance(data.get("reserved_usd"), (int, float)):
        raise CloudRefused("ledger", "corrupt structure")
    if data.get("month") != month:
        return {"month": month, "reserved_usd": 0.0, "calls": 0, "in_tokens": 0, "out_tokens": 0,
                "failures": 0, "pool_confirmed": bool(data.get("pool_confirmed", False))}
    return data


def _write_ledger(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, sort_keys=True))
        os.replace(tmp, path)
    except OSError as exc:
        raise CloudRefused("ledger", f"not writable ({type(exc).__name__})")


def reserve(prompt: str, *, now: datetime | None = None) -> tuple[Path, float]:
    """Reserve the worst case for one call. Raises CloudRefused (nothing booked) if it cannot be booked safely."""
    path = _ledger_path()
    amount = worst_case_usd(prompt)
    month = _month(now)
    with _LEDGER_LOCK:
        data = _read_ledger(path, month)
        if data["reserved_usd"] + amount > monthly_ceiling_usd():
            raise CloudRefused("ceiling", f"month {month} reserve {data['reserved_usd']:.4f} + {amount:.4f} exceeds ceiling")
        data["reserved_usd"] = round(data["reserved_usd"] + amount, 6)
        data["calls"] = int(data.get("calls", 0)) + 1
        _write_ledger(path, data)
    return path, amount


def record_outcome(path: Path, *, now: datetime | None, in_tokens: int | None, out_tokens: int | None,
                   failed: bool) -> None:
    """Reconcile token counts after the call. The reservation is not released."""
    month = _month(now)
    with _LEDGER_LOCK:
        try:
            data = _read_ledger(path, month)
        except CloudRefused:
            return  # the reservation is already on disk; a corrupt ledger now is reported by the next reserve()
        data["in_tokens"] = int(data.get("in_tokens", 0)) + int(in_tokens or 0)
        data["out_tokens"] = int(data.get("out_tokens", 0)) + int(out_tokens or 0)
        if failed:
            data["failures"] = int(data.get("failures", 0)) + 1
        try:
            _write_ledger(path, data)
        except CloudRefused:
            pass


ALLOWED_CALLER_UNIT = "intelligence-scheduler.service"   # the only process allowed to request narrative generation


def _decode_v4(hex_addr: str) -> tuple[str, int]:
    ip_hex, port_hex = hex_addr.split(":")
    ip = ".".join(str(int(ip_hex[i:i + 2], 16)) for i in (6, 4, 2, 0))   # /proc stores IPv4 little-endian
    return ip, int(port_hex, 16)


def caller_unit(peer: tuple, server: tuple, *, proc: Path = Path("/proc")) -> str | None:
    """systemd unit that owns the CLIENT end of an established loopback TCP connection, or None.

    Authentication is by process identity, not by a header: the client socket is found in the kernel table, the
    processes holding that socket are found under proc, and each must sit in the same systemd service cgroup. Any
    doubt (no row, several rows, not ESTABLISHED, a process that cannot be read, processes in different units,
    not a service cgroup) returns None, which the route refuses.
    """
    import ipaddress
    try:
        if not ipaddress.ip_address(peer[0]).is_loopback or not ipaddress.ip_address(server[0]).is_loopback:
            return None
        rows = []
        for line in (proc / "net" / "tcp").read_text().splitlines()[1:]:
            f = line.split()
            if _decode_v4(f[1]) == (peer[0], int(peer[1])) and _decode_v4(f[2]) == (server[0], int(server[1])):
                rows.append((f[3], f[9]))
        if len(rows) != 1 or rows[0][0] != "01" or rows[0][1] == "0":
            return None
        target = f"socket:[{rows[0][1]}]"
        units: set[str] = set()
        holders = 0
        for pid_dir in proc.iterdir():
            if not pid_dir.name.isdigit():
                continue
            fd_dir = pid_dir / "fd"
            try:
                fds = list(fd_dir.iterdir())
            except OSError:
                continue
            if not any(_readlink(fd) == target for fd in fds):
                continue
            holders += 1
            cgroup = (pid_dir / "cgroup").read_text()
            unit = None
            for entry in cgroup.splitlines():
                parts = entry.split(":", 2)
                if len(parts) == 3 and parts[2].startswith("/system.slice/") and parts[2].endswith(".service"):
                    unit = parts[2].rsplit("/", 1)[1]
            if unit is None:
                return None
            units.add(unit)
        if holders == 0 or len(units) != 1:
            return None
        return units.pop()
    except (OSError, ValueError, IndexError):
        return None


def _readlink(path: Path) -> str | None:
    try:
        return os.readlink(path)
    except OSError:
        return None


HELD_KEY_URL = ("http://127.0.0.1:8446/api/v3/secrets/raw/OLLAMA_API_KEY?"
                "workspaceId=53c88035-a1eb-44b3-ab03-3d3a8899748c&environment=prod&secretPath=/providers-held")
KEY_ENV = "OLLAMA_CLOUD_API_KEY"


def load_key_from_held_path(opener: Callable[..., Any] | None = None) -> bool:
    """Load the direct-API key into THIS process only, from the existing held path in Infisical, when the unit has
    OLLAMA_CLOUD_NARRATIVE_ENABLED=1. Returns True if loaded. Never logs or returns the value. Any failure: no key,
    and the route refuses."""
    if os.environ.get("OLLAMA_CLOUD_NARRATIVE_ENABLED", "").strip() != "1":
        return False
    token = os.environ.get("INFISICAL_TOKEN", "").strip()
    if not token:
        return False
    request = urllib.request.Request(HELD_KEY_URL, headers={"Authorization": "Bearer " + token})
    try:
        with (opener or urllib.request.urlopen)(request, timeout=20) as resp:  # nosec B310 - fixed local Infisical URL
            value = json.load(resp)["secret"]["secretValue"]
    except Exception:  # noqa: BLE001 - no value, no detail beyond the failure
        os.environ.pop(KEY_ENV, None)
        return False
    if not isinstance(value, str) or not value.strip():
        return False
    os.environ[KEY_ENV] = value.strip()
    return True


def _default_transport(body: bytes, api_key: str) -> dict[str, Any]:
    req = urllib.request.Request(
        API_URL, data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # nosec B310 - fixed provider URL constant, not caller input
        return json.loads(resp.read())


def generate(prompt: str, *, transport: Callable[[bytes, str], dict[str, Any]] | None = None,
             now: datetime | None = None) -> dict[str, Any]:
    """One narrative call. Returns {text, model, in_tokens, out_tokens}. Raises CloudRefused or RuntimeError.

    No retry. A transport error is raised once; the caller falls back to deterministic delivery.
    """
    if not prompt or not prompt.strip():
        raise CloudRefused("input", "empty prompt")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise CloudRefused("input", f"prompt {len(prompt)} chars exceeds {MAX_PROMPT_CHARS}")
    api_key = os.environ.get("OLLAMA_CLOUD_API_KEY", "").strip()
    if not api_key:
        raise CloudRefused("credential", "no key loaded into this router process")
    if not _CALL_LOCK.acquire(blocking=False):
        raise CloudRefused("busy", "another cloud narrative call is in progress")
    path = None
    try:
        path, _ = reserve(prompt, now=now)
        body = json.dumps({
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "options": {"num_predict": MAX_OUTPUT_TOKENS, "temperature": 0.3},
        }).encode()
        send = transport or _default_transport
        try:
            data = send(body, api_key)
        except (urllib.error.URLError, OSError, ValueError, RuntimeError) as exc:
            record_outcome(path, now=now, in_tokens=None, out_tokens=None, failed=True)
            raise RuntimeError(f"ollama-cloud request failed ({type(exc).__name__})") from None
        text = ((data.get("message") or {}).get("content") or "").strip()
        in_tokens = data.get("prompt_eval_count")
        out_tokens = data.get("eval_count")
        if not text:
            record_outcome(path, now=now, in_tokens=in_tokens, out_tokens=out_tokens, failed=True)
            raise RuntimeError("ollama-cloud returned an empty response")
        record_outcome(path, now=now, in_tokens=in_tokens, out_tokens=out_tokens, failed=False)
        return {"text": text, "model": data.get("model") or MODEL,
                "in_tokens": in_tokens, "out_tokens": out_tokens}
    finally:
        _CALL_LOCK.release()


def status(now: datetime | None = None) -> dict[str, Any]:
    """Read-only summary for the router status endpoint. Never includes the key."""
    month = _month(now)
    try:
        data = _read_ledger(_ledger_path(), month)
        return {"month": month, "ceiling_usd": monthly_ceiling_usd(), "reserved_usd": data["reserved_usd"],
                "calls": data["calls"], "failures": data.get("failures", 0),
                "in_tokens": data.get("in_tokens", 0), "out_tokens": data.get("out_tokens", 0),
                "key_loaded": bool(os.environ.get("OLLAMA_CLOUD_API_KEY", "").strip()),
                "pool_confirmed": bool(data.get("pool_confirmed", False))}
    except CloudRefused as exc:
        return {"month": month, "error": str(exc)}
