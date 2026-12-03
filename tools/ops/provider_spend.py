"""Month-to-date provider consumption from the router's ledger: free versus paid, by task, model, credential NAME and tier, against the delegated
ceiling. Usage: python3 tools/ops/provider_spend.py [ledger path]. Prints no credential values."""
import json
import os
import sys
from pathlib import Path

path = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PROVIDER_SPEND_FILE", "/var/lib/tjrhq/provider-spend.json"))
ceiling = float(os.environ.get("GEMINI_MONTHLY_CEILING_USD", "15"))
try:
    data = json.loads(path.read_text(encoding="utf-8"))
except (OSError, ValueError):
    sys.exit(f"no ledger at {path}")
paid, free = float(data.get("paid_usd", 0)), float(data.get("free_usd", 0))
print(f"{data.get('month')}: paid US${paid:.2f} of US${ceiling:.2f} ceiling ({100 * paid / ceiling:.0f}%), free-tier consumption US${free:.2f} at list price "
      f"(saved), {data.get('calls', 0)} booked calls since the ledger began; seeded from earlier runs: US${data.get('seeded_from_runs_usd', 0):.2f}")
for purpose, row in sorted((data.get("by_purpose") or {}).items()):
    print(f"  purpose {purpose:8} {row.get('calls', 0):4} calls  paid US${row.get('paid_usd', 0):.3f}  free US${row.get('free_usd', 0):.3f}   "
          "(seeded earlier-run spend is not split by purpose)")
for key, row in sorted(data.get("by", {}).items(), key=lambda kv: -kv[1]["usd"]):
    task, model, credential, tier = key.split("|")
    print(f"  {tier:4} {row.get('purpose', '?'):8} {task:24} {model:24} {credential:34} {row['calls']:4} calls  US${row['usd']:.3f}")
