"""
Memory Graph — Graphiti Slice 1 (2026-08-22).

Fills the "no real long-term memory infrastructure" gap the platform audit
found: Unified Memory (core/platform/unified_memory.py) is a routing shim
over 9 flat Supabase tables, not a memory system — no cross-session
synthesis, no temporal fact tracking, no auto-built entity graph. This
module is the first real slice of that, per the integration research done
the same day (context7-grounded against Graphiti's actual current docs,
not assumptions):

- Graph store: FalkorDB Lite, embedded in-process via `redislite`'s
  AsyncFalkorDB — no new systemd unit, no Docker, no separate DB server to
  supervise. Matches this platform's actual deployment convention (every
  other capability here is a plain Python process, not a container).
- LLM/embedder: Gemini (GEMINI_API_KEY, already working — see today's
  provider_chain.py / model-router fixes), not Model Router — Model
  Router's REST shape isn't OpenAI-compatible and Graphiti has no native
  client for it; writing an adapter wasn't worth it when Gemini already
  works out of the box.
- Feed: add_fact(), called by unified_memory.py's remember() for
  RELATIONSHIPS. The original core_events backfill (backfill_from_core_events)
  was removed on 8 Dec 2026: it had no caller, and core_events moves to the
  local store with only its retained readers and writers (DB decision 3).

Every public function is async (Graphiti's own API is async throughout)
and constructs its own Graphiti/driver instance per call — this is a
low-frequency, backfill/query tool, not a long-lived service; there's no
warm-instance-reuse concern at this call volume.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DB_FILE = str(_REPO_ROOT / "data" / "memory_graph.db")

_GEMINI_LLM_MODEL = "gemini-flash-latest"
# Graphiti's own GeminiEmbedderConfig default ("text-embedding-001") 404s —
# doesn't exist under that name at all, confirmed live via ListModels.
# Same class of stale-model-name bug found and fixed elsewhere today
# (core/llm/provider_chain.py's thinkingConfig issue) — different cause,
# same lesson: verify against the real API, don't trust a library's
# built-in default without checking.
_GEMINI_EMBEDDING_MODEL = "gemini-embedding-001"


async def _build_graphiti():
    """Constructs one Graphiti instance backed by embedded FalkorDB Lite +
    Gemini. Raises RuntimeError with a clear message if GEMINI_API_KEY
    isn't set — never silently no-ops, unlike this platform's LLM fallback
    chains elsewhere, since there's no fallback provider wired for this
    yet and a silent no-op here would look identical to "nothing to add"."""
    from core.security import personal_data_policy

    # Everything written to or searched in the graph is private platform or Captain content, and
    # there is no local extraction/embedding backend: refuse before any client is built.
    personal_data_policy.assert_external_eligible(False, route="memory graph (Gemini extraction and embeddings)")

    from graphiti_core import Graphiti
    from graphiti_core.cross_encoder.gemini_reranker_client import GeminiRerankerClient
    from graphiti_core.driver.falkordb_driver import FalkorDriver
    from graphiti_core.embedder.gemini import GeminiEmbedder, GeminiEmbedderConfig
    from graphiti_core.llm_client.config import LLMConfig
    from graphiti_core.llm_client.gemini_client import GeminiClient
    from redislite.async_falkordb_client import AsyncFalkorDB

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set — required for Graphiti's extraction/embedding calls")

    _REPO_ROOT.joinpath("data").mkdir(parents=True, exist_ok=True)
    db = AsyncFalkorDB(_DB_FILE)
    driver = FalkorDriver(falkor_db=db)
    llm_config = LLMConfig(api_key=api_key, model=_GEMINI_LLM_MODEL)
    llm_client = GeminiClient(config=llm_config)
    embedder = GeminiEmbedder(config=GeminiEmbedderConfig(api_key=api_key, embedding_model=_GEMINI_EMBEDDING_MODEL))
    # Graphiti defaults cross_encoder to OpenAIRerankerClient() if not given
    # explicitly — needs OPENAI_API_KEY, which this platform doesn't set.
    # Reuse Gemini here too rather than add a provider this platform has no
    # other use for.
    cross_encoder = GeminiRerankerClient(config=llm_config)

    graphiti = Graphiti(
        graph_driver=driver, llm_client=llm_client, embedder=embedder, cross_encoder=cross_encoder
    )
    await graphiti.build_indices_and_constraints()
    return graphiti


async def add_fact(
    text: str,
    *,
    name: str | None = None,
    group_id: str = "general",
    workbench: str | None = None,
    reference_time: datetime | None = None,
) -> bool:
    """Write one arbitrary fact/episode into Graphiti — the generic write
    path.

    USS-TJR-MSN-0378 Stream 5 needed this: unified_memory.py's remember()
    had NO write path for MemoryType.RELATIONSHIPS at all before this
    function existed (checked live — remember() only ever wrote to mem0,
    for SEMANTIC/FACTUAL; every other type, RELATIONSHIPS included, was
    silently a no-op). This is what remember()'s RELATIONSHIPS branch
    calls into.

    Args:
        text: The fact/episode content, already-composed plain text.
        name: Episode name; auto-generated from a hash-free timestamp if
            omitted (Graphiti requires a name but doesn't need it unique
            across calls the way core_events' event_id-based names are).
        group_id: Which FalkorDB graph this lands in — same "multi-tenant
            by group_id" caveat as search().
        workbench: The workbench tag convention (USS-TJR-MSN-0378 Stream 4) —
            written into both episode_body and source_description so
            search()'s workbench resolution finds it.
        reference_time: When the fact was true; defaults to now().

    Returns:
        True on success, False on any failure (logged, never raised —
        matches this module's existing per-call error-isolation pattern).
    """
    from graphiti_core.nodes import EpisodeType

    if not text or not text.strip():
        log.warning("[memory-graph] add_fact called with empty text; skipping")
        return False

    ref_time = reference_time or datetime.now(timezone.utc)
    episode_name = name or f"fact:{ref_time.isoformat()}"
    body = f"workbench: {workbench}\n{text}" if workbench else text
    description = f"workbench={workbench}; " if workbench else ""
    description += "unified_memory.remember() write"

    try:
        graphiti = await _build_graphiti()
        await graphiti.add_episode(
            name=episode_name,
            episode_body=body,
            source_description=description,
            reference_time=ref_time,
            source=EpisodeType.text,
            group_id=group_id,
        )
        return True
    except Exception as exc:  # noqa: BLE001 - already logs the causing exception at this boundary; broad catch is deliberate so one failure mode can't silently escape
        log.warning("[memory-graph] add_fact failed (non-blocking): %s", exc)
        return False


def _parse_workbench_tag(source_description: str | None) -> str | None:
    """Pulls the `workbench=<value>` prefix written by add_fact (and formerly the core_events backfill)
    (USS-TJR-MSN-0378 Stream 4) back out of an edge's source_description.
    Returns None for edges written before this field existed, or by any
    other caller that doesn't tag its episodes."""
    if not source_description or not source_description.startswith("workbench="):
        return None
    return source_description.split(";", 1)[0].removeprefix("workbench=").strip() or None


async def search(
    query: str,
    num_results: int = 10,
    group_ids: list[str] | None = None,
    workbench: str | None = None,
) -> list[dict[str, Any]]:
    """Hybrid search over whatever's been backfilled so far. Returns plain
    dicts (fact text + temporal bounds), not Graphiti's internal
    EntityEdge objects — this is meant to be easy to print/inspect while
    evaluating whether Slice 1 is actually useful, not a stable API other
    modules should depend on yet.

    group_ids matters more here than it would on Neo4j: FalkorDB is
    multi-tenant by separate graph per group_id (confirmed live — episodes
    landed in graphs literally named after each event's domain, e.g.
    "health-intelligence", not one shared graph), so an unscoped search()
    call only ever sees whatever's in the default empty graph. Defaults to
    the domains the former core_events backfill populated — extend this list
    as other group_ids get written.

    workbench (USS-TJR-MSN-0378 Stream 4): optional client-side filter —
    Graphiti/FalkorDB has no server-side per-edge property filter exposed
    through this wrapper, so this filters the already-returned edges by
    their parsed workbench tag. None (default) returns everything,
    matching the pre-Stream-4 behaviour exactly."""
    from graphiti_core.nodes import EpisodicNode

    graphiti = await _build_graphiti()
    if group_ids is None:
        group_ids = ["health-intelligence", "operational-resilience-intelligence"]
    edges = await graphiti.search(query, num_results=num_results, group_ids=group_ids)

    # workbench lives on the episode (EpisodicNode.source_description), not
    # the edge itself — EntityEdge only carries `episodes` (a list of
    # originating episode uuids), so attributing/filtering by workbench
    # needs one batched lookup against those episode nodes.
    episode_workbench: dict[str, str | None] = {}
    episode_uuids = sorted({uuid for edge in edges for uuid in (edge.episodes or [])})
    if episode_uuids:
        episodes = await EpisodicNode.get_by_uuids(graphiti.driver, episode_uuids)
        episode_workbench = {
            ep.uuid: _parse_workbench_tag(ep.source_description) for ep in episodes
        }

    results = []
    for edge in edges:
        edge_workbench = None
        for episode_uuid in edge.episodes or []:
            edge_workbench = episode_workbench.get(episode_uuid)
            if edge_workbench is not None:
                break
        if workbench is not None and edge_workbench != workbench:
            continue
        results.append({
            "fact": edge.fact,
            "valid_at": str(edge.valid_at) if edge.valid_at else None,
            "invalid_at": str(edge.invalid_at) if edge.invalid_at else None,
            "workbench": edge_workbench,
        })
    return results
