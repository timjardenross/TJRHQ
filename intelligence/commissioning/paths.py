"""Metered paths a mandate does NOT govern. The router gate covers the ``pdb-agent`` research stages (and refuses its replay) only.
These stay on their own controls (named), are kept off where not routine, and are checked by reconciling provider balances.

"closed by flag": refused where PDB_P3_CLOSE_BYPASSES is set IN THE CALLING PROCESS (PDB_P3_PAID_AUTHORITY_REQUIRED or
PDB_P3_SPEND_CAPS close the same model paths except grounded search, replay, Ollama Cloud approvals, the router's and
platform-runtime's own cloud Ollama checks and the self-improvement search).
"floor by flag": still outside any mandate, but held to the account's reading, reserve floor and per-call limit with PDB_P3_FETCH_FLOORS.
"NOT closed": nothing in this repository refuses it."""

UNGOVERNED = (
    ("core/model-router/app.py", "every other Gemini task type and the judgement and digest routes: closed by flag unless an operator allowance"),
    ("core/model-router/app.py", "search/grounding asked for on a generic or agent route, and agent replay: closed by flag"),
    ("core/model-router/app.py", "Ollama Cloud models (escalate, fallback-complex, engineering-review): closed by flag (served locally)"),
    ("core/llm/provider_chain.py", "direct Gemini, Mistral and cloud Ollama calls and all their callers (brief, health, XO debrief): closed by flag"),
    ("intelligence/brief/llm_provider.py", "direct Mistral agents, screened through provider_chain: closed by flag"),
    ("platform-runtime/llm.py", "direct Gemini and cloud Ollama: closed by flag"),
    ("platform-runtime/lib/research_delegator.py", "direct Gemini SDK research, screened through provider_chain: closed by flag"),
    ("platform-runtime/lib/mistral_agent_client.py", "Mistral agents, screened through provider_chain: closed by flag"),
    ("core/engineering/providers/gemini.py", "engineering providers screened through provider_chain (also glm, kimi, qwen): closed by flag"),
    ("tools/supabase/embedding_client.py", "Mistral embeddings: closed by flag"),
    ("scripts/self_improvement/sources/firecrawl_search.py", "Firecrawl search: closed by flag; floor by flag"),
    ("intelligence/ingestion/firecrawl_client.py", "collection and publisher checks: fetch budget; floor by flag"),
    ("intelligence/ingestion/brightdata_fetch.py", "collection: fetch budget; floor by flag; a payment refusal there stops no account"),
    ("platform-runtime/commands/mission_brief.py", "direct Mistral agent SDK: NOT closed"),
    ("telegram-bots/llm.py", "Ollama Cloud tier: NOT closed (its own OLLAMA_CLOUD_DISABLED switches it off)"),
    ("lcars-portal/src/app/api/ai/chat/route.ts", "Ollama Cloud from the portal (also api/xo and content-workbench routes): NOT closed"),
    ("lcars-portal/src/app/api/human-systems/report/route.ts", "direct Gemini and Mistral: NOT closed"),
    ("lcars-portal/src/app/api/human-systems/trends/route.ts", "direct Gemini and Mistral: NOT closed"),
    ("services/revs-content-agents/src/integrations/gemini_client.py", "direct Gemini SDK: NOT closed"),
    ("core/platform/memory_graph.py", "Graphiti on Gemini (also mem0 in unified_memory.py): NOT closed"),
    ("core/engineering/providers/mistral_batch.py", "engineering Mistral SDK, own screening (also mistral_batch_api.py jobs): NOT closed"),
    ("tools/a5_catalogue/gemini_content_pass.py", "direct Gemini: NOT closed"),
    ("tools/hierarchy/classify_missions.py", "direct Gemini SDK: NOT closed"),
)
# outside the repository, seen only by reconciliation: interactive CLI and MCP tools using the same provider accounts
