#!/usr/bin/env python3
"""Derive the router's caller authentication map from Infisical-injected credentials. Run ONLY inside a wrapper child, e.g.:
    run-with-infisical-bot.sh xo -- python3 -I provision_caller_scopes.py
Raw credential values are read into memory, hashed, and discarded. Nothing secret is printed, logged or written. Output is
caller names, counts and a changed/unchanged flag. Fail closed: a caller whose variable is missing is omitted (its credential is
then refused), the map is still written, and the exit status is 1 so the failure alerts. A changed map restarts the router
(stateless). Usage: provision_caller_scopes.py [definition] [target] [router_unit]"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local_guard as g

DEFINITION = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "caller_scopes.definition.json"
TARGET = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/etc/tjrhq-local-rest/caller-scopes.json")
ROUTER_GROUP = os.environ.get("ROUTER_GROUP", "tjrhq-intel-rest")
ROUTER_UNIT = sys.argv[3] if len(sys.argv) > 3 else "tjrhq-local-router.service"
LOCAL = frozenset(Path(os.environ.get("ROUTER_TABLES", "/opt/tjrhq-local-rest/local_names.txt")).read_text().split())


def build(definition: dict):
    mapping, missing = {}, []
    for caller in definition["callers"]:
        value = os.environ.get(caller["env"], "")
        if not value:
            missing.append(caller["name"])
            continue
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        value = None  # drop the raw value as soon as it is hashed
        if digest in mapping:  # two names for one credential would be ambiguous: refuse both
            raise ValueError("two callers present the same credential")
        mapping[digest] = {"name": caller["name"], "role": caller["role"], "tables": sorted(caller["tables"])}
    return mapping, missing


def main() -> int:
    definition = json.loads(DEFINITION.read_text())
    try:
        mapping, missing = build(definition)
        text = json.dumps(mapping, indent=2, sort_keys=True) + "\n"
        g.load_caller_scopes(text, LOCAL)          # validate before anything is written
        status = 0 if not missing else 1
    except Exception as exc:  # noqa: BLE001 - fail closed on any error: an empty map refuses every credential caller
        print(f"provision: FAILED ({type(exc).__name__}); writing empty map", file=sys.stderr)
        text, missing, status = "{}\n", [], 1
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    old = TARGET.read_text() if TARGET.exists() else None
    tmp = TARGET.with_suffix(".tmp")
    tmp.write_text(text)
    os.chmod(tmp, 0o440)
    shutil.chown(tmp, group=ROUTER_GROUP)     # the router reads the map as its own service user, not root
    os.replace(tmp, TARGET)
    changed = old != text
    print(f"provision: callers={len(json.loads(text))} missing={len(missing)} changed={'yes' if changed else 'no'}")
    for name in missing:
        print(f"provision: omitted (variable absent): {name}")
    if changed:
        subprocess.run(["systemctl", "try-restart", ROUTER_UNIT], check=False)
    return status


if __name__ == "__main__":
    sys.exit(main())
