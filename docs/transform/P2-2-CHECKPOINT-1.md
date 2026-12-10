# P2.2 checkpoint 1: evidence contract and verification (10 Dec 2026, first working day)

Offline, spend-free: no model call, no cloud call, no store, no network. Additive code; `intelligence/ai_tasks` is untouched. All data below is **synthetic** (the evaluation fixtures and the stored replies to them). **No real-content result exists or is claimed**: the 9 Dec reconstruction kept counts only.

## Delivered (work items W1 to W4, first cut; W5 stub; W6 first tool)

| File | Content |
|---|---|
| `intelligence/evidence/model.py` | `Record` (with rights class), `Span`, `Claim`, `Verdict`; statement `Kind` (fact, interpretation, hypothesis, judgement) and verdict `Status` (fact, unverified, rejected) as types |
| `intelligence/evidence/text.py` | normalisation, sentence and clause splitting, stems, numbers (digits, number words, scales), entities with acronym expansion, negation and hedge cues |
| `intelligence/evidence/verify.py` | L1 provenance (verbatim quote or aligned span in a cited, permitted record; rights-blocked records refused), L2 structural consistency (numbers, dates, entities, polarity, hedge or attribution, words in no cited record), L3 `SemanticVerifier` interface with an abstaining default |
| `intelligence/evidence/adapt.py` | Understand reply to typed claims by field (never by wording); `evidence_for_next_stage()` is the gate: verified facts with spans only |
| `tools/intelligence/evidence_eval.py` | offline evaluation: stored replies, programmatic mutations, hand-written adversarial sentences, generated-text-in-evidence check; non-zero exit on any breach |
| `tests/test_evidence_verify.py` | 15 tests (with `test_ai_tasks.py`: 83 pass together) |

Design points settled:
- **Provenance is not support.** A quoted or aligned span proves where words came from. Every accepted fact carries `needs_l3=True` unless an L3 verifier says "supported"; an abstaining L3 can never promote a claim.
- **Kind is by field, not wording.** `what_is_new`, `exposure`, significance and confidence reasons are interpretation; open questions are hypotheses. The gate returns only facts, so generated statements cannot become evidence by overlapping vocabulary.
- **Rights travel with the record.** A claim citing a non-permitted record is rejected.
- Stored replies carry no spans, so for them the span is **aligned by the verifier** (best sentences in the cited records); the production design asks the generator for a verbatim span (`quote`), checked verbatim. Both paths exist and are tested.

## Measures at this commit (synthetic only)

| Measure | Result | Criterion |
|---|---|---|
| Programmatic mutations of accepted facts accepted as facts (number change, negation flip, entity swap, fabricated tail; 175 mutants) | **0** | 0 |
| Hand-written adversarial sentences accepted (10 sentences including Prod Ops' one-shared-word families, over the 6 fixtures; 60 trials) | **0** | 0 |
| Generated statements (interpretation, hypothesis) present in gate output (89 interpretation and 70 hypothesis claims) | **0** | 0 |
| Accepted facts with a verified span and rights class | 100 % by construction (tested) | 100 % |
| Stored Understand claims judged as facts: 110 fact claims in 32 replies | 69 accepted, 35 unverified, 6 rejected | no label yet |
| Replies with at least one accepted fact | 25 of 32 (78 %) | at least 50 %, target 70 % |

How to read these honestly:
- The 0-accepted results are against **mutations and written probes**, which are adversarial by construction; they are not yet the full 150-claim hand-labelled adversarial set, and the rules were tuned while these probes were visible, so they are optimistic. The Prod Ops independent adversarial review is the real test.
- "Useful 78 %" counts replies that yield at least one accepted fact, over the 32 Understand replies only (the 58 in the validator figure include Reason and Synthesise). It is not comparable to the 23 of 58 and not precision.
- **False refusal is not yet measured.** The 35 unverified and 6 rejected claims are not labelled. Reasons for unverified: words in no cited record 12, name only elsewhere in the record 9, negation stated in another sentence 5, number only elsewhere 4, an inability stated as a failure 3, sentence-initial unknown word 2. Some are paraphrase of faithful claims. A labelled faithful set is the next step; until then the false-refusal figure (target at most 20 %, goal 10 %) is unreported.

## Known limits of this cut
- L2 is rule-based and conservative: it sends paraphrase to unverified. L3 is a stub, so semantic support is not checked by anything but the human gate.
- Entity detection is capitalisation-based; sentence-initial names are caught only as unknown words (soft).
- Numbers are compared as values; units, per-period quantities and "about versus exactly" are not distinguished.
- Only Understand replies are adapted. Reason and Synthesise adapters, the judgement and uncertainty types, and the labelled sets are still to do.

## Next (within the two-day checkpoint window and after)
1. Label the 110 stored fact claims (supported, paraphrase, unsupported, fabricated) and report false refusal and precision with counts; second labeller sample from Prod Ops.
2. Build the adversarial set to at least 150 claims on every fixture, independent of the rules (Prod Ops reviews).
3. Reason and Synthesise adapters; judgement and uncertainty statement types; the labelled-set files committed.
4. P2.2 report against the Captain's criteria, synthetic and real-content kept separate (real: none).

Reviewer ask: exact head for independent assurance is the commit that carries this file.
