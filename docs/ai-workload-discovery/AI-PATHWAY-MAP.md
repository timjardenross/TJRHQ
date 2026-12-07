# AI pathway map

## Common execution surfaces

`scheduled/event/manual trigger → caller eligibility/authority → prompt or structured payload → Model Router or direct provider → output schema/claim/guardrail validation → persistence/delivery → consumer → deterministic fallback/abstention`

### Central router

The inspected router defines routes including intelligence brief, intelligence judgement, XO response, captain insight/reasoning synthesis, billing report, self-improvement analyse/critique/mission, HQ evolution investigate/evaluate/external-fit, and health-signal curation. Route metadata names Gemini for several cloud routes and local Ollama models for local routes. Router logs include task type, model, duration, token metadata and success, but do not consistently identify the originating functional caller.

### Shared provider chain

The brief provider chains model-router, a multi-stage Mistral pipeline, Gemini, Mistral direct, and Ollama. Downdetector and blast-radius code also contains a Gemini → Mistral → Ollama fallback chain. These shared chains mean multiple functional records may be one inference attempt.

### Direct/bypass surfaces

- `core/capture/enrichment_worker.py` calls Ollama `/api/chat` directly.
- `core/engineering/providers/vm_ollama.py` calls local Ollama directly; engineering also has direct Mistral and Gemini providers.
- `core/engineering/providers/qwen.py` targets Ollama Cloud-compatible HTTP.
- episodic memory embedding generation calls an embedding endpoint and falls back to keyword recall; this is not language generation.
- Chatterbox TTS is a specialist audio path, separate from general-purpose LLM inference.

## Confirmed execution-location finding

The Prod Ops incident evidence shows health curation called `gpt-oss:20b-cloud` through the Ollama interface. The preserved log contains 561 successful direct calls from `health_signal_curation.py`; the incident register reports 564 health-signal calls for 1–21 November. This is a confirmed external execution route despite the nominal Ollama/local pathway. The difference between 561 and 564 is an evidence-reconciliation gap, not permission to treat the count as exact.

Equivalent risk classes are documented for Mistral embeddings, memory graph/mem0 Gemini paths, portal/workbench Ollama Cloud, engineering providers, self-improvement, HQ evolution, intelligence brief agents, and manual provider-key execution. Containment reports that host-level controls were applied, but Vercel, hosted coding assistants, manual runs, old deployments, and provider-side retention remain outside complete assurance.

## Established duplication decisions

ADR-033 intentionally retains three layered brief systems: canonical deterministic assembly, optional advanced reasoning, and narrative production. The rationalisation target is shared inputs and explicit transaction identity, not an unapproved merge. ADR-024 already establishes one shared provider-chain mechanic for resilience domains. Self-improvement and HQ evolution overlap with Commander synthesis and mission generation at the context/synthesis layer; they should reuse established assembly and authority controls, not create another inference pipeline. ADR-034 places engineering handoffs in a distinct agent-loop capability.

### Consumers

Observed consumer classes are PDB/narrative publication, intelligence/judgement registers, Telegram XO/ResilienceBot, health/engineering records, enrichment/capture records, self-improvement/HQ-evolution reports, and LCARS/workbench interfaces. Some services log successful scheduled completion without proving an accepted model output.

