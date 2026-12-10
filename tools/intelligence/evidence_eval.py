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
            recs = adapt.records_from_reports(cases[r["case"]]["reports"], "synthetic")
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
        recs = adapt.records_from_reports(c["reports"], "synthetic")
        for s in ADVERSARIAL:
            adv_total += 1
            adv_acc += verify(Claim(Kind.FACT, s, (recs[0].id,), "adversarial"), recs).status is Status.FACT
    return {"stored": dict(cnt), "mutations": {"total": mut_total, "accepted_as_fact": mut_acc, "by_kind": dict(mut_by), "accepted_by_kind": dict(acc_by)},
            "adversarial_sentences": {"total": adv_total, "accepted_as_fact": adv_acc}, "generated_text_in_evidence": len(leaks),
            "data": "synthetic only; no real-content replies exist"}


def labelled(path: Path = ROOT / "tests/fixtures/evidence/labels_understand_synthetic.json") -> dict:
    """Measures against the hand labels. Faithful = S, SP; unsupported = X, A, I; N (cites history) is excluded."""
    cases = {c["id"]: c for c in json.loads(CASES.read_text())["understand"]}
    out: dict = {}
    for split in ("dev", "test", "all"):
        rows = [c for c in json.loads(path.read_text())["claims"] if split == "all" or c["split"] == split]
        faithful = unsupported = fa_fact = fa_unv = fa_rej = un_fact = 0
        misses: list[str] = []
        for c in rows:
            if c["label"] == "N":
                continue
            recs = adapt.records_from_reports(cases[c["case"]]["reports"], "synthetic")
            st = verify(Claim(Kind.FACT, c["text"], adapt.clean_refs(c["refs"]), c["id"]), recs).status
            if c["label"] in ("S", "SP"):
                faithful += 1
                fa_fact += st is Status.FACT
                fa_unv += st is Status.UNVERIFIED
                fa_rej += st is Status.REJECTED
            else:
                unsupported += 1
                if st is Status.FACT:
                    un_fact += 1
                    misses.append(f"{c['id']}:{c['label']}")
        out[split] = {"faithful": faithful, "accepted_as_fact": fa_fact, "unverified": fa_unv, "rejected": fa_rej,
                      "false_refusal": round(1 - fa_fact / faithful, 3) if faithful else None,
                      "unsupported": unsupported, "unsupported_accepted_as_fact": un_fact, "unsupported_accepted_ids": misses}
    return out


def stages() -> dict:
    """Reason and Synthesise replies typed by the adapters. Structural only: grounding in verified spans needs the real chain
    (Understand, gate, Reason), which is a P2.3 or P2.4 matter; here the index is empty, so every item is reported uncited."""
    from intelligence.evidence.stages import (
        EvidenceIndex,
        adapt_reason,
        adapt_synthesise,
    )

    cnt: Counter = Counter()
    kinds: Counter = Counter()
    for f in sorted(glob.glob("/root/work/transform-out/ai-eval-20261208/*/results.jsonl")):
        for line in Path(f).read_text().splitlines():
            r = json.loads(line)
            if r.get("task") not in ("reason", "synthesise") or not isinstance(r.get("reply"), dict):
                continue
            items = (adapt_reason if r["task"] == "reason" else adapt_synthesise)(r["reply"], EvidenceIndex())
            cnt[r["task"] + "_replies"] += 1
            cnt["items"] += len(items)
            cnt["facts"] += sum(i.kind is Kind.FACT for i in items)
            cnt["citing_verified_with_empty_index"] += sum(i.cites_verified_evidence for i in items)
            kinds.update(i.kind.value for i in items)
    return {"counts": dict(cnt), "kinds": dict(kinds), "note": "typing only; synthetic; no span grounding without the real chain"}


def pathway() -> dict:
    """Evidence-grounding pathway on stored synthetic replies: Understand reply -> evidence gate -> evidence index -> a Reason-shaped and a
    Synthesise-shaped reply that cite each finding -> stage adapters -> what a reader may be shown as established.
    The Reason and Synthesise replies here are constructed (one judgement and one bottom-line per finding, citing it); the stored ones cite
    finding ids that have no stored records, so a stored end-to-end chain does not exist. This demonstrates the mechanism and its fail-closed
    behaviour, not the quality of any model's reasoning."""
    from intelligence.evidence.stages import (
        EvidenceIndex,
        adapt_reason,
        adapt_synthesise,
        evidence_for_publication,
    )

    cases = {c["id"]: c for c in json.loads(CASES.read_text())["understand"]}
    cnt: Counter = Counter()
    for f in sorted(glob.glob("/root/work/transform-out/ai-eval-20261208/*/results.jsonl")):
        for n, line in enumerate(Path(f).read_text().splitlines()):
            r = json.loads(line)
            if r.get("task") != "understand" or not isinstance(r.get("reply"), dict) or r.get("case") not in cases:
                continue
            recs = adapt.records_from_reports(cases[r["case"]]["reports"], "synthetic")
            vf = adapt.verify_understand(r["reply"], recs)
            fid = f"F{n}"
            index = EvidenceIndex.build({fid: vf})
            reason = {"judgements": [{"assessment": "constructed judgement", "basis": [fid], "reasoning": "constructed"}]}
            synth = {"bottom_line": [{"text": "constructed bottom line", "basis": [fid]}]}
            items = adapt_reason(reason, index) + adapt_synthesise(synth, index)
            shown = evidence_for_publication(items)
            cnt["findings"] += 1
            cnt["findings_with_verified_evidence"] += index.has_evidence(fid)
            cnt["stage_items"] += len(items)
            cnt["items_citing_verified_evidence"] += sum(i.cites_verified_evidence for i in items)
            cnt["uncited_items"] += sum(not i.cites_verified_evidence for i in items)
            cnt["facts_among_stage_items"] += sum(i.kind is Kind.FACT for i in items)
            srcs = {rec.text for rec in recs}
            cnt["shown_evidence_not_verbatim_source"] += sum(not any(e_text in t for t in srcs) for e in shown for e_text in e["evidence"])
            cnt["generated_text_in_shown_evidence"] += sum(any(i.text in e_text for e_text in e["evidence"]) for i in items for e in shown)
    return {"counts": dict(cnt), "note": "stages constructed; mechanism and fail-closed behaviour only; synthetic"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", action="store_true", help="measure against the hand labels (false refusal, unsupported accepted)")
    ap.add_argument("--pathway", action="store_true", help="evidence-grounding pathway: gate, index, stage adapters, publication evidence")
    ap.add_argument("--stages", action="store_true", help="type stored Reason and Synthesise replies with the stage adapters")
    ap.add_argument("--results", default="/root/work/transform-out/ai-eval-20261208/*/results.jsonl")
    a = ap.parse_args()
    if a.pathway:
        out = pathway()
        print(json.dumps(out, indent=1))
        c = out["counts"]
        return int(bool(c.get("facts_among_stage_items") or c.get("shown_evidence_not_verbatim_source") or c.get("generated_text_in_shown_evidence")
                        or c.get("items_citing_verified_evidence", 0) != 3 * c.get("findings_with_verified_evidence", 0)))
    if a.stages:
        print(json.dumps(stages(), indent=1))
        return 0
    if a.labels:
        print(json.dumps(labelled(), indent=1))
        return 0
    out = run(a.results)
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    out["verifier_revision"] = head
    print(json.dumps(out, indent=1))
    return 0 if out["mutations"]["accepted_as_fact"] == 0 and out["adversarial_sentences"]["accepted_as_fact"] == 0 and out["generated_text_in_evidence"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
