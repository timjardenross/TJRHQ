"""Replay captured PDB agent stage prompts at different reasoning levels, to compare quality, verification outcome, latency and cost before any
reduction is adopted. Talks to the router's root-only replay endpoint (it re-sends a prompt the router itself kept, by sha256; enabled only while
PDB_AGENT_REPLAY_ENABLED=1 in the router's environment); the router books each call in the spend ledger and applies the monthly ceiling. No key is
read here. Usage: replay_reasoning.py label=sha256 ... --levels low,medium [--out file.json]"""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

URL = "http://127.0.0.1:8891/api/model/pdb-agent-replay"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("prompts", nargs="+")
    ap.add_argument("--levels", default="low,medium")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    results = []
    for item in args.prompts:
        label, sha = item.split("=", 1)
        for level in args.levels.split(","):
            request = urllib.request.Request(URL, data=json.dumps({"sha": sha, "thinking_level": level}).encode(), headers={"Content-Type": "application/json"})
            started = time.monotonic()
            try:
                with urllib.request.urlopen(request, timeout=600) as resp:  # nosec B310 - fixed local router address
                    data = json.load(resp)
            except Exception as exc:  # noqa: BLE001 - reported, never retried
                results.append({"label": label, "level": level, "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
                continue
            results.append({"label": label, "level": level, "seconds": data.get("seconds"), "wall": round(time.monotonic() - started, 1), "usd": data.get("usd_est"),
                            "thoughts": (data.get("token_info") or {}).get("thoughts_token_count"), "out_tokens": (data.get("token_info") or {}).get("eval_count"),
                            "reply": data.get("response", "")})
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=1), encoding="utf-8")
        Path(args.out).chmod(0o600)
    for r in results:
        print({k: v for k, v in r.items() if k != "reply"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
