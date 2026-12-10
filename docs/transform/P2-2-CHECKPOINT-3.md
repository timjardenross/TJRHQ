# P2.2 checkpoint 3: mandatory integrity corrections and freeze candidate (10 Dec 2026)

Synthetic data only; no real-content result exists. No inference, no spend. This commit is the revision proposed for the independent adversarial assessment; no rule changes follow it unless Prod Ops' results show an integrity defect.

## Corrections made (Captain's mandatory controls; Prod Ops defect classes B1 to B6 on 6e8b478ef)
| Control | Change | Test |
|---|---|---|
| B6 rights fail closed | `Record.rights` has no default; `records_from_reports` requires the class; only `open_licence` and `synthetic` verify; missing, empty, unknown or `permitted` is rejected | `test_rights_have_no_default_and_unknown_rights_fail_closed` |
| B5 generated text is never evidence | the gate returns the **source text of verified spans** with offsets and record ids as `evidence`; the generator's wording is returned only as `generated_gloss` | `test_gate_returns_source_text_as_evidence_and_claim_text_only_as_gloss` |
| Unresolved stay visible | `VerifiedFinding.unresolved()`; every claim remains in `verdicts`; unverified is never promoted or dropped | `test_unresolved_claims_are_kept...` |
| B3 quotes | matched on word boundaries; judged inside the enclosing sentence, so a quote that drops a denial, condition or attribution is not a fact | `test_quote_matches_on_word_boundaries...` |
| B1 single-word substitution | a rules-accepted fact needs **every** content word of the claim in the supporting span (paraphrase goes to L3), and all of a claim sentence's words in **one** record sentence (no stitching across sentences) | `test_single_word_substitutions...`, `test_support_stitched...` |
| B2 binding | numbers and named things must occur in the span in the same order (role, quantity and comparative swaps become unverified) | `test_binding_and_order_are_not_lost` |
| B4 qualifiers | conditionals, modals, quantifiers, superlatives, attribution: added or dropped means unverified; hedge or attribution dropped against a hedged clause stays rejected | `test_conditions_quantifiers_and_attribution...` |
| Numbers | hyphenated number words are one number ("twenty-five" is 25) | `test_faithful_extractive_claims...` |

## Measures at this commit (synthetic only; structural acceptance by deterministic checks, separate from semantic verification and from usefulness)
| Measure | Result | Criterion |
|---|---|---|
| Unsupported claims accepted as facts (22 hand-labelled unsupported) | **0** | 0 |
| Mutations of accepted facts accepted (number, negation, entity, fabricated tail) | **0** | 0 |
| Written adversarial sentences accepted (60 trials) | **0** | 0 |
| Generated statements in gate output | **0** | 0 |
| Accepted facts carrying a verified span and permitted rights class | 100 % by construction | 100 % |
| **False refusal, deterministic checks alone** | **59.4 %** of 64 faithful claims not accepted as fact (dev 43.3 %, test 73.5 %); all but one went to unverified, none discarded | at most 20 % (goal 10 %): **not met** |
| False refusal, end-to-end pathway (rules plus L3 plus review) | **not measured**: L3 does not exist | to be measured in P2.3 |
| Understand replies with at least one accepted fact (structural, not semantic usefulness) | 19 of 32 (59 %); checkpoint 2: 72 %, checkpoint 1: 78 % (upper bounds) | at least 50 %, goal 70 % |

Second labeller (Prod Ops, 18 of 87): exact agreement 12 of 18; agreement on faithful versus unsupported 16 of 18. Both disagreements (C031 "at least" dropped, C034 cause stated flatly) are claims I labelled faithful and they labelled attribution or qualifier drops; so my faithful set slightly overstates faithfulness and the false-refusal figure above is slightly pessimistic. Not used for tuning.

## What this shows
- **Controls proven (offline, synthetic):** rights fail closed; generated text cannot reach the gate; gate returns source text and provenance; unresolved claims are retained; quotes are word-bounded and sentence-judged; conditionals, quantifiers, attribution, order and cross-sentence stitching no longer promote a claim.
- **Limit of deterministic verification:** at strict settings rules accept only near-extractive claims. Paraphrase, restated attribution, inability-as-failure and stitched support are routed to unverified; 59 % of faithful claims land there. That is the requirement for L3, not a reason to loosen rules.
- **One known residual defect:** "unverified" in a claim is not recognised as a negation cue, so one faithful claim (C004) is *rejected* rather than unverified (still retained, never evidence). It is not fixed here (no further rule tuning).
