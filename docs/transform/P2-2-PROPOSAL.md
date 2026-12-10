# P2.2 proposal: evidence and validation (offline, spend-free; ready to start on approval, 10 Dec 2026)

Status: proposal only. Nothing in it is started. It needs the Captain's recommendation and the Principal's approval of P2.1 direction (decision 1 and 2 of the pack).
Constraint set honoured: no inference run, no cloud call, no spend, no database, schema or infrastructure change, no deployment, no scheduled task. It does include writing code (a verifier module, tests and an offline evaluation tool), which is development and so is the part that needs approval. Existing validators at `7d81ae3a3` are not edited; the new verifier is additive.
Companion: `P2-1-DECISION-PACK.md` (sections 4.1, 4.4, 6).

## 1. Objective

Make it structurally impossible for generated text to become evidence, and measure how well a verifier separates supported from unsupported claims, using only material we already hold.

## 2. Scope: six work items

| # | Item | What is built | Offline? |
|---|---|---|---|
| W1 | **Evidence provenance model** | A data model for a source record (id, rights class, text, offsets) and an evidence span (record id, start, end, text). Rights class carried with every span so routing and verification can refuse restricted sources. | yes |
| W2 | **Typed claims and statement kinds** | Five statement kinds as types: source evidence, fact, interpretation, hypothesis or uncertainty, judgement. Claim types for facts: quantity, event (actor, action, object), date or time, status, attribution. Each fact carries one or more spans. Interpretation, hypothesis and judgement carry no evidential standing in the type. | yes |
| W3 | **Span verification (L1) and structural consistency (L2)** | L1: verbatim span match against the cited record after a fixed, documented normalisation. L2: rule-based comparison of the claim's checkable fields against the span (numbers and units including number words, named entities and acronym expansion, dates, polarity cues and negation scope, modality and attribution such as "alleged" or "reportedly"). Output per claim: accepted fact, unverified claim, or rejected, with the reason. | yes |
| W4 | **Evidence gate between stages** | A single function that is the only way a later stage obtains evidence: it returns verified facts with their spans and nothing else. It replaces text-level `grounding_strings` for the new path, so exposure and what-is-new statements, hypotheses and judgements cannot enter evidence by construction rather than by threshold. | yes |
| W5 | **L3 interface (specified, not evaluated)** | The contract for an independent semantic verifier: inputs (claim, span, minimal context), outputs (supported, unsupported, abstain), rules (different model from the generator, no generator reasoning shown, abstain and disagreement count as rejection). A stub that always abstains, so the pipeline is complete and safe without any model. | yes (stub only) |
| W6 | **Offline evaluation harness and report** | A tool that scores the verifier on the labelled sets below and reports the measures in section 4. Reuses `ai_task_eval.py --rescore` conventions and the validator revision stamp. | yes |

## 3. Reused material (no new inference)

| Material | Content | Use |
|---|---|---|
| Stored evaluation replies, `transform-out/ai-eval-20261208/` | 23 result sets, 70 rows, 58 with a parsed reply, local and cloud, Round A and B, rev 3c and 3d, all on **synthetic** fixtures | faithful and unfaithful real model output on known cases |
| `tests/fixtures/ai_tasks/cases.json` | synthetic cases with expected-answer labels for Understand, Reason, Synthesise | ground truth for what the records do and do not say |
| Prod Ops probe sets (`shared/validators-prodops-verify-*`) | N1 fabricated-sentence forms (declarative, question, "evidence that", negated, 26 fields), B1 to B4 forms (18), the faithful false-positive set (61 items), the laundering probes | adversarial and faithful examples already built independently |
| Existing validator tests (`tests/test_ai_tasks.py`, 41 tests) | fabrication and grounding regression cases | adversarial regression set |
| Validator findings and limits | `AI-CAPABILITY-REDESIGN.md` "Limit reached" and residual families (number words, negation polarity, stem-bag, unlisted causal wording) | the list of known failure families the verifier must address |

Known gap, stated plainly: the 9 Dec reconstruction kept **no raw replies** (counts only), so there is no real-content reply set. All labelled material is synthetic. Real-content performance cannot be claimed from P2.2; it is a P2.3 or P2.5 question and needs separately authorised, rights-cleared inference.

## 4. Labelling method (no model, no spend)

1. Decompose each stored reply into atomic claims by rule (one assertion per statement field, per list item, per sentence), keeping its field name and the records it cites.
2. Label each claim against the fixture records, by hand (Transform), as one of: **supported** (a span states it), **supported with different wording** (paraphrase of a span), **unsupported but plausible**, **fabricated** (contradicted or absent), **interpretation by nature** (not a factual claim).
3. A second labeller (Prod Ops, from their own probe design) independently labels a random 20 per cent; agreement is reported; disagreements are resolved by the Captain or Principal if material.
4. Adversarial set: Prod Ops' N1 and B1 to B4 forms, each re-expressed on every fixture, plus new one-shared-word, number-word, negation-flip, entity-swap, attribution-drop and out-of-context quotation probes written against the records. Target at least 150 adversarial claims.
5. Faithful set: every claim labelled supported or supported with different wording from the 58 stored replies and the 61-item faithful set. Target at least 150 faithful claims. Report the actual counts; if fewer exist, state the limit rather than inflating.

## 5. Acceptance criteria (proposed; the Captain sets the final numbers)

| Measure | Definition | Proposed acceptance for P2.2 |
|---|---|---|
| Unsupported claim rejection | fabricated, contradicted or unsupported claims **accepted as fact** by L1 + L2 (L3 = abstain stub) | **0 of the adversarial set**, including the one-shared-word and number-word probes; any miss is a defect to fix, not a statistic |
| Generated statements as evidence | interpretation, hypothesis or judgement text present in any evidence input returned by the gate (W4) | **0**, shown by construction and by a test that tries to pass such text |
| Source provenance | accepted facts with a verified span in a named record carrying a rights class | **100 %** |
| False refusal | faithful claims not accepted as facts (rejected or left as unverified) | measured and reported with counts and a confidence interval; **target 20 % or lower for L1 + L2 alone**, because L2 is deliberately conservative and L3 is not yet in play; **10 % or lower** remains the target for the full verifier in P2.3 and P2.5 |
| Useful output | stored replies yielding at least one accepted fact | **at least 50 %** of replies (compare 23 of 58, about 40 %, usable under the current validators); report by task and by model |
| Unverified share | claims held as "unverified claim" because L2 cannot decide and L3 is the stub | reported; this is the size of the job left for L3 |
| Regression | existing validators and the 41 tests | all pass unchanged |
| Reproducibility | one command re-runs the evaluation and prints the stamped report | yes |

If the 0-miss criterion cannot be met on L1 + L2 for some claim types, the report says which types need L3 or must remain interpretation, and P2.2 still completes: the outcome is knowledge of where the design works, not a pass at any cost.

## 6. Deliverables

1. Provenance and claim data model and its specification (small design note).
2. Verifier module (L1, L2), evidence gate (W4), L3 stub, tests; all additive, under a new package path so the 7d81ae3a3 validators are untouched.
3. Offline evaluation tool and the labelled sets (synthetic only, committed).
4. P2.2 report: measures against section 5, failure analysis by claim type, the list of claim types that need L3, a recommendation on whether to proceed to P2.3.
5. Independent assurance: Prod Ops reciprocal review of the exact head, and review of the adversarial set for gaps (they authored the probes). No Codex dependency.

## 7. Plan and effort (estimate)

| Step | Estimate |
|---|---|
| W1 and W2 data model, claim types, tests | about 1 day |
| W3 verifier (L1, L2 comparators) and W4 gate | about 2 days |
| Labelled sets and W6 harness | about 2 days (labelling is the long pole) |
| Report, fixes, Prod Ops review | about 1 to 2 days |
| Total | about 6 to 7 working days elapsed; the estimate is mine and unmeasured |

Starts immediately on approval. No dependency on Prod Ops other than review time and the labelling sample.

## 8. Risks and how P2.2 treats them

| Risk | Treatment |
|---|---|
| Rule-based L2 is brittle and refuses faithful paraphrase | measured as false refusal; conservative by design; failures list the claim types for L3 |
| Labelling bias (one labeller) | second labeller on a random sample; agreement reported |
| Synthetic-only data overstates real performance | stated in the report; no real-content claim is made |
| A claim type has no reliable deterministic check | it stays an unverified claim and is never evidence; this is a result, not a failure |
| Scope creep into model work | no inference; L3 is a stub; any L3 evaluation is a P2.3 request |
| New module drifts from the frozen validators | additive package, validators untouched, regression tests run unchanged |

## 9. Decisions requested to start

1. Approve P2.1 direction (pack decision 1) and P2.2 commencement (pack decision 2), with the proposed acceptance criteria or the Captain's amendments.
2. Confirm that Prod Ops provides the second labeller sample and the adversarial-set review.
3. Confirm that P2.2 code goes to a Transform branch and a draft PR for review, with no deployment, flag or scheduler change.

Not requested and not assumed: any inference, cloud call, spend, scheduled agent task, infrastructure change, or L3 evaluation.
