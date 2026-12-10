# P2.2 checkpoint 2: labelled false-refusal measurement (10 Dec 2026)

Synthetic fixtures and stored replies to them only. **No real-content result exists.** No inference, no spend. Structural acceptance (L1+L2), semantic verification (L3, not implemented) and useful intelligence are kept separate below.

## Protocol
- 87 unique fact claims from the 32 stored Understand replies were hand-labelled **before** any verdict was seen (`tests/fixtures/evidence/labels_understand_synthetic.json`): S supported, SP supported with different wording, X unsupported or fabricated, A attribution or hedge dropped or derived, I interpretation presented as fact, N faithful but cites history (excluded). 64 faithful (S, SP), 22 unsupported (X, A, I), 1 excluded.
- Split by `sha1(id)` parity: dev 40, test 47. Rules may be tuned on dev only. **Contamination, stated plainly:** I saw the accepted-unsupported ids of both splits once (four attribution-drop claims) before choosing the attribution rule, so the test split is held out for the sentence-augmentation change but **not** for the attribution rule. The genuinely independent set is Prod Ops' adversarial set, which stays unseen by me until a revision is frozen.
- Labels are mine alone; a second-labeller sample (18 of 87) is in `shared/p2-2-second-label-sample-20261210.json` for Prod Ops. One inconsistency I know of: I labelled some "X said ..." claims restated without "said" as faithful (S) and the chef claims as A; agreement with a second labeller will test this.

## Results
| Revision | Split | Faithful accepted as fact | False refusal | Unsupported accepted as fact |
|---|---|---|---|---|
| 6e8b478ef (checkpoint 1, frozen for assurance) | all | 44 of 64 | **31.2 %** (dev 33.3, test 29.4) | **4 of 22** (all attribution dropped) |
| this commit (attribution rule + one-more-sentence rule) | all | 40 of 64 | **37.5 %** (dev 26.7, test 47.1) | **0 of 22** |

Other measures at this commit: 0 of 175 mutations and 0 of 60 written adversarial sentences accepted; 0 generated statements at the gate; 23 of 32 Understand replies carry at least one accepted fact (72 %; checkpoint 1: 78 %).

## Reading
- **The two P2.2 criteria do not hold together on L1+L2 alone.** Requiring attribution to be kept gives 0 unsupported accepted but 37.5 % false refusal; not requiring it gives about 25 % false refusal and 4 minor attribution drops accepted. Neither meets false refusal at most 20 %.
- Faithful claims not accepted at this commit (24 of 64) by cause: attribution not repeated 10, paraphrase words no record contains 11 (needs an independent semantic verifier), support in another sentence 4, an inability restated as a failure 4 (claims can have more than one cause). The paraphrase and failure-restatement cases are what L3 exists for; the attribution cases are a **policy** choice (does restating "the companies said they paused transits" as "the companies paused transits" count as faithful?).
- None of the faithful claims was **rejected**; all went to unverified, so nothing faithful is lost, only held for L3 or review. The false-refusal figure here is "not accepted as a fact by rules alone".
- Useful output (at least one accepted fact per reply) stays above 50 % (72 %) but is provisional and not comparable to the validator figures.

## Decisions needed (P2.2 owner: Captain)
1. Attribution policy: strict (keep "said", fail-safe, higher false refusal pending L3) or relaxed for first-person factual reports (lower false refusal, minor attribution drops accepted). Transform recommends **strict** until L3 exists, because the criterion is zero unsupported accepted.
2. Whether false refusal is measured on "accepted by L1+L2" (this table) or on "not eventually accepted after L3 or review". Recommend reporting both, with the L1+L2 figure as the structural measure and the L3 figure deferred to P2.3.
3. Which revision to freeze for the independent adversarial assessment. Recommended: this commit, with no further rule change after it.

## Not done yet
Reason and Synthesise adapters; 150-claim independent adversarial set (Prod Ops, held back); second labeller agreement; real-content measurement (none possible).
