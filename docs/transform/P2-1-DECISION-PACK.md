# P2.1 decision pack: architecture and capability review (consolidated with Prod Ops contribution, 10 Dec 2026)

Owner: Transform. Challenge: Prod Ops (operational feasibility, infrastructure, model allocation, processing boundary); their contribution is `shared/P2-1-PRODOPS-CONTRIBUTION-20261210.md` and is reconciled in section 9.
Scope: review and design only. No inference run, no cloud call, no validator change, no spend, no deployment was made for this pack.
Evidence base: `AI-CAPABILITY-REDESIGN.md`, `MORNING-AI-UPLIFT.md`, the stored evaluations in `transform-out/ai-eval-20261208/`, the four Prod Ops
validator assurance reports (`shared/validators-prodops-verify-*`), the 9 Dec reconstruction run record, and read-only host facts checked 10 Dec.
Not read: the Notion North Star page (no access from this session); this pack follows the directive text only.
Status labels: **verified** (seen in evidence or on the host), **reported** (Prod Ops or earlier record, not rechecked), **not assessed**.

## 0. Answer in five lines

1. The previous approach failed because it asked a CPU-only 8B model to rebuild a whole day in one batch and then trusted word-overlap checks as the authority on truth. Both halves failed: compute (Understand about 7 min a call, Reason over 30 min) and validation (a fabricated sentence that shares one record word passes).
2. Keep: the task contracts, the deterministic editions, the rights gate, the evaluation harness and the stored evidence. Retire: AI on the publication critical path, word-overlap thresholds as authority, whole-day batch reconstruction as the test.
3. Preferred direction (option D): a model-agnostic **evidence-bound claim architecture**. The model proposes claims; every factual claim must point at a quoted span in a permitted source that a deterministic check confirms; interpretation, hypotheses and judgements are stored separately, labelled, and can never be evidence for a later stage.
4. Smallest viable path: P2.2 builds and measures that verifier on data we already hold; P2.3 decides compute from measured numbers; P2.4 adds optional, offline, flag-gated enrichment beside the unchanged deterministic editions; P2.5 accepts on the measures in section 6.
5. The Principal decisions needed are in section 7. None needs spend now.

## 1. Current-state capability inventory

### 1.1 Compute and constraints (verified 10 Dec)

| Item | State |
|---|---|
| Host | 8 vCPU AMD EPYC (virtual), 23 GB RAM (about 13 GB free), no GPU, 218 GB free disk |
| Local models installed | qwen3:8b, gemma4:12b, gemma3:4b, phi4-mini, qwen3.5:2b, qwen3:1.7b, granite3.3:2b, qwen2.5:1.5b, nomic-embed-text |
| Speed (reported, consistent with runs) | about 1.3 to 2.3 tokens/s under interactive load (Prod Ops), 0.5 to 1.4 in our runs; the 9 Dec Understand calls ran 161 to 1,060 s and Reason did not finish in 1,800 s |
| Cloud route | Ollama Cloud code-blocked and disabled (`OLLAMA_CLOUD_ENABLED=false`); evaluation ledger closed at 20 of 20 calls; cloud may receive only the synthetic fixtures |
| Rights and privacy | Hosted AI only for openly licensed public content (`config/judgement_source_allowlist.json`); BoM never to hosted AI; headline-only items give a model almost nothing to interpret (5 of 10 in the reconstruction) |
| Provider spend | `provider-spend.json`: 42 paid calls, about USD 4.09 for December, last updated 5 Dec (purpose breakdown not reviewed here; the P2 cloud evaluation is the separate 20-call ledger) |

### 1.2 Capabilities and consumers

| Capability | Interface | Consumers | State |
|---|---|---|---|
| Understand (`ai_tasks/understand.py`) | build, prompt, validate contracts; schema-mode decoding | none live; reconstruction harness only (`tools/intelligence/lifecycle_slice.py`) | **restricted**: built, assured as a human-gated tool, not wired |
| Reason (`reason.py`) | same | none live | **unavailable**: 0 of 1 on real content (timeout 1,800 s); local review mode reliable on synthetic only; judge mode needs cloud and fails validators |
| Synthesise (`synthesise.py`) | same | none live | **unavailable** for editions: refused on real content; bottom-line grounding label fails on every local run |
| AI-01 (morning narrative and so-whats) | old design in `brief_generator` | morning brief | **stopped** by `zzzzz-ai-attempts-stopped.conf` since 8 Dec after 8 of 8 daily 60 s timeouts; deterministic templates serve |
| AI-07 (selective augmentation) | no caller | none | **dormant**, placeholders only |
| AI-11 (judgements) | router route, `PDB_JUDGEMENTS_V1` unset | judgement register | **suspended**: route off, key empty, allowance 0; last router calls 28 Nov (7 calls, about 320 s each) |
| Deterministic pathways | PR 935 stages, significance edition, Emergency Alerts situation reports | morning and evening editions, alerts | **operational**; Stage 1 live since 20:54 9 Dec, EA in shadow |
| Other model consumers found by search, unrelated to the edition chain | `core/security` (injection triage, LLM guardrails), `core/health/health_llm.py`, `core/content/draft_worker.py`, `core/engineering/*` router and providers, `intelligence/adhd/task_decomposition.py`, `intelligence/eod_narrative.py`, `weekly_evidence.py` | various | **not assessed** by Transform; Prod Ops to confirm which are live, which models they use, and whether they compete for the same CPU (guardrail and injection-triage caches show recent activity, 6 Dec and 4 Dec) |

### 1.3 Evidence of what works (verified in stored results)

| Model and task | Result under the corrected validators (7d81ae3a3) |
|---|---|
| Understand, best case | gpt-oss:120b 3 of 4; gpt-oss:20b 2 of 4; qwen3:8b 2 of 7 (6 of 6 usable earlier before validators tightened); phi4-mini 3 of 6; models of 2B or under 0 |
| Reason | qwen3:8b 4 of 4 usable but the key-finding and inference labels fail on all four; cloud 0 of 1 |
| Synthesise | qwen3:8b 4 of 4 usable but the bottom-line grounding label fails on all four; cloud 0 of 1 |
| Overall | 23 of 58 stored replies usable (26 before the shared-word floor); 7 of 61 faithful items falsely refused (11.5 %) |
| Real content (9 Dec) | Understand 3 of 10 usable; Reason timeout; Synthesise refused; no draft |
| Integrity | lexicon-listed fabrications refused in all 26 fields; one-shared-word fabrications still pass; generated statements can launder into later stages |

## 2. Failure analysis and lessons learned

Each cause is separated. Evidence is in the sections cited.

| Class | What happened | How we know | Fixable by |
|---|---|---|---|
| **Compute constraint** | CPU-only 8B at about 1 token/s: Understand 161 to 1,060 s per item (about 68 min for ten), Reason over 1,800 s, Synthesise 972 s. Full day of 427 events could not be processed inside a publication window; AI-01 timed out 8 of 8 mornings | reconstruction run record; `AI-CAPABILITY-REDESIGN.md` morning evidence | more or different compute, or smaller and incremental workload; not by prompts |
| **Model limitation** | Only qwen3:8b is consistently capable locally; it under-claims and over-claims significance (noise items rated notable); bottom lines lead with the breach figures; cloud 120b is better at Understand but its Reason and Synthesise fail integrity checks | Round A and B, cloud rev 3c and 3d | model choice, partly; significance should stay advisory |
| **Architectural weakness** | One-shot chain over a whole day instead of the continuous, incremental design the Captain set on 8 Dec; AI placed on the critical path; no provenance between stages (generated `exposure.statement` and `what_is_new.statement` became evidence for Synthesise); only a whole-draft label | reconstruction was a batch run; Prod Ops N1 and laundering findings | redesign (section 4) |
| **Validation defect** | Truth is approximated by word overlap and listed vocabularies. Every rule that refuses the one-shared-word fabrication also refuses faithful paraphrase (usable 3 to 17 of 58); false refusals 11.5 % | validator rounds B1 to B4, N1, `AI-CAPABILITY-REDESIGN.md` "Limit reached" | not by tightening; needs claim-to-span evidence checks, a second verifier, or both |
| **Integration issue** | No live callers; provider authority gates; headline-only rights gate leaves half of items with nothing to interpret; the lifecycle runner ran without raw-reply storage until `b2a1cf590`; `OLLAMA_BASE_URL` dead since 8 Dec makes any flag-on path fail fast | MORNING-AI-UPLIFT, Prod Ops G3 note | scoped integration work in P2.4 |

Lessons that survive:
1. The deterministic edition is the product. AI that cannot be wrong safely should not be on its path.
2. Overlap is not authority. A claim is true because a named source says it, not because it uses the same words.
3. The reusable unit is the evidence-bound finding, not the day's narrative.
4. Measure compute first. Quality conclusions from a pipeline that cannot finish are unreliable.
5. The validators did their job: nothing unverified reached a draft. They are a safety net, not a quality engine.

## 3. Retain, redesign, retire

| Decision | Item | Reason |
|---|---|---|
| **Retain** | Task contracts (controlled input, prompt, deterministic validate); no model call inside contracts | clean seam; reusable by any model |
| **Retain** | Deterministic editions and fallbacks (PR 935 stages, significance edition, EA) | the product; AI is optional |
| **Retain** | Rights gate and allowlist, synthetic-only cloud rule, supplier restrictions | binding controls |
| **Retain** | Listed-vocabulary refusals (causal, speculative, universal terms) as a first filter | refuse all 52 lexicon fabrications at no cost |
| **Retain** | Schema-mode decoding, evaluation harness (`ai_task_eval.py --rescore`), synthetic cases, validator revision stamp, `replies.jsonl` | reproducible evidence; no new inference needed to re-score |
| **Retain** | Judgement register and indicator ledger as the accumulation stores | already exist; no new infrastructure |
| **Retain** | Local Understand as a human-gated offline assist (Captain 9 Dec) | interim allocation stands |
| **Redesign** | Provenance model: separate evidence, fact, interpretation, hypothesis, judgement, uncertainty (section 4) | the central gap |
| **Redesign** | Validation: from word overlap to claim-to-span verification plus labelled interpretation | overlap cannot be tightened further |
| **Redesign** | Scheduling: incremental per development on material change, queue with deadline-free background processing; Synthesise only composes from stored items | matches the 8 Dec principle and the compute reality |
| **Redesign** | Synthesise: compose from stored, verified items and references, instead of free generation over everything | removes the weakest task as an authority |
| **Retire** | AI-01 on the morning critical path (60 s narrative) | failed 8 of 8; stopped already |
| **Retire** | AI-07 placeholder routing bands | no contract, no caller |
| **Retire** | Further lexical threshold tuning as a strategy | proved circular |
| **Retire** | Whole-day batch reconstruction as the acceptance test | tests compute, not capability |
| **Retire** | Cloud Reason-judge on real editions | rights rule leaves no permitted content; fails validators |

## 4. Target architecture

### 4.1 Principles
- **Optional enhancement.** Editions publish identically with AI off. A drill proves it.
- **Five kinds of statement, never mixed:**

| Kind | Source of authority | May be evidence for later stages? |
|---|---|---|
| Source evidence | quoted span or structured field in a permitted source, with source id and rights class | yes |
| Fact | a claim whose span is deterministically confirmed in the cited source | yes, with its span |
| Interpretation | model-generated meaning (exposure, what is new, significance) | **no**; labelled, advisory |
| Hypothesis and uncertainty | model-generated alternatives, assumptions, what would change the view | **no** |
| Judgement | analyst or model judgement entered in the register with its basis and review date | only as a judgement, never as fact |

- **Cumulative.** Each stored finding keeps its evidence refs and version; new reports update it incrementally; Reason and Synthesise read stored items, not raw text.
- **Independent capabilities.** Understand writes findings; Reason reads findings and writes judgements; Synthesise reads both. Each can run, fail or be absent alone.
- **Rights first.** Item processed by a hosted model only if its source class permits; headline-only items get deterministic handling only.

### 4.2 Options

| Option | What it is | Strength | Weakness | Needs |
|---|---|---|---|---|
| A. Status quo | local qwen3:8b, human-gated, offline | no change, no risk | about 30 % usable, no cumulative value | nothing |
| B. Compute first | add GPU or faster permitted model, keep current validators | fixes speed | does nothing for integrity; spend | Principal investment |
| C. Cloud for permitted content | hosted model on openly licensed items only | fast, better Understand | small share of real items; Reason and Synthesise still fail integrity; data-use limits | Principal scope |
| **D. Evidence-bound claims (preferred)** | model extracts claims with quoted spans; deterministic span check; interpretation stored separately and labelled; Synthesise composes from stored items | model-agnostic; removes overlap as authority; works at current compute because work is per item and background; extractive output is easier for small models | unproven: span verification and false-refusal rate must be measured; paraphrase and numbers need care | P2.2 measurement; no spend |
| E. Do nothing more | deterministic only | zero risk | no AI capability | nothing |

Preferred: **D, with B or C kept as later, measured add-ons** (decision at P2.3). D is the only option that addresses the integrity failure at its root; B and C only change speed or reach.

### 4.3 Operating model under D (design, not built)
1. Trigger (deterministic, existing story-consolidation relations): a development is new or materially changed and its source rights permit processing.
2. Understand (local, background queue, one item at a time, outside protected windows): returns claims with source ids and verbatim spans, plus clearly labelled interpretation.
3. Verify (deterministic): every span must occur in the cited source text; numbers and named entities must match; claims failing verification are dropped, not repaired; interpretation fields are kept apart and never passed on as evidence.
4. Store: finding with evidence refs and version in the existing local-file pattern next to the indicator ledger.
5. Reason (on change or due indicator): reads stored findings only; outputs go to the judgement register as judgements.
6. Synthesise (once per edition, composition from stored items with references, label for generated wording); never blocks publication, fallback is the deterministic edition.
7. Human gate remains until acceptance proves otherwise.

Open design risks to test, not assume: verbatim span matching under paraphrase and truncation; claims that are true but irrelevant; numbers in words; negation and polarity; whether small models can reliably emit exact spans.

## 5. Sequenced delivery pathway (recommendation only; nothing starts without authorisation)

| Package | Content | Needs new inference? | Output |
|---|---|---|---|
| P2.2 Evidence and validation | Specify the data model (section 4.1). Build the span verifier. Measure on the 58 stored replies plus the 10 reconstruction replies where text allows (false-refusal and fabrication-pass rates, no new calls). Build an adversarial set including one-shared-word, number-word and negation probes. Define the labelled replay set. | **Not at first.** A small authorised local run only if the stored replies cannot exercise span output (they carry no spans); size and window to be proposed and approved | verifier, measured rates, replay set |
| P2.3 Model and compute allocation | From P2.2 and Prod Ops' envelope: model per task, throughput against daily volume, memory, coexistence with other consumers; decide B or C only if measured need | local run inside the approved window if needed | allocation recommendation and any investment case for the Principal |
| P2.4 Capability integration | Findings store, queue, flags, AI-off drill, labelled outputs in a local review view; no publication change | no | integrated, flag-off by default |
| P2.5 Production acceptance | Run against the measures below; Principal grading; separate activation decision | yes, bounded | accept, extend or stop |

Smallest viable pathway: P2.2 (no spend, mostly offline) then a go or no-go. If P2.2 shows span verification cannot separate faithful from fabricated, stop at A and report.

Dependencies: Prod Ops host envelope and consumer inventory (section 1.2 gaps); provider authority only if C is ever pursued; Principal authorisation for any inference.

## 6. Proposed acceptance measures (to be set at P2.2, numbers are proposals)

| Area | Measure | Proposed target |
|---|---|---|
| Integrity | fabricated or unsupported claims accepted on the adversarial set, including one-shared-word, number-word and negation probes | 0 |
| Traceability | accepted facts with a verified span in a permitted source | 100 % |
| Separation | interpretation, hypothesis or judgement text found in evidence inputs of any later stage | 0 |
| Usefulness | share of permitted full-text items yielding at least one accepted fact | at least 70 % (today about 30 %) |
| False refusal | faithful claims refused, measured on at least 100 real replays | 10 % or lower, and reported |
| Throughput | daily qualifying developments processed within 24 h with at least 2 times headroom; p95 per item | to be set from the measured envelope |
| Resilience | publication identical and on time with AI off, across a scripted drill | pass |
| Rights | restricted content sent to a hosted model, audited | 0 |
| Cumulative value | findings reused or updated rather than rebuilt for a returning development | measured and reported; target set in P2.2 |
| Analytical value | blind Principal grading of AI-assisted items against the deterministic edition on at least 20 items | AI-assisted not worse on any item and better on a majority |
| Human load | review minutes per edition | measured; target set with the Principal |

## 7. Decisions required from the Principal

1. **Direction.** Approve option D (evidence-bound claims) as the P2 architecture direction, with deterministic editions unchanged and AI strictly optional.
2. **Authorise P2.2** as the next package, offline-first and spend-free, with the right to propose one small, bounded local inference run if the stored data cannot exercise span output (that run would come back for approval with its size and window).
3. **Compute and spend.** No decision now. Confirm that GPU or other investment is considered only at the end of P2.3 with measured evidence.
4. **Hosted AI scope.** Confirm that hosted models stay limited to openly licensed content and synthetic cases, so option C is not pursued for real editions without a new decision.
5. **Editorial question outstanding since 9 Dec.** Whether a bottom line that leads with the breach figures is the right lead; it affects how Synthesise is graded.
6. **Human gate.** Confirm the human gate stays the control for any AI-assisted output until P2.5, and is not the permanent control for unattended publication.

## 8. For Prod Ops to challenge

- Is the per-item, background, one-at-a-time model feasible alongside the other model consumers on the 8 vCPU host (section 1.2 "not assessed" row)? What is the real daily headroom?
- Is the store location (local file pattern beside the indicator ledger) acceptable operationally?
- Does anything in section 3 "retire" still have a live dependency?
- Are any of the "not assessed" consumers degraded or unavailable?
- Any processing-boundary or privacy objection to the stages in 4.3?

## 9. Reconciliation with the Prod Ops contribution (10 Dec)

Agreed, and folded into the pack:
- **Reason estimate was wrong.** The redesign doc estimated Reason at 6 to 9 min a call; observed is more than 1,800 s (at least 3 times worse). The "2 to 5 hours a day of background model time" feasibility figure in `AI-CAPABILITY-REDESIGN.md` does not hold for an 8B model on this host. **Continuous local Reason and Synthesise are not feasible here**; this removes them from any local pathway and is why option D keeps Reason and Synthesise as composition over stored, verified items, run rarely, and not as free generation.
- **Cloud Reason and Synthesise are inconclusive, not failed.** Corrected: the rev 3c R1 and S1 zeros were the 2,000-token cap spent on reasoning tokens (a harness limit). Rev 3d did return output at the 5,000-token cap, and under the corrected validators all four replies were refused; but that is one reply per cell on synthetic fixtures. It shows those replies were not groundable under strict checks; it does not show larger models cannot be. Section 1.3 states this; no conclusion on cloud Reason or Synthesise capability is drawn either way.
- **Cloud Understand figure.** 120b was 4 of 4 usable as run and 3 of 4 under the validators at 7d81ae3a3; both figures are valid, the second is the one used here.
- **Operational boundaries** (no publisher content to hosted models, no personal health information off host, local models only on permitted full text and human-reviewed, deploy windows 09:30 and 14:30, no restarts in brief windows) are binding on section 4.3. The local-only background queue meets them; any cloud step does not without a Principal decision.
- **Hardware and cloud are the two compute levers**, and neither is justified until P2.2 shows whether the verification design works at all. Prod Ops notes there is no evidence yet that hardware is needed before the cloud route is tested; Transform adds that cloud cannot take real restricted content, so a cloud test measures capability on synthetic cases only.
- **Models installed.** 9 installed against a monitor expectation of 5 or fewer (known discrepancy, not raised); no action in P2.1.
- **Chatterbox and other consumers:** not assessed by either side; retirement not authorised. Section 3 "retire" covers only the edition-chain items listed.

Added acceptance measures from Prod Ops (operational), to sit beside section 6:
- AI-off run of both briefs with zero model calls and on-time delivery, measured daily.
- Any AI stage has a timeout-bounded fallback with zero publication delay over 14 days.
- Model calls only outside 06:00 to 07:30 and 17:00 to 18:30.
- At least 6 GiB resident memory headroom while a model is loaded.
- A per-stage usable-rate gate on a rights-cleared set, set before any reviewer-facing use.
- A ledger and cost cap stated before any cloud use.

Added Principal decisions from Prod Ops (to sit beside section 7):
- 7. Whether to authorise a later corrected-harness cloud Reason and Synthesise test on synthetic or rights-cleared sets (needs spend and provider authority). Transform recommends **not before P2.2**: the verifier determines what a cloud result would mean.
- 8. Hardware versus cloud as the compute route: decide at the end of P2.3 with measured evidence (same as decision 3).
- 9. Local Understand assist: keep or retire. Transform recommends **keep, offline and human-gated**, measured against reviewer minutes, because it is the only real-content capability today and costs nothing.

Still open for Prod Ops: confirm feasibility of option D steps 2 to 4 (section 4.3) for a one-item-at-a-time background queue, and the live status of the other model consumers.
