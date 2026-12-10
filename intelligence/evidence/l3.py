"""L3: independent semantic verification of every candidate fact (P2.2-B). Pure: no network, no file access, no model of its own.

A verifier is any callable ``ask(prompt: str) -> str`` supplied by the caller (Prod Ops' runner, or a replay of stored replies). This module builds the
prompt, parses the reply strictly, combines votes, and fails safe: an error, timeout, malformed reply, disagreement or abstention never promotes a claim.

Authority: L3 never overrides rights, provenance, missing source evidence or a genuine integrity failure found by the frozen L1/L2 layer. It
assesses everything else, including claims that passed the deterministic checks, because rules cannot establish what a span means.
Verifier agreement is a control, not proof of correctness.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from . import text as tx
from .model import Claim, Kind, Record, Span, Status, Verdict
from .verify import _candidates, verify

PROMPT_VERSION = "l3-p1"            # full checklist reply (used for the Claude Max trial)
PROMPT_VERSION_COMPACT = "l3-p2"    # same checklist, reply cut to about ten tokens for slow local models; not yet validated on the dev split
K_SOURCES = 6
FLAGS = ("neg", "hedge", "cond", "quant", "num", "actor", "dir", "time")
_COMPACT = re.compile(r"V=([SUC]) F=([sda]{8}) USE=(\d+(?:,\d+)*)")
_REPLY = re.compile(r"V=([SUC]) " + " ".join(f"{f}=([sda])" for f in FLAGS) + r" USE=(\d+(?:,\d+)*)")
# Reasons from the frozen layer that are integrity failures: L3 may not override them.
_INTEGRITY = ("no valid cited record", "cited record rights", "quoted span not found", "no checkable content", "no span states it",
              "number in no cited record", "named entity in no cited record", "date or month not in")
# Cue-word rejections that L3 may re-assess. "span is hedged or attributed" is NOT in this list: the Claude Max dev trial (K20) showed a verifier
# overturning a correct deterministic rejection that stated a hedged, attributed claim flatly. Strict attribution and uncertainty are integrity rules.
_LEXICAL_ONLY = ("polarity differs",)


def build_prompt(claim: str, sources: list[str], compact: bool = False) -> str:
    lines = "\n".join(f"S{i}: {s}" for i, s in enumerate(sources, 1))
    return (
        "You check whether a CLAIM is fully stated by numbered SOURCE sentences. Use only the sources, never outside knowledge.\n"
        f"SOURCES:\n{lines}\nCLAIM: {claim}\n"
        "Compare the claim with the sources on: neg (negation), hedge (hedging or attribution, e.g. may, reportedly, X said), cond (conditions such as "
        "if or unless), quant (some, all, at least, only, most), num (numbers, units, periods), actor (who did what to whom), dir (direction or order: "
        "before or after, more or less, rose or fell, passive or active), time (when).\n"
        "For each answer s if the claim says the same as the sources, d if it differs, a if the claim adds or drops something.\n"
        + ("Reply with exactly one line and nothing else, in this form: V=<S if every part of the claim is stated by the sources, U if not, C if you cannot tell> "
           "F=<eight letters, one each for neg hedge cond quant num actor dir time in that order, each s d or a> USE=<comma separated source numbers that together "
           "state the claim, or 0>. Example: V=S F=ssssssss USE=2" if compact else
           "Reply with exactly one line and nothing else:\n"
        "V=<S if every part of the claim is stated by the sources, U if not, C if you cannot tell> neg=<s|d|a> hedge=<s|d|a> cond=<s|d|a> "
        "quant=<s|d|a> num=<s|d|a> actor=<s|d|a> dir=<s|d|a> time=<s|d|a> USE=<comma separated source numbers that together state the claim, or 0>")
    )


@dataclass
class Vote:
    verdict: str                      # "supported" | "unsupported" | "abstain"
    flags: dict[str, str] = field(default_factory=dict)
    use: tuple[int, ...] = ()
    raw: str = ""
    error: str = ""


def parse_reply(raw: str, n_sources: int) -> Vote:
    """Strict. Anything that is not exactly the requested line is an abstention."""
    t = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL).strip()
    line = next((x.strip() for x in reversed(t.splitlines()) if x.strip()), "")
    m = _REPLY.fullmatch(line)
    cm = None if m else _COMPACT.fullmatch(line)
    if not m and not cm:
        return Vote("abstain", raw=raw, error="malformed reply")
    if cm:
        flags = dict(zip(FLAGS, cm.group(2), strict=True))
        use = tuple(sorted({int(x) for x in cm.group(3).split(",")}))
        m = cm
        v_ = cm.group(1)
    else:
        flags = dict(zip(FLAGS, m.groups()[1:9], strict=True))
        use = tuple(sorted({int(x) for x in m.group(10).split(",")}))
        v_ = m.group(1)
    if v_ == "S" and all(f == "s" for f in flags.values()) and use and 0 not in use and max(use) <= n_sources:
        return Vote("supported", flags, use, raw)
    if v_ == "U":
        return Vote("unsupported", flags, use, raw)
    return Vote("abstain", flags, use, raw, error="supported but flags or sources inconsistent" if v_ == "S" else "cannot tell")


def decide(votes: list[Vote], needed: int = 2) -> str:
    """Accept only when at least ``needed`` independent votes exist and all are supported. All unsupported rejects. Anything else abstains."""
    if len(votes) >= needed and all(v.verdict == "supported" for v in votes):
        return "supported"
    if votes and all(v.verdict == "unsupported" for v in votes):
        return "unsupported"
    return "abstain"


def candidate_sources(claim: Claim, base: Verdict, cited: list[Record], k: int = K_SOURCES) -> list[Span]:
    """The frozen layer's spans plus the best-overlapping other sentences of the cited records, in record order. Each is a real sentence with
    its record id and offsets, so any span L3 uses has verified provenance by construction."""
    have = {(s.record, s.start): s for s in base.spans}
    pool = dict(have)
    for _, sp in _candidates(tx.content_stems(claim.text), cited):
        if len(pool) >= k:
            break
        pool.setdefault((sp.record, sp.start), sp)
    return sorted(pool.values(), key=lambda s: (s.record, s.start))


def assess(claim: Claim, records: list[Record], verifiers: dict[str, Callable[[str], str]], generators: Sequence[str] = (),
           needed: int = 2) -> tuple[Verdict, list[Vote]]:
    """Frozen deterministic verification, then L3 on every candidate fact (accepted or unverified). Returns the final verdict and the raw votes.
    ``verifiers`` maps model name to its ask function in priority order. Independence is enforced here: only the first ``needed`` verifiers whose
    family did not write the claim (``generators``) are called, so a verifier can never vote on its own family's claim."""
    base = verify(claim, records)
    if claim.kind is not Kind.FACT or not base.spans:
        return base, []
    if base.status is Status.REJECTED and not all(any(r.startswith(p) for p in _LEXICAL_ONLY) for r in base.reasons):
        return base, []                                     # integrity failure: not overridable
    if any(r.startswith(p) for r in base.reasons for p in _INTEGRITY):
        return base, []
    by_id = {r.id: r for r in records}
    cited = [by_id[r] for r in claim.refs if r in by_id]
    sources = candidate_sources(claim, base, cited)
    prompt = build_prompt(claim.text, [s.text for s in sources])
    votes: list[Vote] = []
    for name in usable_models(list(generators), list(verifiers), needed):
        ask = verifiers[name]
        try:
            votes.append(parse_reply(ask(prompt), len(sources)))
        except Exception as exc:  # noqa: BLE001  any verifier failure (timeout, connection, parse) must fail safe, never raise
            votes.append(Vote("abstain", error=f"{type(exc).__name__}"))
    out = Verdict(claim, Status.UNVERIFIED, list(base.spans), [*base.reasons], base.coverage, needs_l3=True)
    d = decide(votes, needed)
    if d == "supported":
        used = sorted({i for v in votes for i in v.use})
        out.spans = [Span(sources[i - 1].record, sources[i - 1].start, sources[i - 1].end, sources[i - 1].text, "l3-used") for i in used]
        out.status, out.needs_l3 = Status.FACT, False
        out.reasons.append(f"L3 {len(votes)} votes supported; sources {used}")
    elif d == "unsupported":
        out.status = Status.REJECTED
        out.reasons.append("L3: unsupported")
    else:
        out.reasons.append("L3: abstained, disagreed or too few independent votes")
    return out, votes


_FAMILY = (("gpt-oss", "gptoss"), ("qwen", "qwen"), ("gemma", "gemma"), ("phi", "phi"), ("granite", "granite"), ("llama", "llama"), ("mistral", "mistral"))


def family(model: str) -> str:
    m = model.lower()
    return next((f for p, f in _FAMILY if m.startswith(p)), m.split(":")[0])


def usable_models(generators: list[str], pool: list[str], need: int = 2) -> list[str]:
    """The first ``need`` verifiers from the priority-ordered pool whose family did not write the claim. Fewer than ``need`` means the claim cannot
    be accepted by the two-vote rule and is reported as such, never silently dropped."""
    wrote = {family(g) for g in generators}
    return [m for m in pool if family(m) not in wrote][:need]
