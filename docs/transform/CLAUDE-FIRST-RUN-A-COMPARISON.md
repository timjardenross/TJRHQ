# Claude-first run A: candidate PDB vs the deterministic edition (structure and editorial pass)

Batch b20261210T0412-3109b9. Counts only; no publisher text. Candidate and reports are local files (shared folder, mode 0440). First run is a capability demonstration, not production acceptance or P2.2 closure.

## Structure (deterministic edition counts from Prod Ops, 9 Dec edition)
| | Deterministic edition | Claude candidate |
|---|---|---|
| Length | 4,734 words, 134 bullets, 1 formal heading | about 4,900 words, 9 sections |
| Items surfaced | long item list (not ranked by consequence) | 32 of 220 assessed (5 relevance 3, 27 relevance 2); 188 left out by design |
| Cross-item connections | about 1 | 6 typed (shared dependency, same mechanism) |
| Judgements | none with stated basis, assumption, what-would-change | 6 (5 about the world, 1 about product coverage, moved to gaps), each with confidence, key assumption, what would change |
| Risks (hypotheses) with horizon | not structured | 7 |
| Dated forward indicators | few (about 5 mentions) | 7 dated, each with basis |
| Gaps stated | few | 11 |
| Independent research | none | 4 discovered items, labelled not verified |
| Evidence | publisher text | 36 verbatim quotes put to the frozen gate: 33 accepted, 3 held (reasons listed), 0 rejected |

## Editorial pass (what to keep, what to watch)
Keep: ranking by consequence; the Microsoft-stack thread (three items from two agencies plus a patch-volume item); the Australian retail and postal incident thread; the third/fourth-party concentration thread, correctly rated low confidence; every judgement carries a basis, an assumption and a falsifier; dated indicators are checkable.
Watch, before the Principal relies on it:
1. About two thirds of items are headline-only. Claims are limited to what a headline says; several hypotheses (reinsurer outage, postal breach scale) rest on one headline. Claude says so in its gaps.
2. Judgement and risk wording goes beyond the quoted evidence by design. Labelled generated; not verified. Do not read "verified quote" as "verified conclusion".
3. Discovered items: two come from a summarising fetch tool (quotes need rechecking), one rests on a search snippet because the page failed to load. Treat as leads. Two of the five main judgements cite them.
4. Several relevance-2 items are thin (a rate decision, legislative instruments with no content); they pad rather than inform.
5. Collection weighting: UK government items dominate the batch; Australian telecom, water, health and bank-operations feeds are absent. That is a collection gap, now listed under gaps.
6. One generated context line comments on TJRHQ's own processing provider. Generated; the editor should decide whether it stays.
7. The deterministic edition remains the fallback and the only published edition; the candidate is delivered beside it, labelled.

## What changed in tooling for batch B (cb-p3)
Quote-anchored intake (quotation is the evidence object; Claude restatement kept apart as generated); facts keep full conditions; product coverage remarks go to gaps; fresh overnight developments first; optional PRIOR INTELLIGENCE block of reviewed judgements, watch items and threads from earlier batches; held items and reasons preserved in the candidate.
