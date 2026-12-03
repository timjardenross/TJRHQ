#!/usr/bin/env python3
"""Path-aware staleness for auto-deploy.sh: which repo paths, when changed, require restarting a unit.

2026-12-03. auto-deploy.sh restarted every unit in auto-deploy-services.conf whenever ANYTHING in the repo
differed from that unit's last deployed commit (`git diff --quiet <base> HEAD -- .`). A docs-only or tests-only
merge therefore restarted ten daemons, killed in-flight work (a 3 Dec shadow cycle died with model-router) and
raised "Service Down ... deactivating" alerts.

This tool answers, for one unit, "did anything that unit actually runs change between <base> and HEAD?":

  service_paths.py changed <unit> <base-sha>   exit 0 = restart, exit 1 = no restart needed, prints the reason
  service_paths.py paths <unit>                prints the unit's trigger path set (for review/debugging)

Trigger set for a unit = its UNITS entry (entrypoints, launchers, requirements, extra paths) plus the static import
closure of its Python entrypoints (every `import`/`from` anywhere in a file, including lazy in-function imports, and
importlib.import_module("literal")), file by file, plus data files those modules name by literal and the data files
(json/yaml/txt/...) sitting beside them. A new dependency can only appear by editing a file that is already in the
closure, so the closure is recomputed from HEAD (cached per HEAD) rather than stored.

Conservative rules (fail toward restarting):
  * Unknown unit, any exception, missing base, git error -> restart (exit 0), i.e. the old whole-repo behaviour.
  * SHARED_CORE (launch wrappers, platform-runtime/requirements.txt, config/**) restarts every Python unit.
  * IGNORE (tests, conftest, lcars-portal/ - rebuilt on its own path -, runtime state files) never triggers.
  * NO_RESTART (docs, *.md, deploy/, tools/, scripts/, and code trees outside every closure) never triggers on its own.
  * Any other changed path ("unclassified": root files, a new top-level dir) restarts every unit.
Changes to the closure dirs of oneshot/timer jobs need no restart: they re-read from disk on every run.

Stdlib only; runs as the `deploy` user under /usr/bin/python3.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(os.environ.get("AUTO_DEPLOY_REPO_ROOT", Path(__file__).resolve().parent.parent))

# Shell launchers every infisical-wrapped unit runs through.
_LAUNCH = ["platform-runtime/run-with-infisical.sh", "platform-runtime/lib-infisical.sh"]
_LAUNCH_BOT = _LAUNCH + ["platform-runtime/run-with-infisical-bot.sh"]

# unit -> (python entrypoint files, extra sys.path roots to try first, extra trigger paths/globs)
# Entrypoints/roots verified against `systemctl show -p ExecStart -p WorkingDirectory` on the VM, 2026-12-03.
UNITS: dict[str, tuple[list[str], list[str], list[str]]] = {
    "context-service.service": (
        ["core/context-assembly/context_service.py"], ["core/context-assembly"],
        _LAUNCH + ["platform-runtime/requirements.txt"]),
    "intelligence-scheduler.service": (
        ["intelligence/scheduler.py"], [],
        _LAUNCH_BOT + ["platform-runtime/requirements.txt"]),
    "mint-server.service": (["tools/mint_server.py"], ["tools"], []),
    # ExecStart is /etc/tjrhq/containment/router_launcher.py (outside the repo), which exec-loads core/model-router/app.py.
    "model-router.service": (["core/model-router/app.py"], ["core/model-router"], _LAUNCH),
    "self-improvement-dashboard.service": (
        ["scripts/self_improvement/dashboard.py"], ["scripts/self_improvement"],
        _LAUNCH + ["scripts/self_improvement/requirements.txt"]),
    "tg-capacitybot.service": (
        ["telegram-bots/capacitybot/app.py"], ["telegram-bots/capacitybot"],
        _LAUNCH_BOT + ["telegram-bots/capacitybot/requirements*.txt"]),
    "tg-resiliencebot.service": (
        ["telegram-bots/resiliencebot/app.py"], ["telegram-bots/resiliencebot"],
        _LAUNCH_BOT + ["telegram-bots/resiliencebot/requirements*.txt"]),
    "tg-xo.service": (
        ["telegram-bots/xo/app.py"], ["telegram-bots/xo"],
        _LAUNCH_BOT + ["telegram-bots/xo/requirements*.txt"]),
    "human-systems-scheduler.service": (
        ["platform-runtime/human_systems_scheduler.py"], ["platform-runtime"],
        _LAUNCH_BOT + ["platform-runtime/requirements.txt"]),
    # Node: whole backend tree (require() graph not parsed). Outside it, it reads only core/security/personal_health_*.json
    # at load time and core/coordination/outputs/ (runtime data, read per request) - checked 2026-12-03.
    "command-centre.service": ([], [], ["core/command-centre/backend/**", "core/security/personal_health_*.json"]),
}

# Changes here restart every Python unit regardless of the closure: launch wrapper, shared venv pins, shared config.
SHARED_CORE = [
    "platform-runtime/run-with-infisical*.sh", "platform-runtime/lib-infisical.sh",
    "platform-runtime/requirements.txt", "config/**",
]

# Never trigger a restart, even inside a unit's closure dirs: tests, runtime state files rewritten by other jobs and read
# from disk per call, and lcars-portal/ (auto-deploy.sh rebuilds+restarts it on its own path).
IGNORE = [
    "tests/**", "**/tests/**", "**/test_*.py", "**/*_test.py", "**/conftest.py", "pytest.ini", "fixtures/**",
    "lcars-portal/**", "data/self-improvement/**", ".id-counters.json", "Missions/**",
]

# Do not restart anything on their own, but DO count when they fall inside a unit's trigger set (e.g. tools/mint_server.py
# or a prompt .md next to a module). Anything matching neither this, IGNORE nor any unit is "unclassified" -> restart all.
NO_RESTART = [
    "**/*.md", "docs/**", "knowledge/**", "governance/**", "USS-TJR-Control/**", "schemas/**",
    ".github/**", ".claude/**", "**/.gitignore", "*.json", "*.docx", "*.command", "package*.json",
    "deploy/**",            # unit files need a manual install; auto-deploy's own scripts take effect next cycle
    "tools/**", "scripts/**",   # oneshot/CLI jobs re-read from disk on each run
    "intelligence/**", "core/**", "platform-runtime/**", "telegram-bots/**", "specialists/**", "services/**",
    # ^ code trees: only the parts inside some unit's closure matter; the rest is run by oneshot timers/CLIs.
]

_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "tests"}


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True, text=True).stdout


_RX: dict[str, re.Pattern[str]] = {}


def _glob_rx(pat: str) -> re.Pattern[str]:
    """Git-style glob: `*` and `?` stay inside one path segment, `**/` = zero or more dirs, trailing `/**` = everything below."""
    if pat not in _RX:
        out, i = "", 0
        while i < len(pat):
            if pat.startswith("**/", i):
                out, i = out + "(?:.*/)?", i + 3
            elif pat.startswith("**", i):
                out, i = out + ".*", i + 2
            elif pat[i] == "*":
                out, i = out + "[^/]*", i + 1
            elif pat[i] == "?":
                out, i = out + "[^/]", i + 1
            else:
                out, i = out + re.escape(pat[i]), i + 1
        _RX[pat] = re.compile(out + r"\Z")
    return _RX[pat]


def _match(path: str, patterns: list[str]) -> bool:
    return any(_glob_rx(p).match(path) for p in patterns)


_INDEX: dict[str, list[Path]] | None = None


def _module_index() -> dict[str, list[Path]]:
    """Top-level module name -> every repo dir that could provide it (sys.path hacks are everywhere here)."""
    global _INDEX
    if _INDEX is None:
        idx: dict[str, list[Path]] = {}
        for root, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
            r = Path(root)
            for f in files:
                if f.endswith(".py"):
                    idx.setdefault(f[:-3], []).append(r)
            for d in dirs:
                if (r / d / "__init__.py").exists():
                    idx.setdefault(d, []).append(r)
        _INDEX = idx
    return _INDEX


def _resolve(dotted: str, roots: list[Path]) -> Path | None:
    """Most specific existing file for `a.b.c` under the first root that has `a`."""
    parts = dotted.split(".")
    for root in roots:
        base = root / parts[0]
        if not (base.with_suffix(".py").exists() or base.is_dir()):
            continue
        best = None
        cur = root
        for part in parts:
            cur = cur / part
            if cur.with_suffix(".py").exists():
                return cur.with_suffix(".py")
            if (cur / "__init__.py").exists():
                best = cur / "__init__.py"
            elif cur.is_dir():
                best = best or cur
            else:
                break
        return best
    return None


def _imports(path: Path) -> list[tuple[str, int]]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), str(path))
    except (SyntaxError, ValueError, OSError):
        return []
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(a.name, 0) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            out.append((mod, node.level))
            out += [(f"{mod}.{a.name}" if mod else a.name, node.level) for a in node.names]
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name in ("import_module", "__import__"):
                out.append((node.args[0].value, 0))
    return out


# Files that load another repo file by a computed path (importlib spec_from_file_location) somewhere other than their
# own directory. Any other file using spec_from_file_location pulls in all of its sibling .py files.
DYNAMIC_EDGES = {"platform-runtime/llm.py": ["core/llm/call_log.py"]}


def closure(entries: list[str], extra_roots: list[str]) -> set[Path]:
    stdlib = set(getattr(sys, "stdlib_module_names", ()))
    seen: set[Path] = set()
    todo = [REPO / e for e in entries if (REPO / e).exists()]
    base_roots = [REPO / r for r in extra_roots] + [REPO, REPO / "platform-runtime"]
    while todo:
        f = todo.pop()
        if f in seen or f.suffix != ".py":
            continue
        seen.add(f)
        rel = str(f.relative_to(REPO)) if REPO in f.parents else ""
        if rel in DYNAMIC_EDGES:
            todo += [REPO / t for t in DYNAMIC_EDGES[rel]]
        elif "spec_from_file_location" in f.read_text(encoding="utf-8", errors="replace"):
            todo += list(f.parent.glob("*.py"))   # loads siblings by computed name (_local_import_*.py helpers)
        for name, level in _imports(f):
            if not name and not level:
                continue
            if level:
                pkg = f.parent
                for _ in range(level - 1):
                    pkg = pkg.parent
                hit = _resolve(name, [pkg]) if name else (pkg / "__init__.py")
            else:
                top = name.split(".")[0]
                if top in stdlib:
                    continue
                hit = _resolve(name, [f.parent] + base_roots)
                if hit is None:   # conservative: any repo dir that provides this top-level name
                    for root in _module_index().get(top, []):
                        h = _resolve(name, [root])
                        if h is not None and h.is_dir():
                            todo += list(h.glob("*.py"))
                        elif h is not None:
                            todo.append(h)
                    continue
            if hit is not None and hit.exists():
                if hit.is_dir():
                    todo += [p for p in hit.glob("*.py")]
                else:
                    todo.append(hit)
        # Importing a.b.c also executes a/__init__.py and a/b/__init__.py.
        d = f.parent
        while d != REPO and REPO in d.parents:
            if (d / "__init__.py").exists():
                todo.append(d / "__init__.py")
            d = d.parent
    return seen


# Python files are tracked individually: a new dependency can only appear by editing a file already in the closure,
# and the closure is recomputed at HEAD, so file granularity loses nothing for imports. Data files are the gap: closure
# dirs also get their sibling data files (except in tools/ and scripts/, loose collections of unrelated CLIs).
FILE_LEVEL_TREES = {"tools", "scripts"}
_SIBLING_DATA = (".json", ".yaml", ".yml", ".toml", ".txt", ".csv", ".sql")
_DATA_SUFFIXES = (".json", ".yaml", ".yml", ".toml", ".txt", ".csv", ".sql", ".j2", ".jinja", ".prompt", ".md")


def _data_literals(path: Path) -> set[Path]:
    """Data files a module names by literal ("foo.json", "prompts/x.md") that exist beside it or at that repo path."""
    found: set[Path] = set()
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError, OSError):
        return found
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.endswith(_DATA_SUFFIXES) \
                and len(node.value) < 200 and "\n" not in node.value:
            for cand in (path.parent / node.value, REPO / node.value):
                try:
                    if cand.is_file():
                        found.add(cand)
                except OSError:
                    pass
    return found


def trigger_patterns(unit: str) -> list[str]:
    entries, roots, extra = UNITS[unit]
    pats = set(extra)
    real_repo = REPO.resolve()
    files = closure(entries, roots)
    for f in list(files):
        files |= _data_literals(f)
    for f in files:
        try:   # platform_runtime/ and telegram_bots/ are symlinks; git sees the target
            rel = f.resolve().relative_to(real_repo)
        except ValueError:   # absolute literal outside the repo (/var/lib/...): not deployed by git
            continue
        pats.add(str(rel))
        parent = str(rel.parent)
        if parent != "." and parent.split("/")[0] not in FILE_LEVEL_TREES:
            # Sibling data files a module may read by a computed name (not caught by _data_literals).
            pats.update(f"{parent}/*{ext}" for ext in _SIBLING_DATA)
    if entries:
        pats.update(SHARED_CORE)
    return sorted(pats)


def _all_patterns() -> dict[str, list[str]]:
    """All units' trigger sets, cached per HEAD commit in $SERVICE_PATHS_CACHE_DIR (one ~10 s AST walk per new HEAD)."""
    cache_dir = os.environ.get("SERVICE_PATHS_CACHE_DIR")
    cache = None
    if cache_dir:
        try:
            cache = Path(cache_dir) / f"service-paths-{_git('rev-parse', 'HEAD').strip()}.json"
            return json.loads(cache.read_text())
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
    pats = {u: trigger_patterns(u) for u in UNITS}
    if cache is not None:
        try:
            for old in cache.parent.glob("service-paths-*.json"):
                old.unlink()
            tmp = cache.with_suffix(".tmp")
            tmp.write_text(json.dumps(pats))
            tmp.replace(cache)
        except OSError:
            pass
    return pats


def decide(unit: str, changed: list[str], all_pats: dict[str, list[str]] | None = None) -> tuple[bool, str]:
    all_pats = all_pats or _all_patterns()
    if unit not in all_pats:
        return True, "unit has no path map - whole-repo rule"
    changed = [p for p in changed if not _match(p, IGNORE)]
    hits = [p for p in changed if _match(p, all_pats[unit])]
    if hits:
        return True, f"{len(hits)} relevant change(s), e.g. {hits[0]}"
    unclassified = [p for p in changed
                    if not _match(p, NO_RESTART) and not any(_match(p, v) for v in all_pats.values())]
    if unclassified:
        return True, f"unclassified change(s) restart everything, e.g. {unclassified[0]}"
    return False, f"{len(changed)} changed path(s), none relevant"


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "paths":
        print("\n".join(_all_patterns()[argv[1]]) if argv[1] in UNITS else ".")
        return 0
    if len(argv) != 3 or argv[0] != "changed":
        print(__doc__, file=sys.stderr)
        return 2
    unit, base = argv[1], argv[2]
    try:
        changed = [p for p in _git("diff", "--name-only", base, "HEAD").splitlines() if p]
        restart, why = decide(unit, changed)
    except Exception as exc:  # noqa: BLE001 - any failure means "restart", never "skip"
        print(f"path check failed ({exc.__class__.__name__}: {exc}) - whole-repo rule")
        return 0
    print(why)
    return 0 if restart else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
