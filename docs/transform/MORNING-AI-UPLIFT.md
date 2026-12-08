# Morning Brief AI uplift: AI-07, AI-11, AI-01 (8 Dec, evening)

Scope: Captain direction "Morning Brief Priority Uplift". Transform owns the task contracts, enrichment, reasoning requirements,
expected outputs and quality evaluation. Prod Ops owns execution readiness, model availability, provider authority, latency and
resources. Codex validates. Evaluate existing models first; no new infrastructure.

Existing local models (Ollama, CPU only, 8 cores, 23 GB): qwen3:8b, gemma4:12b, gemma3:4b, qwen2.5:1.5b-instruct.

## Position for 07:00 on 9 Dec

**None of the three AI tasks can realistically be operational at 07:00 tomorrow without bypassing controls.**

| Task | State now | What blocks 07:00 |
|---|---|---|
| AI-01 | SUSPENDED 19:51 (Prod Ops drop-in). Local qwen3:8b timed out at 60 s every day from 1 to 8 Dec. | No contract-scoped task has been evaluated, and no model has evidence for the latency budget. |
| AI-07 | DORMANT (no caller). | It has no contract. Its routing band and expected gain are recorded in code as unvalidated placeholders. |
| AI-11 | SUSPENDED. Route off, key empty, allowance 0, judgement window closed. | Provider authority and the window are Prod Ops and Captain decisions. Transform does not substitute a provider or mechanism. |

The 07:00 edition stays deterministic, as on every day since 1 Dec. Transform's deterministic package (below) can improve the reader
only if Codex passes it and the Captain authorises activation. It is not deployed and is not authorised for deployment.

## Task contracts (small, narrow, reusable)

### AI-07 becomes T-SIG: significance extraction, one item per call

- **Purpose.** Replace the headline-wording rules (`significance_edition.assess`) only for borderline items, meaning items that meet
  exactly one criterion. Those are the items where wording rules decide inclusion and are weakest.
- **Input.**
  - One eligible item: title, source, eligible summary (≤300 characters, `attribution.prompt_summary`) and published date.
  - The ids of any standing requirement it matched.
  - Its related-history relation, if any.
  - No register text and no other items.
- **Output (JSON).**
  - `stated_consequence`: a verbatim span of 12 words or fewer, or null.
  - `affected_scale`: a verbatim span, or null.
  - `australian_exposure`: one of direct, indirect, none_stated.
  - `development`: one of decision, incident, warning, finding, commentary.
  - `abstain` and `reason`.
- **Validation (deterministic).**
  - Every span must appear verbatim in the input, otherwise the result is rejected.
  - Enumerations are checked.
  - "direct" requires an Australian place or entity in the input.
  - A rejected or abstained result leaves the rule-based assessment unchanged.
- **Bound.** At most 15 calls per edition, applied in significance order; anything beyond is left rule-based.
- **Effectiveness measures.**
  - Agreement with labelled items on consequence, exposure and development type.
  - A false "stated consequence" rate of zero.
  - Correct abstentions.
  - A verbatim-span rate of 100% after validation.
  - Change in edition order measured against the reference editions.
- **Proposed model.** gemma3:4b first, then qwen2.5:1.5b-instruct, with qwen3:8b (`think:false`) as the quality ceiling. The smallest
  model that meets the measures is chosen. Latency is for Prod Ops to measure; the budget is 15 × 10 s or less within the 5-minute read.

### AI-01 becomes T-WHY: implication for a selected item, top 3 only

- **Purpose.**
  - The model narrative and so-what calls have no consumer: `BRIEF_ORI_DETERMINISTIC_V1` removes them, and the evidence is in
    INCREMENT-5.
  - What the reader lacks is a supported "why it matters" for the top items. Today that line is either a standing record's reason
    or a "[rule-based]" domain sentence.
- **Input.**
  - One shown item: title, source and eligible summary.
  - The text of the standing requirement it matched.
  - Its related-history line.
  - The ids of up to 2 standing judgements that cite it, with their implication sentences. These are register text, so the call is
    local only.
- **Output (JSON).**
  - `implication`: 30 words or fewer.
  - `basis`: ids drawn only from the input.
  - `confidence`: one of low, moderate, high.
  - `abstain`.
- **Validation (deterministic).**
  - Basis ids must be a subset of the input ids.
  - The existing claim gate (`BRIEF_CLAIM_GATE_V1`, shadow today) checks numbers, names and causal words against the input.
  - Anything that fails falls back to today's line.
- **Bound.** 3 calls per morning.
- **Effectiveness measures.**
  - Supported-claim rate of 100% after the gate.
  - Reviewer preference over the rule-based line, scored on the acceptance framework's depth dimension.
  - Abstention where the input holds no basis.
- **Proposed model.** qwen3:8b (`think:false`, keep_alive, from PR 928 when deployed) against gemma3:4b. Prompts are about 400 tokens,
  against today's multi-thousand-token narrative prompt that times out.

### AI-11: judgements (contract exists; enrichment only)

- **Contract.**
  - Unchanged: `intelligence/judgements.py`, covering evidence binding, validators, competing explanation, uncertainty,
    indicators and the outcome model.
  - No new reasoning mechanism, and no provider change.
- **Enrichment (deterministic, built today, default off).**
  - Related history, so a judgement sees what the Principal was already told.
  - Indicator ledger state: due, overdue and outcomes.
  - Omission `challenge_refs`, so the challenge step sees suppressed items that qualified.
  - All of these are ids and dates. None adds hosted processing of publisher text.
- **Effectiveness.** The judgement-window sequence (4, 2, 3, 5 and 6 Dec) is unchanged and ready, and runs when Prod Ops releases it.
- **Model.** Prod Ops provider authority only.

## Evaluation plan (Transform)

1. **Fixtures.**
   - Synthetic fixtures for T-SIG and T-WHY. Each is labelled with the expected output, including the abstention cases.
   - The Codex discovery reference set, where its items are eligible.
2. **Harness.**
   - A local harness: one call per fixture, the deterministic validator, then scores per measure.
   - Prod Ops runs it against the existing local models and records latency and resource use.
   - Transform scores quality. Codex re-scores a blind sample.
3. **Gate.** A task moves to shadow in the morning run only when it meets every measure on the fixtures. Shadow output is logged, not
   shown. Activation is a Captain decision after Codex validation.

## Deterministic package ready for assurance (not AI tasks; default off)

| Flag | What it changes in the reader | Commit |
|---|---|---|
| `BRIEF_ORI_DETERMINISTIC_V1` | Nothing; removes 2–4 timed-out calls per morning (moot while AI-01 is stopped) | 4d98dab9c |
| `BRIEF_INDICATOR_LEDGER_V1` | Indicators earlier judgements set, with outcomes | 14e673ec3 |
| (library) omission assurance | None; ids for the challenge step | 0f4840c90 |
| `BRIEF_RELATED_HISTORY_V1` | "Earlier:" line on developments; repeats folded | d9cf58bc5 |
| `BRIEF_EVENING_REVISIT_V1` | Evening covers world, strategic and intellectual developments since 07:00 | b25b59d8d |
| `BRIEF_READER_EDITORIAL_V1` | Process wording out of the reader; uncertainty stated once | 3b44685f7, 043fa968e |
