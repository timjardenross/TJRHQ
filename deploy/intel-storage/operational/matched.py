#!/usr/bin/env python3
"""A matched backup set of the local intelligence store and the file registers that stay authoritative, and its check after restore.

    matched.py make <out dir> <file or directory> ...    one database snapshot: plain dump, per-table counts and digests; files with checksums
    matched.py check <set dir> [restored files root]      compare a restored database (and files) with the manifest

DST_PSQL is the psql command line of the store, DUMP_CMD the matching pg_dump command line. The dump and the digests read the same
exported snapshot, so writes made while the set is taken cannot make them disagree. Plain format on purpose: the repository's own
compression and de-duplication do better on it than on a compressed dump. The caller puts the directory into the encrypted repository.
"""
import hashlib
import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def psql() -> list[str]:
    return [*shlex.split(os.environ["DST_PSQL"]), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"]


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class Snapshot:
    """One repeatable-read transaction held open while the dump and the digests are taken."""

    def __enter__(self):
        self.process = subprocess.Popen(psql(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.ask("begin isolation level repeatable read; set timezone='UTC';")
        self.id = self.ask("select pg_export_snapshot();")[0]
        return self

    def ask(self, sql: str) -> list[str]:
        self.process.stdin.write(sql + "\n\\echo __end__\n")
        self.process.stdin.flush()
        out = []
        for line in iter(self.process.stdout.readline, ""):
            if line.rstrip("\n") == "__end__":
                return out
            out.append(line.rstrip("\n"))
        raise RuntimeError("the database session ended")

    def __exit__(self, *exc):
        self.process.stdin.close()
        self.process.wait(timeout=30)


def table_state(ask) -> dict:
    names = ask("select tablename from pg_tables where schemaname='public' order by 1;")
    state = {}
    for name in names:
        row = ask(f"select count(*) || ':' || coalesce(md5(string_agg(h,'' order by h)),'') from (select md5(row_to_json(t)::text) h from public.\"{name}\" t) x;")[0]  # nosec B608 - names come from the catalogue and tables.txt
        count, _, digest = row.partition(":")
        state[name] = {"rows": int(count), "digest": digest}
    return state


def copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix == ".db":          # a live SQLite file is copied through its own backup call, not byte by byte
        with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as src, sqlite3.connect(target) as dst:
            src.backup(dst)
    else:
        shutil.copy2(source, target)


def make(out: Path, sources: list[Path]) -> dict:
    os.umask(0o077)
    out.mkdir(parents=True)
    files = {}
    for root in sources:
        for source in sorted([root] if root.is_file() else (p for p in root.rglob("*") if p.is_file())):
            if (source.parent / "CACHEDIR.TAG").exists() or source.name.endswith(("-wal", "-shm", ".lock")):
                continue          # kept on this host only by its own marker, or transient
            relative = str(source).lstrip("/")
            copy_file(source, out / "files" / relative)
            files[relative] = sha(out / "files" / relative)
    with Snapshot() as snapshot:
        with (out / "intel.sql").open("wb") as handle:
            subprocess.run([*shlex.split(os.environ["DUMP_CMD"]), "-Fp", "--exclude-schema=intel_quarantine", f"--snapshot={snapshot.id}"], stdout=handle, check=True)
        tables = table_state(snapshot.ask)
    if not tables.get("intelligence_events", {}).get("rows"):
        raise SystemExit("refused: the event table is empty; an empty store must never replace a good set")
    manifest = {"taken_at": datetime.now(timezone.utc).isoformat(), "tables": tables, "files": files, "dump_sha256": sha(out / "intel.sql"),
                "dump_bytes": (out / "intel.sql").stat().st_size}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def check(folder: Path, files_root: Path | None = None) -> list[str]:
    manifest = json.loads((folder / "manifest.json").read_text())
    problems = []
    if sha(folder / "intel.sql") != manifest["dump_sha256"]:
        problems.append("dump differs from the manifest")

    def ask(sql: str) -> list[str]:
        return subprocess.run([*psql(), "-c", "set timezone='UTC'", "-c", sql], capture_output=True, text=True, check=True).stdout.splitlines()

    have = table_state(ask)
    for name, want in manifest["tables"].items():
        if have.get(name) != want:
            problems.append(f"table {name}: {have.get(name, {}).get('rows')} rows against {want['rows']}")
    root = files_root or folder / "files"
    for relative, want in manifest["files"].items():
        if not (root / relative).is_file() or sha(root / relative) != want:
            problems.append(f"file {relative} missing or changed")
    return problems


if __name__ == "__main__":
    if sys.argv[1] == "make":
        result = make(Path(sys.argv[2]), [Path(p) for p in sys.argv[3:]])
        print(json.dumps({"tables": len(result["tables"]), "files": len(result["files"]), "dump_bytes": result["dump_bytes"]}))
    else:
        found = check(Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else None)
        print(json.dumps(found, indent=1))
        sys.exit(1 if found else 0)
