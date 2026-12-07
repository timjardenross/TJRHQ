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

## 5. Strategic population of the 41 records

The following maps each existing record to the established strategy. `No specific decision located` is an evidence result, not a request to redefine the capability.

| IDs | Approved strategic capability / source | Intended outcome and consumer | Future implementation / minimum capability | Authority / disposition / remaining decision |
|---|---|---|---|---|
| AI-01–AI-05 | Captain brief convergence, ADR-033; shared mechanics, ADR-024 | Canonical brief layers, consumed by Captain brief/Telegram/UI | Retain outcome; one bounded narrative path, Tier 2 | Local/private or explicitly authorised public-only; consolidate; no new strategic decision |
| AI-06–AI-10 | Resilience convergence, ADR-024 | Signal scoring, augmentation, outage/correlation decisions | Tier 0 rules first; Tier 1 only for bounded extraction | Local; replace deterministic where equivalent; confirm only task-specific quality threshold |
| AI-11–AI-14 | Intelligence/judgement operating mandate; security baseline ADR-032 partial | Evidence-bound judgement/research and suppression assurance | Tier 3 only for demonstrated competing-hypothesis work; otherwise structured abstention | Restricted/local by default; further evidence required for any authorised external route |
| AI-15–AI-17 | Health OSINT and health-domain operational capability; ADR-032 applies | Curated health signals and health brief consumers | Tier 1/2 local-only curation and bounded synthesis | Health/private local-only; optimise/redesign; authority decision already established by containment |
| AI-18 | ADR-024 RESIL-INFRA convergence | Infrastructure narrative for operations | Tier 0 metrics plus bounded Tier 2 narrative | Engineering restricted/local; optimise; no new strategic decision |
| AI-19 | Agent operating model / commander synthesis capability; no separate ADR found | Commander operating picture | Reuse canonical brief/context assembly; Tier 2, Tier 3 only for explicit reasoning | Private/local; consolidate; confirm exact consumer ownership |
| AI-20–AI-22 | XO/ResilienceBot operating capability; ADR-032 controls | Private conversational debrief, Telegram response and resilience support | One local Tier 2 conversation path with deterministic command/status handling | Private/local; consolidate/optimise; no strategic redefinition |
| AI-23 | Capture/enrichment implementation; security baseline ADR-032 | Enrich captured items for notebook workflow | Tier 0 metadata plus Tier 1 local extraction | Private/local; replace deterministic portions and retain outcome if consumer remains |
| AI-24 | Content drafting capability; LCARS retirement register marks workbench UI-only | Draft content for workbench/production workflow | Retain outcome only if owner confirms active consumer; Tier 2 local | Content authority required; further evidence required; owner decision on consumer |
| AI-25 | Mission/agent operating model; ADR-034 engineering handoff boundary | Mission brief for execution/engineering consumer | Reuse existing brief/context assembly; Tier 1/2, no duplicate agent synthesis | Engineering/private local; consolidate; no new strategic decision |
| AI-26 | ADR-034 agent loop for engineering handoffs; ADR-032 partial | Engineering review/handoff artifact | Deterministic lint/validation plus Tier 1/2 local review; Tier 3 only for complex diagnosis | Engineering restricted/local; optimise; external authority remains unresolved |
| AI-27 | Operational healthcheck capability; no model requirement established | Model/service availability status for Ops | Metadata-only Tier 0 checks | Local; replace with deterministic processing; no remaining strategic decision |
| AI-28 | Assurance/testing mandate; ADR-032/quality controls | Security and model-path validation | Synthetic offline tests and metadata checks; no production inference | Local/assurance; retain; test coverage decision only |
| AI-29–AI-33 | LCARS retirement register 2026-12-04: UI-only or suspended | Legacy UI/workbench consumers; Vercel suspended | Retain backing APIs only where registered; retire UI AI paths after consumer confirmation | Local/private; suspend/retire per existing decision; Captain approval only for destructive deletion |
| AI-34–AI-35 | Human Systems capability and health-data preservation mandate | Human systems report/trends | Tier 0 trends and Tier 2 local summary only if active consumer remains | Health/private local-only; AI-35 deterministic; AI-34 further evidence for consumer |
| AI-36 | REVS content-agent implementation; no approved production continuation located | Content-agent outputs | Assurance/development only until owner confirms production consumer; Tier 2 if retained | Content authority required; consolidate; owner confirmation unresolved |
| X-01 | Existing semantic memory/retrieval capability; ADR-032 vector controls | Semantic recall for memory/knowledge | Specialist embeddings with local/private authority and keyword fallback | Local/private; optimise or retire after auth repair; no model replacement decision |
| X-02–X-03 | Self-improvement/HQ evolution operating capabilities; agent operating model | Improvement proposals and evolution investigation | Deterministic opportunity selection plus Tier 3 only for systemic analysis; no duplicate Commander synthesis | Internal/private local or explicitly approved isolated route; consolidate; approval of advanced route remains open |
| X-04 | Emergency alert capability; no separate approved AI requirement located | Claim-linked alert digest | Tier 0 claim assembly plus Tier 1 bounded summary | Source/publicity rules; optimise; confirm whether narrative adds material value |
| X-05 | LCARS retirement register explicitly says Chatterbox TTS retained; consolidation to Kokoro deferred | Specialist brief-audio generation | Preserve existing specialist capability; measure separately, no general LLM substitution | Content/licence authority; retain; any future consolidation needs Captain approval |

## 6. Rationalisation decisions

1. Retain Tier 0 deterministic processing and move scoring, thresholds, correlation, validation, persistence and delivery out of model calls.
2. Consolidate AI-01–AI-05, AI-10, AI-18, AI-19 and AI-25 behind explicit route/request identity; do not count wrappers as separate inference transactions.
3. Optimise bounded local inference for AI-06/07/09/13/15/17/20–23/27; keep private or health data local by policy.
4. Suspend or require approval for AI-11/12/14/24/26 and X-02/X-03 until data authority and execution location are explicit.
5. Replace AI-13, AI-27 and AI-35 with deterministic processing where equivalence is accepted.
6. Retire or confirm retirement of AI-29–AI-33 and X-04/X-05 consumers before removing code; current evidence is not sufficient by itself.
7. Treat X-01 embeddings and X-05 Chatterbox as specialist capabilities with separate controls and metrics.

## 7. Target capability architecture

Tier 0 handles deterministic work. One efficient local model may cover Tier 1 classification/extraction and Tier 2 bounded summaries, narratives and private conversation. Tier 3 advanced reasoning is a small, explicitly authorised exception for complex investigations and competing hypotheses. Embeddings and TTS remain specialist lanes. External inference is deny-by-default and requires explicit data-class authority, provider/model identity, audit record and fail-closed behavior.

## 8. Minimum future model requirements

No model is selected here. A future candidate must: complete short structured extraction within 10 seconds; complete bounded narrative within 30 seconds; meet the platform’s 60-second transaction budget with margin; support reliable JSON/schema validation and abstention; handle local-only prompts without network egress; provide load/prompt/generation timing and token metrics; tolerate one bounded retry; and demonstrate quality thresholds on authorised fixtures. Complex synthesis must be evaluated separately.

## 9. Prioritised implementation options

1. Credential isolation, explicit route labels, data-class gates and immutable outcome telemetry.
2. Clean production/test ledger and caller/provider correlation.
3. Deterministic preprocessing and bounded local Tier 1/2 workload design.
4. Confirm consumer inventory and retire dormant LCARS/workbench/REVS paths.
5. Controlled benchmark only after the above controls are in place.

## 10. Captain/Principal decisions required

- Whether any external processing of internal, health, private, engineering or intelligence material is authorised.
- Whether hosted coding assistants may access this VM’s operational material.
- Provider account privacy/training settings, retention and deletion decisions.
- Whether to retain or destructively remove stale `.env` copies and old Vercel deployments.
- Which advanced reasoning routes merit continued external or isolated processing.
- Whether portal/XO/workbench capabilities are worth restoring after local-only verification.

## 11. Remaining gaps and confidence

Confidence is high for the confirmed cloud-tagged health route, containment actions, historical exposure categories, and existence of direct provider surfaces. Confidence is medium for route-level historical counts and low for current per-path delivery/effectiveness. Outstanding gaps are the 1,007-record classification ledger, 561/564 reconciliation, current deployed commit/configuration, exact provider spend, Vercel/old deployment inspection, hosted-assistant policy, provider retention settings, and clean 7/30/90-day counters.
