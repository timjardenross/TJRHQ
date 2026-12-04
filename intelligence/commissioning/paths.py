"""Metered paths a mandate does NOT govern. The router gate covers the ``pdb-agent`` research stages (and refuses its replay) only.
These stay on their own controls (named), are kept off where not routine, and are checked by reconciling provider balances."""

UNGOVERNED = (
    ("core/model-router/app.py", "every other Gemini task type and the judgement and digest routes: Gemini ceiling only"),
    ("core/model-router/app.py", "Ollama Cloud models (escalate, fallback-complex, engineering-review): no spend control"),
    ("core/llm/provider_chain.py", "direct Gemini and Mistral calls (call_gemini, call_mistral) and all their callers: none"),
    ("intelligence/brief/llm_provider.py", "direct Mistral: none"),
    ("platform-runtime/llm.py", "direct Gemini: none"),
    ("platform-runtime/lib/research_delegator.py", "direct Gemini SDK research: none"),
    ("platform-runtime/lib/mistral_agent_client.py", "Mistral agents: none"),
    ("lcars-portal/src/app/api/human-systems/report/route.ts", "direct Gemini and Mistral: none"),
    ("lcars-portal/src/app/api/human-systems/trends/route.ts", "direct Gemini and Mistral: none"),
    ("services/revs-content-agents/src/integrations/gemini_client.py", "direct Gemini SDK: none"),
    ("core/engineering/providers/gemini.py", "engineering model providers (also glm, kimi, qwen, mistral_batch beside it): none"),
    ("tools/supabase/embedding_client.py", "Mistral embeddings: none"),
    ("tools/a5_catalogue/gemini_content_pass.py", "direct Gemini: none"),
    ("tools/hierarchy/classify_missions.py", "direct Gemini SDK: none"),
    ("scripts/self_improvement/sources/firecrawl_search.py", "Firecrawl search: fetch budget only (timers disabled)"),
    ("intelligence/ingestion/firecrawl_client.py", "collection and publisher checks: fetch budget only"),
    ("intelligence/ingestion/brightdata_fetch.py", "collection: fetch budget only"),
)
# outside the repository, seen only by reconciliation: interactive CLI and MCP tools using the same provider accounts
