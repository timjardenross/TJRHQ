#!/usr/bin/env python3
"""Derive each service group's credential digests for the local router, inside a run-with-infisical wrapper child.
    run-with-infisical-bot.sh xo -- python3 -I /opt/tjrhq-local-rest/provision_identities.py
Reads identities.template.json (non-secret: ports, roles, tables). For each group it hashes the group's credential variable
(credential_env, default SUPABASE_SERVICE_ROLE_KEY) with SHA-256 and drops the raw value. Writes identities.json with digests only.
Fail closed: a group whose variable is missing gets no digest (its requests are refused, 401); any error writes nothing new and
leaves the previous file in place, except that a template error refuses to write. Exit 1 on any omission so the run alerts.
A group whose digests changed has its router listener restarted (stateless). Output: group names, counts, changed flags only."""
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

TEMPLATE = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "identities.template.json"
TARGET = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/etc/tjrhq-local-rest/identities.json")
GROUP_OWNER = os.environ.get("ROUTER_GROUP", "tjrhq-intel-rest")
LOCAL = frozenset(Path(os.environ.get("ROUTER_TABLES", "/opt/tjrhq-local-rest/local_names.txt")).read_text().split())


def digests_for(template: dict):
    out, omitted = {}, []
    for group, entry in template.items():
        var = entry.get("credential_env", "SUPABASE_SERVICE_ROLE_KEY")
        value = os.environ.get(var, "")
        if not value:
            omitted.append(group)
            digests = []
        else:
            digests = [hashlib.sha256(value.encode("utf-8")).hexdigest()]
            value = None  # the raw value is dropped as soon as it is hashed
        out[group] = {k: v for k, v in entry.items() if k != "credential_env"}
        out[group]["credential_digests"] = digests
    return out, omitted


def main() -> int:
    template = json.loads(TEMPLATE.read_text())
    try:
        identities, omitted = digests_for(template)
        text = json.dumps(identities, indent=2, sort_keys=True) + "\n"
        g.load_identities(text, LOCAL)                  # validate before anything is written
    except Exception as exc:  # noqa: BLE001 - template or validation error: write nothing, alert
        print(f"provision: FAILED ({type(exc).__name__}); identities file unchanged", file=sys.stderr)
        return 1
    old = json.loads(TARGET.read_text()) if TARGET.exists() else {}
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    tmp = TARGET.with_suffix(".tmp")
    tmp.write_text(text)
    os.chmod(tmp, 0o440)
    shutil.chown(tmp, group=GROUP_OWNER)
    os.replace(tmp, TARGET)
    changed = []
    for group, entry in identities.items():
        if old.get(group, {}).get("credential_digests") != entry["credential_digests"] or group not in old:
            changed.append(group)
            subprocess.run(["systemctl", "try-restart", f"tjrhq-local-router@{group}.service"], check=False)
    print(f"provision: groups={len(identities)} omitted={len(omitted)} changed={len(changed)}")
    for group in omitted:
        print(f"provision: no credential for group {group}: its requests will be refused")
    return 0 if not omitted else 1


if __name__ == "__main__":
    sys.exit(main())
