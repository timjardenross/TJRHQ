# AI Capability Decision Pack

Decision date: 2026-12-08. Status: advisory, read-only assurance. This pack supersedes only conclusions revised by Prod Ops evidence; the initial baseline remains in Git history.

## 1. Confirmed current estate

The estate has 41 functional records and fewer shared transactions: Model Router, shared Gemini/Mistral/Ollama chains, direct Ollama enrichment, direct engineering providers, embeddings, guardrail inference, self-improvement/HQ-evolution routes, Telegram/XO routes, and Chatterbox TTS. Several routes were subsequently suspended or contained by Prod Ops. The Vercel portal is paused; hosted coding assistants and manual provider-key runs remain separate assurance gaps.

## 2. Actual usage and effectiveness

Historical evidence confirms external execution that was previously liable to be mistaken for local execution. Health curation used `gpt-oss:20b-cloud` through an Ollama interface: 561 successful direct log entries versus 564 reported calls. The discrepancy is unresolved. Historical evidence also records 96 rejected-but-sent Mistral brief-agent requests, 28 Mistral risk-state queries, Gemini activity across HQ evolution/self-improvement/engineering/brief/health/judgement, and local Qwen3:8B latency/failure against a 60-second budget.

No clean current 7/30/90-day production rate can be stated: the log contains 1,007 test-generated records, observation evidence ends 27 November, and caller-to-provider correlation is incomplete. Service/scheduler success is not accepted as AI effectiveness.

## 3. Material governance and security findings

- Execution location was ambiguous and failed in practice: a nominal local Ollama path reached a cloud model.
- Provider keys existed in multiple service and manual paths; Vercel and hosted-assistant exposure were not fully verified.
- Embeddings, memory, portal/workbench, engineering, intelligence, self-improvement and HQ-evolution had direct or indirect external routes.
- Health-related context was included in the reported cloud-curation calls. Sensitive payloads are intentionally not reproduced here.
- The production call ledger is contaminated by 1,007 test records and lacks complete caller, spend, failure and delivery identity.
- Containment reduced current host egress, but historical disclosure, provider retention, manual access, old deployments and hosted assistants remain open decisions.

## 4. Resource consumption and waste

The principal local resource risk is long-context CPU inference: one retained call spent 71.4 seconds in prompt evaluation and about 72.6 seconds total before the HTTP request completed. External waste includes calls rejected after transmission, cloud health calls that lacked a verified authority basis, and retries/fallbacks without accepted outputs. Exact CPU-seconds, RSS, swap deltas and expenditure by capability are unavailable.

## 5. Rationalisation decisions

1. Retain Tier 0 deterministic processing and move scoring, thresholds, correlation, validation, persistence and delivery out of model calls.
2. Consolidate AI-01–AI-05, AI-10, AI-18, AI-19 and AI-25 behind explicit route/request identity; do not count wrappers as separate inference transactions.
3. Optimise bounded local inference for AI-06/07/09/13/15/17/20–23/27; keep private or health data local by policy.
4. Suspend or require approval for AI-11/12/14/24/26 and X-02/X-03 until data authority and execution location are explicit.
5. Replace AI-13, AI-27 and AI-35 with deterministic processing where equivalence is accepted.
6. Retire or confirm retirement of AI-29–AI-33 and X-04/X-05 consumers before removing code; current evidence is not sufficient by itself.
7. Treat X-01 embeddings and X-05 Chatterbox as specialist capabilities with separate controls and metrics.

## 6. Target capability architecture

Tier 0 handles deterministic work. One efficient local model may cover Tier 1 classification/extraction and Tier 2 bounded summaries, narratives and private conversation. Tier 3 advanced reasoning is a small, explicitly authorised exception for complex investigations and competing hypotheses. Embeddings and TTS remain specialist lanes. External inference is deny-by-default and requires explicit data-class authority, provider/model identity, audit record and fail-closed behavior.

## 7. Minimum future model requirements

No model is selected here. A future candidate must: complete short structured extraction within 10 seconds; complete bounded narrative within 30 seconds; meet the platform’s 60-second transaction budget with margin; support reliable JSON/schema validation and abstention; handle local-only prompts without network egress; provide load/prompt/generation timing and token metrics; tolerate one bounded retry; and demonstrate quality thresholds on authorised fixtures. Complex synthesis must be evaluated separately.

## 8. Prioritised implementation options

1. Credential isolation, explicit route labels, data-class gates and immutable outcome telemetry.
2. Clean production/test ledger and caller/provider correlation.
3. Deterministic preprocessing and bounded local Tier 1/2 workload design.
4. Confirm consumer inventory and retire dormant LCARS/workbench/REVS paths.
5. Controlled benchmark only after the above controls are in place.

## 9. Captain/Principal decisions required

- Whether any external processing of internal, health, private, engineering or intelligence material is authorised.
- Whether hosted coding assistants may access this VM’s operational material.
- Provider account privacy/training settings, retention and deletion decisions.
- Whether to retain or destructively remove stale `.env` copies and old Vercel deployments.
- Which advanced reasoning routes merit continued external or isolated processing.
- Whether portal/XO/workbench capabilities are worth restoring after local-only verification.

## 10. Remaining gaps and confidence

Confidence is high for the confirmed cloud-tagged health route, containment actions, historical exposure categories, and existence of direct provider surfaces. Confidence is medium for route-level historical counts and low for current per-path delivery/effectiveness. Outstanding gaps are the 1,007-record classification ledger, 561/564 reconciliation, current deployed commit/configuration, exact provider spend, Vercel/old deployment inspection, hosted-assistant policy, provider retention settings, and clean 7/30/90-day counters.
