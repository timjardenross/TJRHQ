"""Replay captured PDB agent stage prompts at different reasoning levels, to compare quality, verification outcome, latency and cost before any
reduction is adopted. Uses the router module's own tiered call (so the ledger and the monthly ceiling apply) and the key held for the agent route;
the key lives in this process only and is never printed. One call per (prompt, level); no retries. Usage (under run-with-infisical.sh):
    replay_reasoning.py STAGE_LABEL=SHA256 ... --levels low,medium
Prompts are the owner-only files the router keeps under <agent dir>/prompts."""
import argparse
import importlib.util
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
HELD = ("http://127.0.0.1:8446/api/v3/secrets/raw/GEMINI_API_KEY?workspaceId=53c88035-a1eb-44b3-ab03-3d3a8899748c&environment=prod&secretPath=/providers-held")


def load_router():
    spec = importlib.util.spec_from_file_location("router_replay", REPO / "core" / "model-router" / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("prompts", nargs="+", help="label=sha256")
    ap.add_argument("--levels", default="low,medium")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    request = urllib.request.Request(HELD, headers={"Authorization": "Bearer " + os.environ["INFISICAL_TOKEN"]})
    with urllib.request.urlopen(request, timeout=20) as resp:  # nosec B310 - fixed local http URL (the secret store on this host)
        os.environ["PDB_AGENT_GEMINI_API_KEY"] = json.load(resp)["secret"]["secretValue"]
    app = load_router()
    folder = app._agent_route.agent_dir() / "prompts"
    results = []
    for item in args.prompts:
        label, sha = item.split("=", 1)
        prompt = (folder / f"{sha}.txt").read_text(encoding="utf-8")
        for level in args.levels.split(","):
            policy = {**app.TASK_POLICY["pdb-agent"], "thinking_level": level}
            started = time.monotonic()
            try:
                raw, tier, _env = app._gemini_call_tiered(policy["model"], prompt, 400, policy)
            except Exception as exc:  # noqa: BLE001 - a failed replay call is reported, never retried
                results.append({"label": label, "level": level, "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
                continue
            usage = raw.get("usageMetadata", {})
            info = {"prompt_eval_count": usage.get("promptTokenCount"), "eval_count": usage.get("candidatesTokenCount"),
                    "thoughts_token_count": usage.get("thoughtsTokenCount"), "model_version": raw.get("modelVersion")}
            usd = app._spend_add("pdb-agent-replay", "PDB_AGENT_GEMINI_API_KEY", tier, policy["model"], info)
            parts = ((raw.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts).strip()
            results.append({"label": label, "level": level, "seconds": round(time.monotonic() - started, 1), "usd": round(usd, 4),
                            "thoughts": info["thoughts_token_count"], "out_tokens": info["eval_count"], "reply": text})
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=1), encoding="utf-8")
        Path(args.out).chmod(0o600)
    for r in results:
        print({k: v for k, v in r.items() if k != "reply"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
