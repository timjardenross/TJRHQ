"""Metered paths a mandate does NOT govern. The router gate covers the ``pdb-agent`` research stages (and refuses its replay) only.
These stay on their own controls (named), are kept off where not routine, and are checked by reconciling provider balances.
PDB_P3_PAID_AUTHORITY_REQUIRED (core/llm/paid_policy.py), where set in the calling process, closes the entries marked "closed by flag"."""

UNGOVERNED = (
    ("core/model-router/app.py", "every other Gemini task type and the judgement and digest routes: Gemini ceiling only; closed by flag unless allowance"),
    ("core/model-router/app.py", "Ollama Cloud models (escalate, fallback-complex, engineering-review): no spend control; closed by flag"),
    ("core/llm/provider_chain.py", "direct Gemini and Mistral calls (call_gemini, call_mistral) and all their callers: none; closed by flag"),
    ("intelligence/brief/llm_provider.py", "direct Mistral agents, screened through provider_chain: none; closed by flag"),
    ("platform-runtime/llm.py", "direct Gemini: none; closed by flag"),
    ("platform-runtime/lib/research_delegator.py", "direct Gemini SDK research, screened through provider_chain: none; closed by flag"),
    ("platform-runtime/lib/mistral_agent_client.py", "Mistral agents, screened through provider_chain: none; closed by flag"),
    ("lcars-portal/src/app/api/human-systems/report/route.ts", "direct Gemini and Mistral: none"),
    ("lcars-portal/src/app/api/human-systems/trends/route.ts", "direct Gemini and Mistral: none"),
    ("services/revs-content-agents/src/integrations/gemini_client.py", "direct Gemini SDK: none"),
    ("core/engineering/providers/gemini.py", "engineering model providers (also glm, kimi, qwen, mistral_batch beside it): none; screened ones closed by flag"),
    ("tools/supabase/embedding_client.py", "Mistral embeddings: none; closed by flag"),
    ("core/platform/memory_graph.py", "Graphiti on Gemini (also mem0 in unified_memory.py): none, not closed by flag"),
    ("core/engineering/providers/mistral_batch_api.py", "Mistral batch jobs: none, not closed by flag"),
    ("tools/a5_catalogue/gemini_content_pass.py", "direct Gemini: none"),
    ("tools/hierarchy/classify_missions.py", "direct Gemini SDK: none"),
    ("scripts/self_improvement/sources/firecrawl_search.py", "Firecrawl search: fetch budget only (timers disabled)"),
    ("intelligence/ingestion/firecrawl_client.py", "collection and publisher checks: fetch budget only"),
    ("intelligence/ingestion/brightdata_fetch.py", "collection: fetch budget only"),
)
# outside the repository, seen only by reconciliation: interactive CLI and MCP tools using the same provider accounts
