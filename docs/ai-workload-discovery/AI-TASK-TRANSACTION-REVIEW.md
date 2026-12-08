# AI Task and Transaction Effectiveness Review

**Review date:** 8 December 2026.

**Owner:** Transform (PDB). The review is functional and analytical. Model, provider, infrastructure and database choices are out of scope.

**Status:** advisory. Nothing here is implemented, reactivated or reconfigured.

**Companion file:** `AI-TASK-TRANSACTION-ASSESSMENT.csv`. It has one row per existing register ID, keyed by `transaction_id`. Identifiers AI-01…AI-36 and X-01…X-05 are unchanged. The `prior_disposition` column carries each row's disposition from `AI-WORKLOAD-REGISTER.csv`.

## 1. Evidence basis and limits

| Source | What it supports |
|---|---|
| Code read of `origin/main` at `8fa0bd658`: prompts, call chains, validation, persistence and readers | Purpose, trigger, inputs, instructions, processing, output and consumer for every ID. Spot-checked independently. |
| Prod Ops facts verified 8 Dec, relayed in mailbox messages of 17:14 | AI-01 morning call timed out twice (06:08/06:09) and the fixed-format brief was published at 07:02. AI-22 unit stopped at 14:21. PR 928 (AI-08, AI-09, AI-13, AI-21) is not merged. |
| Prod Ops `workload-suspension-register-20261208.tsv` | Runtime suspension state for AI-16, AI-17, AI-19 and AI-29…AI-33. |
| Prod Ops `_live-env.txt` (8 Dec): flag names and values, with secrets shown only as set or empty | Which code paths are reachable today. |
| Router call log since 28 Nov (metadata only; Prod Ops pack of 8 Dec) | Attempt and failure counts by task and caller. |

**Unverified states.** Prod Ops' `REGISTER-STATUS-20261208.tsv` had not arrived when this review was written. Any operational state not listed above is marked **unverified** in the CSV. It will be updated when the status file arrives. The review's conclusions about purpose and design do not depend on those states.

**Call-log limit.** The call log covers router-mediated and instrumented direct calls only. Loopback Ollama calls from the LCARS routes (AI-34, AI-35) are not attributed to a caller.

## 2. Headline findings

1. **Most AI steps produce nothing that is used.** Five AI outputs have no reader in the repository:
   - AI-06 shadow scores (the evaluation that would read them "has never been run");
   - AI-07 (unreachable);
   - AI-10 correlation synthesis (persisted, never read);
   - AI-13 audit verdicts (only the heartbeat is displayed);
   - AI-14 research findings (only `research_confidence` is averaged).

   AI-04 cannot run while the PDB morning product is on, and `BRIEF_MORNING_PDB_V1=1` is set in the live configuration. The morning narrative (AI-01/AI-03) is stored and shown in the portal only. The PDB path states "No model narrative is included".
2. **The scheduled narrative AI calls fail at the transaction level.** Since 1 Dec, all 76 of the scheduler's direct local calls during the morning window failed: 63 on `gemma4:12b` and 13 on `qwen3:8b`, all timeouts. The same applies to all 13 suppression-audit calls. The deterministic fallback delivered every edition. The failure is in the transaction design, not only in the model: one brief makes up to four sequential model calls on a five-provider chain with no overall deadline.
3. **The register's description of the evening narrative (AI-02) is wrong.** The 18:00 edition is deterministic (`eod_assessment.py`: "Deterministic and pure: no model call"). It tells the reader its assessment is "rule-based… not analyst or model judgement". The intended outcome, an evening assessment of what changed and why it matters, has no AI transaction delivering it.
4. **The genuine reasoning work sits in two overlapping workloads that are not connected to the delivered editions.** These are AI-11 (judgements) and AI-12 (agent research). Both write the same judgement register, and both are switched off (`PDB_JUDGEMENTS_V1` and `PDB_AGENT_V1` unset). They are the only workloads whose instructions are designed for analysis rather than paraphrase: they ask for competing explanations, dated indicators and abstention, and their claims are checked by code.
5. **Most other AI steps only rephrase deterministic results.** This applies to AI-05, AI-10, AI-15, AI-16, AI-18, AI-34, AI-35, X-02 and the X-04 overview paragraph. Code has already computed what the reader needs, the model rewrites it, and the fallback template is already complete. These steps reflect earlier assumptions about what prose generation was needed for, not current analytical need.
6. **Instructions conflict across shared paths.** A single generic system prompt in `LLMProvider` is prepended to AI-01, AI-03, AI-04, AI-10 and AI-06. It frames the output as a personal digest across health and engineering and says "Do not include caveats about your own uncertainty". That conflicts with:
   - the OSINT-only narrative, which asks for `known_unknowns`;
   - the correlation prompt's "Flag insufficient data";
   - the narrative's rule "don't manufacture a banking angle", against the bank/CPS 230 framing of the "so what" prompt.

   The system prompt is applied on some providers and not others, so the instructions in force depend on which provider answers.
7. **Some steps carry their own chain or no grounding.**
   - Three separate Gemini→Mistral→Ollama fail-through implementations exist (`LLMProvider`, `provider_chain`, and the weekly-summary chain) alongside the router routes.
   - AI-14 asks an 8B local model to "research" with no retrieval.
   - AI-23 lets a model classification write directly into the Captain's log and task tables.
8. **Unregistered AI workloads exist.**
   - The router's guardrail checks (`guardrail-check-input/-output`, about 400 calls in 7 days) run on every router call.
   - The LCARS Google Cloud TTS route.
   - The benchmark broker (Prod Ops).
   - Orphaned modules: `health_signal_synthesis.py`, `core/health/narrative_intelligence.py`, `model_warmup.py`, and the dead self-improvement `critique`/`mission` routes.

   They need register IDs (section 8).
9. **Two security defects were found and passed to Prod Ops** (message `20261208T172420-pdb-19541b`):
   - AI-16 prints its whole health result to stdout, and its unit sends stdout to the journal.
   - X-05 accepts a client-supplied `voice_ref` server path and has no text length cap.

## 3. Assessment by workload

Columns:
- **State:** V = verified by Prod Ops 8 Dec; C = from live configuration; U = unverified.
- **Disp.:** the recommended disposition.

| ID | State | Validated purpose | Relevant / necessary | Design and instruction finding | Consumed? | Disp. |
|---|---|---|---|---|---|---|
| AI-01 | V failing; fallback in use | Morning assessment of what changed and why it matters | Yes / yes, as an outcome | The AI step writes a portal "ORI narrative", not the delivered PDB. Four sequential calls on a five-provider chain, no overall deadline. Conflicting system prompt. Prose only: no significance, connection or indicator structure. | Portal only | **Redesign** → T1 |
| AI-02 | C: no AI step in code; Prod Ops grouped it with AI-01 | Evening assessment of change since morning | Yes / yes | No model call exists. The deterministic assessment states it is not analyst judgement. The router budget assumes a second narrative that has no caller. | n/a | **Redesign** → T1 (evening) |
| AI-03 | U | Same as AI-01 | Duplicate | It is the same inference as AI-01 (`brief_generator.py`). | Portal | **Consolidate** into AI-01 |
| AI-04 | C: unreachable | Daily digest prose | No / obsolete | Runs only on the legacy path, which returns early when `BRIEF_MORNING_PDB_V1=1`. Repeats System A's assembly. Can never pass the claim gate (no evidence refs). | No | **Retire** |
| AI-05 | U | Weekly view of the week's developments | Yes / yes | Titles-only inputs cannot support claims about trends. Uses a third provider chain. Ignores the week's own editions and judgements. | Weekly Telegram | **Consolidate** with AI-15 → T4 and **Improve** |
| AI-06 | C: shadow flag off | LLM second score for signals | No / obsolete | Prompt fields (`services_affected`, `customers_affected`, `source_tier`) are always blank. No rubric anchors. The heuristic is authoritative. | No | **Retire** (heuristic retained) |
| AI-07 | C: unreachable | Re-score ambiguous signals | No | No caller passes the flag. Its scoring band was "a placeholder, not a measured value". | No | **Retire** |
| AI-08 | U; PR 928 open | Decide whether an outage is broader than one product | Yes / no model needed | A binary scope question over title, summary and geography. Fails open. | Telegram alert | **Replace** (deterministic rule, PR 928) |
| AI-09 | U; PR 928 open | Learn per-source Downdetector thresholds | Yes / no model needed | Arithmetic over summary statistics. A guard already rejects implausible values. | Adapter cache | **Replace** (rule formula, PR 928) |
| AI-10 | U | Health–mission correlation insight | Doubtful / no | Paraphrases statistics. No grounding check on r or n. **No reader.** The job docstring still says "no LLM required". | No | **Retire** AI step; keep the deterministic statistics |
| AI-11 | C: flag off | Evidence-bound executive judgements | Yes / yes | The best-designed instructions in the estate: abstention favoured, no restated headlines, competing explanations, dated indicators, code-side validation, confidence set by code. Not connected to the delivered edition. | Register; brief behind flag | **Consolidate** with AI-12 → T2 |
| AI-12 | C: flag off | Multi-stage research, assessment and challenge | Yes / yes | Genuine analytical design with challenge and verify stages, but 8+ sequential calls with stage boundaries shaped by older model limits. Its compare and profile machinery is model-selection work, which is out of scope here. | Same register | **Redesign** → T2 |
| AI-13 | U; PR 928 open | Quality-assure suppression decisions | Yes / no model needed | Verdicts written to `audit_events` are never read. The worst-case run time exceeds the subprocess timeout. | No | **Replace** with a deterministic disagreement report (spec in 5.6) |
| AI-14 | U | Research captured items | Doubtful | Asks for "research" with no retrieval. Temperature 0.7. Retries every 5 minutes when nothing is produced. The findings are not read. | No | **Retire** |
| AI-15 | U | Weekly health-signal summary | Yes / yes (priority: health intelligence) | Title rewording under a 350-token budget that thinking tokens can exhaust. 60 s CPU timeout. A wired copy (`narrative_intelligence.py`) is orphaned. | Weekly Telegram | **Consolidate** → T4 |
| AI-16 | V suspended (runtime) | Personal weekly health narrative | Yes (outcome) / no model needed | Every metric, flag and finding is deterministic. The model restates them. **Health data is printed to the journal.** | LCARS, wellness bot | **Replace** with a deterministic narrative; fix the log leak first |
| AI-17 | V contained | Curate health signals: publish, reject or escalate | Yes / yes | Sound decision instruction ("Default to ESCALATE"). But: publisher abstract text (up to 4,000 characters) goes into the prompt; one classification is applied to a whole near-duplicate group; 10 signals a week against a backlog of about 3,600; local-first ordering is a workaround. | Weekly brief, LCARS | **Improve** (5.3) |
| AI-18 | U | Narrate degraded infrastructure domains | Yes (outcome) / no model needed | Rephrases structured rows. A deterministic list fallback already exists. | Brief section | **Replace** with a template |
| AI-19 | V partially suspended | Commander recommendation over specialist views | Not currently | The code default is already deterministic. Ollama and LiteLLM branches remain. `tg-capacitybot` still has `COMMANDER_SYNTHESIS_PROVIDER=ollama`. | Telegram | **Retire** the AI branches |
| AI-20 | V awaiting verification; local path open | XO debrief questions and extraction | Not currently | Never validated. Processes sensitive personal data. A fixed question list already exists. | debrief_logs → brief | **Defer** (fixed questions meanwhile) |
| AI-21 | U; PR 928 open | Open conversation in XO | Not currently | No successful call since 11 Oct, per PR 928. | Telegram | **Retire** (PR 928). Retarget the garak gate first. |
| AI-22 | V stopped 14:21 | Map requirements to regulatory clauses (crosswalk) | Possibly (regulatory analysis) | The best-grounded design outside intelligence: a clause catalogue, IDs copied verbatim or null, a repair pass, accept/reject audit. Misregistered as a chat bot. | Captain | **Defer**; reclassify (Principal decision P3) |
| AI-23 | U | Classify and route captures | Not currently | Model output writes directly to canonical tables (Captain's log, tasks, notes). | Several tables | **Defer**; if restored, **Redesign** as propose-only |
| AI-24 | U | Draft content pieces | No | Duplicates AI-31's state transition. Its consumer is retiring. | Workbench | **Retire** |
| AI-25 | U | Mission brief for coding agents | No | No in-repo caller. Direct cloud SDK path, "NOT closed" in commissioning paths. | Unknown | **Retire** |
| AI-26 | U | Engineering review and coding dispatch | Not currently | 9 provider modules, several not closed. Only the fail-closed review gate has a defensible design. | GitHub/handoffs | **Defer**; keep only the gate if retained (P6) |
| AI-27 | U | Model and service availability | Yes / yes | Deterministic already. `model_warmup.py` sends real prompts and has no caller. | Ops | **Retain** (remove dead warm-up) |
| AI-28 | U | Model security testing | Yes / yes | The register's "stubbed" is wrong: live garak runs hit the router, and deepteam uses a cloud judge. | Reports | **Improve** (register correction, retarget after PR 928) |
| AI-29 | V inactive, blocked | General LCARS chat | No | Client-steerable system prompt on a cloud default. | Advisory workbench | **Retire** with LCARS |
| AI-30 | V inactive, blocked | LCARS XO interface | No | A second XO persona that emits executable action blocks. | LCARS | **Retire** |
| AI-31 | V inactive, blocked | Workbench draft generation | No | A third implementation of the same draft generator. | Workbench | **Retire** |
| AI-32 | V inactive, blocked | Editorial QA checklist | Not currently | Advisory only. Low risk. | Workbench | **Retire** with the workbench |
| AI-33 | V inactive, blocked | Suggested polish, applied by a person | Not currently | A good "AI proposes, a person applies" pattern. Its consumer is retiring. | Workbench | **Retire** with the workbench |
| AI-34 | U (LCARS route, not human-systems-scheduler) | 14-day capacity report | Yes (outcome) / no model needed | Statistics and drivers are deterministic, and `buildFallbackReport` is already complete. The 20 s CPU timeout means the fallback is the usual output. | LCARS | **Replace** (deterministic report) |
| AI-35 | U (LCARS route) | 30-day trend sentence | Yes (outcome) / no model needed | Free text with no validation. CapacityTrendCard triggers generation on every Now-view load and discards the result. | LCARS | **Replace**; remove the wasted call |
| AI-36 | U | REVS learning content | Not currently | Unguarded direct cloud SDK. Runs from a non-standard checkout. | Captain | **Defer** (development only) |
| X-01 | U | Semantic recall of past research | Not currently | Embedding is blocked by construction. The keyword fallback matches the whole query string and almost never hits. Writes to a superseded column. | Officer signal | **Replace** with deterministic tag/topic recall |
| X-02 | U | Find repo improvement opportunities | Not currently | Evidence collection is deterministic, and most finding categories are static checks. The critique and mission routes are dead. | Remediation | **Replace** with rule checks |
| X-03 | U | Judge the fit of external tools | Not currently | Speculative judgement over third-party README text. No consumer needs the output. | Own dashboard | **Defer** |
| X-04 | C: AI overview flag off | Emergency alert digest | Yes / outcome needed, model not | Strong guards. But the AI paragraph only rephrases deterministic sections, and the deterministic summary is already sent on failure. | Email | **Replace** the AI paragraph with a grouped template (P5) |
| X-05 | U | Brief audio | Audio yes; Chatterbox doubtful | Brief audio moved to Kokoro. No in-repo caller uses Chatterbox's distinguishing capability. Security defects passed to Prod Ops. | None evidenced | **Retain** per the existing decision, pending P4 |

**Disposition count across the 41 IDs:**

| Disposition | Count |
|---|---|
| Retain | 2 |
| Improve | 2 |
| Consolidate | 4 |
| Redesign | 3 |
| Replace | 10 |
| Retire | 14 |
| Defer | 6 |

Several dispositions only confirm the Principal's existing suspension direction. Those are marked as such in the CSV.

## 4. Target transactions

A transaction is one unit of work, from trigger to accepted outcome. There are five AI transactions in place of 41 functional records. Every other outcome is delivered deterministically.

| Txn | Replaces | Trigger | Steps | Completion | Failure | Abstention |
|---|---|---|---|---|---|---|
| **T1 Edition** (morning and evening) | AI-01, AI-02, AI-03, AI-04; AI-18 by template | Edition schedule (06:00 / 18:00) | 1. Deterministic edition: selection, publication status, significance sections. 2. Consume T2 results available at the cutoff. 3. Render. | Edition delivered, with judgements integrated into the executive assessment | Fixed-format edition, with a notice that reasoning is unavailable | Section reads "no assessment this edition" plus the reason |
| **T2 Reasoning** (one per edition) | AI-11, AI-12 | Reasoning cutoff (generation time minus a margin) | 1. Deterministic candidate pack (eligible sources only). 2. **Assess** call: tool-enabled retrieval over the local store and allowlisted official pages, structured output. 3. **Challenge** call: adversarial review of the drafts. 4. Code validation (refs, claim gate, connection rule, dates, confidence from independent origins). 5. Append to register. 6. Review indicators falling due. | Register entries validated, or an explicit abstention record | Named outcome (`drafting_unavailable`, etc.); edition proceeds | Required and recorded with reasons; never inferred from a malformed reply |
| **T3 Health curation** | AI-17 | New health signals (after ingestion) | 1. Deterministic pre-filter: priority domains, FDA flag, duplicates, unusable text. 2. One classification call per distinct signal (local, metadata plus a locally held abstract). 3. Schema validation. 4. Disposition. | Each signal published, rejected or escalated | Escalate (signal retried once; then left to a person) | ESCALATE is the abstention |
| **T4 Weekly synthesis** | AI-05, AI-15 | Monday morning | 1. Deterministic week pack: the week's editions, judgement register changes, indicator outcomes, curated health signals. 2. One synthesis call. 3. Claim gate. | Weekly brief delivered | Deterministic roll-up | "A thin week" is stated plainly |
| **T5 Regulatory crosswalk** (only if P3 approves) | AI-22 | Captain request | Existing design: clause catalogue, generate, validate and repair, then human accept or reject | Accepted or rejected mapping | Report not produced | Null clause IDs allowed |

**Deterministic transactions** (no model):
- AI-08 and AI-09 (PR 928);
- the AI-13 replacement;
- AI-16, AI-18, AI-34 and AI-35 templates;
- X-01 recall;
- X-02 rule checks;
- the X-04 grouped overview;
- AI-06 heuristic scoring;
- AI-27 health checks.

**Context flow.** T2 is the only transaction carrying context over time, through the judgement register: standing judgements, their indicators and their retirement. T1 and T4 read the register and do not re-derive it. That replaces the four separate context assemblies found in AI-19, X-02, X-03 and AI-25, and the double assembly in AI-04.

**What the redesign removes.**
- **The single generic system prompt.** Each transaction gets its own instruction, the same on every provider.
- **The four-call brief.**
- **AI-12's 8+ stages, reduced to two calls plus tools.** Current models can retrieve with tools and return structured output reliably in one pass. A separate challenge pass is kept because it adds an independent adversarial review, not because of model limits.
- **"So what" sentences per event.** The edition's own significance structure covers them.
- **Model quality and risk checks whose output only reaches logs.**

## 5. Proposed revised instructions

These replace the current prompts for the retained AI steps. Each is complete as written. Placeholders are in `{braces}`. The text is identical whichever provider runs it.

### 5.1 T2 Reasoning: Assess

```
You are the assessment analyst for the {edition} intelligence edition. The reader is an executive
who needs to understand what changed, why it matters and what to watch, not a list of events.

EVIDENCE. Use only the evidence records supplied and the retrieval tools provided. Each record has an
id, source, publication status (new / published earlier / undated / same day, time not stated) and
collection time. Treat "undated" and "published earlier" material as context, never as a new
development. If a tool returns nothing useful, say so; do not fill the gap from memory.

STANDING JUDGEMENTS. You are given the current standing judgements, with their indicators and review
dates. For each one the new evidence bears on, say whether it is strengthened, weakened, unchanged or
should be retired, citing the evidence.

TASK. Produce at most {max_judgements} judgements. Fewer, or none, is correct when the evidence does
not support more. A judgement must:
- state a consequence or change in the situation, not restate a headline;
- explain why it matters (scope, who is affected, what it changes);
- name a connection to another development only where the evidence shows one;
- give at least one competing explanation and what would distinguish it;
- give forward indicators, each with what to observe and by when;
- cite evidence ids for every factual statement.
State a cause only if the evidence states it. Do not assign confidence; the system does.

ABSTAIN when the evidence is thin, single-sourced on a material claim, or the significance cannot be
established. Record each abstention with the reason and what evidence would change it.

OUTPUT. Return only JSON matching the supplied schema: judgements[], standing_updates[], abstentions[].
```

### 5.2 T2 Reasoning: Challenge

```
You are reviewing draft judgements before publication. Assume each is wrong until the cited evidence
shows otherwise. For each draft, check: is every factual statement supported by the cited ids; is it a
judgement rather than a restated headline; is the stated significance justified; is a stronger
competing explanation ignored; are the indicators observable and dated? Return JSON: for each draft id,
verdict (keep / revise / withdraw), the specific defect, and a revised text only for "revise". Do not
add new claims or evidence.
```

### 5.3 T3 Health curation (replaces the system prompt at `health_signal_curation.py:90-148`)

```
You curate public health-intelligence signals for a private executive health brief. For the signal
below decide PUBLISH, REJECT or ESCALATE.
PUBLISH: the signal reports a finding, regulatory action or safety issue in a priority area
({priority_domains}) that a well-informed non-specialist should know about this week.
REJECT: off-topic, promotional, a duplicate, a protocol or registration with no finding, or unusable text.
ESCALATE: relevance or safety significance is unclear from what is supplied. A wrong PUBLISH or REJECT
is worse than ESCALATE.
Judge only from the fields supplied; do not add knowledge about the study. Return only JSON:
{"decision", "reason" (one sentence), "relevance" (high/medium/low), "safety_relevant" (true/false),
"population_fit" (general/specific/unclear)}.
```

Changes to the transaction:
- Deterministic rules set `safety_relevant` where the FDA flag or adverse-event field already establishes it. The model is not asked.
- Each distinct signal is classified. Near-duplicates inherit the result only when their normalised titles are identical, not from a 60-character prefix.
- Abstract text is supplied only on a local path. No hosted path receives publisher text.
- The batch is sized to clear new signals each week. The backlog is a Principal decision (P7).

### 5.4 T4 Weekly synthesis (replaces both weekly prompts at `captains_brief.py:991-1024`)

```
Write the weekly intelligence summary from the week pack supplied: this week's edition assessments,
changes to standing judgements, indicators that fell due and whether they occurred, and curated
health signals. In 4-6 sentences say what moved this week, which standing judgements strengthened or
weakened, and what to watch next week. Use only the pack; cite pack item ids in brackets. If the week
was thin, say so plainly rather than inflating it. No markdown.
```

### 5.5 Deterministic templates replacing model prose

**AI-16 and AI-34 health narratives.** Render the computed findings in fixed order: change against baseline, flags, intentions. Use one sentence per finding, chosen from a phrase table keyed by metric and direction. Add a closing "data gaps" line when fewer than {n} days are recorded. Remove the stdout print before any re-enable.

**AI-35 trend sentence.** "{metric} {rose/fell/held} over 30 days ({from}→{to}, n={days})." Use this for the top two metrics by change.

**AI-18 infrastructure.** Render the degraded critical domains as "{domain}: {state} since {time}; {never_succeeded → 'not yet instrumented'}; next: {runbook step}".

**X-04 emergency overview.** Group active alerts by state and hazard: "{state}: {n} {hazard} warnings, highest {severity}." This keeps the existing rules: no national statement, no all-clear, no advice.

**AI-13 replacement.** A daily count of suppressed events with operational relevance ≥ 0.5 that also match a PIR tag or a vendor-tier entry, listed by event ID for human review. Nothing is changed automatically.

**X-01 replacement.** Recall research memories by tag and topic overlap with the current top findings, scored by the number of shared tags. Do not match the whole query string.

## 6. Missing transactions

1. **Evening reasoning.** This is AI-02 as intended. No AI transaction serves the evening edition today, and no existing workload can serve it: AI-11 runs at 07:12, and AI-12's 15:00 pass writes to a shadow register. It is delivered by T2 with an evening cutoff, so it needs no separate transaction. It is listed here because the current register implies it exists.
2. **Indicator follow-through.** Judgements record dated forward indicators. I found no step in the code that checks, when an indicator falls due, whether it occurred and updates the judgement. That needs confirming with a runtime read. Without it, intellectual continuity and anticipation cannot be assessed. It is step 6 of T2, so no new transaction is needed.
3. **Per-transaction outcome record.** No workload records whether its output was accepted, used or fell back. This is already rationalisation item 3 (the clean ledger, owned by Prod Ops). It is listed here only because every acceptance criterion in section 7 depends on it.

## 7. Acceptance criteria

| Txn / ID | Success and acceptance criteria |
|---|---|
| T1 | 1. The edition is delivered on time whether or not T2 succeeded. 2. Any reasoning shown carries a validated register entry. 3. Undated or earlier material is never presented as new. 4. The increment 5 evaluation criteria in `docs/transform/INCREMENT-5.md` on branch `claude/transform-reconstruction-20261207` (prioritisation, consequence, connections, anticipation, intellectual value, abstention). Additional length is not a success measure. |
| T2 | 1. Every factual statement cites an evidence ID that resolves. 2. 0 restated-headline judgements pass validation. 3. Each judgement has at least one competing explanation and at least one dated indicator. 4. Abstentions are recorded with reasons. 5. A malformed reply is never counted as an abstention. 6. The run finishes before the edition cutoff, or the edition proceeds without it. 7. Processing stays within source eligibility and the payload release gate. |
| T3 | 1. Every new signal reaches a disposition within 7 days. 2. ESCALATE share is reported. 3. Human-reviewed sample agreement is at or above an agreed threshold. 4. No publisher text on any hosted path. 5. Schema-valid output, or ESCALATE. |
| T4 | 1. Every claim cites a pack item. 2. Indicator outcomes are reported for the week. 3. A thin week is stated as thin. 4. A deterministic roll-up is sent on failure. |
| T5 | 1. Clause IDs are always from the catalogue or null. 2. Every output is accepted or rejected by a person. |
| Deterministic replacements | Output identical in content to the current fallback, or better. No model call. Existing tests pass. AI-08 and AI-09: alert and threshold decisions stay within the agreed tolerance of the prior results on retained history. |

## 8. Register corrections and additions

**Corrections to existing rows:**
- AI-02 has no AI step.
- AI-03 is the same transaction as AI-01.
- AI-10 is triggered by the 07:30 correlation job, not the brief pipeline.
- AI-19 is triggered from XO `/advise` and `/challenge`, not a command cycle.
- AI-25 has no in-repo caller.
- AI-28 makes live and cloud inference, not stubbed calls.
- AI-34 and AI-35 are LCARS routes, not human-systems-scheduler.
- X-04 goes through the router route, not direct providers.

**Workloads with no register ID** (proposed IDs for Prod Ops and Codex to confirm):

| Proposed ID | Workload |
|---|---|
| X-06 | Router guardrail checks (input and output), a safety control on every router call |
| X-07 | LCARS Google Cloud TTS |
| X-08 | Benchmark broker |
| X-09 | Orphaned `health_signal_synthesis.py` and `core/health/narrative_intelligence.py`; retire |

**Disposition for X-06.** Retain as an essential control. Its own effectiveness needs measuring: no record shows what it blocks.

## 9. Decisions requiring Principal input

| # | Decision | Recommendation |
|---|---|---|
| P1 | Consolidate AI-01, AI-02, AI-03, AI-11 and AI-12 into T1 and T2. This retires the portal "ORI narrative" and AI-04, and makes judgements part of the delivered editions. | Approve. This is the outcome increment 5 is already evaluating. |
| P2 | Retire AI-04, AI-06, AI-07, AI-10 (AI step), AI-14, AI-19 (AI branches), AI-21, AI-24, AI-25 and AI-29…AI-33. | Approve. Most only confirm existing suspensions. |
| P3 | AI-22 ResilienceBot crosswalk. It is a regulatory-analysis capability, not chat, and lies outside the approved priority scope. Bring it into scope as T5, or keep it deferred? | Defer. Reclassify in the register now. |
| P4 | X-05 Chatterbox. The existing decision says retain, but no consumer is evidenced, and brief audio now uses Kokoro. | Re-confirm or retire. |
| P5 | X-04. Replace the AI overview paragraph in a priority area with a deterministic grouped summary. | Approve. The AI paragraph adds little beyond the deterministic sections, and the flag is already off. |
| P6 | AI-26. Keep only the fail-closed engineering review gate, or retire all of it? | Principal choice. Outside the priority scope. |
| P7 | AI-17 backlog of about 3,600 uncurated signals. Curate new signals only, or clear the backlog? | Curate new signals only. Treat the backlog as archive unless a use is named. |
