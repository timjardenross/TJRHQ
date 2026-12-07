# Increment 3: existing and transformed morning edition, ten-dimension comparison

Working evidence for Captain review, 7 Dec 2026. Counts only: the example editions hold publishers' headlines and stay local
(`/root/work/transform-out/captain-review-increment3/`, mode 700; existing reader part, transformed reader part, transformed full text,
2 to 6 Dec). Not a scored acceptance: the framework (`docs/commissioning/pdb-transform/ACCEPTANCE-FRAMEWORK.md`) needs the seven-day,
14-edition reconstruction, the known-miss set, the Codex discovery set, unseen generalisation and live observation. None of those
is complete, so no dimension is scored here.

## What was compared
- **Existing:** replay of the production flag set (`flags.json`, 6 Dec) with the P3 fixes on, register copies as of each date.
- **Transformed:** the same, plus `EDITION_CONSOLIDATION_V1` and `EDITION_SIGNIFICANCE_V1`.
- Same harness, same snapshot (collected 30 Nov to 6 Dec), same registers. Replays, not delivered editions. The replayed existing
  reader part (1.5 to 5.3 KB) is shorter than the delivered ones (about 6 to 7 KB on 4 and 6 Dec): the replay does not reproduce
  every input to the delivered text. The comparison is between the two replays only.

## Measurements (reader part, morning, per day 2 / 3 / 4 / 5 / 6 Dec)
| Measure | Existing | Transformed |
|---|---|---|
| Reader part, characters | 2897 / 1706 / 5316 / 2454 / 1537 | 8657 / 7259 / 10910 / 7598 / 7633 |
| Layers shown (world, strategic, intellectual) | none labelled | 2 / 1 / 1 / 2 / 3 |
| Domains shown | 0 | 2 / 3 / 2 / 5 / 3 |
| Items with a stated selection basis | 0 | 8 each day |
| Items selected on a stated consequence or a regulator's decision | n/a | 1 / 3 / 4 / 8 / 0 |
| "Why it matters" lines | 1 / 0 / 3 / 0 / 0 | 9 / 8 / 11 / 8 / 7 |
| Cross-domain or register connections | 0 | 2 / 2 / 4 / 6 / 4 |
| Competing explanations + second-order implications from the register | 0 | 1 + 2 each day |
| Lines carrying a cumulative-record label | 0 | 19 / 13 / 13 / 13 / 16 |
| Lines labelled rule-based | 0 | 1 / 2 / 2 / 4 / 3 |
| Dated forward indicators | 0 | 5 / 0 / 0 / 0 / 5 |
| Sentences repeated from the previous day's reader part | - / 8 / 8 / 8 / 11 | - / 15 / 21 / 17 / 18 |

Breadth candidates not shown (full text) range from 34 (6 Dec) to 369 (5 Dec, a 788-item collection day).

## Ten dimensions
| Dimension | Evidence from the replay | Status |
|---|---|---|
| Coverage | Collection unchanged. The edition now reads 31 already-collected sources it previously ignored. No known-miss or discovery-set test run. | Not demonstrated |
| Breadth | World, strategic and intellectual items in one list; up to 5 domains a day. Intellectual items reached the reader on 2 of 5 days, world on 2 of 5 (world sources are thin before 5 Dec). | Improved in replay; not demonstrated against the framework |
| Significance | One order across domains on stated criteria; a regulator's decision or stated consequence leads; the regulation limit no longer cuts by kind and title. Criteria are headline-wording rules, not validated against Captain judgement. | Partially demonstrated |
| Depth | Every shown item states why it was selected and why it matters. Most reasons come from the standing record or a standing requirement; the rest are one-line domain context labelled rule-based. No new evidence-based analysis. | Partially demonstrated |
| Connectivity | Links between items in different domains, and from items to standing judgements, are shared subject terms only and are labelled so. | Weak; not demonstrated |
| Anticipation | Indicators already in the register, grouped by horizon (24 h, 7 days, 1 to 3 months, strategic); future-dated wording in today's items listed. Only 2 of 5 days had a new dated indicator. No forecast. | Partially demonstrated |
| Continuity | Standing judgements and investigation assessments carried, as-of filtered; unchanged register lines are not restated. Day-to-day repetition is still higher than the existing edition (see note). | Partially demonstrated, with a regression to fix |
| Intellectual value | Research and ideas sources compete on novelty, learning and strategic interest. No reference set of concepts exists in the repo to reuse; no transferable insight is written. | Not demonstrated |
| Analytical independence | No reasoning is generated today: cumulative record is reused and every other line is rule-based and labelled. | Not demonstrated |
| Integrity | Each item names its source and identifier; epistemic key printed; no model call, so hosted-processing eligibility is unaffected; Australian warnings keep their own uncapped section. Risk: a lexical match can attach the wrong standing judgement. | Demonstrated structurally in replay; matching precision not measured |

Note on repetition: after reasons already given are referred to ("stated earlier") rather than restated, 15 to 21 sentences a day
still repeat the previous day's reader part, against 8 to 11 in the existing edition. Most are regulation lines carried over and
identical "Selected for" lines. To fix before any live observation.

## Captain product review pack (8 Dec)
A masked pack of the five reader pairs was prepared locally (`/root/work/transform-out/captain-review-pack/`, not committed: it holds
eligible publisher text). Withholding is fail closed: any sentence traced to an ineligible item, or sharing a three-word run with
an ineligible headline, and all investigation-register text, is withheld. The masked transformed reader parts have 18 to 43
sentences withheld out of 83 to 104 a day, against 1 to 4 in the existing reader parts.

Reading the editions revises the table above:
- Significance **regressed** in ranking: keyword criteria ("bans", "million", "disruption") place individual enforcement and a
  vendor status page above the standing assessments (4 Dec: assessments 5th to 7th; 2 Dec: the only new assessment second).
- The executive assessment is identical in both versions every day: requirement 2 (one significance-led edition) is not met.
- Defects: forward-watch subheadings left empty when their lines are dropped as already given (3, 4, 5 Dec); a "Selected for"
  line without its item (4 Dec); the CRS 230 consultation shown twice (4 Dec); one GitHub incident three days running.
- Lost: a 5 Dec forward-watch item from the judgement register (watch_item) is absent from the transformed edition; it was not
  dropped as already given and has no headline collision. Cause not established.
- 5 Dec "Not shown" counts (119/50/200) suggest the breadth window did not narrow to the previous edition. Not established.
- 28 of 63 gained reports are from sources outside the hosted-processing allowlist, including every world and intellectual
  item that reached the reader except one, so breadth and intellectual value cannot be judged from the hosted pack.

## Boundaries kept
No new source, provider, expenditure, infrastructure or activation. Both flags default off. No publisher text in this record.
