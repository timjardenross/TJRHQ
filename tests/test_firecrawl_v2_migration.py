"""Firecrawl v1 -> v2 (v1 returns HTTP 410 from 2026-12-10 15:00 UTC). No network: urlopen is faked; the request actually built is inspected."""
import io
import json
import urllib.error
import urllib.request
from unittest import mock

import pytest

from intelligence.ingestion import external_fetch_budget as budget
from intelligence.ingestion import firecrawl_accounting as accounting
from intelligence.ingestion import firecrawl_client as client


@pytest.fixture
def sent(monkeypatch, tmp_path):
    seen = []

    def urlopen(request, timeout=None):
        seen.append(request)
        return io.BytesIO(json.dumps({"success": True, "data": {"rawHtml": "<html>x</html>", "markdown": "m", "metadata": {"statusCode": 200}}}).encode())

    monkeypatch.setattr(budget, "check_and_increment", lambda provider, **kw: 1)
    monkeypatch.setattr(client.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(client, "FIRECRAWL_API_KEY", "key-a")
    monkeypatch.setattr(client, "FIRECRAWL_API_KEY_2", "")
    monkeypatch.setattr(client, "_wait_for_spacing", lambda provider: None)
    monkeypatch.setenv(accounting.LEDGER_ENV, str(tmp_path / "ledger.jsonl"))
    for name in (accounting.ACCOUNTING_FLAG, accounting.NO_FAILOVER_FLAG):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(accounting, "_exhausted", set())
    return seen


def test_scrape_uses_v2_and_no_cache_by_default(sent):
    html = client.fetch_html("https://example.org/list")
    assert html == "<html>x</html>"
    req = sent[0]
    assert req.full_url == "https://api.firecrawl.dev/v2/scrape"
    body = json.loads(req.data)
    assert body == {"url": "https://example.org/list", "formats": ["rawHtml"], "maxAge": 0}      # fresh render, never the 2-day v2 cache
    assert req.get_header("Authorization") == "Bearer key-a"


def test_no_v1_endpoint_remains_in_the_client_or_search_source():
    from scripts.self_improvement.sources import firecrawl_search
    assert "/v1/" not in client._SCRAPE_ENDPOINT and "/v1/" not in firecrawl_search.FIRECRAWL_SEARCH_ENDPOINT
    assert firecrawl_search.FIRECRAWL_SEARCH_ENDPOINT.endswith("/v2/search")


def test_max_age_override_is_explicit_and_never_negative(monkeypatch):
    monkeypatch.setenv("FIRECRAWL_MAX_AGE_MS", "-5")
    import importlib
    importlib.reload(client)
    try:
        assert client._MAX_AGE_MS == 0
    finally:
        monkeypatch.delenv("FIRECRAWL_MAX_AGE_MS", raising=False)
        importlib.reload(client)


def test_http_410_is_a_clear_failure_not_a_silent_empty(sent, monkeypatch):
    def gone(request, timeout=None):
        raise urllib.error.HTTPError("u", 410, "Gone", {}, io.BytesIO(b'{"error":"v1 removed"}'))
    monkeypatch.setattr(client.urllib.request, "urlopen", gone)
    with pytest.raises(RuntimeError, match="HTTP 410"):
        client.fetch_html("https://example.org/list")


def test_v2_search_response_shape_web_results_are_read():
    from scripts.self_improvement.sources import firecrawl_search as fs
    fake_budget = mock.MagicMock()
    fake_budget.check_and_increment.return_value = 1
    payload = {"success": True, "data": {"web": [{"url": "https://example.com/a", "title": "A", "description": "d"}]}}
    resp = mock.MagicMock()
    resp.__enter__.return_value.read.return_value = json.dumps(payload).encode()
    topic = {"id": "t", "gap_hypothesis": "g"}
    with mock.patch.dict("os.environ", {"FIRECRAWL_API_KEY": "k"}, clear=False), \
         mock.patch.object(fs, "_budget_gate", return_value=fake_budget), \
         mock.patch.object(fs.urllib.request, "urlopen", return_value=resp) as op:
        out = fs.search(query="q", topic=topic, max_per_search=3, timeout=5, retrieved_at="2026-12-10T00:00:00Z")
    assert op.call_args[0][0].full_url == "https://api.firecrawl.dev/v2/search"
    assert json.loads(op.call_args[0][0].data)["limit"] == 3
    assert len(out) == 1 and out[0]["source"] == "https://example.com/a"
