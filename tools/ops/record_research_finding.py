"""Record what a piece of targeted research established, corrected or could not establish, on an investigation, so every later analytical cycle sees it.

Writes ONE case_note carrying research_findings to the investigation register, for an investigation that is already recorded (the briefs read every recorded
case and fail on one that is not in the transition register, so a new topic is first opened as an investigation by the normal route). The findings reach the analyst, challenger, reviser and verifier prompts as the 'research_findings' of ACCEPTED INVESTIGATIONS
(core/security/public_agent_route.accepted_investigations). Statuses: reported_unverified | not_substantiated | corrected | verified. A lead is never
recorded as verified without a primary source.
Usage: record_research_finding.py INV-ID --question "..." findings.json   (findings.json: a list of {claim,status,finding,limits,as_of})"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

STATUSES = {"reported_unverified", "not_substantiated", "corrected", "verified"}


def record(directory: Path, inv_id: str, question: str, findings: list[dict], actor: str = "pdb") -> str:
    if not inv_id.startswith("INV-"):
        raise SystemExit("investigation id must start with INV-")
    clean = [{k: str(f.get(k) or "")[:500] for k in ("claim", "status", "finding", "limits", "as_of")} for f in findings]
    if not clean or any(f["status"] not in STATUSES or not f["claim"] or not f["finding"] for f in clean):
        raise SystemExit(f"each finding needs claim, finding and a status in {sorted(STATUSES)}")
    known = directory / "investigations.jsonl"
    if not known.exists() or f'"id": "{inv_id}"' not in known.read_text(encoding="utf-8"):
        raise SystemExit(f"{inv_id} is not a recorded investigation (it must be in investigations.jsonl: the briefs read every recorded case and fail on a stranger)")
    path = directory / "register.jsonl"
    existing = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    if question and not any(r.get("type") == "case" and r.get("id") == inv_id for r in existing):
        rows.append({"at": now, "type": "case", "id": inv_id, "question": question, "actor": actor, "explanations": [], "evidence_wanted": "", "review_by": ""})
    rows.append({"at": now, "type": "case_note", "id": inv_id, "run_date": now[:10], "actor": actor, "research_findings": clean})
    with path.open("a", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return f"{inv_id}: {len(clean)} finding(s) recorded"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("inv_id")
    ap.add_argument("findings")
    ap.add_argument("--question", default="")
    args = ap.parse_args()
    directory = Path(os.environ.get("INTEL_INVESTIGATIONS_DIR") or "/var/lib/tjrhq/investigations")
    print(record(directory, args.inv_id, args.question, json.loads(Path(args.findings).read_text(encoding="utf-8"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
