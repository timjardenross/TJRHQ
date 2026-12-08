# AI Capability Decision Pack

Decision date: 2026-12-08. Status: advisory, read-only assurance. This pack supersedes only conclusions revised by Prod Ops evidence; the initial baseline remains in Git history. Principal scope direction: investment is limited to intelligence publication/assessment/investigation/reasoning, health intelligence, and emergency alerts.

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
| AI-01–AI-05 | Priority: intelligence publication; ADR-033/024 | Canonical intelligence briefs and publication | Retain outcome; one bounded narrative path, Tier 2 | Local/private or explicitly authorised public-only; retain/optimise; no new strategic decision |
| AI-06–AI-10 | Priority: intelligence assessment/investigation; ADR-024 | Signal scoring, augmentation, outage/correlation decisions | Tier 0 rules first; Tier 1 only for bounded extraction | Local; retain priority outcomes, replace deterministic portions |
| AI-11–AI-14 | Priority: intelligence investigation/reasoning; ADR-032 partial | Evidence-bound judgement/research and suppression assurance | Tier 3 only for demonstrated competing-hypothesis work; structured abstention otherwise | Restricted/local by default; retain priority outcome; external route requires existing authority |
| AI-15–AI-17 | Priority: health intelligence; ADR-032 applies | Curated health signals and health brief consumers | Tier 1/2 local-only curation and bounded synthesis | Health/private local-only; retain/optimise; containment remains prerequisite |
| AI-18 | Suspended: infrastructure narrative; ADR-024 dependency only | Infrastructure narrative for operations | Preserve Tier 0 metrics and monitoring; no automated narrative | Engineering restricted/local; suspend; dependency is deterministic operational telemetry |
| AI-19 | Suspended: Commander synthesis; no separate approved priority | Commander operating picture | Preserve source data and deterministic status; no automated synthesis | Private/local; suspend; may depend on priority brief data but not required for publication |
| AI-20–AI-22 | Suspended: XO/conversational support | Private conversational debrief, Telegram response and resilience support | Preserve bot/service delivery and deterministic status/commands; suspend inference | Private/local; suspend; exceptions require approval |
| AI-23 | Suspended: capture enrichment | Enrich captured items for notebook workflow | Preserve capture, storage and backups; suspend AI enrichment | Private/local; suspend; capture queue is retained |
| AI-24 | Suspended: content drafting; LCARS register UI-only | Draft content for workbench/production workflow | Preserve stored content and delivery mechanisms; suspend generation/review | Content authority; suspend; no priority dependency established |
| AI-25 | Suspended: mission generation; ADR-034 boundary | Mission brief for execution/engineering consumer | Preserve mission registry and deterministic dispatch records; suspend generation | Engineering/private local; suspend; priority intelligence may supply context but does not require this generator |
| AI-26 | Suspended: automated engineering review; ADR-034 | Engineering review/handoff artifact | Preserve engineering queue, validators and handoff delivery; suspend AI review | Engineering restricted/local; suspend; no priority dependency established |
| AI-27 | Essential supporting control; operational healthcheck capability | Model/service availability status for Ops | Metadata-only Tier 0 checks | Local; retain deterministic control; no remaining strategic decision |
| AI-28 | Essential supporting control; assurance/testing mandate; ADR-032 | Security and model-path validation | Synthetic offline tests and metadata checks; no production inference | Local/assurance; retain; not suspended |
| AI-29–AI-33 | LCARS retirement register 2026-12-04: UI-only or suspended | Legacy UI/workbench consumers; Vercel suspended | Retain backing APIs only where registered; retire UI AI paths after consumer confirmation | Local/private; suspend/retire per existing decision; Captain approval only for destructive deletion |
| AI-34–AI-35 | Suspended: Human Systems AI reporting; health-data preservation remains | Human systems report/trends | Preserve health records, storage and deterministic trends; suspend AI reporting | Health/private local-only; suspend AI narrative; deterministic trends retained |
| AI-36 | Suspended/legacy: REVS content agents | Content-agent outputs | Assurance/development only; no automated production execution | Content authority; suspend, with existing retirement direction preserved |
| X-01 | Suspended: automated embeddings/semantic memory; ADR-032 vector controls | Semantic recall for memory/knowledge | Preserve source corpus and keyword/manual retrieval; suspend automated embedding generation | Local/private; suspend; restore only by approval after authority/quality evidence |
| X-02–X-03 | Suspended: self-improvement/HQ evolution; agent operating model | Improvement proposals and evolution investigation | Preserve registers, queues and deterministic controls; suspend automated analysis | Internal/private; suspend; priority intelligence may consume approved outputs but does not require these agents |
| X-04 | Priority: emergency alerts | Claim-linked alert digest | Tier 0 claim assembly plus Tier 1 bounded summary | Source/publicity rules; retain/optimise; no new strategic decision |
| X-05 | LCARS retirement register explicitly says Chatterbox TTS retained; consolidation to Kokoro deferred | Specialist brief-audio generation | Preserve existing specialist capability; measure separately, no general LLM substitution | Content/licence authority; retain; any future consolidation needs Captain approval |

## 6. Current Principal-approved scope

The target for every non-priority workload is zero automated inference, whether local or external. Local-only processing is not suspension: it still consumes model resources and remains an automated AI path. Non-priority data and deterministic workflows may remain stored, queued, monitored, backed up and deliverable without invoking inference.

Priority AI is limited to intelligence publication, intelligence assessment/investigation/reasoning, health intelligence and emergency alerts. Essential deterministic monitoring, data collection, persistence, security testing, delivery controls and Chatterbox specialist audio remain retained. No recommendation in this pack authorises implementation or expands processing authority.

The latest Prod Ops evidence is incorporated as follows:

- Commander synthesis is non-priority and is suspended; any dependency is limited to consuming priority brief data, not invoking Commander inference.
- `gemma4:12b` is recorded as a local inference timeout/resource-risk example, not as a candidate or recommendation.
- Infisical precedence means service-level empty environment settings must be applied after secret injection; a local-only flag or blank lower-precedence variable is not sufficient suspension evidence.
- Health curation is suspended as an automated AI workload pending explicit priority-route assurance; the 574, 564 and 561 populations remain distinct.

The current disposition is therefore: retain priority outcomes and essential controls; suspend non-priority automated inference; retain existing retirement decisions; retain Chatterbox; defer every model decision.

## 7. Target capability architecture

Tier 0 handles deterministic work. One efficient local model may cover Tier 1 classification/extraction and Tier 2 bounded summaries, narratives and private conversation. Tier 3 advanced reasoning is a small, explicitly authorised exception for complex investigations and competing hypotheses. Embeddings and TTS remain specialist lanes. External inference is deny-by-default and requires explicit data-class authority, provider/model identity, audit record and fail-closed behavior.

## 8. Minimum future model requirements

No model is selected here. A future candidate must: complete short structured extraction within 10 seconds; complete bounded narrative within 30 seconds; meet the platform’s 60-second transaction budget with margin; support reliable JSON/schema validation and abstention; handle local-only prompts without network egress; provide load/prompt/generation timing and token metrics; tolerate one bounded retry; and demonstrate quality thresholds on authorised fixtures. Complex synthesis must be evaluated separately.

## 9. Prioritised implementation options

1. Prod Ops verifies effective suspension using post-injection runtime configuration, not repository defaults.
2. Verify no direct, indirect, manual or fallback path can invoke non-priority inference.
3. Preserve deterministic inputs/outputs, queues, storage, monitoring, security testing and delivery.
4. After suspension is evidenced, rationalise only the four priority capability groups and Chatterbox.
5. Benchmark only after a future approved scope and clean resource baseline exist.

## 10. Independent suspension assurance

Prod Ops owns implementation under existing Captain authority. Codex does not establish a competing implementation programme. From the retained evidence, the controls reported as existing are: disabled capture/memory/HQ/self-improvement/mission/engineering timers, suspended portal/workbench, router containment, empty post-injection provider variables on restarted services, and retained deterministic queues/records. A post-change runtime snapshot proving all non-priority paths are now at zero automated inference was not supplied to this assessment; manual wrappers, direct clients, fallback routes and Infisical precedence remain the principal verification risks.

## 11. Resource baseline and transition

The available metadata baseline remains 8 logical CPUs, 23 GiB RAM, 8 GiB swap with 4.4 GiB used at inspection, and 194 GiB disk available. Installed-model inventory, active allocations and post-suspension resource telemetry were not independently supplied. The retained `gemma4:12b` timeout and Qwen prompt-evaluation example are pre-suspension evidence only. No model was loaded, unloaded, downloaded, removed or benchmarked.

The commission now transitions to priority workload rationalisation. Future work is limited to intelligence publication/assessment/investigation/reasoning, health intelligence, emergency alerts, essential controls and Chatterbox. Commander/conversational, XO/Telegram, engineering, mission, self-improvement/HQ evolution, infrastructure, capture, content, Human Systems, embeddings and legacy AI are not optimisation targets.

## 12. Captain/Principal decisions required

- Whether any external processing of internal, health, private, engineering or intelligence material is authorised.
- Whether hosted coding assistants may access this VM’s operational material.
- Provider account privacy/training settings, retention and deletion decisions.
- Whether to retain or destructively remove stale `.env` copies and old Vercel deployments.
- Which advanced reasoning routes merit continued external or isolated processing.
- Whether portal/XO/workbench capabilities are worth restoring after local-only verification.

## 13. Remaining gaps and confidence

Confidence is high for the confirmed cloud-tagged health route, containment actions, historical exposure categories, and existence of direct provider surfaces. Confidence is medium for route-level historical counts and low for current per-path delivery/effectiveness. Outstanding gaps are the 1,007-record classification ledger, 561/564 reconciliation, current deployed commit/configuration, exact provider spend, Vercel/old deployment inspection, hosted-assistant policy, provider retention settings, and clean 7/30/90-day counters.
