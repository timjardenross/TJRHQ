# P2.2-B: closing the semantic verification gap (plan and authorisation request, 10 Dec 2026)

Status: plan only. No inference, cloud call, spend or deployment has been made or is assumed. Criteria are unchanged and not relaxed:
0 unsupported accepted as fact; 0 generated statements used as evidence; 100 % verified provenance; false refusal at most 20 % (goal 10 %); useful replies at least 50 % (goal 70 %).

## 1. Where the gap is (measured now, deterministic, no inference, frozen revision b052c528e)
64 faithful claims in the labelled set; 38 (59.4 %) not accepted as fact. Causes (a claim can have several):
| Cause | Claims | Can rules settle it? |
|---|---|---|
| Support spread across more than one record sentence | 29 | No: whether two sentences together state the claim is semantic |
| Claim words not in the span (paraphrase) | 23 | No: synonymy and entailment |
| Attribution or hedge in the span not carried by the claim | 11 | Partly: strictness stays; some are true attribution drops (second labeller agreed on 2 of 2 disputed) |
| Qualifier added or dropped (some, about, only, modal) | 8 | Partly, as above |
| Numbers or named things not in span order | 5 | Partly |
| Inability stated as failure | 4 | No: paraphrase class already seen |
| Other | 5 | n/a |
Reading: 52 of the 64 cause-counts that remain are paraphrase or multi-sentence support. That is semantic entailment, which is what L3 is for. Further lexical rules would trade unsupported acceptance for refusal; I am not proposing them.

## 1a. P2.2-A result that bears on this plan (Prod Ops, exact b052c528e)
Controls PASS (rights fail closed, gate returns source text, provenance kept, unresolved retained, quote defects closed). Adversarial HOLD: set 1 accepted 1 of 23 (comparative flip), fresh set 2 accepted 4 of 20 (passive/active agent swap, reordered same words, lower-case role swap, function-word antonym such as after/before). Every remaining accepted case needs word order or function-word meaning, which a bag-of-content-words check cannot see and which I am not tuning further. They are therefore requirements on L3 (the checklist below has explicit direction, role and order flags) and the first test cases for the independent round 3.
Prod Ops also proposes an interim **extractive-only gate** (every word of the claim, function words included, in span order) as a policy for the Captain. It would likely close these classes at the cost of more refusal, so it is a safety fallback, not a route to the false-refusal criterion. Not built; Captain's choice.

## 2. Smallest viable approach
One new offline module, **outside the frozen verifier files** (`intelligence/evidence/l3.py`, with a wrapper `end_to_end.py` that calls the frozen `verify()` and then applies L3 only to its UNVERIFIED results). Nothing in L1/L2, the gate or the adapters changes.

1. **Authority is narrow.** L3 can only *upgrade* an UNVERIFIED verdict to FACT. It can never override a REJECTED verdict, a rights block, a missing span, or a hard L2 failure. Every UNVERIFIED claim it does not clear stays UNVERIFIED and visible.
2. **Input is only the claim and the verified span text** (up to three spans, with their enclosing sentences). The verifier never sees the generator's reasoning or the rest of the record.
3. **Output is a compact checklist, not free text**: overall supported / not supported / cannot tell, plus one same / different / absent flag for each of: negation, hedge or attribution, condition, quantifier, numbers and units, actors and roles (who did what to whom), direction and order (before/after, more/less, passive/active), time. Accept only if overall is supported **and every flag is "same"**. Any "different", "absent", malformed output, timeout or abstain: UNVERIFIED. This keeps the Captain's strict attribution, negation, uncertainty, conditionality and material-qualification rule in force, now checked by a model instead of a word list.
4. **Independence.** The verifier is a different model family from the one that wrote the claim; where a stored reply was written by the verifier's own family, that reply is excluded from that verifier's results (not scored).
5. **Two votes to accept.** Two independent verifier runs (two models, or one model with two differently worded prompts if only one is available) must both say supported. Disagreement is UNVERIFIED. This is the unsupported-accepted control; its cost is some extra refusal, which the measurement will show.
6. **Fail closed** on every error path (tested with a mock verifier, no model).
7. **L4 human gate stays** until P2.5; L3 does not grant publication authority.

Why this is smallest: reuses the existing interface (`SemanticVerifier.supports`), the frozen rules, and the labelled and mutation sets; it needs no generator change, no queue, no new service, and no change to the pinned prompt files.

## 3. Work, in order
| Step | Needs inference | Needs authority |
|---|---|---|
| A. Build `l3.py`, `end_to_end.py`, mock-verifier tests, compact prompt, parser, vote logic, fail-closed tests, reporting by deterministic vs end-to-end | No | Already within P2.2 |
| B. Dev run on the 40-claim dev split to fix the prompt (at most 3 prompt revisions, then frozen) | Yes | **Needed** |
| C. One run on the test split, the 175 mutants, the 60 probes, and Prod Ops' independent set on the frozen prompt and models | Yes | **Needed** |
| D. Prod Ops: independent set of at least 150 adversarial claims (so zero accepted gives a 95 % upper bound near 2 %), second labels on at least 20 % of all labelled claims, usefulness review | No (labour) | Prod Ops capacity |
| E. Report against every criterion; Prod Ops PASS/HOLD on the exact commit | No | None |

## 4. Requirements for B and C
**Models.** Local first, because it needs nothing new: `gemma4:12b` as verifier 1 (different family from the qwen3 and gpt-oss generators that wrote most stored replies; fits in about 8 GB of the 13 GB free) and a second vote from a second local model of another family, `phi4-mini` or `qwen3:8b` (the latter excluded on its own replies). Local 8B and 12B models are weak judges; the local path may fail the unsupported-accepted criterion or leave refusal high. That is a result, not a reason to relax.
**Compute (estimate, to be measured on 5 calls before any bulk run).** Local CPU only: about 1 token per second generation, so the compact checklist output (about 12 tokens) keeps each call near 30 to 60 s including a cold load. Calls: dev about 200, then test, mutants (at most 175), probes (60), Prod Ops set (about 200) at most 520 per vote. About 1,200 calls in total, about 10 to 20 hours of machine time, run by Prod Ops overnight outside 06:00 to 07:30 and 17:00 to 18:30, one at a time, sharing the 8 vCPUs with the security screens.
**Cloud (only if the local path cannot meet the criteria).** Ollama cloud verifier on synthetic and openly licensed content only, about 1,000 calls (same sets, a stronger model such as gpt-oss:120b as the second vote, excluded on its own replies). Needs: provider authority from Prod Ops and the Principal, the cloud route enabled for synthetic evaluation under Prod Ops control, and the Ollama Pro plan (US$60 a month, parameter confirmed on 10 Dec, not an approved purchase). Claude API credits: not requested.
**Evaluation.** Frozen prompt and models before the test run; one test run; dev data never reused as test; results by defect class and by deterministic vs end-to-end; Prod Ops runs or verifies every run; the verifier sees no real publisher content (none is involved: synthetic only).
**Commercial.** Local path: zero marginal cost. Cloud path: inside the Ollama Pro subscription if the Captain approves that plan; no overage exposure expected at about 1,000 short calls.

## 5. Honest risks
- Strict attribution and qualifier rules block 11 and 8 faithful claims. If most of those are true attribution or qualifier drops (the second labeller reclassified 2 of 18 of my "faithful" labels that way), the faithful set itself is smaller and the 20 % target depends on L3's checklist clearing the rest. This is measured, not assumed.
- Two weak local votes may still accept an unsupported claim. The 150-claim independent set exists to find that; if it does, the criterion fails and cloud is the next step, not rule changes.
- "Useful replies" is structural today (a reply with at least one accepted fact: 19 of 32). The Captain's criterion needs a human-labelled usefulness rubric and a named reviewer; I propose Prod Ops labels usefulness on the 32 stored Understand replies after step C.

## 6. Authorisation requested from the Captain (nothing is executed until granted)
1. Local verifier inference, up to about 1,200 calls on installed models, executed only by Prod Ops, outside protected windows.
2. Decision in principle on the cloud fallback (about 1,000 synthetic-only calls; route enablement; Ollama Pro plan), to be triggered only if the local result misses a criterion.
3. Prod Ops time: independent set of at least 150 adversarial claims, second labels on 20 % of the labelled set, usefulness review of 32 replies.
4. Confirmation that no real or restricted content is ever sent to the verifier in P2.2.

## 7. Captain's directive of 10 Dec (accepted) and what was built (no inference run)
Changes against section 2, as directed:
- **L3 assesses every candidate fact before promotion, including claims that pass the deterministic checks.** A deterministic FACT is no longer authoritative until two independent L3 votes support it; abstain, error, timeout, malformed reply or disagreement leaves it UNVERIFIED.
- **Integrity failures are not overridable:** missing or non-permitted rights, no valid cited record, quote not found, no span, number, name or date in no cited record. Rejections that rest only on the cue-word judgements (polarity, "hedged or attributed") are lexical limitations and L3 may re-assess them; the checklist still has to agree on every item.
- **Multi-sentence support keeps each contributing span.** L3 is shown up to six numbered source sentences (the frozen layer's spans plus the best-overlapping other sentences of the cited records) and names the ones that together state the claim; the final evidence is exactly those sentences with their record ids and offsets. This replaces "up to three spans, with their enclosing sentences" in section 2 item 2.
- Built in commit following `d54432d78`: `intelligence/evidence/l3.py` (prompt `l3-p1`, strict parser, vote rule, fail-safe `assess`), `tools/intelligence/l3_bench.py` (jobs, bench, run, score), `tests/test_evidence_l3.py`. Frozen files unchanged. `bench` and `run` are for Prod Ops only, loopback only, paused automatically in the 06:00-07:30 and 17:00-18:30 windows, on a STOP file, under high load, or after three consecutive errors; raw replies, model identity, prompt version and hash, timing and system load are recorded; `score` replays the stored raw replies offline.
- **Recalculated volume (before any benchmark):** 123 own jobs after dropping 86 that the frozen layer already rejects as integrity failures (no model needed): 82 labelled, 40 mutants, 1 probe. Two verifier models is 246 calls for my sets; Prod Ops' independent set of at least 150 plus controls adds roughly 300 to 450. Total about 550 to 700 calls, plus at most about 200 for prompt development on the 40-claim dev split. That is below the 1,200 ceiling. Duration comes from the five-call benchmark.
- **Independence note:** per-job exclusion removes a verifier whose family wrote the claim. With `gemma4:12b` and `phi4-mini`, 41 of the 123 jobs (phi4-mini-generated) have only one independent vote and so cannot be accepted by the two-vote rule; they will be reported separately, not dropped. Choice of second model is Prod Ops' to confirm against what is installed and fits.
- Scoring reports end-to-end and deterministic-only false refusal side by side, by source (labelled, mutant, probe, independent), with sample sizes and the 95 % upper bound on the unsupported-accepted rate. Zero observed is not represented as proof of zero future failures.

## 8. Local benchmark result (Prod Ops, gemma4:12b, five calls, shared/p22-bench-gemma4-prodops-20261210.md) and consequence
Per call 119 to 337 s (mean 165 s excluding load), generation 0.5 to 1.0 tokens a second, load average reached 16 with 8 threads on 8 vCPUs. Bulk estimate for my volumes 25 to 40 hours (4 threads: 40 to 65 hours). **Local bulk verification is impractical**; the Captain's rule applies: return the evidence and an alternative rather than spend nights proving it.
Defects found by the benchmark and fixed (not yet re-run): rows are now appended as they arrive and an unload failure is tolerated; all five replies hit the 64-token cap, so the cap is 96 for the full format and 32 for a new compact reply format (`l3-p2`: `V=S F=ssssssss USE=1`, about ten tokens, same checklist, same strict parser; not validated until a dev run); `--num-thread` is available; run pauses on the five-minute load average above 7.
What the compact format can and cannot do: generation was most of each call (64 tokens at about 0.7 tokens a second is roughly 90 s); cutting it to about ten tokens should remove most of that, leaving prompt processing. Expected result is on the order of a minute or less a call, still tens of hours for the full volume on one 12B model, so local remains for small supervised batches only (for example the dev split).
**Recommended alternative:** (1) Claude Max for development iteration and as a candidate verifier on rights-cleared and synthetic batches (20 cases in about 30 s; see P2-2-CLAUDE-TRIAL-DEV20.md; 18 of 20 correct, 2 of 11 unsupported accepted, so not sufficient alone). (2) Ollama Pro cloud as the conditional bulk pathway, which needs a separate execution decision. Volume if used: about 550 to 700 calls of about 600 input and 12 output tokens each (well under one million tokens in total); consumption against the US$60 monthly allowance cannot be stated until Prod Ops verifies the remaining allowance and the plan's metering. Information-rights controls: synthetic and rights-cleared claims only, the same loopback-style gate replaced by a cloud-route enable that Prod Ops controls, no independent set sent without the Captain's approval, raw replies kept locally.

## 9. Closed development actions and recorded residuals (Captain directive, 10 Dec)
Closed on independent delta assurance at 14339cc25 (Prod Ops PASS): verifier independence (enforced inside `assess()`), adapter robustness (F1 to F4), acceptance accounting (refused jobs counted), frozen integrity controls preserved (verify.py, text.py, model.py, adapt.py unchanged since b052c528e).
**The stricter attribution control at 698cf2fc6 is NOT covered by the assessed revision:** 698cf2fc6 is a descendant of 14339cc25 (L3 may no longer overturn a "hedged or attributed" rejection). The benchmark-tooling corrections at f969ef169 and the truncation handling below are also after it. Delta for assurance: 14339cc25..HEAD (l3.py, l3_bench.py, claude_trial.py, tests, docs only).
Residuals, non-blocking: (N1) generator identity defaults to empty, which counts as independent; must be explicit and enforced before production use. (N2) a string `judgements` field in a Reason reply is dropped without a flag; carried forward unless it affects acceptance.
Recorded limitation: per-flag accuracy of the Claude trial cannot be established against the existing key (one label per case, no per-flag truth).
Benchmark tooling corrected and validated offline with a mocked server, no inference: each raw reply is persisted at once; an unload failure is reported and cannot destroy results; token caps 96 (full) and 32 (compact); a reply that hit the cap is flagged `truncated` (from `done_reason` or `eval_count` at the cap), is never parsed, is replayed as an abstention and is counted in `score`.
