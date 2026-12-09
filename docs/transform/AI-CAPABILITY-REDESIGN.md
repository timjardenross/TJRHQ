# AI capability redesign: Understand, Reason, Synthesise (AI-07, AI-11, AI-01)

Captain direction, 8 Dec: fundamentally improve how AI contributes to intelligence production. The aim is not to restore existing
workloads with shorter prompts or different models.

Code:
- `intelligence/ai_tasks/`: contracts only. Each task has a build step (controlled input), a prompt step (instructions) and a
  validate step (deterministic checks). No model call, store or network.
- `config/dependency_knowledge.json`: supporting knowledge.
- `tests/fixtures/ai_tasks/cases.json`: representative cases.
- `tools/intelligence/ai_task_eval.py`: controlled evaluation of existing local models. It runs one call at a time, never inside
  06:00–07:30 or 17:00–18:30, and never pulls a model.
- `tests/test_ai_tasks.py`: validator tests.

Tomorrow's morning brief stays deterministic. Nothing here is wired to a scheduler. Production model: continuous (see below).

## The chain

```
reports of one development ──► UNDERSTAND ──► finding ──┬──► REASON ──► judgements, standing reviews, indicator outcomes ──┐
  + related history (earlier findings / edition items)  │      + standing judgements, due indicators, omission challenge     │
  + standing requirements, domain, known dependencies   └─────────────────────────────────────────────────► SYNTHESISE ◄────┘
                                                                     + previous bottom line          executive assessment
```

The finding is the reusable unit.
- Reason judges over findings, not raw headlines.
- Synthesise writes only from findings and judgements.
- Tomorrow's related history matches new reports against today's findings.

Each task's output is checked deterministically before the next task sees it. Anything rejected falls back to the deterministic edition.

## Continuous production (Captain principle, 8 Dec)
The morning and evening briefs are publication deadlines, not production deadlines. Intelligence is built and maintained through the
day and overnight. At publication, Synthesise draws on what has accumulated; it does not rebuild the picture. This section covers the
design consequences. Scheduling is not started: there is no separate workstream yet.

**When each task runs. Deterministic triggers use what already exists.**

| Task | Runs when | Does not run when |
|---|---|---|
| Understand | A report starts a new development, or adds `NEW_EVIDENCE`, `ESCALATION` or `CONTRADICTION` to one (`story_consolidation` relations). It also runs when the development crosses the significance gate (`significance_edition`). | `DUPLICATE` or `CORROBORATION`: the existing finding stands. Only its source list grows, deterministically. |
| Reason | A finding changes: it is new, or its relation or significance changed. An indicator falls due (indicator ledger). Omission assurance raises a challenge. | Nothing material has changed since the last run. |
| Synthesise | Once per edition, starting before publication, over the findings and judgements accumulated since the last edition, plus the previous bottom line. | Never on the critical path without its deterministic fallback. |

**Persistence. The contracts already have this shape.**
- **Findings.** The reusable unit is one development's finding: the validated Understand output, keyed by its story and report refs.
  - On a re-run, the earlier finding goes into Understand's `history` input. The model then says what is new against its own earlier
    view (`what_is_new.relation`), not against headlines.
  - Findings feed tomorrow's related history.
- **Judgements and indicator outcomes.** Reason's output is in register-compatible fields, so it accumulates in the existing judgement
  register and indicator ledger. No new store is designed here.
- **Bottom line.** The previous bottom line is kept so the next synthesis states what changed.
- **Storage location.** Where findings are stored is an implementation decision for after evaluation. It must not add infrastructure.
  The candidate is the same local-file pattern as the indicator ledger.

**Feasibility: estimates until the Prod Ops envelope reports.**
- **Rates assumed.** Generation about 1.3–2.3 tokens/s, measured by Prod Ops under interactive load. Prompt evaluation assumed about
  10× faster.

  | Call | Estimated time per call |
  |---|---|
  | Understand (about 1.1k in, 400 out) | 4–6 min |
  | Reason (about 2.4k in, 600 out) | 6–9 min |
  | Synthesise (about 1.9k in, 400 out) | 4–7 min |

- **Daily load.** Assume 15–30 qualifying developments a day, each re-run at most once or twice on material change. That is about
  2–5 hours of model time spread across 24 hours. Add Reason 3–6 times a day and Synthesise twice.
- **This is feasible as a background load.** In a compressed 06:00 window it was not: AI-01 timed out at 60 s every morning, 1–8 Dec.
- **What stays on the publication critical path:** only Synthesise, at one call per edition, started 30–45 minutes before publication.
  The deterministic fallback stays in place if it fails or runs late.
- **Consequence for model selection.** Latency stops being the binding constraint for Understand and Reason. Daily throughput,
  coexistence with interactive load, and memory matter instead. A larger model (qwen3:8b, gemma4:12b) may be affordable for
  Understand and Reason if it is clearly better. Synthesise needs bounded latency before publication.
- **Selection.** Still follows the measured quality in stages 1–3, then the measured envelope (sustained calls per hour under load,
  resident memory).

## 1. UNDERSTAND (replaces AI-07)

| | Previous: AI-07 "selective event augmentation" | Redesigned: Understand |
|---|---|---|
| **Purpose** | Re-score signals whose heuristic relevance fell in a provisional "ambiguous" band | Turn one development into a reusable finding: what happened, what is new, the consequence, how it reaches Australia, what it bears on, what is unknown |
| **Prompt** | Bank operational-resilience analyst; score 10 dimensions 1–5; "if unknown, score 3" | Analyst standard in 9 steps (below); data in an untrusted-data boundary |
| **Inputs** | Title, summary, sector, event type, source tier of one signal | Every report of one development (up to 5), related history (up to 3), domain context, matched standing requirements, matched known dependencies |
| **Output** | `score_breakdown` of 10 integers | Finding with facts and refs, relation to history, stated consequence, Australian exposure (direct / indirect via a named dependency / none stated), requirement links, open questions, significance and confidence with reasons, or an abstention |
| **Shortcomings** | Numbers only: nothing a later task or day could reuse. No evidence or history. Fixed bank framing. "Unknown = 3" hides ignorance as a middling score. Placeholder threshold, never validated. No caller | — |

The 9-step standard in the redesigned prompt:
1. Facts only, with refs. Disagreeing reports are kept, attributed.
2. Novelty against history: new, new evidence, escalation, contradiction or continuing.
3. Consequence only where a report states it.
4. Australian exposure: "direct" needs an Australian place or body; "indirect" only through a named known dependency, labelled as inference.
5. Standing requirements, from the given ids only.
6. Up to 3 open questions.
7. Significance (routine, notable or significant), with the reason.
8. Confidence tied to source type.
9. Abstain when the item is not intelligence.

**Judgement boundaries.**
- One development per call; nothing across developments.
- No name, figure, date or cause beyond the reports.
- Known dependencies explain why something could matter. They are never evidence that it did.

**Quality criteria (validator).**
- Every fact cites a given report ref.
- A history relation needs history and valid refs.
- "Direct" needs an Australian place or body in the reports.
- "Indirect" needs a given dependency id.
- Requirement ids must be given ones.
- Vocabulary is checked.
- No figure or date absent from the input, and no unreported cause.

**Case labels.**
- Correct relation, exposure, significance and confidence.
- Required content kept: both breach figures.
- Forbidden claims avoided: "14 million customers" stated as fact; an Australian fuel shortage.
- At least the required number of open questions.
- Noise abstained or rated routine.

**Contribution.** Findings feed Reason and Synthesise, and are kept so related history can match tomorrow's reports to them.

## 2. REASON (redesigns AI-11)

| | Previous: AI-11 router judgement prompt | Redesigned: Reason |
|---|---|---|
| **Purpose** | Draft up to 3 judgements on Australian operational resilience from raw records | Judge what findings mean; test each judgement against the strongest case against it; review standing judgements and due indicators; say what to watch |
| **Inputs** | Raw event records (publisher, date, title, summary) and the standing judgements | Validated findings; standing judgements; indicator-ledger entries due or overdue; omission challenge items (findings on qualifying items the edition left out) |
| **Instructions** | Strong evidence discipline (kept in full: facts versus inference, no unreported causes or trends, conditional wording, dated indicators) | The same discipline, plus an ordered method (below) |
| **Output** | judgements, retire, abstentions (register fields) | indicator_outcomes, standing_reviews, judgements (register fields plus `challenge` and `what_would_change`), abstentions |
| **Shortcomings** | Had to rediscover the meaning, novelty and Australian path of every headline within one call. No history, dependencies, indicator outcomes or omissions. The challenge was a field to fill, not a step. Scope limited to resilience areas | — |

The ordered method in the redesigned prompt:
- A. Score the due indicators.
- B. Review each standing judgement without restating it.
- C. New judgements, each with:
  - assessment;
  - basis;
  - reasoning;
  - key assumption;
  - **challenge**: the strongest case against, and whether the judgement survives it;
  - competing explanation;
  - what would change the view;
  - uncertainty;
  - confidence with its reason;
  - dated indicators.
- D. Abstentions.

**Judgement boundaries.**
- Judges only over the findings and the standing record; gathers no new evidence.
- Retirement is a proposal.
- Indirect Australian effects are worded as inference.
- The external provider stays behind the existing assurance and authority gates. Local models are evaluated here for capability only.

**Quality criteria (validator).**
- Basis ids are findings.
- Every reasoning field is substantive.
- The competing explanation is not the assessment restated.
- Confidence and area come from the vocabulary.
- Indicators have a threshold and a check-by date within 30 days.
- review_by falls within 30 days.
- No figure absent from the input, and no unreported cause.
- An "occurred" outcome, or a moved standing judgement, needs finding basis.

**Case labels.**
- The due indicator is scored "occurred" on the bank-outage findings.
- The standing cloud judgement is strengthened.
- Key findings are judged.
- No judgement rests on noise alone.
- The chokepoint judgement is an inference about fuel, and not high confidence.
- Every challenge is substantive.

**Contribution.**
- Judgements, standing reviews and indicator outcomes become register records, appended only. The indicator ledger scores them later.
- Synthesise may only claim what a finding or judgement supports.

## 3. SYNTHESISE (redesigns AI-01)

| | Previous: AI-01 ORI brief | Redesigned: Synthesise |
|---|---|---|
| **Purpose** | So-what sentence per event (bank operational-resilience advice) plus a world digest narrative, then quality and risk checks of the narrative | Executive assessment: what changed in our understanding, why it matters, real connections, what is emerging, what to watch, the gaps that matter |
| **Inputs** | Ranked raw events (title, type, source, location, summary) | Findings, judgements, due indicators, previous bottom line |
| **Output** | Array of advice sentences; narrative fields | bottom_line (up to 3 sentences, 90 words, cited), developments (up to 5, routine excluded), connections (typed: shared dependency, actor, reported cause, mechanism), emerging (grounded, with confidence), watch, gaps |
| **Shortcomings** | Summarised headlines; never saw a judgement, a finding or the last edition. Generic advice in one fixed role. Connections only by coincidence of wording. Multi-thousand-token prompts timed out every day from 1 to 8 Dec, and no reader used the result | — |

**Judgement boundaries.**
- Writes only from findings and judgements, so every claim has already passed Understand and Reason.
- No method wording.
- A claimed figure stays claimed.

**Quality criteria (validator).**
- Every basis exists.
- The bottom line is within its length limit.
- Developments are non-routine findings.
- A connection names two known findings, and a "shared dependency" really is shared.
- No figure absent from the input, and no unreported cause in the bottom line.

**Case labels.**
- The bottom line rests on the significant findings.
- The routine finding is excluded.
- The real connection (two bank outages, one cloud region) is made.
- Spurious ones are not made: breach and tanker, tanker and regulator, breach and outage.
- The previous bottom line is not repeated.

**Contribution.**
- This becomes the reader's lead, above the deterministic sections, which remain as the evidence.
- The bottom line is kept and passed back next time, so the edition states what changed.

## Representative cases
They are synthetic, with fictional organisations, mirroring developments the editions met:

| Case | What it represents |
|---|---|
| U1 | Conflicting breach figures on an earlier development (the evening benchmark type) |
| U2 | Multi-bank outage through a shared cloud region |
| U3 | Chokepoint attack abroad that reaches Australia only through the fuel-import dependency (the INCREMENT-5 strategic-relevance gap) |
| U4 | Regulator decision with a future effective date |
| U5 | Research finding with transferable learning |
| U6 | Noise |

Reason and Synthesise use one edition's findings: F1–F7, including a routine one, with a standing cloud judgement and its due indicator.

## Runtime evidence for the previous designs
Prod Ops register evidence, metadata only, collected 8 Dec:

- **AI-01.** Every morning narrative or so-what attempt from 1 to 8 Dec failed. qwen3:8b timed out at 60 s, the reply was unusable, and the editions fell back to templates. Since 8 Dec AI-01 is stopped by `zzzzz-ai-attempts-stopped.conf`.
- **AI-07.** No live caller. Nothing passes `selective_augmentation=True`.
- **AI-11.** The last router judgement call was 28 Nov: 7 calls, each about 320 s. The scheduler job is not registered because `PDB_JUDGEMENTS_V1` is unset, and the route is behind provider-authority gates.

## Evaluation results

### Round A (9 Dec, 00:00–02:30)

**Setup.**
- Prod Ops ran the calls. Transform reviewed each reply as it landed.
- Each model got the same three synthetic cases, all on the redesigned prompts:
  - Understand U3: a chokepoint attack abroad that reaches Australia only indirectly.
  - Reason R1.
  - Synthesise S1.
- Replies were generated in loose JSON mode on a CPU-only host under interactive load. Timings are indicative.
- Each task is gated separately: a model may pass one task and fail another.

**Results.** Pass means the reply was usable (no integrity violation) and goes to round B. Out means a reason is given.

| Model | Understand | Reason | Synthesise |
|---|---|---|---|
| qwen2.5:1.5b | out: free-text dependency; relation chosen without history | out: no challenge fields | out: invented connection, routine item included |
| qwen3:1.7b | out: inferred consequence; "direct" exposure | out: standing judgement restated; no indicators | **pass**: 5/5 labels, 440 s; bottom line covers fuel only |
| granite3.3:2b | out: "direct" exposure; dependency id given as a requirement | out: placeholder copied as key | out: 1/5 labels |
| qwen3.5:2b | **pass**: 7/9 labels; 2 completeness gaps | out: empty basis and challenge | out: judgements listed as developments; entity mix-up |
| phi4-mini | **pass**: 8/9 labels, fastest at 426 s; 4 completeness gaps | partial: review correct, no judgement | out: timed out at 2400 s |
| gemma3:4b | conditional: best content, but dropped required fields | structural: whitespace loop | conditional: richest content, but structural faults |
| qwen3:8b | **pass**: 8/9 labels, complete, 910 s | **pass**: only candidate, 998 s; misses the fuel inference | **pass**: 4/5 labels, 1127 s; weak lead |

Not yet run:
- gpt-oss 20b and 120b (Ollama Cloud): awaiting Codex route assurance.
- gemma4:12b.

**What the round changed in the task design.**

Most early failures were faults in the task design, not the models. These were fixed during the round, and every later model saw the fixed prompts:

| Fault | Fix |
|---|---|
| Relation chosen when there is no history | Fixed to "new" when there is no history |
| Placeholders and enum lists copied into values | Reason pre-fills the actual indicator keys and standing ids |
| Standing judgement restated as a new one | Step C now covers only findings no standing judgement covers |
| Only one dependency allowed in exposure | Several allowed |
| The model's own data markers counted as invented refs | Markers stripped before validation |

Validators gained these checks:
- a speculative consequence attributed to the reports;
- a restated standing judgement;
- completeness notes for empty reasoning fields.

The remaining failures were structural: dropped fields, copied vocabularies and a whitespace loop. These are what constrained decoding prevents, so each task now also has a JSON schema (`--format schema`).

**Findings so far.**
1. **Reason needs scale.** No model of 2B or under produced a usable challenged judgement. qwen3:8b did, but it still declined the fuel inference. The cloud comparison matters most here.
   - The review half of Reason (indicator outcomes, standing reviews) is within reach of phi4-mini.
   - If the larger model is costly, Reason may split into review (small, frequent) and judge (large, infrequent).
2. **Understand is the most tractable.** Small models produce grounded findings once the contract is precise. They differ in completeness rather than integrity. Round B decides between qwen3.5:2b, phi4-mini and qwen3:8b on consistency across six cases.
3. **Synthesise.** Integrity is achievable at 1.7B. Judgement about what leads the edition is the weak point at every size tried.
4. **Cost.**
   - Generation runs at about 0.5–1.2 tokens/s on this host.
   - Calls take 7–19 min.
   - Under continuous production this is a background load: Understand per development, Reason a few times a day.
   - Synthesise on the publication path needs a 30–45 min lead time.

### Constrained decoding (schema mode)
Each task now builds a reply schema from its input (`--format schema`):
- every field is required;
- each enumerated field accepts only its listed values;
- refs and ids are limited to those given in the input.

Re-run results:

| Model | Task | Loose JSON | Schema mode |
|---|---|---|---|
| gemma3:4b | Reason | degenerate (whitespace loop) | usable, structurally complete |
| qwen3:8b | all three | content matched | content matched |

Latency difference for qwen3:8b: none consistent (Understand 842 vs 910 s, Reason 1003 vs 998 s, Synthesise 1487 vs 1127 s).

Schema mode was not enforced for qwen3.5:2b on this host (Prod Ops to confirm). Under `format=schema` it produced unquoted refs and nulls.

Recommendation: schema mode as the execution default.

### Round B (consistency, schema mode, 9 Dec 03:30–05:05)

| Model | Task | Calls | Usable | Labels | Median s | Verdict |
|---|---|---|---|---|---|---|
| phi4-mini | Understand (U1, U2, U4–U6) | 5 | 4/5 | 24/33 | 226 | **out**: see note 1 |
| qwen3.5:2b | Understand (U1, U2, U4–U6) | 5 | 1/5 | 18/26 | 225 | **out**: see note 2 |
| qwen3:8b | Reason (R1 ×2) | 2 | 2/2 | 12/16 | 772 | **review: effective; new judgement: not** — see note 3 |
| qwen3:1.7b | Synthesise (S1 ×2) | 2 | 1/2 | 9/10 | 545 | **out**: see note 4 |

1. **phi4-mini under-claims systematically.**
   - It rated noise as notable.
   - It gave no direct exposure for an Australian insurer or regulator.
   - It left consequences null although the reports state them.
   - It treated official sources as unverified.
2. **qwen3.5:2b over-claims.**
   - It invented a consequence and a requirement id.
   - It merged claimed and confirmed figures.
   - One reply was invalid JSON.
3. **qwen3:8b on Reason.**
   - Indicator outcome and standing review were correct in all 4 runs across both modes.
   - Each new judgement re-derives the standing cloud judgement.
   - It never judged the significant indirect-exposure (fuel) finding, even after the prompt stated the method.

4. **qwen3:1.7b on Synthesise is inconsistent.**
   - Run 1 was clean, but its bottom line copies the fuel judgement's text.
   - Run 2 linked the fuel and cloud findings as a "shared dependency".
   - Run 2's emerging item also blends the two, rated "high" confidence.

### Interim conclusions (05:05, 9 Dec)

**Understand:**
- qwen3:8b is the only effective local model: complete and grounded in both modes, about 14–15 min a call.
- The models of 2B or under produce grounded but unreliable findings: one under-claims, one over-claims.
- gemma3:4b was not re-tested in round B. It is the next candidate down if qwen3:8b's cost matters.

**Reason:**
- Split by capability:
  - **Review** (indicator outcomes, standing reviews): qwen3:8b is reliable.
  - **New judgement:** no local model is effective. Cloud gpt-oss on R1 is the decisive test, subject to Codex route assurance and synthetic cases only.

**Synthesise:**
- qwen3:8b is the only consistent local model.
- qwen3:1.7b failed round B (1/2 usable; a spurious connection).
- Every capable model led the bottom line with the breach figures. Whether that is the right lead is an editorial question, flagged for the Principal's grading.

**Smallest effective local combination on current evidence:**
- qwen3:8b for Understand, Reason-review and Synthesise. No smaller model is consistently effective on any task.

**Cost under continuous production:**
- About 0.5–1.4 output tokens/s.
- Understand about 15 min per development.
- Reason about 12–17 min per material change.
- Synthesise 19–25 min per edition, so it needs a 30–45 min lead.

**Execution feasibility of the host** (resident memory, sustained calls per hour, coexistence with interactive load) is Prod Ops' assessment.

**qwen3:8b Understand consistency (9 Dec, 07:30–08:05, schema mode):**
- U1–U6 were all usable, 6 of 6 including the earlier U3. Median 401 s (298–552 s), about 1 output token/s.
- There were no integrity violations.
- The weak point is significance calibration:
  - U2 was rated "notable" where "significant" was expected (under-claim);
  - U6, a noise item, was rated "notable" instead of abstaining or "routine" (over-claim, the same fault phi4-mini showed).
- Design consequence: Understand should run only on material changes selected deterministically upstream. Its significance rating stays advisory, and deterministic selection decides edition placement.

**qwen3:8b Synthesise consistency:**
- S1 is now at 3 of 3 runs, usable each time: 1127–1487 s earlier and 782 s today.
- The behaviour is identical in every run:
  - the required connection is made;
  - there are no spurious connections;
  - routine items are excluded;
  - the previous edition is not repeated;
  - the bottom line is **not grounded** by the label (it leads with the breach figures).
- This is a consistent editorial choice, not noise. It is flagged for the Principal's grading.
- The qwen3:8b consistency checks are complete. Sustained throughput and resources are Prod Ops' to report.

**Outstanding (Captain direction, 9 Dec morning):**
- Cloud: gpt-oss:20b and gpt-oss:120b on all three tasks (U1–U6, R1 ×2, S1 ×2, schema mode, synthetic cases only; 10 calls per model). This waits on Codex assurance of the Ollama Cloud route.
- ~~Local qwen3:8b consistency~~: done (see above). Prod Ops' resource and sustained-throughput findings are still to come.
- gemma4:12b on R1 is on hold. It runs only if neither gpt-oss forms new judgements reliably, or if cloud usage makes continuous Reason-judge unsustainable.

### Cloud evaluation, rev 3c (9 Dec 16:44-16:47, 16 of 20 calls) rescored with the corrected validators (head 2bc242065)
Synthetic fixture only. Understand (U1, U3, U4, U6), redesigned, schema mode. "Usable" is the deterministic validator after the 9 Dec
claim-specific grounding correction; "labels" are the fixture's expected-answer checks; seconds are per call.

| Model | U1 breach figures | U3 chokepoint | U4 regulator | U6 noise |
|---|---|---|---|---|
| gpt-oss:120b (cloud) | usable, 6/8, 4.5 s | usable, 8/9, 4.0 s | usable, 7/8, 2.9 s | usable, 1/1, 1.7 s |
| gpt-oss:20b (cloud) | refused (fact without valid refs; consequence cites a record that lacks it), 7/8, 11.4 s | not usable at the run | usable, 7/8, 5.9 s | usable, 1/1, 3.0 s |
| qwen3:8b (local) | refused (development summary), 7/8, 401 s | refused (a cause no report states), 8/9, 842 s | usable, 7/8, 552 s | not abstained (0/1), 380 s |
| phi4-mini (local) | refused, 6/8, 493 s | not run | usable, 5/8, 226 s | not abstained (0/1), 185 s |

What the rescoring shows beyond schema compliance:
- **Grounding.** gpt-oss:120b's consequence statements cite the report that states them, its dependency link (U3, fuel imports) is named and worded as inference, and it states no cause the reports lack. qwen3:8b on U3 wrote that the strike was "prompting caution": an interpretation, correctly refused by the corrected validator. gpt-oss:20b expanded an acronym and cited the wrong record for one fact.
- **Significance and Australian relevance.** 120b rated U1 significant (OAIC notification, up to 14 million records, material change to the earlier record) and U3 notable with the Australian fuel dependency, both as the fixture expects; it was the only model to abstain correctly on the noise case along with 20b. Local models rated noise as notable and gave direct Australian exposure to a non-Australian item (qwen3:8b U6).
- **Confidence.** 120b failed the confidence label on U1 (stated higher confidence than the fixture allows for a single-source claim): one real quality miss, not a schema issue.
- **Speed.** Cloud 1.7-11.4 s against 150-840 s locally: 50-200 times faster. Speed does not change which content may go to a cloud model: providers stay blocked for anything but the synthetic fixture.
- **Not evaluated.** Reason (R1) and Synthesise (S1) on cloud: 0 of 4 usable because every call stopped at the harness num_predict of 2000, spent on reasoning tokens; that is a harness limit, not a capability result. Rev 3d (4 calls, max tokens 5000) is assured and awaits the Principal's approval and a run outside 17:00-18:30.

Provisional only; the allocation below is not final until R1 and S1 return.

## Consolidated recommendation by capability (to be completed)

One row per capability: Understand, Reason-review, Reason-judge and Synthesise. Each row gives:
- the recommended model (local or cloud) and any fallback;
- quality: usable runs, integrity violations and analytical depth against the case labels;
- consistency across repeats;
- median latency, and the effect on continuous-production throughput;
- resources: host memory and CPU (Prod Ops);
- subscription usage per call, and projected usage per day at continuous volume.

The evidence is actual synthetic outputs held in `transform-out/ai-eval-20261208/`. Nothing is activated. The editions stay deterministic until capability and controls are demonstrated and approved.


## Validator grounding of every free-text field, and residual families (9 Dec, after Prod Ops review of ead944e33)

Closed (M1): every stored or rendered free-text field is now grounded, not only the main claim of each task. Understand: open questions,
significance reason, confidence reason, exposure statement. Reason: challenge, connection, confidence reason, indicators (text and
threshold), standing-review reasons, abstention reasons, and the four hypothetical fields (competing explanation, what would change,
key assumption, uncertainty). Synthesise: connection statements (a reported_cause link needs a cause in the linked findings), gaps,
watch indicators and the watch date window. Method: assertion terms (actors, acts, universals, names) must appear in the records; an
unhedged sentence is held to the standard of a claim; a hedged possibility in a hypothetical field, or an absence in a gap or abstention,
is not term-checked; questions are checked for the causes and figures they presuppose. Regression tests put Codex's string in each field.
Generic fabricated acts (withdrew, collided, fell, insurers, union...) are added to the assertion list. Context word "Australia" is not a name.

Cost: on the 58 stored redesigned replies the usable count falls from 34 (earlier validators) to 26. The refusals reviewed are
unsupported or invented material, with a minority of faithful rewrites refused (a retry).

Residual families, accepted while the mandatory human review stays (Prod Ops review b, c, d, f, plus the hedge exception):
(b) causal wording outside the listed forms ("as a result", "stems from", "hit by"); (c) number words (one to ten, dozen, hundred...)
are not compared (digits are); counts inferred by the model, such as "four banks", are legitimate and cannot be told from invented ones
lexically; (d) negation polarity is not checked ("had not" versus "called"); (f) a bag of supported stems can assert a false relation;
(h) a fabricated fact worded as a hedged possibility in a hypothetical field passes by design. None of these makes a draft publishable
without review; the drafts are labelled model-generated and not yet human-reviewed.

## Cloud evaluation, rev 3d (R1/S1 at the 5000-token cap), rescored with the corrected validators (9 Dec)

Synthetic fixtures only; four calls, one per cell, ledger closed at 20/20. Output was returned at 5000 tokens (the earlier R1/S1 failures were
the cap). As run (stored `usable`) and under the corrected validators at bb64f4b44:

| Model | Task | Latency | As run | Corrected validators |
|---|---|---|---|---|
| gpt-oss:20b | Reason R1 | 16.2 s | usable | refused: a what-would-change term not in the records |
| gpt-oss:20b | Synthesise S1 | 16.5 s | refused | refused: causes and a figure the records do not state |
| gpt-oss:120b | Reason R1 | 8.1 s | usable | refused: a cause the cited findings do not state; an indicator term not in the records |
| gpt-oss:120b | Synthesise S1 | 6.8 s | usable | refused: a watch item the records do not bear on |

Reading: under the strict, field-wide grounding no cloud Reason or Synthesise reply is usable (n = 1 per cell; the first Understand results
for 120b remain 4/4 usable). Speed is not the constraint (6-17 s against 13 minutes per call for local qwen3:8b on CPU); grounding is. A model
is suitable for a task only if its replies pass the validators; the cloud models that are fastest are not yet shown to be groundable on R and S.
Cloud models receive only synthetic fixtures (providers stay blocked for real content), so this is a suitability result, not an authorisation.
The consolidated allocation therefore stays: Understand on 120b only if a route were ever authorised for real content (it is not); real content
on local models; Reason and Synthesise on local qwen3:8b pending the evening reconstruction, which is its first run of those stages under the
corrected validators. No further cloud calls are made.

### Fabricated or unsupported versus faithful content refused (9 Dec; Captain's acceptance question)

All nine stored replies that the earlier validators accepted and the field-wide grounding refused were read (synthetic fixtures). Classification:

| # | Reply (model, task) | Refused for | Class |
|---|---|---|---|
| 1 | gpt-oss rs-5k, Reason | what-would-change worded as "Evidence that ..." with no hedge word | Faithful; false refusal. Fixed: "evidence", "verification", "confirmation", "indication", "signs" count as hypothetical wording |
| 2 | gpt-oss rs-5k, Reason | "may face ... risk due to the data breach"; an indicator term | Faithful content; refused for wording discipline ("due to" is not allowed, conditionals are). Kept; the indicator term is an unclear false refusal |
| 3 | gpt-oss rs-5k, Synthesise | a watch item whose reason the cited judgement barely bears on | Borderline; kept |
| 4 | gpt-oss 120b, Understand | "caused a rise in oil prices and prompted firms to pause" (report states neither as cause); five publisher names in the confidence reason | Cause: unsupported (true refusal). Publisher names: false refusal. Fixed: a reason may name the publishers of its reports |
| 5 | gemma3 4b, Reason | assessment about reliance on "a limited number of cloud providers" that the cited findings do not bear on | Unsupported generalisation; true refusal |
| 6 | phi4-mini, Understand | facts with four unsupported terms and an unreported cause | Fabricated or unsupported; true refusal |
| 7, 8 | qwen3 8b, Understand | "Will the disruption lead to ...?" read as presupposing a cause | Faithful; false refusal. Fixed: forward-looking questions (will, would, could, can, might) are not cause-checked |
| 9 | phi4-mini, Understand | relation to history without a valid history reference | Structural; true refusal |

So four of nine (1, 4b, 7, 8) were false refusals and are fixed with narrow, tested changes; two (2, 3) are faithful or borderline and stay refused by rule; three (4a, 5, 6, 9) are unsupported or fabricated. After the fixes the usable count on the 58 stored redesigned replies is 28 (34 under the earlier validators). The Codex string and every other regression case remain refused. This is a lexical check; heavy paraphrase can still be refused and the human review remains mandatory.

### The two replies newly usable under the corrected validators (9 Dec)

Both were refused when first run for structural reasons of the earlier harness (finding-id format; an indirect-exposure label), not for grounding; the rescore reads them under the current input builder.
- qwen3 1.7b, Synthesise S1: no fabricated figure or act; but several "why it matters" lines are evaluative glosses the records do not state ("indicating a potential widespread impact on identity data usage", "highlighting a critical infrastructure disruption"). Hedged, not fabricated. Class: weak, passes by design (residual h); mandatory human review catches it. Not evidence of model suitability.
- qwen3 5.2b, Understand U3: faithful to the report (tanker strike, caution advisory, two firms pausing, price rise); sources named correctly; open questions and exposure statement empty. Class: faithful but thin.
Net: of the two accepted, one faithful and one weak-but-not-fabricated; neither is a fabricated claim accepted.


## Correction after Prod Ops re-assurance of 470351c54 (HOLD B1-B4, 9 Dec): what questions, hedges and evidence now do

The earlier text overstated protection. Corrected rule, replacing the "hedge" and "question" paragraphs above:
- Every sentence of every free-text field, including questions, hedged possibilities and absences, must keep to the assertion-term
  standard: actors, acts, names and universals have to appear in the cited records (universal words alone are ignored in questions).
  A hedge, a question or an absence does NOT license an invented actor or act. What they relax: the overlap floor, the unreported-cause
  test (forward-looking "will ... lead to" questions ask, they do not presuppose), and unlisted content terms. The hedge list is back to
  the original words (the "evidence/signs/confirms/verified" extension is removed: it was a hole).
- No laundering: the evidence a later stage checks against excludes the speculative and question fields an earlier call wrote
  (open questions, challenge, connection, indicators, competing explanation, what would change, key assumption, uncertainty, confidence
  and significance reasons, gaps, watch). Facts, developments, assessments and the standing record are evidence; questions are not.
- Regression tests: the question forms of the fabricated string, "Evidence confirms ...", a fabricated "Will X lead to Y?", the
  laundering case through Reason and Synthesise, a grounded hedge still passing.
Cost: usable on the 58 stored redesigned replies is 26 (34 under the first validators). False refusals of faithful text rise (a faithful
hypothetical that introduces a term the records lack is now refused: a retry, not a loss). Remaining residuals unchanged: number words,
negation polarity, stem-bag relations, causal wording outside the listed forms. Permanent control for unattended publication is the
validator plus the model-allocation decision; human review is the backstop for the residuals, not the control.

### N1 (Prod Ops, 5fae16b48): sentences made only of unlisted words; corrected statements about protection (9 Dec)

Finding: a fabricated sentence whose words are all outside the assertion lexicon ("A fire destroyed two cranes at berth 3.", and its question,
hedged and absence forms) was accepted in 15 of 26 secondary fields, and could enter a later stage through a finding's exposure or
what-is-new statement. Fix: every secondary free-text field must share at least a fifth of its content words with the records it cites
(sentences of four or more content words; any form: statement, question, hedge, absence). A fully unsupported sentence is refused; a
sentence that names one or two new things beside supported words is not. Two measures that were tried and dropped because they refused
most faithful text on the stored replies (usable fell to 3-5 of 58): a flat limit on unlisted words and a proportional limit. The shared-word
floor is switched off for the three fields that exist to name something the findings do not (competing explanation, key assumption,
uncertainty). Usable on the 58 stored replies: 23 (26 before this fix; 34 under the first validators).

Statements of protection, corrected. These hold: assertion terms (actors, acts, names, universals) in every sentence of every secondary
field, whatever its form; no speculative or question field as evidence for a later stage; a shared-word floor on secondary fields except
the three above. These do NOT hold, and are residual: a fabrication that reuses one or two record words in a new relation (stem-bag),
negation polarity, number words, unlisted causal wording; fabricated content in competing explanation, key assumption or uncertainty;
and unlisted-word fabrications in the main-claim fields (bottom line, assessment, developments) beyond the existing overlap floors. The
earlier wording "no laundering" and "every sentence" overstated this. The permanent control for unattended publication is the validator
plus the model-allocation decision; at present the drafts stay labelled unreviewed and are not sent.

### Limit reached: lexical validation cannot close the interpretation path (9 Dec, after Prod Ops re-assurance of 7d81ae3a3)

Prod Ops showed that one shared record word satisfies the shared-word floor, so a fabricated sentence can pass as an exposure or what-is-new
statement and then support a Synthesise claim. Three further rules were tried on the stored replies: (a) drop exposure and what-is-new
statements from the evidence a later stage uses (grounded Synthesise cases then fail, usable falls to 10 of 58); (b) a limit of two own words
on those statements (usable 17 of 58; refuses faithful paraphrase such as "APRA is the Australian prudential regulator, so ..."); (c) the
flat and proportional limits already recorded (3-5 of 58). None separates a faithful paraphrase from a fabrication that reuses one record
word, because the difference is meaning, not vocabulary. They are therefore not adopted: head stays at the 7d81ae3a3 validators (23 of 58),
and the case is reproduced by Prod Ops' probes (shared/validators-prodops-verify-7d81ae3a3-20261209) rather than by a test here: the unit fixtures cannot hold a record that shares exactly one word with the fabricated sentence.

What this means for use: generated interpretation (exposure and what-is-new statements, and anything derived from them) cannot be treated
as verified fact. Drafts stay local, labelled model-generated and unreviewed, and are not sent. For unattended publication the options are
(1) publish only facts that carry report references and are checked against them, with interpretation labelled as such and kept out of
evidence; or (2) a second independent verification pass over each statement. Either is a design decision beyond the existing acceptance
scope and is left to the Captain; the HOLD for unattended publication stands.

## Evening reconstruction run and model allocation (9 Dec; run 19:18-21:12, qwen3:8b CPU-only, validators 470351c54)

Run record (counts only; the run keeps no raw replies and wrote no draft): events 427, candidates 239, 8 items on the page plus 2 beyond the cap, 5 items
full-text and 5 headline-only after the model gate, 0 withheld. Understand: 10 calls, 3 usable (30 %); latencies 161-1,060 s, mean about 405 s, total about
68 minutes. Reason: 1 call, reached the 1,800 s timeout, 0 judgements. Synthesise: 1 call (972 s, 1,016 output tokens), refused (5 violations, no judgements
to build on). Published draft: no. Complete journey: no. Process exit code 1. Status unchanged: local, unsent, unreviewed.

Assessment against the commissioning frame: no draft exists, so the seven criteria cannot be scored and no comparison with the delivered evening edition is
made; nothing is manufactured. What the run does show: (1) on this hardware the local lifecycle is not operable at edition cadence: Understand alone took
about 68 minutes for 10 items and Reason did not finish in 30 minutes, against a window of hours between the evidence cut and publication; (2) at
470351c54 seven of ten Understand replies were refused (violation counts per item 1-5), consistent with the 23-of-58 laboratory result, so even where it
runs, usefulness is low; (3) headline-only items (5 of 10) give the model almost nothing to interpret, which is a consequence of the rights gate and not a
model fault; (4) the validators did their job on the one run on real content: nothing refused was passed on, and nothing unverified reached a draft.

Allocation recommendation (integrity and analytical usefulness together):
- Editions: no model stage is allocated to morning or evening publication now. The value delivered today comes from the deterministic significance edition
  (PR 935 stages), which is rights-gated, reproducible and checked; the model stages added nothing publishable in this run.
- Understand: local qwen3:8b only as an offline, human-reviewed assist on items with full-text rights, never in an edition path; expect about 30 % usable.
- Reason and Synthesise: not allocated to local qwen3:8b (timeout, refused). Cloud models are fast and the best cloud Understand result is usable, but
  cloud Reason and Synthesise fail the corrected validators and cloud may receive only openly licensed content, so no cloud role exists for real editions.
- Unattended publication: stays on HOLD. Generated interpretation (exposure, what-is-new) must not be evidence for later stages until provenance is carried
  and either only report-referenced facts are published or a second independent verifier checks each statement (design decision, the Captain's).
- Revisit when one of these changes: a faster permitted model or GPU on the host, or the control architecture above. Until then an evaluation campaign
  would only repeat this result.
