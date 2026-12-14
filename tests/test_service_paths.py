"""deploy/service_paths.py: path-aware restart decisions fail toward restarting (2026-12-03)."""
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("service_paths", REPO / "deploy" / "service_paths.py")
sp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sp)

PATS = {"a.service": ["core/x/mod.py", "core/x/*.json", "config/**"], "b.service": ["svc_b/app.py"]}


@pytest.mark.parametrize("pat,path,hit", [
    ("tools/*", "tools/a.py", True), ("tools/*", "tools/x/a.py", False),
    ("**/tests/**", "core/x/tests/t.py", True), ("**/*.md", "README.md", True),
    ("config/**", "config/a/b.json", True), ("core/x/*.json", "core/x/sub/a.json", False),
])
def test_glob(pat, path, hit):
    assert sp._match(path, [pat]) is hit


@pytest.mark.parametrize("changed,a,b", [
    (["core/x/mod.py"], True, False),                 # in a's closure only
    (["docs/x.md", "tests/test_a.py"], False, False),  # docs/tests restart nothing
    (["core/x/tests/test_mod.py"], False, False),     # IGNORE beats the closure
    (["tools/ops/new_cli.py"], False, False),         # oneshot tools
    (["core/other/unused.py"], False, False),         # code outside every closure
    (["newtopdir/thing.py"], True, True),             # unclassified -> everything
    (["requirements-root.txt"], True, True),
])
def test_decide(changed, a, b):
    assert sp.decide("a.service", changed, PATS)[0] is a
    assert sp.decide("b.service", changed, PATS)[0] is b


def test_unknown_unit_restarts():
    assert sp.decide("nope.service", ["docs/x.md"], PATS)[0] is True


def test_bad_base_restarts(capsys):
    assert sp.main(["changed", "model-router.service", "0" * 40]) == 0


def test_every_entrypoint_exists():
    """Drift guard: a moved/renamed entrypoint would silently empty that unit's closure."""
    for unit, (entries, roots, _extra) in sp.UNITS.items():
        for e in entries + roots:
            assert (REPO / e).exists(), f"{unit}: {e} missing"


def test_units_match_restart_allowlist():
    conf = REPO / "deploy" / "auto-deploy-services.conf"
    listed = {ln.split("#")[0].strip() for ln in conf.read_text().splitlines()} - {""}
    assert listed == set(sp.UNITS), "every auto-deploy unit needs a path map (unmapped units fall back to whole-repo)"
