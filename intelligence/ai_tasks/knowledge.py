"""Supporting knowledge the tasks are given: standing requirements, domain context and known dependencies. Read-only config."""
from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@cache
def dependencies(path: str | None = None) -> tuple[dict, ...]:
    data = json.loads(Path(path or ROOT / "config" / "dependency_knowledge.json").read_text(encoding="utf-8"))
    return tuple(data.get("entries") or [])


@cache
def requirements(path: str | None = None) -> tuple[dict, ...]:
    data = json.loads(Path(path or ROOT / "config" / "intelligence_requirements.json").read_text(encoding="utf-8"))
    return tuple(data.get("pirs") or [])


@cache
def domains(path: str | None = None) -> dict:
    return json.loads(Path(path or ROOT / "config" / "edition_domains.json").read_text(encoding="utf-8")).get("domains") or {}


def _hits(terms, text: str) -> int:
    low = text.lower()
    return sum(1 for t in terms if re.search(rf"(?<![a-z0-9]){re.escape(t.lower())}(?![a-z0-9])", low))


def matching_dependencies(text: str, most: int = 3, entries=None) -> list[dict]:
    """Known dependencies whose terms the development's own wording uses (two or more terms, or one multi-word term)."""
    scored = []
    for e in entries if entries is not None else dependencies():
        n = _hits(e.get("terms") or [], text)
        multi = any(" " in t and _hits([t], text) for t in e.get("terms") or [])
        if n >= 2 or multi:
            scored.append((n, e))
    return [{k: e[k] for k in ("id", "dependency", "why_it_matters")} for _, e in sorted(scored, key=lambda x: -x[0])[:most]]


def matching_requirements(text: str, most: int = 2, pirs=None) -> list[dict]:
    """Standing requirements whose own terms the development uses: question and indicators only."""
    scored = [(_hits(p.get("terms") or [], text), p) for p in (pirs if pirs is not None else requirements())]
    return [{"id": p["id"], "question": p.get("question", ""), "indicators": list(p.get("indicators") or [])[:4]}
            for n, p in sorted(scored, key=lambda x: -x[0]) if n][:most]
