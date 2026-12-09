# Transform increment 4: intelligence reasoning and editorial integration

Captain directive, 8 Dec 2026. Increment 3 (`30639858a`) was not accepted. It is kept as development evidence, and its flag (`EDITION_SIGNIFICANCE_V1`) stays off.

## 1. Defects investigated

### Card-fraud forward-watch item lost on 5 Dec

Reproduced locally with `/root/work/transform-out/diag/watch_debug.py`.

- **Cause.** With the significance flag on, the quiet 5 Dec morning is no longer composed as a quiet edition. It goes through the full composition path instead, and that path applies the accepted P3 rule: the watch does not point at an unverified finding that the edition does not repeat, because that finding is unchanged (`_without_suppressed`; acceptance test `test_the_watch_does_not_point_at_a_finding_that_is_not_repeated`).
- The card-fraud item is exactly that case. The vendor's claim of card theft is unverified and unchanged.
- **The existing edition carried the item only because its quiet-edition path does not apply the rule.** The inconsistency is in the existing product, not in increment 3.
- **Resolution.** No change to the rule. An exemption was tried and withdrawn because it broke the accepted test.
- **Decision required.** Whether a quiet edition should apply the same rule (production behaviour under `PDB_P3_BRIEF_FIXES`), or whether a still-dated register watch item should be allowed to point at an unrepeated finding (a change to the accepted rule).

### 5 Dec candidate counts (119 world, 50 strategic, 200 intellectual not shown)

Checked with a counts-only script against the snapshot.

- **Cause.** Coverage recovery collected 25 mapped sources for the first time between 4 Dec 07:05 and 5 Dec 07:05. Their first collection returned the back catalogue: 564 of the window's 608 mapped rows, 198 of them published more than two days before the window.
- Breadth counted items by collection time, so the back catalogue was treated as new.
- **Fix.** An item published before the previous edition (allowing 24 hours of grace) is not new. It is counted on one line as back catalogue.
- **What remains.** The rest of the 5 Dec volume is recent material from the 25 newly collected sources, so it is real. It is counted, not listed.

## 2. Reasoning capability: reuse, not a parallel authority

| Capability | What it does | Role in the edition |
|---|---|---|
| Judgement register (`intelligence/judgements.py`) | Drafts judgements through the existing router route (eligible public sources only, identifiers sent, not text), checks them deterministically, reviews them and has them adjudicated by the principal | **The reasoning authority.** Assessment, facts, implications, competing explanation, uncertainty, indicators and review-by date |
| Register syntheses (`brief_text`, `theme`, `watch_item`, `watch_meaning`) | Text written into the register for the brief. The 4 Dec executive synthesis is one of these | Opening assessment and forward watch |
| Investigation register | Case assessments and indicators | Cumulative reasoning. Protected context: withheld from externally processed review packs |
| EOD narrative route (`eod_narrative.py`) | Narrative through the existing route, gated by cloud eligibility | Not used. It is a narrative, not an assessment authority |
| Deterministic selection (increment 3) | Candidates, stated criteria, provenance and labels | **Supporting only.** Finds candidates, demotes routine items and enforces integrity. It never promotes an item by its wording |

What follows for the edition:
- Contextual significance (what changed, who is affected, scale, duration, novelty, uncertainty, implications) is established by the judgement process, not by the edition code.
- A development counts as assessed only when a standing record cites it: the same document address appears in the record's evidence.
- Every other development is listed as a candidate, not yet assessed. No candidate is placed above the standing assessments.

## 3. What increment 4 changes (flag `EDITION_SIGNIFICANCE_V1`, still off)

1. **Order.** The standing assessments lead the priority section. Candidates follow, with stated consequence first.
2. **Routine items.** Regulator actions against an individual, and vendor status-page incidents, are counted in one line and not ranked. A routine item is ranked only when a standing record cites it.
3. **Scope.** A sum of money is no longer counted as scope. Only stated numbers of people, customers or accounts are.
4. **Links to standing judgements.**
   - A development is connected to a judgement only when that judgement cites the same document.
   - Shared subject terms are shown in the full text as "Candidate link, not assessed", never in the reader.
   - The standing requirement's question and the domain sentence are no longer given as "Why it matters". Only a citing record says why it matters; the domain sentence remains in the full text as context.
5. **Cited developments.** A development cited by a standing record is carried by that record, not listed again. Its implication, competing explanation and uncertainty come from the record.
6. **Repetition.** Developments shown in the previous edition are counted, not listed again. Back-catalogue items are counted, not listed.
7. **No padding.** A development meeting no stated criterion is counted, never listed to fill the page, so a quiet day stays short.
8. **Executive assessment.** It now states what the edition adds beyond the standing assessments: how many developments, in which domains, and that they are not yet assessed.
9. **Integrity of the layout.**
   - A bullet left out as already given takes its indented commentary with it, so no orphaned lines remain.
   - A sub-heading with no item under it is removed.
   - The "already given" note goes under the priority section.

## 4. Information governance

| Activity | Governing rule | State |
|---|---|---|
| Collection | Source register and collection permissions (Prod Ops) | Unchanged |
| Local processing (host code, local model) | Collection permission; local AI on headlines where terms permit (29 Nov) | Edition code: all collected sources. No local model used |
| External (hosted) processing | `judgements.public_source`: allowlist, public link, personal-health screen. Investigation context protected | Unchanged. Review packs mask at sentence level, fail closed |
| Publication to the principal | Delivered brief (existing) | Unchanged |

**Review access is limited.**
- Almost every world and intellectual item comes from a source that is outside the allowlist although openly licensed or official: UK FCO, UK DESNZ, NSW Ministerial, the Federal Register of Legislation, gCaptain, WattClarity, The Record, and Psychology Today.
- The investigation indicators are protected context.
- As a result, externally processed review cannot assess breadth, intellectual value or anticipation.

**Proportionate proposals within existing authority:**
- (a) The principal reviews the unmasked editions on the host, which is local and not external processing.
- (b) Prod Ops assesses the openly licensed official sources for the allowlist through the existing source-register process. Each source would be decided on its own merits; there would be no blanket change.
- (c) Investigation records would be classified at record level, separating own reasoning from public-source evidence and from private context, so that the first two can be reviewed externally. The Captain decides.

## 5. Intellectual intelligence

Headlines alone cannot give learning. Explaining concepts, evidence, competing perspectives and transferable insight needs the item's text and reasoning over it.

The intellectual sources the edition maps are not on the allowlist: arXiv (metadata CC0), Our World in Data (CC BY), MIT News, Greater Good and Psychology Today. So no route available today can produce reasoning on them. Increment 4 therefore does not claim intellectual value. The decision required is listed below.

## 6. Decisions required

1. **Development runs of the existing judgement route.** Authorise development-only runs of the `intelligence-judgement` route (existing provider and allowance) on eligible replay candidates. This is needed to show contextual assessment on 4 Dec and generalisation on unseen days. Without it, the edition can integrate only the reasoning already in the register.
2. **Allowlist review.** Should Prod Ops assess the openly licensed official and research sources named in section 4 for the hosted-processing allowlist, source by source?
3. **Record-level classification of investigation records**, for external review (proposal c).
4. **Card-fraud watch item.** Should the quiet edition also apply the P3 watch rule, or should a register watch item that is still in date be exempt from it (section 1)?
