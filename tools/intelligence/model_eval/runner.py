"""Run the benchmark against one endpoint. Refuses anything that is not a local model unless an evaluation is authorised.

Local baseline:   python -m tools.intelligence.model_eval.runner --model <local model> --out <file>
Hosted (only after the owner authorises it; key in OLLAMA_API_KEY, never on the command line):
  ... --base-url https://ollama.com --evaluation-authorised --model <name> --out <file> \
      --price-in <US$ per 1M> --price-out <US$ per 1M> --max-cost-usd <limit>

Only the built-in invented cases are sent. Requests go to the native /api/chat. A loopback address does not by itself mean local:
a signed-in Ollama server forwards cloud models, and other services listen on loopback, so the model must appear in /api/tags
as a local model. No proxy, no redirects.

A local run also has host safeguards (safeguards.py), checked before the first case and between cases: memory, swap, pressure,
load, the scheduler being active and the scheduled brief windows.
"""
import argparse
import ipaddress
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import safeguards
from .cases import build_cases
from .scoring import score

LOCAL_DEFAULT = "http://127.0.0.1:11434"
HOSTED_HOSTS = ("ollama.com",)
KEY_ENV = "OLLAMA_API_KEY"
STOP_STATUSES = (401, 402, 403, 429)


class Refused(Exception):
    """The run is not permitted. Nothing further is sent."""


@dataclass
class Limits:
    max_calls: int = 200
    max_input_tokens: int = 600_000
    max_output_tokens: int = 300_000
    max_wall_s: float = 3600
    max_cost_usd: float | None = None
    call_timeout_s: float = 300
    max_consecutive_errors: int = 3


def check_endpoint(base_url, authorised=False, api_key=None):
    """Return "local" or "hosted", or raise Refused."""
    url = urllib.parse.urlsplit(base_url)
    host = (url.hostname or "").lower()
    if url.scheme not in ("http", "https") or not host or url.username or url.password or url.query or url.fragment or url.path not in ("", "/"):
        raise Refused("the endpoint must be a plain http(s)://host[:port] address")
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if loopback:
        return "local"
    if not authorised or not api_key:
        raise Refused(f"{host} is not this machine: it needs --evaluation-authorised and a key in {KEY_ENV}")
    if url.scheme != "https" or host not in HOSTED_HOSTS or url.port not in (None, 443):
        raise Refused(f"an authorised evaluation may only use https to {', '.join(HOSTED_HOSTS)}")
    return "hosted"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_transport(method, url, headers, body, timeout):
    """(status, response headers, decoded JSON or None)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json", **headers}, method=method)
    try:
        with opener.open(request, timeout=timeout) as response:  # nosec B310 - scheme checked by check_endpoint
            return response.status, dict(response.headers), json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), None


def require_local_model(base, model, transport, timeout=20):
    if model.endswith("cloud"):
        raise Refused(f"{model} is a cloud model: a local server would forward it to a hosted service")
    status, _, data = transport("GET", base + "/api/tags", {}, None, timeout)
    entries = data.get("models") if status == 200 and isinstance(data, dict) else None
    entry = next((m for m in entries or [] if model in (m.get("name"), m.get("model"))), None)
    if entry is None or entry.get("remote_host") or entry.get("remote_model"):
        raise Refused(f"cannot confirm that {model} is held on this machine")


def estimate_tokens(case):
    """Deliberately high, so a limit is not overshot."""
    return (len(case["system"]) + len(case["user"])) // 3 + 50


def run(model, cases, *, base_url=LOCAL_DEFAULT, authorised=False, api_key=None, limits=None, price_in=None, price_out=None,
        repeats=1, think=None, headroom=4000, threads=None, transport=http_transport, emit=lambda row: None, clock=time.monotonic,
        guard=None):
    """Send cases one at a time. Returns a summary; every attempted call is passed to `emit`."""
    limits = limits or Limits()
    kind = check_endpoint(base_url, authorised, api_key)
    base = base_url.rstrip("/")
    priced = price_in is not None and price_out is not None
    if kind == "hosted" and not (priced and limits.max_cost_usd is not None):
        raise Refused("a hosted run needs both prices and a cost limit")
    if limits.max_cost_usd is not None and not priced:
        raise Refused("a cost limit needs both prices")
    def record(action, reasons):
        emit({"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "model": model, "safeguard": action, "reasons": reasons})

    if kind == "local":
        guard = guard or safeguards.Guard()                       # a hosted model puts no load on this machine
        if why := guard.check(limits.call_timeout_s, starting=True, record=record):
            raise Refused(f"host safeguard: {why}")
        require_local_model(base, model, transport)
    headers = {"Authorization": "Bearer " + api_key} if kind == "hosted" else {}

    def cost(tokens_in, tokens_out):
        return (tokens_in * price_in + tokens_out * price_out) / 1e6 if priced else 0.0

    total = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "errors": 0, "stopped": None}
    started, consecutive = clock(), 0
    for repeat in range(repeats):
        for case in cases:
            est_in, cap = estimate_tokens(case), case["max_output"] + headroom  # hidden reasoning counts as output
            if total["calls"] >= limits.max_calls:
                total["stopped"] = "max_calls"
            elif total["input_tokens"] + est_in > limits.max_input_tokens:
                total["stopped"] = "max_input_tokens"
            elif total["output_tokens"] + cap > limits.max_output_tokens:
                total["stopped"] = "max_output_tokens"
            elif clock() - started >= limits.max_wall_s:
                total["stopped"] = "max_wall_s"
            elif limits.max_cost_usd is not None and total["cost_usd"] + cost(est_in, cap) > limits.max_cost_usd:
                total["stopped"] = "max_cost_usd"
            if total["stopped"]:
                return total
            if kind == "local" and total["calls"] and (why := guard.check(limits.call_timeout_s, starting=False, record=record)):
                total["stopped"], total["reason"] = "safeguard", why
                return total
            options = {"temperature": 0, "seed": 1, "num_predict": cap}
            if kind == "local":
                options["num_ctx"] = max(4096, (est_in + cap) // 4096 * 4096 + 4096)
                if threads:
                    options["num_thread"] = threads                      # leave processors for the host's own work
            body = {"model": model, "stream": False, "options": options,
                    "messages": [{"role": "system", "content": case["system"]}, {"role": "user", "content": case["user"]}]}
            if think is not None:
                body["think"] = think
            before = clock()
            try:
                status, response_headers, data = transport("POST", base + "/api/chat", headers, body, limits.call_timeout_s)
                failure = None
            except (OSError, ValueError) as error:
                status, response_headers, data, failure = None, {}, None, type(error).__name__
            data = data if isinstance(data, dict) else {}
            used_in, used_out = data.get("prompt_eval_count"), data.get("eval_count")
            reported = isinstance(used_in, int) and isinstance(used_out, int)
            # Without a usage report (including a failed call, which may still be billed) charge the worst case.
            tokens_in, tokens_out = (used_in, used_out) if reported else (est_in, cap)
            total["calls"] += 1
            total["input_tokens"] += tokens_in
            total["output_tokens"] += tokens_out
            total["cost_usd"] += cost(tokens_in, tokens_out)
            row = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "endpoint": kind, "model": model, "served_model": data.get("model"),
                   "case": case["id"], "category": case["category"], "repeat": repeat, "status": status,
                   "latency_s": round(clock() - before, 3), "input_tokens": tokens_in, "output_tokens": tokens_out,
                   "cached_input_tokens": data.get("prompt_eval_cached_count"), "usage_reported": reported,
                   "total_duration_ns": data.get("total_duration"), "done_reason": data.get("done_reason"),
                   "estimated_cost_usd": round(cost(tokens_in, tokens_out), 6)}
            content = (data.get("message") or {}).get("content")
            if status == 200 and isinstance(content, str):
                consecutive = 0
                row["content"] = content
                row["score"] = score(case, content)
                emit(row)
                if kind == "hosted" and not reported:
                    total["stopped"] = "usage_not_reported"
                    return total
                continue
            consecutive += 1
            total["errors"] += 1
            row["error"] = failure or f"status_{status}"
            row["retry_after"] = response_headers.get("Retry-After")
            emit(row)
            if status in STOP_STATUSES:
                total["stopped"] = f"status_{status}"
            elif consecutive >= limits.max_consecutive_errors:
                total["stopped"] = "consecutive_errors"
            if total["stopped"]:
                return total
    return total


def main(argv=None, transport=http_transport):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", required=True)
    p.add_argument("--out", required=True, help="JSONL results file (appended); keep it outside the repository")
    p.add_argument("--base-url", default=LOCAL_DEFAULT)
    p.add_argument("--evaluation-authorised", action="store_true")
    p.add_argument("--category", action="append")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--think", choices=["true", "false"])
    p.add_argument("--threads", type=int, help="local only: processor threads the model may use")
    p.add_argument("--headroom", type=int, default=4000, help="output tokens allowed on top of each case's answer size, for reasoning")
    p.add_argument("--price-in", type=float)
    p.add_argument("--price-out", type=float)
    p.add_argument("--block", action="append", type=safeguards.parse_window, default=[], metavar="HH:MM-HH:MM",
                   help="local only: a further Melbourne time window in which not to run")
    defaults = Limits()
    for name in ("max_calls", "max_input_tokens", "max_output_tokens", "max_wall_s", "max_cost_usd", "call_timeout_s"):
        p.add_argument("--" + name.replace("_", "-"), type=int if name.startswith(("max_calls", "max_input", "max_output")) else float,
                       default=getattr(defaults, name))
    a = p.parse_args(argv)
    cases = [c for c in build_cases() if not a.category or c["category"] in a.category]
    limits = Limits(a.max_calls, a.max_input_tokens, a.max_output_tokens, a.max_wall_s, a.max_cost_usd, a.call_timeout_s)

    def emit(row):
        with open(a.out, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

    try:
        total = run(a.model, cases, base_url=a.base_url, authorised=a.evaluation_authorised,
                    api_key=os.environ.get(KEY_ENV) if a.evaluation_authorised else None, limits=limits, price_in=a.price_in,
                    price_out=a.price_out, repeats=a.repeats, think=None if a.think is None else a.think == "true",
                    headroom=a.headroom, transport=transport, emit=emit, threads=a.threads,
                    guard=safeguards.Guard(windows=safeguards.BRIEF_WINDOWS + tuple(a.block)))
    except Refused as refusal:
        print("refused:", refusal)
        return 2
    print(json.dumps(total))
    return 1 if total["stopped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
