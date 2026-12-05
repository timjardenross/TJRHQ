#!/usr/bin/env python3
"""Decide which CI tiers a change needs. Used by .github/workflows/ci.yml.

    python3 tools/ci/scope.py --changed-files changed.txt   # one path per line
    python3 tools/ci/scope.py --all                         # schedule, manual run, or the diff could not be worked out

Writes `matrix`, `components`, `regression`, `database` and `full` to $GITHUB_OUTPUT (and prints them).

Rules, in order:
  1. A change to how CI itself runs (GLOBAL_PATHS), or no usable file list, selects everything.
  2. A component runs when a file under its own paths, or under a path it depends on, changed.
  3. The root tests/ suite runs for every change except documentation in the trees named in DOC_TREES, and only then when no
     test or gate script names the file.
  4. The database tier runs when SQL, migrations, the local store, backup scripts or the database credential boundary changed.

Anything this file cannot place is treated as code (rule 3), so an unknown path costs a full regression run, never a skipped one.
tests/test_ci_scope.py holds the rules to the repository: every test file must be run by some tier or be listed in NOT_RUN.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[2]

PLATFORM_REQ = "platform-runtime/requirements.txt"

# name -> paths (prefixes), exclude (prefixes), pytest (arguments), req (requirements file or ""), after (other components whose
# change also runs this one, because this one imports them).
COMPONENTS: dict[str, dict] = {
    "platform-runtime": {
        "paths": ["platform-runtime/"],
        "pytest": "platform-runtime",
        "req": PLATFORM_REQ,
        "after": ["core"],
    },
    "core": {
        "paths": ["core/", PLATFORM_REQ],
        "exclude": [
            "core/infrastructure/mac-collector/",
            "core/infrastructure/vm-processing/",
            "core/infrastructure/vm-transfer/",
        ],
        # The three infrastructure subsystems each ship a same-named config.py, so they never share a pytest process with core.
        "pytest": (
            "core --ignore=core/infrastructure/mac-collector --ignore=core/infrastructure/vm-processing "
            "--ignore=core/infrastructure/vm-transfer"
        ),
        "req": PLATFORM_REQ,
        "llmsec": True,
    },
    "core-infrastructure-mac-collector": {
        "paths": ["core/infrastructure/mac-collector/"],
        "pytest": "core/infrastructure/mac-collector",
        "req": "core/infrastructure/mac-collector/requirements.txt",
    },
    "core-infrastructure-vm-processing": {
        "paths": ["core/infrastructure/vm-processing/"],
        "pytest": "core/infrastructure/vm-processing",
        "req": "core/infrastructure/vm-processing/requirements.txt",
    },
    "core-infrastructure-vm-transfer": {
        "paths": ["core/infrastructure/vm-transfer/"],
        "pytest": "core/infrastructure/vm-transfer",
        "req": "core/infrastructure/vm-transfer/requirements.txt",
    },
    "telegram-bots-capacitybot": {
        "paths": ["telegram-bots/capacitybot/", "telegram-bots/llm.py", "telegram-bots/log_redaction.py"],
        "pytest": "telegram-bots/capacitybot",
        "req": "telegram-bots/capacitybot/requirements.txt",
        "after": ["core"],
    },
    "telegram-bots-resiliencebot": {
        "paths": [
            "telegram-bots/resiliencebot/",
            "telegram-bots/llm.py",
            "telegram-bots/log_redaction.py",
            "platform-runtime/lib/resilience/",
            "knowledge/regulatory-corpus/",
        ],
        "pytest": "telegram-bots/resiliencebot",
        "req": "telegram-bots/resiliencebot/requirements.txt",
    },
    "telegram-bots-xo": {
        # intelligence/ has no tests of its own (they are in tests/, the regression tier); the XO bot imports it.
        "paths": ["telegram-bots/xo/", "telegram-bots/llm.py", "telegram-bots/log_redaction.py", "intelligence/"],
        "pytest": "telegram-bots/xo",
        "req": "telegram-bots/xo/requirements.txt",
        "after": ["core"],
    },
    "services-revs-content-agents": {
        "paths": ["services/revs-content-agents/"],
        "pytest": "services/revs-content-agents/tests",
        "req": "services/revs-content-agents/requirements.txt",
        "apt": "pandoc ffmpeg",  # its tests shell out to both
    },
}

# A change here changes what every tier does, so every tier runs.
GLOBAL_PATHS = [".github/workflows/", ".github/actions/", "tools/ci/", "pytest.ini", "conftest.py"]

# Documentation trees. A file here with a DOC_SUFFIXES suffix does not run the root suite unless a test names it.
# Markdown elsewhere (prompts, knowledge packs, the regulatory corpus) is read by code and counts as code.
DOC_TREES = ["docs/", "Missions/", "knowledge/missions/", "USS-TJR-Control/"]
DOC_SUFFIXES = {".md", ".docx", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".svg"}
# Inside DOC_TREES but read by tests or deploys, so never treated as documentation.
DOC_TREE_CODE = ["docs/migration-drafts/"]

# Tests that need a real PostgreSQL. They skip in the regression tier (no database there) and run in the database tier.
DATABASE_TESTS = [
    "tests/test_supabase_ro_access.py",
    "tests/test_fixdb_migrations_db.py",
    "tests/test_product_history_db.py",
    "tests/test_wp11_cutover_db.py",
    "core/health/test_recovery_score_migration_0234.py",
    # synthetic brief-transfer tests (no database): listed here so the scope rule accepts them
    "deploy/intel-storage/operational/brief_interface_sync_test.py",
    "deploy/intel-storage/operational/brief_transfer_test.py",
    "deploy/intel-storage/operational/test_local_guard.py",
    "deploy/intel-storage/operational/test_caller_scopes.py",
    "deploy/intel-storage/operational/test_provision_caller_scopes.py",
    "deploy/intel-storage/operational/monitor_test.py",
]
DATABASE_PATHS = [
    "core/infrastructure/supabase/",
    "docs/migration-drafts/",
    "deploy/intel-storage/",
    "deploy/starship-backup",
    "intelligence/persistence/",
    "intelligence/product_history.py",
    "intelligence/intel_products_job.py",
    "intelligence/brief_products_block.py",
    "tools/intelligence/ro_scope",
    "tools/supabase/",
    ".claude/hooks/supabase_",
    ".claude/mcp/",
    ".claude/settings.json",
    "tests/wp11_harness.py",
    *DATABASE_TESTS,
]

# Test files no tier runs, each with the reason. tests/test_ci_scope.py fails when a test file is in neither a tier nor this list.
NOT_RUN = {
    "tests/test_quiet_controlled_run.py": (
        "operator-run controlled execution against the local store (needs QUIET_CONTROLLED_RUN=1 and the local REST front). "
        "It skips in CI by design, so it is not registered in a tier; see evidence 6dec-quiet-controlled-run.md."
    ),
    "tools/": (
        "never run in CI. On 2026-12-05, 4 of the 20 files failed to collect and the rest stopped at the first failure "
        "(tools/supabase/test_msn_0013bcd.py); several call live services. Needs triage before it can gate anything."
    ),
}


def _under(path: str, prefixes: list[str]) -> bool:
    return any(path == p or path.startswith(p) for p in prefixes)


def _component_hit(spec: dict, path: str) -> bool:
    return _under(path, spec["paths"]) and not _under(path, spec.get("exclude", []))


def _test_sources_text() -> str:
    """Text of everything that could read a repository file by name: the root tests and the gate scripts."""
    chunks = []
    for pattern in ("tests/**/*.py", "tools/check_*.py"):
        for p in sorted(REPO_ROOT.glob(pattern)):
            try:
                chunks.append(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    return "\n".join(chunks)


def is_documentation(path: str, test_text: str) -> bool:
    p = PurePosixPath(path)
    if p.suffix.lower() not in DOC_SUFFIXES:
        return False
    top_level = "/" not in path
    if not (top_level or _under(path, DOC_TREES)) or _under(path, DOC_TREE_CODE):
        return False
    return p.name not in test_text


def decide(changed: list[str] | None, test_text: str | None = None) -> dict:
    """changed=None means "everything" (schedule, manual run, or an unusable diff)."""
    full = changed is None
    reasons: list[str] = []
    if full:
        reasons.append("full run requested or the changed-file list was unavailable")
    else:
        changed = [c.strip() for c in changed if c.strip()]
        hit = sorted({c for c in changed if _under(c, GLOBAL_PATHS)})
        if hit:
            full = True
            reasons.append(f"CI definition changed ({', '.join(hit[:3])})")

    if full:
        names = list(COMPONENTS)
        regression = database = True
    else:
        if test_text is None:
            test_text = _test_sources_text()
        direct = {n for n, spec in COMPONENTS.items() if any(_component_hit(spec, c) for c in changed)}
        names = [n for n, spec in COMPONENTS.items() if n in direct or direct.intersection(spec.get("after", []))]
        code = [c for c in changed if not is_documentation(c, test_text)]
        regression = bool(code)
        database = any(_under(c, DATABASE_PATHS) or c.endswith(".sql") for c in changed)
        if not changed:
            # An empty diff is not evidence that nothing changed.
            regression = True
            reasons.append("empty changed-file list; running the root suite")
        reasons.append(f"{len(changed)} file(s) changed, {len(code)} treated as code")

    include = [
        {
            "name": n,
            "pytest": COMPONENTS[n]["pytest"],
            "req": COMPONENTS[n]["req"],
            "apt": COMPONENTS[n].get("apt", ""),
            "llmsec": bool(COMPONENTS[n].get("llmsec")),
        }
        for n in names
    ]
    return {
        "matrix": {"include": include},
        "components": bool(include),
        "regression": regression,
        "database": database,
        "full": full,
        "reasons": reasons,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--changed-files", help="file holding one changed path per line")
    g.add_argument("--all", action="store_true", help="select every tier")
    g.add_argument("--database-tests", action="store_true", help="print the database tier's test files and exit")
    args = ap.parse_args(argv)

    if args.database_tests:
        print(" ".join(DATABASE_TESTS))
        return 0

    changed = None
    if not args.all:
        try:
            changed = Path(args.changed_files).read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            print(f"cannot read {args.changed_files} ({exc}); selecting everything", file=sys.stderr)

    result = decide(changed)
    lines = {
        "matrix": json.dumps(result["matrix"], separators=(",", ":")),
        "components": str(result["components"]).lower(),
        "regression": str(result["regression"]).lower(),
        "database": str(result["database"]).lower(),
        "full": str(result["full"]).lower(),
    }
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.writelines(f"{k}={v}\n" for k, v in lines.items())
    print("; ".join(result["reasons"]))
    print("components:", ", ".join(e["name"] for e in result["matrix"]["include"]) or "none")
    for k in ("regression", "database", "full"):
        print(f"{k}: {lines[k]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
