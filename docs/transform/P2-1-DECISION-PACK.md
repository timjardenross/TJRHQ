# P2.1 decision pack: architecture and capability review (final for Captain review, 10 Dec 2026)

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
| Other model consumers | see 1.4 (inventory resolved from code and service configuration; Prod Ops disposition in section 10) | | | |

### 1.3 Evidence of what works (verified in stored results)

| Model and task | Result under the corrected validators (7d81ae3a3) |
|---|---|
| Understand, best case | gpt-oss:120b 3 of 4; gpt-oss:20b 2 of 4; qwen3:8b 2 of 7 (6 of 6 usable earlier before validators tightened); phi4-mini 3 of 6; models of 2B or under 0 |
| Reason | qwen3:8b 4 of 4 usable but the key-finding and inference labels fail on all four; cloud 0 of 1 |
| Synthesise | qwen3:8b 4 of 4 usable but the bottom-line grounding label fails on all four; cloud 0 of 1 |
| Overall | 23 of 58 stored replies usable (26 before the shared-word floor); 7 of 61 faithful items falsely refused (11.5 %) |
| Real content (9 Dec) | Understand 3 of 10 usable; Reason timeout; Synthesise refused; no draft |
| Integrity | lexicon-listed fabrications refused in all 26 fields; one-shared-word fabrications still pass; generated statements can launder into later stages |

### 1.4 Consumer inventory outside the edition chain (resolved 10 Dec; code and service configuration read-only, Ollama request counts from its journal)

Method: static read of each module's environment gates and model names on `origin/main`, the systemd drop-ins in force, and the Ollama server request log. Live per-consumer attribution is not in Ollama's log (it records requests, not callers); Prod Ops confirms in section 10.

| Consumer | Gate and model (verified in code or config) | Status as far as verified | Competes for the local CPU? |
|---|---|---|---|
| Prompt-injection triage (`core/security/injection_triage.py`) | `LLM_GUARDRAILS_TRIAGE=1`, local Ollama via `OLLAMA_BASE_URL`; cache last written 4 Dec | **enabled**; low volume (63 cached entries) | yes, small |
| LLM guardrails screen (`core/security/llm_guardrails.py`, `_llmsec_worker.py`) | `LLM_GUARDRAILS_PERSISTENT=1`, timeout 240 s, gemma3:4b named; cache last written 6 Dec | **enabled**; low volume (48 entries) | yes, small |
| Health LLM (`core/health/health_llm.py`) | qwen3:8b default, mistral and mistral-small named; `HEALTH_LLM_EXTERNAL_ALLOWED` empty (no external); health curation suspended by `zzzz-health-curation-suspended.conf` | **restricted** (local only; curation suspended) | when used, yes (8B) |
| Content draft worker (`core/content/draft_worker.py`) | `OLLAMA_MODEL`, qwen3:8b default | **not assessed for live use**; no scheduler job found by this scan | when used, yes (8B) |
| Captain's brief narrative (`intelligence/captains_brief.py`) | `OLLAMA_MODEL`, `OLLAMA_WEEKLY_MODEL`, `LOCAL_NARRATIVE_TIMEOUT_S` | **stopped** with AI-01 by `zzzzz-ai-attempts-stopped.conf` (base URL on a closed port, keys blank) | no while stopped |
| Brief LLM provider (`intelligence/brief/llm_provider.py`) | `OLLAMA_CLOUD_NARRATIVE=1` but `OLLAMA_CLOUD_ENABLED=false`, `OLLAMA_CLOUD_DISABLED=1`; gpt-oss:20b named | **disabled** (cloud off) | no |
| End-of-day narrative (`eod_narrative.py`, `EOD_NARRATIVE_V1`), weekly evidence (`weekly_evidence.py`), ADHD task decomposition (`adhd/task_decomposition.py`) | flag-gated; no flag set for the first | **on hold or no live caller** per earlier Transform records; not re-verified for the other two | no |
| Model router (`core/model-router/app.py`, `model-router.service`, port 8891) | active; names gemma3:4b and gemma4:12b; cloud route off | **operational as a router**; last judgement calls 28 Nov | routes to local Ollama |
| Engineering router and providers (`core/engineering/*`: qwen, kimi, glm, vm_ollama) | provider-gated; keys held | **not assessed** beyond code; build-bot path, outside intelligence editions | external providers when keyed |
| Cost governance (`intelligence/governance/llm_cost_governance.py`) | accounting module | **present**; reuse candidate for usage accounting in section 4.4 | no |

Ollama server requests (journal, all models, all callers): 102, 26, 33, 12, 51, 54 on 4 to 9 Dec; 17 in the 24 hours to 11:30 on 10 Dec. That is about 0.5 to 4 requests an hour, so today's operational model load is light and intermittent, but each 8B request occupies the CPU for minutes. The 9 Dec figure includes the evaluation and reconstruction calls.

Reading: the live consumers are the two small security screens plus whatever is intermittently using qwen3:8b. None is part of the editions. A background Understand queue would share the same 8 vCPUs, so P2.3 must measure contention rather than assume it (Prod Ops section 10).

### 1.5 Commercial, infrastructure and AI resource parameters (Captain, 10 Dec; confirmed, none is an approved purchase)

| Item | Parameter | Effect on the design |
|---|---|---|
| Existing VM | keep; EUR 20.60 a month (about A$34) | the continuous operational services stay here |
| Infrastructure target | A$50 to 60 a month in total, excluding AI subscriptions | assuming the VM counts inside it, supplementary capacity has about A$16 to 26 a month of headroom; a second permanent VM is excluded unless it fully replaces the first with a demonstrable benefit |
| Supplementary compute | Google Cloud Run Jobs and Cloud Batch preferred candidates for on-demand GPU; Asian and other lower-cost regions acceptable subject to latency, privacy and information-processing requirements | on-demand, per-job, no idle cost; any use needs rights clearance because data leaves the host; evaluate in P2.3 |
| Excluded | paid Gemini and OpenAI API services | not in any option |
| Ollama Pro (new plan) | US$60 a month included usage, no hourly or weekly limits | the earlier 20-call ledger was an approval limit, not a plan limit; the plan removes the rate constraint, not the rights constraint |
| Claude API | US$100 credits, expire 8 Jan 2027; renewal and overage controls unconfirmed | time-boxed: use only under a stated budget cap and only on rights-cleared or synthetic material; decision needed by P2.3 or the credit lapses |
| Claude Max | available for agent workflows and possible scheduled intelligence tasks | candidate for supervised, human-in-the-loop tasks; scheduled agent tasks are not authorised now |
| ChatGPT | Captain duties, strategic analysis and independent review; not API | review role only, not a pipeline component |

Rule that does not change: only openly licensed public content (and synthetic fixtures) may go to any hosted model, whatever the plan or price. Cheaper hosted capacity widens what is affordable, not what is permitted.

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
| C. Hosted capacity for permitted content | Ollama cloud (Pro plan), Claude API credits or on-demand GPU, on openly licensed items and synthetic sets only | fast, better Understand, now affordable inside the subscriptions; ideal as the independent L3 verifier | small share of real items; rights rule unchanged by price; Reason and Synthesise untested beyond n = 1 per cell | Principal scope, budget cap, credit expiry 8 Jan |
| **D. Evidence-bound claims (preferred)** | model extracts claims with quoted spans; deterministic span check; interpretation stored separately and labelled; Synthesise composes from stored items | model-agnostic; removes overlap as authority; works at current compute because work is per item and background; extractive output is easier for small models | unproven: span verification and false-refusal rate must be measured; paraphrase and numbers need care | P2.2 measurement; no spend |
| E. Do nothing more | deterministic only | zero risk | no AI capability | nothing |

Preferred: **D, executed through the hybrid model in 4.5, with B or C used only where P2.3 shows a measured need** (decision at P2.3). B in its permanent-VM form is excluded by the Captain's infrastructure direction; the GPU lever is on-demand only. D is the only option that addresses the integrity failure at its root; B and C only change speed or reach.

### 4.3 Operating model under D (design, not built)
1. Trigger (deterministic, existing story-consolidation relations): a development is new or materially changed and its source rights permit processing.
2. Understand (local, background queue, one item at a time, outside protected windows): returns claims with source ids and verbatim spans, plus clearly labelled interpretation.
3. Verify (deterministic): every span must occur in the cited source text; numbers and named entities must match; claims failing verification are dropped, not repaired; interpretation fields are kept apart and never passed on as evidence.
4. Store: finding with evidence refs and version in the existing local-file pattern next to the indicator ledger.
5. Reason (on change or due indicator): reads stored findings only; outputs go to the judgement register as judgements.
6. Synthesise (once per edition, composition from stored items with references, label for generated wording); never blocks publication, fallback is the deterministic edition.
7. Human gate remains until acceptance proves otherwise.

Open design risks to test, not assume: verbatim span matching under paraphrase and truncation; claims that are true but irrelevant; numbers in words; negation and polarity; whether small models can reliably emit exact spans.

### 4.4 Verification: a quotation that exists is not a claim that is supported

Confirming that a quoted span occurs in the cited source proves provenance, not meaning. A model can quote a real sentence and attach it to a claim the sentence does not support (wrong entity, negation dropped, a number from a different quantity, a past event stated as current, a figure quoted in a denial). Verification therefore has layers, and only the first is fully deterministic.

| Layer | Question | How | Limit |
|---|---|---|---|
| L1 Provenance | Does the span occur verbatim in a named, rights-permitted source, with offsets? | exact string match after fixed normalisation | proves existence only |
| L2 Structural consistency | Do the claim's checkable parts agree with the span? | claims are typed (quantity, event, actor-action-object, date, status); the typed fields (numbers and units, named entities, dates, polarity cue words, modality) are extracted from the claim and the span by rules and compared field by field | catches wrong numbers, swapped entities, dropped negation; does not catch subtle paraphrase |
| L3 Semantic support | Does the span, read in its context, entail the claim? | an independent verifier: a different model from the generator, run on the claim and span only, never on the generator's reasoning; abstention counts as rejection; disagreement counts as rejection | needs inference to evaluate; its error rate must be measured before reliance; not available offline |
| L4 Human gate | Is the accepted set acceptable to read? | reviewer sees claim, span and context side by side | cost in minutes; remains the control until P2.5 |

Rules that follow from this:
- A claim is a **fact** only after L1 and L2 pass and, when the claim type is not fully checkable by L2, L3 also passes. Otherwise it is stored as **unverified claim**, shown labelled, and never used as evidence.
- Interpretation, hypothesis and judgement never enter L1 to L3 as facts and are never evidence for another stage, whatever their wording overlap.
- Generated text can only become evidence by being replaced with the verified span it rests on.
- A rejection is final for that run; the system does not repair claims by asking the same model to try again against the span.

### 4.5 Hybrid execution model (provider-independent; design only)

The capabilities are defined by contract, not by provider. A task is routed by an allocation table (decided in P2.3) to one executor that satisfies the item's rights class, the budget and the deadline.

| Executor | Use | Constraint |
|---|---|---|
| Deterministic | selection, triggers, L1 and L2 verification, fallbacks, accounting | always available; the floor for every product |
| Local Ollama (8 vCPU) | permitted full-text Understand, background, one at a time | about 1 token/s; outside protected windows; share of the CPU with the security screens |
| Ollama cloud (Ollama Pro) | openly licensed content and synthetic sets; L3 verifier candidate | rights rule; the provider authority gate is Prod Ops and Principal's |
| Claude API (credits) | independent L3 verifier or Reason on rights-cleared material | budget cap, expiry 8 Jan 2027, no real restricted content |
| Subscription agents (Claude Max, ChatGPT) | supervised analysis and independent review | not a pipeline dependency; scheduled tasks not authorised |
| On-demand GPU (Cloud Run Jobs or Batch) | burst Understand or Reason for rights-cleared batches | per-job cost, region, privacy; P2.3 decision only |

Control plane (one thin layer; extend the existing `provider-spend.json` ledger and `llm_cost_governance.py`, which are Gemini-priced and do not yet cover Anthropic or Ollama Pro):
- **Task allocation** by capability, rights class and deadline; no task names a provider.
- **Usage accounting** per task and provider, written to a local ledger; a call that cannot be accounted is not made.
- **Budget enforcement** per provider and per day or month; exhaustion makes the executor ineligible, it does not spill to another provider.
- **Timeout-bounded execution** for every call; a timeout is a result (not an error) and triggers fallback.
- **Information rights** checked per item before routing, and logged; headline-only and restricted items are routed to the deterministic executor only.
- **Graceful degradation** in a fixed order: preferred executor, then the next eligible one, then deterministic; the edition is never waiting on any of them.
- **Separation of services:** the continuous operational services (collection, scheduler, editions, alerts) stay on the existing VM; AI work is a queue consumed by a separate worker process with its own resource limits, so an AI workload cannot starve the operational services.

## 5. Sequenced delivery pathway (recommendation only; nothing starts without authorisation)

| Package | Content | Needs new inference? | Output |
|---|---|---|---|
| P2.2 Evidence and validation | Detailed in `P2-2-PROPOSAL.md`: data model and provenance, L1 and L2 verification (4.4), typed-claim comparators, separation of facts, interpretation, hypotheses and judgements, labelled faithful and adversarial sets from existing material, measured rates. L3 is specified, not evaluated | **No.** Offline and spend-free on stored material only. Whether L3 can be evaluated is a P2.3 question needing separately authorised inference | verifier, measured rates, labelled set, L3 interface |
| P2.3 Model and compute allocation | From P2.2 and Prod Ops' envelope: allocation table by task and rights class across the executors in 4.5, throughput against daily volume, contention with the security screens, usage accounting design, budget caps, Claude credit use before 8 Jan, GPU on-demand costing against the A$16 to 26 headroom | bounded, rights-cleared or synthetic, only if separately authorised | allocation recommendation and any investment case for the Principal |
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
7. **Budget frame.** Confirm the section 1.5 parameters as the P2 envelope (existing VM kept, A$50 to 60 a month total, no second permanent VM, Gemini and OpenAI APIs excluded) and that no spend is authorised before P2.3.
8. **Claude API credits (US$100, expire 8 Jan 2027).** Note the time limit; decide at the start of P2.3 whether any of it is spent, on what, under what cap. Renewal and overage controls to be confirmed by the Captain before any use.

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
- 9. Whether to authorise a later corrected-harness cloud Reason and Synthesise test on synthetic or rights-cleared sets (needs spend and provider authority). Transform recommends **not before P2.2**: the verifier determines what a cloud result would mean.
- 10. Hardware versus cloud as the compute route: decide at the end of P2.3 with measured evidence (same as decision 3).
- 11. Local Understand assist: keep or retire. Transform recommends **keep, offline and human-gated**, measured against reviewer minutes, because it is the only real-content capability today and costs nothing.

Still open for Prod Ops: confirm feasibility of option D steps 2 to 4 (section 4.3) for a one-item-at-a-time background queue, and the live status of the other model consumers.

## 10. Prod Ops operational feasibility disposition (received 10 Dec 12:38; `shared/P2-1-PRODOPS-FEASIBILITY-20261210.md`)

**Disposition on option D: FEASIBLE WITH CONDITIONS, as a local, optional, background capability. Not feasible on any publication path, and not at 8B-local for Reason or Synthesise generation.** Prod Ops issues no competing plan; this section is their disposition folded into the single pack. Their report is Prod Ops' own check, not Codex assurance; items they mark unverified remain unverified here.

Why feasible: per-item work with deterministic verification and a local file store needs no new infrastructure or spend, and keeps AI off the critical path.

Conditions (design inputs for P2.3 and P2.4; none authorised now):
1. **No production queue exists.** The bench broker is benchmarks only and the router has one global lock, so a background queue must not share it. A per-item queue with state, resume, pause file, blackout windows (06:00 to 07:30, 17:00 to 18:30, plus 12:25 to 12:40) and memory and load guards is new build. Reuse the bench broker pattern.
2. **Contention is real today.** Ollama has no Nice, CPUWeight or MemoryMax and cold-loads every call (`KEEP_ALIVE=0`), and it shares the CPU with guardrail screening and the bots. Isolation (a cgroup change) or a dedicated queue host is likely needed before 24/7 background load; that is an infrastructure change needing Principal approval.
3. **Headroom:** measured times imply about 3 to 12 items an hour single-threaded outside blackouts. 15 to 30 developments a day is probably reachable only with small models or hosted capacity; a 427-event day is not. The 2 to 5 hours a day estimate is withdrawn until P2.3 measures it.
4. **Store:** a local file beside the indicator ledger is acceptable (atomic write, backup inclusion, size cap like the Emergency Alerts state file); permitted-rights sources only.
5. **Privacy:** no objection to the local-only stages. Any hosted step must carry a per-claim rights class and use the allowlist route; the router does not enforce rights for generic tasks (callers do), so the enforcement point is new.
6. **Cost controls:** no hard USD or credit control exists for Anthropic or Ollama Pro. It must be built and tested fail-closed before either carries paid traffic.

Operational facts that change the pack:
- **Anthropic API:** there is no client, authentication, route, streaming or token counting in the repository; no credit balance, expiry or renewal awareness; and no per-day cap. The US$100 credit expires 8 Jan with nothing built; building the pathway belongs to P2.4, so the credit is probably unusable in time unless a minimal supervised use is authorised sooner. Renewal and overage controls remain unconfirmed by the Principal.
- **Usage accounting that exists:** `provider-spend.json`, per-call logs, a monthly Gemini ceiling (US$15, fail-closed), per-call holds and an Ollama Cloud request window with back-off. Prices are hardcoded for Gemini only. This is the base to extend (section 4.5 control plane), not a finished control.
- **Scheduled agents:** no headless scheduled Claude agent, token or budget pattern exists; the two candidate timers are inactive. Claude Max terms for unattended scheduled use are not verified and need a Captain or Principal check against the plan terms.
- **Cloud Run Jobs, Cloud Batch and other regions:** none exists; adds an egress, rights and security boundary, new credentials and spend. Not feasible within P2.1; consider only if P2.3 shows measured need. Latency is acceptable for background work; data residency and the information-processing boundary need review.
- **Ollama Pro:** client exists but is code-blocked and disabled by privacy containment; needs modification and Principal re-authorisation; subscription-first fits.
- **Code status:** the AI-task contracts and evaluation tools are on Transform's branch, not in main or production; nothing of P2 is deployed, so every pathway starts from unmerged code.
- **Retire list:** none of the section 3 retire items has a live caller (AI-01 stopped, AI-07 dormant, AI-11 suspended). Safe.
- **Consumers (corrects 1.4):** live or on demand: the model router (guardrails pool of four workers, global lock, 240 s), injection triage, the Telegram bots (router first, cloud fallback disabled), the command centre health model (local only), ADHD decomposition (on demand, local only). Timers inactive (checked): capture enrichment, health weekly and OSINT, hq-evolution, self-improving-system, engineering dispatch and sync, vm-processing, memory consolidation, daily ops cycle. Not verified live: `EOD_NARRATIVE_V1`, `PDB_JUDGEMENTS_V1`, `BRIEF_JUDGEMENTS_V1`. Not traced: narrative intelligence, the draft worker unit, advisory and coordination, platform reasoning, insight and memory, `tools/*`. There is no single register of consumers.

Operational acceptance measures added by Prod Ops (join section 6):
- AI-off drill daily with zero model calls and on-time editions.
- No model work inside blackout windows.
- Critical-unit regression (Emergency Alerts cycle time, brief on time) within 5 % over a full day with the background queue running.
- A hard USD or credit control tested fail-closed before any paid call.
- A complete consumer register with live flags.

Effect on the recommendation: option D stands. Hosted and subscription routes are all gaps (no Anthropic client, no hard cost control, no scheduled-agent pattern, no queue), which strengthens the case for P2.2 being offline and for P2.3 deciding allocation only after P2.2 shows whether the design works.

## 11. Final recommendation to the Captain

1. **Architecture.** Adopt option D (evidence-bound claims, verification layers L1 to L4, section 4.4) inside the provider-independent hybrid model (4.5). The deterministic editions are the product and are unchanged. Reason and Synthesise are composition over stored verified items, not free generation, and are not allocated to local 8B.
2. **Proceed to P2.2** as specified in `P2-2-PROPOSAL.md`: offline, spend-free, no inference, no cloud, additive code on a Transform branch, about 6 to 7 working days (estimate). It tests whether claim-to-span verification separates supported from unsupported claims at all, and reports where it cannot.
3. **Do not start** the queue, resource isolation, Anthropic pathway, scheduled agents, cost-control build or any GPU or hosting work. They are P2.3 and P2.4 candidates whose need depends on P2.2.
4. **Time-sensitive item:** the Claude credits expire 8 Jan. Either accept that they may lapse, or authorise a minimal, supervised, rights-cleared use design in P2.3 (week of 14 Dec) with a stated cap; the Principal confirms renewal and overage controls first.

Remaining material decisions (consolidated with section 7 and 9): direction and P2.2 approval; the P2.2 acceptance numbers; budget frame; credit position; hosted-AI scope unchanged; editorial question on the bottom-line lead; human gate until P2.5; keep or retire local Understand (recommend keep, offline and human-gated); later cloud test (recommend not before P2.2); hardware and hosting route (decide at the end of P2.3); Claude Max scheduled use (verify plan terms first).
