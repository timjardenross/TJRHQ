"""The discovery exporter against an invented store: paging, publisher rules, file mode and loud failure."""
import json
import stat
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

import pytest

from intelligence import agenda, discovery_export
from intelligence import collection_permissions as permissions
from intelligence.persistence import intelligence_store as store

NOW = datetime.now(timezone.utc)
SOURCES = {"s-open": "Invented Open Gazette", "s-head": "Invented Headline Wire", "s-pause": "Invented Paused Post",
           "s-meta": "Invented Metadata Monthly"}


def event(n, source="s-open", **more):
    return {"event_id": f"e{n:05d}", "source_id": source, "raw_title": f"Invented water study number {n}", "raw_summary": "invented body",
            "canonical_url": f"https://invented.example/{n}", "published_at": None,
            "collected_at": (NOW - timedelta(seconds=n)).isoformat(), "suppressed": False,
            "intelligence_source_registry": {"source_name": SOURCES[source]} if source in SOURCES else None, **more}


class Store:
    """Serves newest first, never more than ``cap`` rows a request, honouring the paging cursor."""

    def __init__(self, events, cap=1000, fail_on=None):
        self.events, self.cap, self.fail_on, self.paths = events, cap, fail_on, []

    def registry(self, *_):
        return [{"source_id": k, "source_name": v} for k, v in SOURCES.items()]

    def __call__(self, path, timeout=10):
        self.paths.append(path)
        table, query = path.split("?", 1)
        if table == "intelligence_source_registry":
            return self.registry()[:1]
        reads = sum(p.startswith("intelligence_events") for p in self.paths)
        if reads == self.fail_on:
            raise OSError("invented failure")
        rows = sorted(self.events, key=lambda r: (r["collected_at"], r["event_id"]), reverse=True)
        cursor = parse_qs(query).get("or")
        if cursor:
            at = cursor[0].split('collected_at.lt."')[1].split('"')[0]
            rows = [r for r in rows if r["collected_at"] < at]
        return [dict(r) for r in rows[:self.cap]]


@pytest.fixture
def rights(tmp_path, monkeypatch):
    folder = tmp_path / "rights"
    folder.mkdir()
    (folder / "a.conf").write_text('Environment="INTELLIGENCE_PAUSED_SOURCES=Invented Paused Post"\n'
                                   'Environment="INTELLIGENCE_METADATA_ONLY_SOURCES=Invented Headline Wire=metadata+ai,'
                                   'Invented Metadata Monthly=metadata"\n')
    monkeypatch.setenv("PDB_AGENT_RIGHTS_DIR", str(folder))
    monkeypatch.setenv("PDB_P3_DISCOVERY", "1")
    monkeypatch.delenv(permissions.ENV, raising=False)
    return folder


def use(monkeypatch, fake):
    monkeypatch.setattr(store, "_get_strict", fake)
    monkeypatch.setattr(store, "load_source_registry_all", fake.registry)
    permissions.forget_registry()
    return fake


def run(tmp_path, *args):
    out = tmp_path / "items.jsonl"
    return discovery_export.main([str(out), *args]), out


def test_reads_past_the_row_cap_and_writes_a_private_file(tmp_path, monkeypatch, rights, capsys):
    fake = use(monkeypatch, Store([event(n) for n in range(2345)]))
    code, out = run(tmp_path)
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert code == 0 and len(rows) == 2345 and len({r["event_id"] for r in rows}) == 2345
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert sum(p.startswith("intelligence_events") for p in fake.paths) == 4          # three pages and the empty one
    assert {"title", "source", "url", "published_at", "summary", "suppressed", "disposition"} <= set(rows[0])
    assert json.loads(capsys.readouterr().out) == {"read": 2345, "written": 2345, "left_out": 0}


def test_a_server_cap_below_the_page_size_is_not_taken_as_the_end(tmp_path, monkeypatch, rights):
    use(monkeypatch, Store([event(n) for n in range(25)], cap=10))
    code, out = run(tmp_path)
    assert code == 0 and len(out.read_text().splitlines()) == 25


def test_publisher_rules_are_applied(tmp_path, monkeypatch, rights):
    events = [event(1), event(2, "s-head"), event(3, "s-pause"), event(4, "s-meta"), event(5, "s-unknown"),
              event(6, canonical_url="https://www.theguardian.com/invented")]
    use(monkeypatch, Store(events))
    code, out = run(tmp_path)
    rows = {r["event_id"]: r for r in map(json.loads, out.read_text().splitlines())}
    assert code == 0 and set(rows) == {"e00001", "e00002"}
    assert rows["e00001"]["summary"] == "invented body" and rows["e00002"]["summary"] == ""


@pytest.mark.parametrize("fake,args", [
    (Store([event(n) for n in range(30)], cap=10, fail_on=2), ()),          # a page fails part way
    (Store([event(n) for n in range(30)], cap=10), ("--max-rows", "15")),   # the safety limit
    (Store([]), ()),                                                        # nothing at all
])
def test_a_partial_or_empty_read_fails_loudly_and_leaves_the_old_file(tmp_path, monkeypatch, rights, capsys, fake, args):
    use(monkeypatch, fake)
    (tmp_path / "items.jsonl").write_text("earlier\n")
    code, out = run(tmp_path, *args)
    assert code == 1 and out.read_text() == "earlier\n" and not list(tmp_path.glob(".discovery-*"))
    assert "nothing written" in capsys.readouterr().err


def test_unreadable_restrictions_export_nothing(tmp_path, monkeypatch, rights):
    fake = use(monkeypatch, Store([event(1)]))
    (rights / "a.conf").write_text("")
    code, out = run(tmp_path)
    assert code == 1 and not out.exists() and not fake.paths


def test_flag_off_and_repository_paths_are_refused(tmp_path, monkeypatch, rights):
    fake = use(monkeypatch, Store([event(1)]))
    inside = discovery_export.REPOSITORY / "invented-export.jsonl"
    assert discovery_export.main([str(inside)]) == 1 and not inside.exists()
    monkeypatch.delenv("PDB_P3_DISCOVERY")
    assert run(tmp_path)[0] == 2 and not fake.paths


def test_the_export_feeds_discover(tmp_path, monkeypatch, rights):
    use(monkeypatch, Store([event(n, raw_title=f"Invented water study number {n} with a line separator") for n in range(3)]))
    code, out = run(tmp_path)
    monkeypatch.setenv("PDB_AGENT_DIR", str(tmp_path / "agent"))
    result = agenda.discover_file(out, register=agenda.store(tmp_path / "agenda"))
    assert code == 0 and result["counts"]["items"] == 3
