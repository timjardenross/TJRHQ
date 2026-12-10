# Claude Max semantic verification trial: 20-case development batch, scored (10 Dec 2026)
Development evidence only. Synthetic dev-split claims, one vote, one run, manual paste, self-reported time. Original labels retained; ambiguities recorded separately, nothing relabelled. P2.2 stays HOLD.

## Results (key retained by Transform, reply stored locally)
| Measure | Result |
|---|---|
| Format reliability | 20 of 20 lines parsed; 0 malformed, 0 abstentions (no V=C) |
| Overall accuracy (supported vs not, against labels) | **18 of 20 (90 %)** |
| False refusal (9 faithful) | **0 of 9 (0 %)** |
| Unsupported accepted as fact (11 unsupported) | **2 of 11 (18.2 %)**, 95 % upper bound about 42 %: K03 (A) and K20 (A). By class: X 3 of 3 refused, MUT 5 of 5 refused, A 1 of 3 refused |
| Provenance of accepted faithful (USE) | all 9 USE sets exist; used sources cover 75 to 100 % of claim words (K13 0.8, K14 0.8, K19 0.75: partly paraphrase) |
| Execution time | 30 s for 20 cases, self-reported (about 1.5 s a case); subscription consumption not measured |
| Flags | no inconsistent line (V=S always all s; every V=U raised at least one non-s flag except K09) |

Per-flag accuracy cannot be scored directly: the key records one label per case, not the expected value of each flag. What can be said: all 72 flags on the 9 faithful claims were `s` (consistent); across the 11 unsupported claims 9 non-s flags were raised (actor 6, quant 1, hedge 1, time 1). All five fabricated-tail mutants were flagged `actor`, not as added content: the checklist has no "claim adds information" flag, so the taxonomy is a weakness, not the verifier's alone. Both misses carried all-`s` flags, i.e. the checklist did not catch the attribution or derivation problem.

## The two unsupported acceptances (both attribution or derivation)
- **K20 (C009, A):** claim "Harbourline Insurance cyber breach with up to 14 million records accessed"; sources say Harbourline said about 14 million records *may have been* accessed (an "incident"). The claim states a breach flatly and drops the uncertainty and the attribution. The frozen deterministic layer **rejected** this correctly (hedged or attributed span stated flatly); Claude's vote would have overturned that rejection under the L3 policy of d0405e23f. That policy is now tightened (below).
- **K03 (C015, A):** claim says Harbourline "reported a potential breach ... with conflicting figures between a claimed 10.3 million and an estimated 14 million". The 10.3 million figure is the hackers' claim, not Harbourline's report, and "conflicting" is derived, not stated. Deterministic layer: unverified (qualifier, words across sentences). Claude accepted.

## Ambiguities (recorded, labels not changed)
- K20: "up to" partly carries an upper-bound sense; the strict rule (attribution and uncertainty retained) still holds, so A stands.
- K03: could equally be labelled I (derived "conflicting") as A (attribution conflated); either way unsupported under the strict rule.
- K13 (SP): "customer data" for "customer records", "not yet verified" for "not been verified"; faithful under the strict rule, minor wording latitude. Claude accepted; consistent with the label.
No label was changed after seeing the reply.

## Change made because of this result
`intelligence/evidence/l3.py`: L3 may no longer overturn a deterministic rejection of "span is hedged or attributed; the claim states it flatly" (only the polarity cue-word rejection stays re-assessable). Test added; frozen verifier files unchanged. This is a stricter rule, not a relaxation.

## Comparison with local verifiers
Not available: the local five-call benchmark (gemma4:12b) had not finished after 25 minutes with load average 16 on 8 vCPUs, so no local accuracy exists. On speed alone, Claude Max returned 20 cases in about 30 s; a local call took minutes. Compare accuracy when the local dev run exists.

## Recommended role within the multi-verifier architecture
1. **Not a sole verifier, and not yet an acceptance pathway**: it accepted 2 of 11 unsupported claims, both attribution or derivation, which is the class the Captain's strict rule exists for.
2. **Useful now as a fast development instrument**: iterate the checklist taxonomy (add an "adds information" flag, tighten the attribution wording) in l3-p2, within the three-revision limit, using dev-split batches only.
3. **Candidate second vote in the two-vote rule** for rights-cleared or synthetic batches, combined with a local or other independent vote that must also support (agreement is a control, not proof). Its admission is conditional on meeting the same standard on the independent set; that requires the Captain to approve running independent cases through it (they are withheld from Transform and were not used here), and its manual-paste nature limits it to batches, not unattended use.
4. Measure subscription consumption on a repeat run before any scheduled use.
