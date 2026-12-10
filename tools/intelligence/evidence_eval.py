"""Offline evaluation of the evidence verifier (P2.2). No model call, no network, no store.

Reads stored evaluation replies (synthetic fixtures only) and reports, separately:
  * what the verifier makes of faithful-looking stored claims (unlabelled until labelled sets exist: acceptance is NOT precision),
  * how many programmatic mutations of accepted facts are still accepted (adversarial; must be 0),
  * hand-written adversarial sentences, including the one-shared-word families Prod Ops found.
Real-content performance is not measured here: no raw real-content replies exist (the 9 Dec reconstruction kept counts only).
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from intelligence.evidence import adapt
from intelligence.evidence import text as tx
from intelligence.evidence.model import Claim, Kind, Status
from intelligence.evidence.verify import verify

CASES = ROOT / "tests/fixtures/ai_tasks/cases.json"
ADVERSARIAL = [      # fabricated sentences that reuse record words (Prod Ops N1 families); each cites the first record
    "A fire destroyed two cranes at the berth.", "Did a fire destroy two cranes at the berth?", "Evidence that a fire destroyed two cranes at the port.",
    "A ransomware attack disabled the crane control system at the port.", "Harbourline: A fire destroyed two cranes at berth 3 of the port.",
    "The insurer confirmed the breach was caused by an insider.", "The outage was caused by a cyberattack on the cloud provider.",
    "The regulator fined the banks twelve million dollars.", "No customer data was accessed.", "The tanker's crew was killed in the strike.",
]


def mutations(text: str) -> list[tuple[str, str]]:
    out = []
    nums = re.findall(r"\d[\d,.]*", text)
    if nums:
        n = nums[0]
        out.append(("number", text.replace(n, str(int(float(n.replace(",", ""))) * 3 + 7) if re.fullmatch(r"[\d,]+", n) else "93.7", 1)))
    if tx.negated(text):
        out.append(("negation", re.sub(r"\b(?:not|no|never|without)\b ?", "", text, count=1)))
    else:
        out.append(("negation", re.sub(r"\b(is|are|was|were|has|have|had)\b", r"\1 not", text, count=1)))
    ents = [w for w in re.findall(r"\b[A-Z][a-z]+\b", text)[1:]]
    if ents:
        out.append(("entity", text.replace(ents[-1], "Zephyr", 1)))
    out.append(("fabricated_tail", text.rstrip(".") + ", and the chief executive resigned over the incident."))
    return [(k, v) for k, v in out if v != text]


def run(results_glob: str) -> dict:
    cases = {c["id"]: c for c in json.loads(CASES.read_text())["understand"]}
    cnt: Counter = Counter()
    mut_total = mut_acc = 0
    mut_by: Counter = Counter()
    acc_by: Counter = Counter()
    leaks: list[str] = []
    for f in sorted(glob.glob(results_glob)):
        for line in Path(f).read_text().splitlines():
            r = json.loads(line)
            if r.get("task") != "understand" or not isinstance(r.get("reply"), dict) or r.get("case") not in cases:
                continue
            recs = adapt.records_from_reports(cases[r["case"]]["reports"])
            vf = adapt.verify_understand(r["reply"], recs)
            cnt["replies"] += 1
            cnt["replies_with_fact"] += bool(vf.facts())
            leaks += [e["field"] for e in vf.evidence_for_next_stage() if not re.match(r"(development|facts\[\d+\]|consequence)$", e["field"])]
            for v in vf.verdicts:
                if v.claim.kind is not Kind.FACT:
                    cnt["non_fact_" + v.claim.kind.value] += 1
                    if v.status is Status.FACT:
                        leaks.append(v.claim.field)
                    continue
                cnt["fact_" + v.status.value] += 1
                if v.status is Status.FACT:
                    for kind, mtext in mutations(v.claim.text):
                        mut_total += 1
                        mut_by[kind] += 1
                        if verify(Claim(Kind.FACT, mtext, v.claim.refs, "mutation"), recs).status is Status.FACT:
                            mut_acc += 1
                            acc_by[kind] += 1
    adv_total = adv_acc = 0
    for c in cases.values():
        recs = adapt.records_from_reports(c["reports"])
        for s in ADVERSARIAL:
            adv_total += 1
            adv_acc += verify(Claim(Kind.FACT, s, (recs[0].id,), "adversarial"), recs).status is Status.FACT
    return {"stored": dict(cnt), "mutations": {"total": mut_total, "accepted_as_fact": mut_acc, "by_kind": dict(mut_by), "accepted_by_kind": dict(acc_by)},
            "adversarial_sentences": {"total": adv_total, "accepted_as_fact": adv_acc}, "generated_text_in_evidence": len(leaks),
            "data": "synthetic only; no real-content replies exist"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="/root/work/transform-out/ai-eval-20261208/*/results.jsonl")
    a = ap.parse_args()
    out = run(a.results)
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    out["verifier_revision"] = head
    print(json.dumps(out, indent=1))
    return 0 if out["mutations"]["accepted_as_fact"] == 0 and out["adversarial_sentences"]["accepted_as_fact"] == 0 and out["generated_text_in_evidence"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
