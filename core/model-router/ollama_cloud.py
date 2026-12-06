"""Router-only Ollama Cloud direct API client for daily brief narrative (Captain directive, 7 Dec 2026).

Account model (Captain confirmation, 7 Dec 2026): legacy Ollama Pro with SESSION and WEEKLY usage limits. Inference stops
when those limits are exhausted. Auto-reload is off. No additional expenditure is authorised. There is no US$ entitlement
assumed and no US$ ceiling here: the controls are request counts per window, a back-off after any usage-limit response,
and telemetry. The provider's own limit is the authority; this module only refuses earlier, never later.

Controls (enforced here, not by callers):
- Only the model router calls this module. The host-wide Ollama Cloud block in /etc/hosts stays in force; the router
  namespace alone resolves ollama.com (containment bind of router.hosts).
- Caller identity: only the intelligence-scheduler.service unit may request narrative (see caller_unit).
- One task: brief narrative. One attempt per narrative. No retries, no provider switching.
- One concurrent request per router process. Bounded input and output.
- Internal request limits per 5-hour session window and per 7-day window (hard caps in code, conservative for two
  narratives a day), persisted before each send.
- Any usage-limit response (HTTP 429, or 403 naming a usage limit) opens a back-off for the session window. While it is
  open, every narrative falls back to deterministic delivery with no request sent.
- Telemetry in the ledger: requests, failures, limit refusals, input and output tokens, per calendar month (UTC).
- Fail closed: missing key, unreadable or unwritable ledger, window limit, back-off, size, or busy all refuse before send.
"""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

TASK = "intelligence-narrative-cloud"
API_URL = "https://ollama.com/api/chat"
MODEL = "gpt-oss:20b"
TIMEOUT_S = 150                      # single attempt; the scheduler waits slightly longer
MAX_PROMPT_CHARS = 60_000            # refuse rather than truncate silently
MAX_OUTPUT_TOKENS = 1_200
SESSION_WINDOW = timedelta(hours=5)
WEEK_WINDOW = timedelta(days=7)
SESSION_MAX_REQUESTS = 4             # internal, per 5-hour window (two narratives a day needs at most one per window)
WEEK_MAX_REQUESTS = 14               # internal, per 7 days (exactly two narratives a day)
LEDGER_DEFAULT = Path("/var/lib/tjrhq/ollama-cloud-ledger.json")
LEDGER_KEEP = 400                    # request timestamps retained (older ones are outside every window)

_CALL_LOCK = threading.Lock()        # one concurrent cloud request per router process
_LEDGER_LOCK = threading.Lock()


class CloudRefused(RuntimeError):
    """Not sent. The message names the reason; callers must not retry."""

    def __init__(self, code: str, why: str):
        super().__init__(f"{code}: {why}")
        self.code = code


class UsageLimited(RuntimeError):
    """The provider reported a session or weekly usage limit. Raised by the transport; generate() opens a back-off."""


def _ledger_path() -> Path:
    return Path(os.environ.get("OLLAMA_CLOUD_LEDGER", str(LEDGER_DEFAULT)))


def _now(now: datetime | None = None) -> datetime:
    return now or datetime.now(timezone.utc)


def _month(now: datetime | None = None) -> str:
    return _now(now).strftime("%Y-%m")


def _empty(month: str) -> dict[str, Any]:
    return {"calls": [], "backoff_until": None, "backoff_reason": "",
            "telemetry": {"month": month, "requests": 0, "failures": 0, "limit_refusals": 0,
                          "in_tokens": 0, "out_tokens": 0}}


def _read_ledger(path: Path) -> dict[str, Any]:
    """Absent file: empty ledger. Anything unreadable or malformed: refuse (fail closed)."""
    if not path.exists():
        return _empty(_month())
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise CloudRefused("ledger", f"unreadable ({type(exc).__name__})")
    if not isinstance(data, dict) or not isinstance(data.get("calls"), list) or not isinstance(data.get("telemetry"), dict):
        raise CloudRefused("ledger", "corrupt structure")
    if not all(isinstance(t, (int, float)) for t in data["calls"]):
        raise CloudRefused("ledger", "corrupt call record")
    if data["telemetry"].get("month") != _month():
        data["telemetry"] = _empty(_month())["telemetry"]
    return data


def _write_ledger(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, sort_keys=True))
        os.replace(tmp, path)
    except OSError as exc:
        raise CloudRefused("ledger", f"not writable ({type(exc).__name__})")


def _window_count(calls: list[float], now: datetime, window: timedelta) -> int:
    start = (now - window).timestamp()
    return sum(1 for t in calls if t > start)


def reserve(*, now: datetime | None = None) -> Path:
    """Check back-off and window limits, then record this request BEFORE it is sent. Raises CloudRefused (nothing sent)."""
    path = _ledger_path()
    moment = _now(now)
    with _LEDGER_LOCK:
        data = _read_ledger(path)
        backoff = data.get("backoff_until")
        if backoff and float(backoff) > moment.timestamp():
            raise CloudRefused("limit", f"subscription limit back-off until {datetime.fromtimestamp(float(backoff), timezone.utc).isoformat()}")
        if _window_count(data["calls"], moment, SESSION_WINDOW) >= SESSION_MAX_REQUESTS:
            raise CloudRefused("limit", "internal 5-hour request limit reached")
        if _window_count(data["calls"], moment, WEEK_WINDOW) >= WEEK_MAX_REQUESTS:
            raise CloudRefused("limit", "internal weekly request limit reached")
        data["calls"] = (data["calls"] + [moment.timestamp()])[-LEDGER_KEEP:]
        data["telemetry"]["requests"] = int(data["telemetry"].get("requests", 0)) + 1
        _write_ledger(path, data)
    return path


def record_outcome(path: Path, *, now: datetime | None, in_tokens: int | None, out_tokens: int | None,
                   failed: bool, limited: bool = False) -> None:
    """Reconcile telemetry after the call. A usage-limit response opens the back-off for one session window."""
    moment = _now(now)
    with _LEDGER_LOCK:
        try:
            data = _read_ledger(path)
        except CloudRefused:
            return  # the request is already recorded before send; a corrupt ledger now fails closed at the next reserve()
        t = data["telemetry"]
        t["in_tokens"] = int(t.get("in_tokens", 0)) + int(in_tokens or 0)
        t["out_tokens"] = int(t.get("out_tokens", 0)) + int(out_tokens or 0)
        if failed:
            t["failures"] = int(t.get("failures", 0)) + 1
        if limited:
            t["limit_refusals"] = int(t.get("limit_refusals", 0)) + 1
            data["backoff_until"] = (moment + SESSION_WINDOW).timestamp()
            data["backoff_reason"] = "usage limit reported by provider"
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
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # nosec B310 - fixed provider URL constant, not caller input
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        text = ""
        try:
            text = exc.read(2000).decode("utf-8", "ignore").lower()
        except Exception:  # noqa: BLE001 - detail is only used to classify the refusal
            text = ""
        if exc.code == 429 or (exc.code == 403 and ("limit" in text or "usage" in text)):
            raise UsageLimited(f"provider usage limit (HTTP {exc.code})") from None
        raise


def generate(prompt: str, *, transport: Callable[[bytes, str], dict[str, Any]] | None = None,
             now: datetime | None = None) -> dict[str, Any]:
    """One narrative call. Returns {text, model, in_tokens, out_tokens}. Raises CloudRefused or RuntimeError.

    No retry. A transport error or usage limit is raised once; the caller falls back to deterministic delivery.
    """
    if not prompt or not prompt.strip():
        raise CloudRefused("input", "empty prompt")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise CloudRefused("input", f"prompt {len(prompt)} chars exceeds {MAX_PROMPT_CHARS}")
    api_key = os.environ.get(KEY_ENV, "").strip()
    if not api_key:
        raise CloudRefused("credential", "no key loaded into this router process")
    if not _CALL_LOCK.acquire(blocking=False):
        raise CloudRefused("busy", "another cloud narrative call is in progress")
    path = None
    try:
        path = reserve(now=now)
        body = json.dumps({
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "options": {"num_predict": MAX_OUTPUT_TOKENS, "temperature": 0.3},
        }).encode()
        send = transport or _default_transport
        try:
            data = send(body, api_key)
        except UsageLimited:
            record_outcome(path, now=now, in_tokens=None, out_tokens=None, failed=True, limited=True)
            raise CloudRefused("limit", "provider usage limit reached; deterministic fallback, back-off open") from None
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
    """Read-only summary for operators. Never includes the key."""
    moment = _now(now)
    try:
        data = _read_ledger(_ledger_path())
    except CloudRefused as exc:
        return {"error": str(exc)}
    calls = data["calls"]
    return {
        "session_requests_5h": _window_count(calls, moment, SESSION_WINDOW), "session_limit": SESSION_MAX_REQUESTS,
        "week_requests_7d": _window_count(calls, moment, WEEK_WINDOW), "week_limit": WEEK_MAX_REQUESTS,
        "backoff_until": data.get("backoff_until"), "backoff_reason": data.get("backoff_reason", ""),
        "telemetry": data["telemetry"],
        "key_loaded": bool(os.environ.get(KEY_ENV, "").strip()),
    }
