"""Unit tests for the workbench-tag helpers in core/platform/memory_graph.py
(USS-TJR-MSN-0378 Stream 4).

Only the pure, synchronous helper is covered here — _parse_workbench_tag
needs no live FalkorDB/Gemini connection. The async add_fact/search
functions that actually write/read episodes require a live Graphiti
instance and are exercised manually against the real graph, not
unit-tested offline. (_episode_body went with the unused core_events
backfill, 8 Dec 2026.)
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from core.platform.memory_graph import _parse_workbench_tag


class TestParseWorkbenchTag:
    def test_parses_tag_from_prefixed_description(self):
        assert _parse_workbench_tag("workbench=xo; core_events row, source=telegram") == "xo"

    def test_returns_none_for_untagged_description(self):
        assert _parse_workbench_tag("core_events row, source=telegram") is None

    def test_returns_none_for_none_input(self):
        assert _parse_workbench_tag(None) is None

    def test_returns_none_for_empty_tag_value(self):
        assert _parse_workbench_tag("workbench=; core_events row") is None

    def test_handles_tag_with_no_trailing_semicolon(self):
        assert _parse_workbench_tag("workbench=captains-chair") == "captains-chair"
