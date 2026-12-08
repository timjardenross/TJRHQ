# AI Workload Discovery — initial consolidated baseline

Assessment date: 2026-12-08 (Australia/Melbourne). Classification: read-only discovery. Evidence reviewed is metadata-only and contains no prompts, credentials, personal data, or protected source content.

Principal scope direction: future investment and model assessment are limited to intelligence publication/assessment/investigation/reasoning, health intelligence, emergency alerts, and essential supporting controls. Commander/conversational, XO/Telegram, engineering review, mission generation, self-improvement/HQ evolution, infrastructure narrative, capture enrichment, content AI, Human Systems AI, embeddings/semantic memory, and legacy/workbench AI are suspended or materially scaled back. Chatterbox remains retained as a specialist audio service.

## Executive assessment

The 36 nominated pathways are not 36 independent model transactions. The code and retained runtime evidence show a larger set of callers sharing a smaller set of execution surfaces: the Model Router, the shared provider chain, direct Ollama HTTP, direct Mistral SDK/HTTP, Gemini routing, embeddings, and Chatterbox TTS. At least 36 traceable functional records are retained in the register, plus explicit additional surfaces where they do not map cleanly to the hypotheses.

The strongest current conclusion is architectural, not a model recommendation: deterministic ingestion, thresholding, correlation, persistence, validation and delivery should not be counted as AI workloads. Several named capabilities are wrappers over the same brief, judgement, XO, or health-signal route. Conversely, embedding recall and direct enrichment bypass or partially bypass the central router and must be governed separately.

The retained evidence is incomplete for the requested current windows. The principal operational evidence pack runs through 2026-11-27; therefore 7-day activity as at 2026-12-08, current installed models, and post-27-November failures are unknown. The historical router log covers 2026-07-30 through 2026-11-27. No inference was invoked during this assessment.

The Prod Ops incident evidence revises the earlier privacy conclusion materially. The health-curation implementation described as local delegated to a cloud-tagged Ollama model: 561 successful `direct-ollama-generate` records for `gpt-oss:20b-cloud` and a reported 564 health-signal calls. This is confirmed cloud execution, not a local inference failure. The same evidence confirms direct-provider and fallback exposure classes across embeddings, memory, portal/workbench, engineering, self-improvement, HQ evolution and intelligence routes. Host-local blocking and containment were applied by Prod Ops; this assessment does not treat containment as proof that historical exposure did not occur.

The production call log contains 1,007 test-generated records as reported by Prod Ops. The preserved file is not rewritten. Metrics that cannot be deterministically separated from those records are marked contaminated or unknown; the earlier aggregate counts must not be used as clean production rates.

## Answers to the executive questions

1. 36 traceable functional records are registered from the commission, with additional cross-cutting execution surfaces documented; this is not a verified count of distinct production callers.
2. Deployment/enabled/invoked status is differentiated in the CSV. The evidence supports deployed services for router, scheduler, bots, capture, health, self-improvement, HQ evolution and TTS; containment later suspended or disabled several of them. A complete current enabled count remains unavailable.
3. 7-day activity is unassessable; 30/90-day counts are partial because retained evidence ends 27-Nov. The router log has activity in its 30/90-day portion, but caller-level reconciliation is incomplete.
4. Morning/evening narrative and weekly intelligence paths are not recently proven effective in the retained evidence. Local Ollama paths show slow 27–42 second cold-load reports and a 72.6-second prompt-evaluation example.
5. Repeated failures are evidenced for Qwen3:8B/local Ollama and embedding requests; the retained router log also contains failed intelligence-brief, direct-Ollama, HQ-fit and held judgement entries. Health curation also had successful cloud calls, so it must not be classified solely as local failure.
6. Local inference and retries can consume CPU without producing accepted output; embedding failures fall back to keyword recall. Exact waste by transaction is unavailable.
7. The heaviest evidenced local work is long-context Ollama chat/completions, especially scheduled narrative/brief-style calls; host-wide CPU attribution is unavailable.
8. Gemini, Mistral and Ollama Cloud routes consumed external allowance historically. Confirmed categories include 96 rejected-but-sent Mistral brief-agent requests, 28 Mistral risk-state queries, 561 preserved successful cloud-tagged health calls, and Gemini route activity. Exact spend is unavailable; the log contains tokens but not spend.
9. Narrative, synthesis, judgement, XO, and health functions overlap through shared routes. LCARS is separately recorded as retirement/legacy evidence.
10. Thresholding, correlation, eligibility, routing guards, persistence, delivery, fallback selection, and keyword recall can be deterministic.
11. Local-only requirements are governance-dependent, not technically established for every pathway. Restricted publisher/private/engineering/intelligence material must remain local unless explicit authority exists.
12. The minimum viable general capability is mostly structured extraction, classification, bounded summarisation and constrained narrative generation. Advanced reasoning remains evidenced for judgements, research delegation, and some synthesis, but is not demonstrated as a requirement for every caller.
13. Removing Qwen3:8B would affect direct local generation and any defaulted outage/blast-radius or fallback paths that select `OLLAMA_MODEL`/`OLLAMA_OUTAGE_MODEL`; it would not remove Gemini, Mistral, router logic, deterministic processing, or specialist TTS.
14. A later benchmark should use representative structured extraction, short narrative, long-context synthesis, local-only judgement/abstention, and embedding recall—using retained fixtures only and no production prompts.
15. Material weaknesses: incomplete transaction-level telemetry; 1,007 test records contaminating the production call log; caller/router/provider double-count risk; localhost/provider-name ambiguity; direct provider bypasses; stale runtime evidence; unclear current deployment truth across worktrees/releases; embedding authentication failure; dormant executable surfaces; manual credential paths; and incomplete Vercel/hosted-assistant assurance.

## Status and confidence

The register uses `unknown` rather than zero where evidence is absent. `active but degraded` is used only where retained evidence shows execution with material failure/latency; `unassessable` is used where current state cannot be established. Historical success of a service or scheduler is not treated as model success.

## Minimum viable allocation

A single lightweight local language model could cover bounded classification, extraction, short summaries, fallback narratives and private conversational responses if prompts are shortened, outputs are schema-constrained, and deterministic preprocessing removes unnecessary context. It cannot be assumed sufficient for every advanced judgement/research workload without a controlled benchmark. Existing authorised advanced inference can remain conditional for the small set that demonstrably needs it, and only after explicit data-class approval. Embeddings are a separate specialist capability and cannot be inferred from language-model quality.

## Revised assurance conclusion

The principal rationalisation priority is governance and route correctness, before model replacement: make execution location explicit, fail closed for non-authorised data, isolate credentials, and record caller/provider/request identity. The health-curation incident demonstrates that a nominal local route can be an external processing route. Qwen3:8B replacement remains deferred.

## Immediate evidence requests (narrow scope)

Request from Prod Ops only: (a) metadata-only 2026-11-28 through 2026-12-08 router/provider counters by request ID and task type; (b) current `systemctl cat/list-timers`, Ollama `/api/tags` metadata, and resource-limit metadata; (c) spend/quota counters without keys or prompts; and (d) deployment commit/version identifiers for each enabled AI service. These are needed to close the current-window questions without invoking inference or changing state.

