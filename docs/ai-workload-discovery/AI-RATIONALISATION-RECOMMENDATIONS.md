# Rationalisation recommendations

These are advisory only; no remediation was performed.

## Principal scope allocation

Invest future task-contract design, processing optimisation and model assessment only in intelligence publication/assessment/investigation/reasoning, health intelligence, emergency alerts, and essential controls. Suspend or materially scale back the remaining automated AI workloads; preserve their deterministic inputs, records, queues, delivery mechanisms and rollback paths.

## Priority order revised by operational evidence

1. Establish explicit data-class and execution-location gates. `localhost`, `ollama`, and a model name must never be accepted as proof of local processing.
2. Isolate provider credentials from manual wrappers, `.env` backups, hosted deployments, and unrelated services; fail closed when authority is absent.
3. Create a clean, immutable production ledger that marks test, production, refused, skipped, fallback, validation and delivery outcomes separately. Do not use the contaminated 1,007-record log as a clean denominator.
4. Keep health, private memory, portal, XO, engineering and intelligence routes local or explicitly suspended until their authority and actual egress are independently verified.

1. Consolidate narrative, brief, synthesis and judgement callers behind explicit route-level transaction IDs and one outcome ledger. Retain functional IDs AI-01…AI-36 as aliases, not duplicate requests.
2. Replace deterministic eligibility, thresholding, correlation, routing, persistence, delivery reconciliation, and keyword recall with no-model processing where output quality does not require language generation.
3. Optimise or replace local long-context calls before selecting a new model: bound context, pre-aggregate evidence, constrain output schemas, and separate load/prompt/generation budgets.
4. Use lightweight local inference for structured extraction, classification, short summarisation, fallback narratives and bounded chat; keep advanced inference conditional for demonstrated analytical reasoning only.
5. Treat embeddings as a distinct capability. Repair or formally retire the embedding route only after authority and authentication evidence is supplied; do not infer that a chat model replacement fixes retrieval.
6. Retire/suspend LCARS and workbench paths where the retirement register and absence of current consumer are confirmed. Preserve executable code only under explicit development/assurance status.
7. Keep Chatterbox in a specialist inference lane with separate capacity, privacy, and success metrics.
8. Benchmark five representative workloads later: short structured extraction; morning/evening narrative; long-context correlation; local-only judgement/abstention; and embedding recall. Use synthetic or authorised fixtures, never production prompts.

## Governance benefit versus resource benefit

Credential isolation, fail-closed classification, explicit route labels and immutable outcome telemetry primarily reduce governance risk. Context bounding, deterministic preprocessing, retry limits and route consolidation primarily reduce CPU, latency and external allowance. Retirement of dormant LCARS/workbench/REVS paths can deliver both, but only after consumer absence is confirmed.

## Concrete options and evidenced benefit

- Remove model calls from scoring, healthchecks, suppression audits, trend calculations, validation, persistence and delivery; benefit is direct inference avoidance, with no measured savings yet.
- Apply deterministic evidence extraction and correlation before AI; the retained 98.4% prompt-evaluation example indicates context reduction is the highest evidenced latency opportunity.
- Reuse ADR-024’s shared provider chain and ADR-033’s layered brief architecture; benefit is fewer duplicate calls and less double assembly, but caller-level counts are not available to quantify it.
- Cap retries and stop on validation/policy refusal; benefit is reduced failed work and external allowance, with exact cost unavailable.
- Keep Chatterbox as a specialist retained capability; do not replace it with general LLM infrastructure.

## Per-path disposition principle

The CSV records a provisional disposition. Where current consumer, deployment, or authority could not be proven, the disposition is `Further evidence required` rather than retirement. No recommendation broadens external processing authority.

