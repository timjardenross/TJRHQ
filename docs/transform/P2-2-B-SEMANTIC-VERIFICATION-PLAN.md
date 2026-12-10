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
