# AI Task and Transaction Effectiveness Review

**Revision 2, 8 December 2026.** This revision incorporates:
- the completed Prod Ops register (`REGISTER-STATUS-20261208.tsv`; 41 of 41 IDs, none unverified);
- the joint direction of 8 December.

Revision 1 is `b9879080d`.

**Owner:** Transform (PDB). The review is functional and analytical. Execution methods, models, providers, infrastructure and databases are out of scope. They follow once purpose, tasks, transactions, instructions and effectiveness are established.

**Status:** advisory. Nothing here is implemented, retired, reactivated or reconfigured. The Principal positions P1–P7 are applied as design directions, not authorisations.

**Companion file:** `AI-TASK-TRANSACTION-ASSESSMENT.csv`. It has one row per register ID, plus the newly identified workloads. Identifiers are unchanged. Current production state (Prod Ops) and the proposed change are in separate columns.

## 1. Evidence basis

| Source | Use |
|---|---|
| Prod Ops `REGISTER-STATUS-20261208.tsv` and `evidence/<ID>.txt`, revision of 18:00 | Current production state, control, trigger, caller, prompt path and pending change, at production HEAD `8fa0bd658`. PRs 923, 924, 926, 927 and 928 are undeployed and appear only as pending changes. |
| Code read of `8fa0bd658` (four independent reads, spot-checked) | Instructions, inputs, validation, persistence and readers. |
| Router call log since 28 Nov (metadata only) | Attempt and failure counts. |

Where the Prod Ops mapping of an ID differs from revision 1, the Prod Ops mapping is used and the difference is noted:
- **AI-15** is the orphaned `narrative_intelligence.py`.
- **AI-05** covers both weekly summaries.
- **AI-34 and AI-35** are RETIRED: their consumer (LCARS) and the B1a unit are both retired.

## 2. Findings

1. **None of the 41 workloads delivers an AI output to a reader today.**
   - Six are FAILING: AI-01, AI-03, AI-05, AI-08, AI-09 and AI-13. All six fail for the same reason: CPU-only local inference, 60 s client timeouts, and no hosted keys.
   - Eight run deterministically, one is a specialist TTS service (X-05), and the rest are suspended, retired or dormant.
   - Every product the reader receives (editions, weekly brief, alerts, emergency digest) is deterministic. Restoring AI here is therefore a design decision about value, not a repair.
2. **The Ollama Cloud narrative cannot fire at this HEAD.** `llm_provider.py:224` forces local-only before the cloud branch, because `AUTHORISED_HOSTED_WORKLOADS` is empty. This finding is routed to provider rationalisation, as directed. It is not reassessed here.
3. **Unused does not mean suspended.**
   - AI-18, AI-20, AI-21 and AI-24 have no control.
   - AI-19 has a control only in tg-xo and command-bus.
   - AI-14 still has a reachable local research path.

   The proposed dispositions do not rely on these being safe.
4. **Most historical AI steps reworded deterministic results or produced output nobody read.** The capabilities they were meant to serve are still needed: prioritisation, significance, research, enrichment, cross-domain connection and cumulative knowledge. Section 3 maps each one to where it now lives.
5. **The only analytical designs worth preserving are AI-11, AI-12 and the unregistered evolved-insight job.** AI-11 and AI-12 favour abstention, require competing explanations and dated indicators, and are checked by code. The evolved-insight job (X-10) has a deterministic connection finder and a falsifiable insight test. None of the three reaches the delivered product.
6. **Correction to revision 1, X-05.** Chatterbox is ON. It generates audio after every edition, because Kokoro is not configured and the scheduler falls back to the Chatterbox URL. Prod Ops found no fetch of the cached audio in 7 days. **P4 decided (Principal, 8 Dec): retire Chatterbox and discontinue automatic brief audio, with no migration to Kokoro.**
7. **Two security defects** are in the existing remediation pathway:
   - AI-16 health output is printed to the journal;
   - X-05 accepts a client-supplied `voice_ref` path and has no length cap.

## 3. Capabilities preserved

Retiring an implementation is not retiring a capability.

| Capability | Historical implementation (current state) | Why it was ineffective | Where it lives now |
|---|---|---|---|
| Intelligent prioritisation | AI-06 shadow scoring (ON-DETERMINISTIC); AI-07 re-scoring (DORMANT) | Blank inputs, no rubric, output never read | Deterministic ranking (T1) **plus** the T2 triage step. The model judges which developments matter and why, over the ranked pack. That is a significance judgement, not a numeric score. |
| Significance assessment | AI-01 "so what" sentences (FAILING) | One sentence per event, with a banking frame, and not in the delivered product | T2 assessment: significance, structural change, consequence. Integrated into T1 by design. |
| Research | AI-12 research stages (SUSPENDED); AI-14 capture research (latent) | AI-12 is sound but has 8+ fixed stages. AI-14 has no retrieval. | T2 targeted research, with depth chosen per development, tool-enabled retrieval and source quality recorded. Research on personal captures remains outside the priority scope (Defer). |
| Enrichment | AI-07; AI-23 capture classification (SUSPENDED) | AI-07 unreachable; AI-23 writes to canonical tables | Deterministic enrichment at collection, plus T2 context retrieval. Capture classification deferred; propose-only if restored. |
| Cross-domain connection | AI-10 correlation synthesis (ON-DETERMINISTIC, AI skipped); X-10 evolved insight (unregistered) | AI-10 paraphrased statistics and had no reader. X-10's consumer, LCARS, is retired. | T2 relationship step. X-10's deterministic Understanding Engine connections become a T2 input. The model explains connections that have already cleared the deterministic bar, and may propose new ones only as hypotheses. |
| Cumulative knowledge | X-01 embeddings (SUSPENDED); judgement register | Embedding blocked by construction; keyword fallback ineffective | Section 6: register and indicator ledger, plus a retrieval layer. Semantic retrieval is kept open. |
| Outage and emergency analysis | AI-08 (FAILING); X-04 overview (off) | A binary keyword question; a paragraph rephrasing deterministic sections | Deterministic alerting and formatting (P5). Material outages and emergencies enter T2 for analysis like any other development. |
| Suppression quality assurance | AI-13 (FAILING) | Verdicts never read | A deterministic list of relevant suppressed items, fed to the T2 challenge step's omission check. |
| Personal health interpretation | AI-16 (SUSPENDED); AI-34 and AI-35 (RETIRED) | Prose that restated computed statistics | Split into H1 (deterministic reporting) and H3 (interpreting patterns across observations, local only). Section 4.4. |

## 4. Transactions

Each transaction runs from trigger to accepted outcome and has explicit completion, failure and abstention conditions. Every AI step consumes deterministic preparation. Every AI output is validated by code before it reaches a reader.

### 4.1 T1a Morning edition, T1b Evening edition

The two editions have distinct purposes.

| | T1a Morning | T1b Evening |
|---|---|---|
| Purpose | Establish the operating picture: what is happening, what is emerging, the strategic context, and the priorities for the day | Assess what materially changed since the morning, revisit the morning's assumptions and judgements, and identify what remains unresolved and the indicators to watch overnight |
| Deterministic steps | Collection, publication status, selection, significance sections, standing-judgement digest | Change since the morning edition (new, updated or resolved), morning judgements with their indicators, items still unresolved |
| Reasoning input (T2) | T2-M run at the morning cutoff | T2-E run at the evening cutoff, given the morning's T2-M output as an explicit prior |
| Integration | T2 judgements form the executive assessment and lead sections. Developments without a judgement appear under the deterministic significance sections. | T2-E "revisited" results lead: confirmed, revised or withdrawn. New judgements and open questions follow. |
| Completion | Edition delivered on schedule | Same |
| Failure | Fixed-format edition, stating that reasoning was unavailable and why | Same |
| Abstention | "No assessment this edition", with the reason | "Nothing material changed", stated plainly when true |

Retired from the historical path:
- the portal ORI narrative;
- per-event "so what" sentences;
- the model quality and risk checks that only logged;
- the generic system prompt;
- the five-provider chain.

These are AI-01, AI-02, AI-03 and AI-04.

### 4.2 T2 Reasoning

T2 consolidates AI-11 and AI-12 and preserves their strengths:
- abstention favoured;
- no restated headlines;
- competing explanations required;
- dated indicators required;
- confidence set by code;
- code-side claim validation;
- an adversarial challenge;
- named outcomes.

Depth adapts to the material. The bound is the deadline and the budget, not a fixed number of calls.

| Step | Kind | What it does |
|---|---|---|
| 1. Pack | Deterministic | Eligible candidates under the existing item-level and release-gate controls. Standing judgements, and indicators falling due. Retrieved context (section 6). X-10 deterministic connections. The suppressed-but-relevant list (the AI-13 replacement). |
| 2. Triage | Model | For each development: none, note, assess, or research-then-assess, with the reason. Flags possible connections to standing judgements or other domains. |
| 3. Targeted research | Model with tools | Only for "research" items. Retrieval over the local store and allowlisted official pages. Records each source's provenance and quality. Stops when the question is answered or the budget is reached. |
| 4. Assess | Model | Judgements, standing-judgement updates and abstentions (instruction 7.2 or 7.3). |
| 5. Challenge | Model, independent instruction | Evidence quality; omissions against the pack and the suppressed list; stronger competing explanations; missed cross-domain relationships; whether the significance claimed is justified (7.5). |
| 6. Revise | Model, conditional | Runs only on items the challenge marked "revise", or on omissions it judged material. One round. |
| 7. Validate | Deterministic | Evidence references, claim gate, corroboration tier (7.1), indicator dates, headline restatement, confidence. |
| 8. Record | Deterministic | Append to the register: judgements, updates, abstentions, the challenge record, and indicator due dates. |

- **Completion:** a validated register entry, or a recorded abstention, before the edition cutoff.
- **Failure:** a named outcome. The edition proceeds without reasoning.
- **Abstention:** recorded with its reason and what evidence would change it. It is never inferred from a malformed reply.
- **Budget:** a per-edition deadline (the cutoff) and a per-run allowance. Triage spends depth where significance warrants it. When the budget runs low, unassessed items fall back to "note".

### 4.3 T4 Weekly intelligence

T4 replaces AI-05 and absorbs the weekly health section. It is a cumulative product, not a summary of the daily editions.

| Step | Kind | What it does |
|---|---|---|
| 1. Week pack | Deterministic | The week's T2 register changes; indicators that fell due and their outcomes; judgements strengthened, weakened or retired; developments that recurred across editions; cross-sector co-occurrence; curated health signals (H2). |
| 2. Synthesis | Model | Emerging patterns, changes in direction, cross-sector relationships, evolution of judgements, indicator outcomes, and implications for the coming week (7.6). |
| 3. Challenge | Model | Omissions and unsupported pattern claims (7.5, adapted). |
| 4. Validate and deliver | Deterministic | Delivered as the weekly brief. |

Output length follows content. The 2–4 sentence and 700-character limits are removed.

### 4.4 Health intelligence: three distinct tasks

| Task | Replaces | Kind | Purpose | Constraints |
|---|---|---|---|---|
| **H1 Deterministic health reporting** | AI-34/AI-35 output; the computed part of AI-16 | Deterministic | Report computed metrics, changes against baseline, flags and data gaps | Personal data; local only |
| **H2 Public health research intelligence** | AI-17 curation; the weekly health section | Model | Curate public research and regulatory signals for evidence quality, maturity, applicability and safety, and for whether they change existing understanding (7.7). Feed T4. | Existing processing restrictions: no publisher text on any hosted path. Historical backlog kept as an archive with selective recovery (P7). |
| **H3 Personal health synthesis** | The interpretive part of AI-16 | Model, local only | Interpret patterns across observations over time: co-occurrence, sequence, persistence, change in pattern, and alternative explanations, including data artefacts. This is distinct from restating statistics (7.8). | Local only; stays suspended until re-enabled under existing authority. The log leak is fixed first. No diagnosis or medical advice. |

### 4.5 Supporting AI and security controls

These are not functional transactions.

| ID | Role | Disposition |
|---|---|---|
| X-06 Router guardrail checks | Security control on router input and output | **Retain.** Measure what it blocks; no record of that exists today. |
| AI-27 Model health checks | Operational control | **Improve.** No probe runs today (DORMANT), and its only caller is being uninstalled. Re-establish a metadata check. |
| AI-28 Model security testing | Assurance | **Improve.** It runs live and cloud inference, not stubs. Retarget after PR 928. Isolate its log. |
| AI-26 Engineering review | Engineering assurance (P6) | **Redesign.** Keep one fail-closed review gate. Remove dispatch, batch and the redundant provider modules. |
| X-02 Self-improvement | Engineering assurance (P6) | **Replace** with static rule checks. |
| X-05 Chatterbox TTS | Specialist audio | **Retire** (P4 decided). Discontinue automatic brief audio. No replacement service. Prod Ops carries it out through the approved retirement pathway. |

## 5. Assessment by workload: current state and proposed change

**State** is Prod Ops `state_now`, verified for all 41 IDs. **Primary** is the one proposed disposition. **Secondary** lists other actions.

| ID | State now | Purpose (validated) | Primary | Secondary actions | Into |
|---|---|---|---|---|---|
| AI-01 | FAILING | Morning operating picture | Redesign | Remove the "so what", quality and risk calls | T1a + T2 |
| AI-02 | ON-DETERMINISTIC (no AI step) | Evening assessment of change | Redesign | — | T1b + T2 |
| AI-03 | FAILING (same run as AI-01) | Same as AI-01 | Consolidate | — | T1a |
| AI-04 | ON-DETERMINISTIC (AI not reached) | Daily signal prose | Retire | Its capability lives in T1a | — |
| AI-05 | FAILING | Weekly intelligence | Redesign | Absorb the weekly health section | T4 |
| AI-06 | ON-DETERMINISTIC | Prioritisation | Retire (LLM shadow) | Keep the heuristic; T2 triage takes the judgement role | T1, T2 |
| AI-07 | DORMANT | Ambiguous re-scoring | Retire | Its capability lives in T2 triage | T2 |
| AI-08 | FAILING | Outage scope | Replace (deterministic, PR 928) | Material outages assessed in T2 | — |
| AI-09 | FAILING | Downdetector thresholds | Replace (rule, PR 928) | — | — |
| AI-10 | ON-DETERMINISTIC (AI skipped) | Cross-domain correlation | Retire (AI step) | Capability moves to T2 relationships and H3 | T2, H3 |
| AI-11 | SUSPENDED | Evidence-bound judgements | Consolidate | Keep the validators and outcome model | T2 |
| AI-12 | SUSPENDED | Research, assessment, challenge | Redesign | Adaptive depth instead of fixed stages | T2 |
| AI-13 | FAILING | Suppression quality assurance | Replace (deterministic list) | Feeds the T2 omission check | T2 input |
| AI-14 | ON-DETERMINISTIC (latent AI path, no control) | Research on captured items | Retire | Research capability lives in T2. Personal-capture research deferred. Needs a control. | — |
| AI-15 | DORMANT (orphan) | Health narrative | Retire (orphan code) | Capability lives in H2 and T4 | H2 |
| AI-16 | SUSPENDED | Personal weekly health | Redesign | Fix the log leak first; H1 output now | H1 + H3 |
| AI-17 | SUSPENDED | Public health curation | Improve | Revised instruction; backlog kept as archive (P7) | H2 |
| AI-18 | ON-DETERMINISTIC (no control) | Infrastructure state | Replace (template) | — | T1 section |
| AI-19 | PARTIAL-CONTROL | Commander synthesis | Retire | Remove model references in scheduler, router and capacitybot (PR 924) | — |
| AI-20 | DORMANT (no control) | XO debrief | Defer | Needs an effective control meanwhile | — |
| AI-21 | DORMANT (no control) | XO conversation | Retire (PR 928) | Retarget the garak gate | — |
| AI-22 | RETIRED (B2) | Regulatory crosswalk | Defer (P3) | Reclassify as regulatory analysis | T5 if approved |
| AI-23 | SUSPENDED | Capture classification | Defer | Propose-only if restored | — |
| AI-24 | ON-DETERMINISTIC (no control) | Content drafting | Retire | — | — |
| AI-25 | RETIRED (ER-G1) | Mission brief | Retire | — | — |
| AI-26 | SUSPENDED | Engineering review | Redesign (P6) | Keep only the fail-closed gate | 4.5 |
| AI-27 | DORMANT | Model health | Improve | Re-establish a metadata probe | 4.5 |
| AI-28 | DORMANT (manual) | Security testing | Improve | Isolate the test log | 4.5 |
| AI-29 – AI-33 | RETIRED (LCARS) | LCARS chat and workbench | Retire | — | — |
| AI-34 | RETIRED (B1a) | Capacity report | Retire (implementation) | Capability lives in H1 | H1 |
| AI-35 | RETIRED (B1a) | Trend sentence | Retire (implementation) | Capability lives in H1 | H1 |
| AI-36 | DORMANT | REVS content | Defer | Development only | — |
| X-01 | SUSPENDED | Semantic recall | Redesign | Tag retrieval now; semantic option kept (section 6) | C2 |
| X-02 | SUSPENDED | Repo improvement | Replace (rule checks) | — | 4.5 |
| X-03 | SUSPENDED | External tool fit | Defer | — | — |
| X-04 | ON-DETERMINISTIC | Emergency digest | Replace (deterministic formatting, P5) | Analysis lives in T2 | T2 |
| X-05 | ON | Brief audio | Retire (P4 decided) | Remove the scheduler's pre-generation calls, configuration and dedicated resources (Prod Ops retirement pathway) | — |
| X-06 | Unregistered; last call 5 Dec | Guardrail checks | Retain | Measure effectiveness | 4.5 |
| X-07 | Unregistered (LCARS) | Google Cloud TTS | Retire | Goes with LCARS | — |
| X-08 | Unregistered; stopped 12:02 | tjrhq-bench | Defer | Belongs to the later model-evaluation phase | — |
| X-09 | Unregistered (orphan) | health_signal_synthesis and related orphans | Retire | — | — |
| X-10 | Unregistered; 4-hourly; 0 candidates | Evolved insight (cross-domain) | Consolidate | Deterministic connections become T2 input; model step absorbed | T2 |

Section 9 reconciles the counts.

## 6. Context and continuity

### C1 Structured continuity

This is the judgement register, extended into an indicator ledger:
- every judgement's indicators, with their due dates;
- the observed outcome and when it was observed;
- each standing judgement's revisions.

T2 step 1 loads what falls due. T1b and T4 read outcomes from the ledger rather than re-deriving them. This is the main mechanism for cumulative intelligence. It needs no new store: it extends the existing append-only register.

### C2 Retrieval of related history

- **Now:** deterministic retrieval over the local store and the register. It matches by entity, source, PIR tag, domain and time window, and ranks by overlap and recency. This is sufficient to bring back:
  - earlier reports on the same entity;
  - standing judgements on the same subject;
  - recurring developments.
- **Not sufficient:** relationships where vocabularies differ. Examples are a shipping incident and an energy-price movement, or a regulatory consultation and an enforcement trend. Tag overlap misses these. That is the lexical limitation already recorded in the increment 5 selection findings.
- **Semantic retrieval stays open.** Its historical failure was implementation and authority: embedding was blocked by construction, the keyword fallback matched whole query strings, and it wrote to the wrong column. That is not evidence against the approach. It is reconsidered when both of these hold:
  - an evaluation on authorised fixtures shows retrieval gains over tag matching, on pairs of related developments described in different vocabulary;
  - the execution location meets existing restrictions.

  The choice of embedding model or service belongs to the later technology phase.

### C3 Reasoning memory

T2 records the reasoning behind each judgement (competing explanations, the challenge outcome) and not only its conclusion. A later run can then see why a view was held and test it against new evidence.

**Assessment.** C1 and C2 (now) are sufficient to begin cumulative intelligence. C2's semantic extension is likely to be needed for cross-domain relationships. That should be decided on evidence.

## 7. Revised instructions

These replace the current prompts for retained AI steps. Each is complete as written; placeholders are in `{braces}`. The text is the same whichever execution method runs it.

### 7.1 Shared analytic standard

Every T2 and T4 instruction includes this text.

```
PURPOSE. The reader wants to understand the world, not only its risks. Explain what is happening,
why it matters, what it changes and what to learn from it. Operational and executive risk is one
lens among several (strategic, economic, technological, scientific, social), not the default frame.

WHAT GOOD ANALYSIS DOES
- Significance: why this matters beyond the event itself; for whom; at what scale.
- Structural change: whether this alters an underlying condition, trend or balance, or is noise.
- Consequences: plausible first- and second-order effects, with their timing.
- Relationships: links to other developments or domains that the evidence supports.
- Opportunities as well as threats.
- Uncertainty: what is not known, what would resolve it, and how much it matters.
- Learning: the concept, mechanism or context a thoughtful reader should take away.
Do not restate headlines. Do not pad. Length follows substance.

EVIDENCE STANDARD
- Facts. A primary authoritative source speaking within its own authority (a regulator on its
  decision, an agency on its data, a company in its filing) establishes a fact on its own. A single
  secondary report establishes only that it was reported; say "reported by {source}". A secondary
  report is stated as fact when an independent origin or the primary source confirms it.
- Inferences. A minor inference may rest on one line of evidence if its basis is stated. An
  inference that would change priorities, a standing judgement or a decision needs at least two
  independent lines of evidence. Otherwise present it as a hypothesis, with what would confirm or
  refute it.
- Publication status. "Published earlier" and "undated" material is context, never a new development.
- Cite evidence ids for every factual statement. State a cause only where the evidence states it.
- You do not assign confidence; the system does, from the evidence.
```

### 7.2 T2-M Morning assessment

```
{7.1}
You are writing the reasoning for the MORNING edition. Its job is to set the operating picture:
what is happening, what is emerging, the strategic context, and what deserves attention today.
Inputs: triaged developments with evidence and research notes; standing judgements and indicators due;
retrieved related history; deterministic cross-domain connections; the list of relevant items that
were suppressed.
Produce:
1. judgements[]: for each development you assess, a judgement covering significance, structural
   change, consequences, relationships, at least one competing explanation and what would
   distinguish it, forward indicators (what to observe, by when), and what the reader should learn.
2. standing_updates[]: for each standing judgement the evidence bears on: strengthened / weakened /
   unchanged / retire, with evidence.
3. priorities[]: the few things that matter most today and why, ranked by significance rather than
   by volume of reporting.
4. abstentions[]: developments you considered but could not responsibly assess, with the reason and
   what would change that.
Fewer judgements are better than weak ones. Return only JSON matching the schema.
```

### 7.3 T2-E Evening assessment

```
{7.1}
You are writing the reasoning for the EVENING edition. Its job is to assess change since the morning.
Inputs: the morning's judgements, priorities and indicators (your priors); developments since the
morning cutoff; indicators due; retrieved history; the suppressed-relevant list.
Produce:
1. revisited[]: for each morning judgement and priority: confirmed / revised / withdrawn /
   too early, with what changed and the evidence. Say plainly where the morning view was wrong.
2. judgements[]: new developments that materially change the picture (same content as the morning
   assessment).
3. unresolved[]: open developments, what is still unknown, and the indicators to watch overnight and
   tomorrow, each with a date.
4. abstentions[].
If nothing material changed, say so; do not manufacture change. Return only JSON.
```

### 7.4 T2 Triage and targeted research

```
TRIAGE. For each candidate development decide: none | note | assess | research_then_assess, with
a one-line reason. Choose depth by significance and uncertainty, not by volume of coverage. Mark
possible links to standing judgements or other domains. Flag any development whose importance
depends on a fact you do not have.

RESEARCH (research_then_assess items only). State the question you need answered. Use only the
retrieval tools provided. For each source record: origin, whether it is primary, its date, and
whether it is independent of the sources already held. Stop when the question is answered, when two
searches return nothing new, or when the budget is reached. Report what you found, what you could not
find, and whether the answer changes the development's significance. Never fill gaps from memory.
```

### 7.5 T2 Challenge

```
You are an independent reviewer. You did not write the drafts. Assume each draft is wrong or
incomplete until the evidence shows otherwise. Assess:
1. Evidence quality: is each fact supported at the required tier (primary authority, independent
   confirmation, or labelled as reported)? Is any consequential inference resting on one line of
   evidence?
2. Omissions: compare the drafts against the full pack and the suppressed-relevant list. Which
   significant developments, standing judgements or indicators due were ignored? Which evidence that
   cuts against a draft was left out?
3. Competing explanations: is a stronger alternative ignored or dismissed without reason?
4. Relationships: are cross-domain connections missed, or asserted without evidence?
5. Significance: is the claimed importance justified, overstated or understated?
6. Value: does each draft teach the reader something, or does it restate the news?
Return JSON: per draft {verdict: keep|revise|withdraw, defects[], required_change}, and
omissions[] {item, why_material, recommended_action}. Do not write new judgements yourself.
```

### 7.6 T4 Weekly intelligence

```
{7.1}
Write the weekly intelligence assessment from the week pack: register changes, indicator outcomes,
recurring developments, cross-sector co-occurrence, and curated health research.
Cover:
- emerging patterns that are visible only across the week;
- changes in direction;
- cross-sector relationships;
- how the standing judgements evolved and why;
- which indicators came due and what happened (including forecasts that proved wrong);
- implications and indicators for the coming week;
- the main lesson of the week.
Length follows substance. If the week was quiet, say so and explain what that itself indicates.
Cite pack item ids. Return JSON sections with prose fields.
```

### 7.7 H2 Public health research curation

This replaces `health_signal_curation.py:90-148`.

```
You curate public health research and regulatory signals for an informed non-specialist reader.
Decide PUBLISH, REJECT or ESCALATE, and assess:
- evidence_quality: study type and strength (e.g. meta-analysis/RCT, observational, preclinical,
  modelling, expert opinion, regulatory action), and obvious limits (sample, duration, surrogate
  endpoints, conflicts declared);
- maturity: early signal | emerging | replicated | established | regulatory action;
- applicability: who it applies to and how far it generalises;
- safety: whether it reports a safety concern, recall or adverse effect;
- novelty: whether it materially changes existing understanding, confirms it, or merely restates it.
PUBLISH when the finding is credible for its maturity and either changes understanding or is
safety-relevant in a priority area ({priority_domains}). REJECT off-topic, promotional, duplicate,
protocol-only or unusable material. ESCALATE when relevance, quality or safety cannot be judged from
what is supplied; a wrong PUBLISH or REJECT is worse than ESCALATE.
Judge only from the fields supplied. Return only JSON with the fields above plus decision and a
one-sentence reason.
```

Transaction changes:
- Code pre-sets `safety` where the FDA flag or adverse-event field establishes it.
- Near-duplicates inherit a result only when their normalised titles are identical.
- Abstract text is supplied only on a local path.
- The historical backlog is not processed automatically. It is recovered selectively, by named query (P7).

### 7.8 H3 Personal health synthesis (local only)

```
You are interpreting the Captain's own health observations over {period}, given computed metrics,
baselines, flags, logged intentions and decisions. The statistics are already computed; do not
restate them. Interpret:
- patterns across observations: what tends to co-occur or follow what, persistence, and changes
  in pattern against baseline;
- plausible explanations for each pattern, including data artefacts (missing days, device change,
  logging habits);
- what is not established, and what further observation would distinguish the explanations;
- whether patterns relate to stated intentions or decisions.
No diagnosis and no medical advice. Use "may", "is consistent with", or "not enough data" as the
evidence warrants. Return JSON: patterns[], explanations[], open_questions[], data_gaps[].
```

### 7.9 Deterministic formats

These replace model prose:
- **H1 health reporting:** fixed order of change against baseline, flags, intentions and data gaps, using a phrase table.
- **AI-18 infrastructure:** "{domain}: {state} since {time}; next: {step}".
- **X-04 emergency digest:** grouped by state and hazard, with the highest severity. It keeps the rules on national statements, all-clears and advice.
- **AI-13 suppressed-relevant list:** event IDs with relevance ≥ 0.5 and a PIR or vendor-tier match.

## 8. Acceptance criteria

Successful model execution is not evidence of effectiveness. Each transaction is accepted on seven dimensions:
1. purpose;
2. usefulness;
3. analytical depth;
4. intellectual value;
5. evidence integrity;
6. timeliness;
7. downstream consumption.

**How they are measured:**
- **Automatic checks:** validators and timing.
- **Reader rubric:** a structured assessment by the Principal or a delegated reviewer of each edition during evaluation. Increment 5 categories, each rated "demonstrated", "not demonstrated" or "cannot be assessed".
- **Consumption evidence:** downstream use recorded in the register or ledger.

| Txn | Purpose | Usefulness | Depth and intellectual value | Evidence integrity | Timeliness | Consumption |
|---|---|---|---|---|---|---|
| T1a | The rubric confirms the edition sets the operating picture and priorities | Priorities are actionable; the reader can state what matters today | Lead assessments explain significance and context, not events | No undated or earlier item presented as new; every reasoning line validated | Delivered on schedule with or without T2 | Priorities and judgements are referenced by T1b |
| T1b | Assesses change and revisits the morning view | Clear what changed and what is open | States where the morning view was wrong | As T1a | On schedule | Unresolved items and indicators enter the ledger |
| T2 | Judgements, updates and abstentions produced, or a stated reason for none | At least half of judgements rated useful in review | Each judgement has significance, a competing explanation and dated indicators. Rubric: structural insight and learning present. Restated headlines: 0. | 100% of facts at the required tier; consequential inferences meet the two-line rule or are labelled hypotheses; the challenge's omission findings are resolved or recorded | Completes before cutoff, or the edition proceeds | Judgements appear in the edition; indicators are tracked to their outcome; later runs cite earlier judgements |
| T4 | Cumulative, not a recap | The reader learns what the week means | Patterns, direction changes and indicator outcomes covered, including forecasts that proved wrong | Every claim cites a pack item | Delivered Monday morning | Feeds the following week's standing judgements |
| H2 | Every new signal decided within 7 days | Published items rated relevant in review | Quality, maturity, applicability, safety and novelty recorded for each | No publisher text on any hosted path; schema-valid output or ESCALATE | Weekly | Published items appear in T4 |
| H3 | Patterns interpreted, not restated | Rated useful by the Principal | Alternatives and data gaps stated | Local only; no diagnosis | Weekly | Read by the Principal |
| Deterministic replacements | Same content as the current fallback or better | — | — | No model call; existing tests pass | Unchanged | Unchanged consumer |
| Controls (X-06, AI-27, AI-28) | Control is demonstrably active | Blocks and failures recorded | — | — | Continuous or scheduled | Ops alerting |

## 9. Register reconciliation

### 9.1 Classification

| Class | IDs |
|---|---|
| Functional transactions | AI-01–AI-25, AI-29–AI-36, X-01, X-03, X-04, X-07, X-09, X-10 |
| Supporting AI | X-05, X-08 |
| Security and assurance controls | X-06, AI-27, AI-28; engineering assurance AI-26, X-02 |

### 9.2 Current state (Prod Ops `state_now`), 41 registered IDs

| State | Count |
|---|---|
| FAILING | 6 |
| ON | 1 |
| ON-DETERMINISTIC | 8 |
| SUSPENDED | 9 |
| PARTIAL-CONTROL | 1 |
| RETIRED | 9 |
| DORMANT | 7 |

These counts follow Prod Ops' revised README. Their message before revision counted 10 SUSPENDED, because AI-19 had not yet been relabelled PARTIAL-CONTROL.

### 9.3 Proposed primary disposition (46 IDs: 41 registered plus X-06 to X-10)

| Disposition | Registered IDs | New IDs |
|---|---|---|
| Retain | 0 | 1 (X-06) |
| Improve | 3 (AI-17, AI-27, AI-28) | 0 |
| Consolidate | 2 (AI-03, AI-11) | 1 (X-10) |
| Redesign | 7 (AI-01, AI-02, AI-05, AI-12, AI-16, AI-26, X-01) | 0 |
| Replace | 6 (AI-08, AI-09, AI-13, AI-18, X-02, X-04) | 0 |
| Retire | 18 | 2 (X-07, X-09) |
| Defer | 5 (AI-20, AI-22, AI-23, AI-36, X-03) | 1 (X-08) |
| **Total** | **41** | **5** |

The 18 registered retirements are AI-04, 06, 07, 10, 14, 15, 19, 21, 24, 25, 29–33, 34, 35 and X-05.

Eight of those retirements (AI-25, AI-29–AI-35), and one deferral (AI-22), are already in effect in production (RETIRED). Each retirement names where its capability now lives (section 3) or records that the capability is unnecessary:
- AI-24: content drafting outside scope;
- AI-25: mission brief, no caller;
- AI-29 to AI-33: LCARS UI.

### 9.4 Register corrections

- AI-02 has no AI step.
- AI-03 is the same run as AI-01.
- AI-10 is the 07:30 correlation job.
- AI-15 is orphaned.
- AI-19 is reached from XO `/advise` and `/challenge`.
- AI-28 makes live and cloud inference.
- AI-34 and AI-35 were LCARS routes.
- X-04 goes through the router route.
- X-05's brief audio ran on Chatterbox. It is now retired by P4.

New IDs X-06 to X-10 are proposed for Prod Ops and Codex to confirm.

## 10. Principal positions applied and open points

| # | Position | Applied as |
|---|---|---|
| P1 | Consolidate the editions and reasoning, subject to the refined design | T1a, T1b and T2 (4.1, 4.2) |
| P2 | Retire unnecessary workloads, preserving capabilities | Section 3, 9.3 |
| P3 | Crosswalk stays deferred | AI-22 Defer |
| P4 | **Decided 8 Dec: approved for retirement.** The Principal does not use brief audio. | X-05 Retire. Discontinue automatic brief audio generation. No migration to Kokoro, no replacement service and no further assessment of audio alternatives. Prod Ops retires it through the existing approved pathway, under established assurance and security controls: scheduled pre-generation calls, configuration, dependencies and dedicated resources. Evidence: Prod Ops, 18:24 (no audio fetch in 7 days). |
| P5 | Deterministic emergency formatting; analysis stays in intelligence | X-04 Replace; emergencies enter T2 |
| P6 | Preserve essential engineering assurance, remove redundant machinery | AI-26 Redesign (gate only); X-02 Replace (rule checks) |
| P7 | Historical health backlog kept as an archive; selective recovery | H2, 7.7 |

**Open points:**
- How the Principal reviews the T2 reader rubric during evaluation: per edition, or a weekly sample.
- AI-20, AI-21, AI-18, AI-24 and AI-14 need effective controls while they remain in place. These belong to Prod Ops under the existing authority. This review does not depend on them.
