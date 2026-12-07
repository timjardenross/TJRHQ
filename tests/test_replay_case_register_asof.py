import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools", "intelligence"))
import replay_briefs as rb


def test_case_register_holds_only_what_was_written_by_the_cutoff(tmp_path):
    src = tmp_path / "src" / "investigations"
    src.mkdir(parents=True)
    rows = [{"id": "I-1", "at": "2026-12-01T00:00:00+00:00"}, {"id": "I-2", "at": "2026-12-03T00:00:00+00:00"},
            {"id": "I-3", "at": "2026-12-09T00:00:00+00:00"}]
    (src / "investigations.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (src / "investigations.mark").write_text(json.dumps({"lines": 3, "interrupted": []}))
    (src / "detail.txt").write_text("later output")
    rb._registers(str(tmp_path / "src"), str(tmp_path / "out"), datetime(2026, 12, 4, tzinfo=timezone.utc))
    out = tmp_path / "out" / "investigations"
    assert [json.loads(x)["id"] for x in (out / "investigations.jsonl").read_text().splitlines()] == ["I-1", "I-2"]
    assert json.loads((out / "investigations.mark").read_text()) == {"lines": 2, "interrupted": []}
    assert not (out / "detail.txt").exists()
