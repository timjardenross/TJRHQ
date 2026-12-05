"""Controlled, isolated collection + brief run against the LOCAL store, with quiet delivery on.

Two parts:

1. Always-on guard tests (no database): the spies themselves are checked, so a later refactor cannot silently
   disable them. Socket and name resolution outside 127.0.0.1:18431 are refused and recorded; model clients raise.

2. The controlled run (skipped unless QUIET_CONTROLLED_RUN=1 and the local REST front answers). It runs:
   - one collection cycle: intelligence.scheduler._daily_collection_job(), which calls collect_all() and
     process_collected() and saves through the store, with source fetches replaced by fixture items;
   - one brief per type (morning, midday, eod, weekly) through captains_brief.send_brief().
   It asserts: each brief type has exactly one new row in the local captains_daily_briefs; no Telegram, Resend,
   Kokoro, Google Tasks or model attempt; no socket connection outside 127.0.0.1:18431.

Caller sets, in the process environment only (never in a unit or Infisical):
   SUPABASE_URL=http://127.0.0.1:18431
   the service-role key env var set to the local intel_app token
   QUIET_DELIVERY=1
   QUIET_CONTROLLED_RUN=1
   QUIET_RUN_REPORT=<path for the JSON report>
"""

from __future__ import annotations

import json
import os
import socket
import sys
import urllib.parse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

LOCAL_FRONT_HOST = "127.0.0.1"
LOCAL_FRONT_PORT = 18431
LOCAL_FRONT_URL = f"http://{LOCAL_FRONT_HOST}:{LOCAL_FRONT_PORT}"
FIXTURE_PATH = (
    Path(__file__).resolve().parent
    / "data"
    / "quiet_controlled_run"
    / "fixture_items.json"
)
BRIEF_TYPES = ("morning", "midday", "eod", "weekly")
# Outbound classes that must produce zero attempts in quiet mode. Each is matched on the resolved name or port.
EXTERNAL_NAMES = (
    "api.telegram.org",
    "api.resend.com",
    "portal.invalid",
    "tts.invalid",
    "api.mistral.ai",
    "generativelanguage.googleapis.com",
)
DENIED_PORTS = {
    8891: "model-router",
    11434: "ollama",
    8894: "kokoro-tts",
    18999: "lcars-portal-stub",
}


class NetworkSpy:
    """Records every socket connect and name resolution. Anything other than 127.0.0.1:18431 is refused."""

    def __init__(self):
        self.events: list[dict] = []
        self.allowed: list[dict] = []
        self.denied: list[dict] = []

    def _record(self, kind: str, target, ok: bool) -> None:
        entry = {"kind": kind, "target": target}
        (self.allowed if ok else self.denied).append(entry)
        self.events.append({**entry, "allowed": ok})

    def check_connect(self, address) -> None:
        if isinstance(address, str):  # AF_UNIX, local only
            self._record("connect-unix", address, True)
            return
        host, port = address[0], address[1]
        ok = host == LOCAL_FRONT_HOST and port == LOCAL_FRONT_PORT
        self._record("connect", f"{host}:{port}", ok)
        if not ok:
            raise OSError(f"quiet run: connection refused by spy to {host}:{port}")

    def check_resolve(self, host) -> None:
        ok = host == LOCAL_FRONT_HOST
        self._record("getaddrinfo", str(host), ok)
        if not ok:
            raise socket.gaierror(
                f"quiet run: name resolution refused by spy for {host}"
            )


class MeteredSpy:
    """Stands in for model clients. Constructing one records the attempt and raises; no model call can complete."""

    def __init__(self):
        self.attempts: list[str] = []

    def stub(self, name: str):
        spy = self

        class _Refused:
            def __init__(self, *args, **kwargs):
                spy.attempts.append(name)
                raise RuntimeError(f"quiet run: metered client {name} is disabled")

        return _Refused


_METERED_MODULES = {
    "mistralai": ("Mistral",),
    "openai": ("OpenAI", "AsyncOpenAI"),
    "anthropic": ("Anthropic", "AsyncAnthropic"),
    "google.genai": ("Client",),
    "google.generativeai": ("GenerativeModel", "configure"),
}


@pytest.fixture
def spies(monkeypatch):
    net = NetworkSpy()
    metered = MeteredSpy()
    real_socket = socket.socket
    real_getaddrinfo = socket.getaddrinfo

    class _SpySocket(real_socket):
        def connect(self, address):
            net.check_connect(address)
            return super().connect(address)

        def connect_ex(self, address):
            try:
                net.check_connect(address)
            except OSError:
                return 111
            return super().connect_ex(address)

    def _getaddrinfo(host, *args, **kwargs):
        net.check_resolve(host)
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "socket", _SpySocket)
    monkeypatch.setattr(socket, "getaddrinfo", _getaddrinfo)
    for mod_name, classes in _METERED_MODULES.items():
        stub_mod = ModuleType(mod_name)
        for cls in classes:
            setattr(stub_mod, cls, metered.stub(f"{mod_name}.{cls}"))
        monkeypatch.setitem(sys.modules, mod_name, stub_mod)
    yield net, metered


# ---------------------------------------------------------------------------------------------------------------------
# Part 1: guard tests (always run)
# ---------------------------------------------------------------------------------------------------------------------


def test_socket_spy_refuses_external_and_model_ports(spies):
    net, _ = spies
    with pytest.raises(OSError):
        socket.create_connection(("api.telegram.org", 443), timeout=1)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", 8891), timeout=1)
    connects = [e for e in net.events if e["kind"] == "connect"]
    assert len(connects) == 1 and not any(e["allowed"] for e in connects)
    assert net.denied, "refused attempts must be recorded"


def test_name_resolution_refused_for_external_host(spies):
    net, _ = spies
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("api.resend.com", 443)
    assert net.denied[-1] == {"kind": "getaddrinfo", "target": "api.resend.com"}


def test_metered_client_constructor_raises_and_records(spies):
    _, metered = spies
    import mistralai

    with pytest.raises(RuntimeError):
        mistralai.Mistral(api_key="not-used")
    assert metered.attempts == ["mistralai.Mistral"]


def test_fixture_items_are_offline_and_hand_written():
    import json as _json

    doc = _json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    urls = [
        item["canonical_url"] for items in doc["sources"].values() for item in items
    ]
    assert urls and all(u.startswith("https://fixture.invalid/") for u in urls)


# ---------------------------------------------------------------------------------------------------------------------
# Part 2: the controlled run (local store only)
# ---------------------------------------------------------------------------------------------------------------------

_RUN_ENABLED = os.environ.get("QUIET_CONTROLLED_RUN") == "1"


def _local_front_up() -> bool:
    import http.client

    try:
        conn = http.client.HTTPConnection(LOCAL_FRONT_HOST, LOCAL_FRONT_PORT, timeout=5)
        conn.request("GET", "/rest/v1/intelligence_events?limit=1")
        return conn.getresponse().status != 0
    except OSError:
        return False


@pytest.mark.skipif(
    not _RUN_ENABLED,
    reason="controlled run: set QUIET_CONTROLLED_RUN=1 with the local store env",
)
def test_controlled_quiet_run_against_local_store(spies, monkeypatch):
    net, metered = spies
    assert os.environ.get("QUIET_DELIVERY") == "1", "quiet must be set by the caller"
    assert _local_front_up(), "local REST front is not answering"

    # Route every outbound path that the stream 3 evidence lists to a spy-visible placeholder, so an unguarded
    # attempt shows up as a recorded (refused) connect or name resolution instead of reaching anything real.
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:QUIETRUN_PLACEHOLDER")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setenv("RESEND_API_KEY", "re_QUIETRUN_PLACEHOLDER")
    monkeypatch.setenv("KOKORO_SERVICE_URL", "http://127.0.0.1:8894")
    monkeypatch.setenv("KOKORO_SERVICE_SECRET", "quiet-run-placeholder")
    monkeypatch.setenv("LCARS_PORTAL_URL", "http://127.0.0.1:18999")
    monkeypatch.setenv("BOT_API_SECRET", "quiet-run-placeholder")

    from core.platform import quiet_delivery as qd
    from intelligence import captains_brief as cb
    from intelligence import config, scheduler
    from intelligence.ingestion import collection_engine as ce
    from intelligence.persistence import intelligence_store as store

    assert config.SUPABASE_URL == LOCAL_FRONT_URL, (
        f"store is not local: {config.SUPABASE_URL}"
    )
    qd.clear_suppressed_log()

    # Source fetches: fixture adapters only. Every registry source_type maps to the fixture adapter; sources
    # without a fixture return no items. No live fetch is made.
    fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["sources"]
    from intelligence.ingestion.base_adapter import BaseSourceAdapter
    from intelligence.models import IntelligenceItem

    class FixtureAdapter(BaseSourceAdapter):
        def collect(self):
            now = datetime.now(UTC)
            out = []
            for f in fixtures.get(self.source.source_name, []):
                out.append(
                    IntelligenceItem(
                        source_id=self.source.source_id,
                        source_name=self.source.source_name,
                        source_priority=self.source.priority_rank,
                        source_confidence_weight=self.source.confidence_weight,
                        source_category=self.source.category or "fixture",
                        raw_title=f["raw_title"],
                        raw_summary=f["raw_summary"],
                        canonical_url=f["canonical_url"],
                        collected_at=now,
                        published_at=now - timedelta(hours=f["published_hours_ago"]),
                    )
                )
            return out

    monkeypatch.setattr(
        ce,
        "_ADAPTER_MAP",
        {
            t: FixtureAdapter
            for t in (
                "rss",
                "api",
                "scrape",
                "github_markdown",
                "downdetector",
                "browser",
                "uptime_kuma",
                "changedetection",
            )
        },
    )

    # Brief sends: the send layer is real; quiet must stop every transmission.
    run_start = datetime.now(UTC) - timedelta(minutes=1)
    report: dict = {
        "run_start": run_start.isoformat(),
        "store_url": config.SUPABASE_URL,
    }

    # 1. one collection cycle, as the scheduler runs it (collect_all -> process_collected -> enrich_and_save)
    scheduler._daily_collection_job()
    report["collection_events"] = len(store.load_recent_events(days=1, limit=500))

    # 2. one brief per type through send_brief
    results = {}
    for brief_type in BRIEF_TYPES:
        kwargs = {}
        if brief_type == "midday":
            kwargs["signals"] = cb._get_recent_signals(hours=24) or [
                {"title": "Fixture midday signal"}
            ]
        results[brief_type] = cb.send_brief(brief_type, **kwargs)
    report["send_brief_returns"] = results
    report["suppressed"] = [
        {"channel": e["channel"], "chars": e["chars"]} for e in qd.suppressed_log()
    ]

    # 3. rows: exactly one new local brief row per type
    rows = store._get(
        "captains_daily_briefs?select=brief_type,generated_at"
        f"&generated_at=gte.{urllib.parse.quote(run_start.isoformat())}&limit=100"
    )
    counts = {t: sum(1 for r in rows if r["brief_type"] == t) for t in BRIEF_TYPES}
    report["brief_rows_new"] = counts

    report["network_allowed"] = net.allowed
    report["network_denied"] = net.denied
    report["metered_attempts"] = metered.attempts
    report["external_attempts"] = [
        e
        for e in net.events
        if not e["allowed"] and any(n in e["target"] for n in EXTERNAL_NAMES)
    ]
    report["model_or_tts_port_attempts"] = [
        e
        for e in net.events
        if e["target"].split(":")[-1].isdigit()
        and int(e["target"].split(":")[-1]) in DENIED_PORTS
    ]
    report["telegram_attempts"] = sum(
        1 for e in net.events if "telegram" in e["target"]
    )
    report["email_attempts"] = sum(1 for e in net.events if "resend" in e["target"])
    report["tts_attempts"] = sum(1 for e in net.events if "8894" in e["target"])
    report["google_tasks_attempts"] = sum(
        1 for e in net.events if "18999" in e["target"] or "portal" in e["target"]
    )

    out = os.environ.get("QUIET_RUN_REPORT")
    if out:
        Path(out).write_text(
            json.dumps(report, indent=2, default=str), encoding="utf-8"
        )

    assert counts == {t: 1 for t in BRIEF_TYPES}, report
    assert report["telegram_attempts"] == 0
    assert report["email_attempts"] == 0
    assert report["tts_attempts"] == 0
    assert report["google_tasks_attempts"] == 0
    assert report["metered_attempts"] == []
    assert report["model_or_tts_port_attempts"] == []
    assert report["external_attempts"] == []
    assert {e["target"] for e in net.allowed if e["kind"] == "connect"} <= {
        f"{LOCAL_FRONT_HOST}:{LOCAL_FRONT_PORT}"
    }
