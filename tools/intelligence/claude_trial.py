"""Claude Max semantic-verification development trial (P2.2-B). Manual: the Principal pastes the batch into Claude and returns the reply.

  make   write the batch (claims and numbered source sentences only, neutral ids) and, separately, the answer key (mode 600, not shared)
  score  parse the returned reply lines and compare with the key: accuracy, unsupported accepted, false refusals, format reliability

Synthetic development-split claims only. Independent acceptance cases never enter this tool.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools/intelligence"))

import l3_bench as lb

from intelligence.evidence import l3
from intelligence.evidence.verify import verify

QUOTA = {"faithful": 9, "X": 3, "A": 3, "MUT": 5}


def make(a: argparse.Namespace) -> int:
    cases = {c["id"]: c for c in json.loads(lb.CASES.read_text())["understand"]}
    jobs = [j for j in lb._jobs_file(a.jobs) if j.get("split") == "dev" and not j.get("skip_l3") and j["src"] in ("labelled", "mutant")]
    rng = random.Random(20261210)
    chosen = []
    for key, n in QUOTA.items():
        pool = [j for j in jobs if (j["label"] in lb.FAITHFUL if key == "faithful" else j["label"] == key)]
        rng.shuffle(pool)
        chosen += pool[:n]
    rng.shuffle(chosen)
    items, ans = [], {}
    for i, j in enumerate(chosen, 1):
        recs = lb._records(j, cases)
        c = lb._claim(j)
        base = verify(c, recs)
        by_id = {r.id: r for r in recs}
        src = l3.candidate_sources(c, base, [by_id[r] for r in c.refs if r in by_id])
        kid = f"K{i:02d}"
        items.append((kid, j["claim"], [s.text for s in src]))
        ans[kid] = {"job": j["id"], "label": j["label"], "claim": j["claim"], "sources": [s.text for s in src], "split": j["split"]}
    head = l3.build_prompt("<claim>", ["<source>"]).split("SOURCES:")[0] + (
        "\nBelow are 20 independent cases. Judge each one separately, using only its own sources. For each case reply with exactly one line:\n"
        "K<nn>: V=<S|U|C> neg=<s|d|a> hedge=<s|d|a> cond=<s|d|a> quant=<s|d|a> num=<s|d|a> actor=<s|d|a> dir=<s|d|a> time=<s|d|a> USE=<source numbers or 0>\n"
        "Definitions: V=S only if every part of the claim is stated by the sources; V=U if not; V=C if you cannot tell. Flags: s same as the sources, "
        "d differs, a claim adds or drops something. neg=negation; hedge=hedging or attribution such as may, reportedly, X said; cond=conditions such as if "
        "or unless; quant=some, all, at least, only, most; num=numbers, units, periods; actor=who did what to whom; dir=direction or order (before or after, "
        "more or less, rose or fell, passive or active); time=when. USE=the source numbers that together state the claim, or 0.\n"
        "Output the 20 lines only, no commentary. Then, on a final line, write TIME= followed by how long you think this took, and nothing else.\n")
    body = "\n".join(f"\n### {k}\nSOURCES:\n" + "\n".join(f"S{n}: {t}" for n, t in enumerate(srcs, 1)) + f"\nCLAIM: {claim}" for k, claim, srcs in items)
    Path(a.batch).write_text(head + body + "\n")
    Path(a.key).write_text(json.dumps(ans, indent=1))
    os.chmod(a.key, 0o600)
    print(json.dumps({"cases": len(items), "mix": {k: sum(1 for v in ans.values() if (v["label"] in lb.FAITHFUL if k == "faithful" else v["label"] == k)) for k in QUOTA}}))
    return 0


def score(a: argparse.Namespace) -> int:
    key = json.loads(Path(a.key).read_text())
    got: dict[str, l3.Vote] = {}
    for ln in Path(a.reply).read_text().splitlines():
        m = re.match(r"\s*\**(K\d\d)\**\s*:\s*(V=.*)", ln)
        if m and m.group(1) in key:
            got[m.group(1)] = l3.parse_reply(m.group(2).strip(), len(key[m.group(1)]["sources"]))
    fa = [k for k, v in key.items() if v["label"] in lb.FAITHFUL]
    un = [k for k, v in key.items() if v["label"] in lb.UNSUPPORTED]
    acc = lambda ks: [k for k in ks if k in got and got[k].verdict == "supported"]
    out = {"cases": len(key), "replies_parsed": len(got), "malformed_or_missing": len(key) - sum(1 for k in key if k in got and got[k].error != "malformed reply"),
           "faithful": {"n": len(fa), "accepted": len(acc(fa)), "false_refusal": round(1 - len(acc(fa)) / len(fa), 3)},
           "unsupported": {"n": len(un), "accepted": len(acc(un)), "accepted_ids": acc(un), "upper95": lb.upper95(len(un), len(acc(un)))},
           "abstain_or_c": sum(1 for v in got.values() if v.verdict == "abstain"),
           "note": "single vote on 20 cases: a development signal, not an acceptance result"}
    print(json.dumps(out, indent=1))
    return int(bool(out["unsupported"]["accepted"]))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("make")
    p.add_argument("--jobs", required=True)
    p.add_argument("--batch", required=True)
    p.add_argument("--key", required=True)
    p.set_defaults(f=make)
    p = sub.add_parser("score")
    p.add_argument("--key", required=True)
    p.add_argument("--reply", required=True)
    p.set_defaults(f=score)
    a = ap.parse_args()
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())
