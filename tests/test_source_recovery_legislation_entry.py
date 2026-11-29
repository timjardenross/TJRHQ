"""The drafted legislation entry is disabled and is read by the parser it was written for. Made-up record; no network."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from intelligence.ingestion.api_adapter import APIAdapter
from intelligence.models import SourceRecord

SQL = (Path(__file__).parents[1] / "scripts" / "source_recovery_legislation_20261129.sql").read_text()


def test_the_entry_is_disabled_and_the_existing_collector_reads_it(monkeypatch):
    name, category, rank, url, endpoint = re.search(r"\('([^']+)', '(\w+)', (\d), '(https://[^']+)', '(https://[^']+)'", SQL).groups()
    assert "'api', 'AU', false," in SQL and "NOT EXECUTED" in SQL and "active = true" not in SQL
    source = SourceRecord(source_id="made-up", source_name=name, category=category, priority_rank=int(rank), url=url, source_type="api",
                          jurisdiction="AU", confidence_weight=0.8, active=False, api_endpoint=endpoint)
    adapter = APIAdapter(source)
    start = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT00:00:00")
    asked = []
    record = {"titleId": "F2026L00001", "name": "Synthetic Prudential Rules", "start": start}
    monkeypatch.setattr(adapter, "_fetch_json", lambda address: asked.append(address) or {"value": [record], "@odata.count": 1})
    (item,) = adapter.collect()
    assert asked[0].startswith(endpoint + "?") and item.canonical_url == "https://www.legislation.gov.au/F2026L00001"
