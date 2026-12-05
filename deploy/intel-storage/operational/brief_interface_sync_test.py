"""Tests for brief_interface_sync: the hosted interface output path. Synthetic briefs only; every name, reference and figure is invented."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brief_interface_sync as bis
import brief_transfer as bt
import redact

MORNING = """MORNING BRIEF synthetic 2026-01-01 06:00
<b>EXECUTIVE ASSESSMENT</b>
• Synthetic sector item alpha. [ref: EV-0001]
<b>Intelligence posture (3 items)</b>
• Synthetic posture line. Source: theguardian.com/example-item
• Synthetic posture line two.
<b>⚡ CAPACITY TODAY</b>
  Capacity Red · pain 7/10 · synthetic
  <i>checked in 07:00</i>
<b>PERSONAL CAPACITY (separate)</b>
  Synthetic personal line zeta
<b>SOMETHING NEW IN THE FORMAT</b>
• Synthetic unknown-heading line delta.
<b>Key judgements</b>
• Synthetic judgement gamma. [ref: EV-0004]
🤖 <i>Synthetic footer</i>"""

EOD = """END-OF-DAY SUMMARY synthetic
<b>Full detail</b>
• Synthetic detail alpha. [ref: EV-0101]
<b>Standing investigations</b>
• Synthetic investigation line. [ref: EV-0102]
"""


def _iface(**overrides):
    """A row exactly as the hosted interface view returns it (sanitised text already applied by the SQL function)."""
    base = {"id": 42, "brief_type": "morning", "brief_date": "2026-01-01", "generated_at": "2026-01-01T06:00:00+11:00",
            "signals_count": 3, "evidence_window_hours": 24, "brief_text": redact.brief_text(MORNING, "morning")[0],
            "collection_caveat": None}
    base.update(overrides)
    return base


class _Raises:
    def __init__(self, exc):
        self.exc = exc

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        if kind is None:
            raise AssertionError(f"expected {self.exc.__name__}")
        return issubclass(kind, self.exc)


def test_rows_in_upserted_and_text_has_no_publisher_or_capacity():
    result = bis.receive([_iface()], {})
    assert len(result["upsert"]) == 1
    text = result["upsert"][0]["row"]["brief_text"]
    assert "theguardian" not in text and "CAPACITY" not in text and "PERSONAL CAPACITY" not in text
    assert "Synthetic sector item alpha" in text and "Synthetic judgement gamma" in text
    assert "Synthetic personal line" not in text and "Synthetic unknown-heading" not in text


def test_identifiers_and_timestamps_are_kept():
    row = bis.receive([_iface()], {})["upsert"][0]["row"]
    assert row["id"] == 42 and row["brief_type"] == "morning" and row["brief_date"] == "2026-01-01"
    assert row["generated_at"] == "2026-01-01T06:00:00+11:00" and row["signals_count"] == 3 and row["evidence_window_hours"] == 24
    assert "EV-0001" in row["brief_text"] and "EV-0004" in row["brief_text"]


def test_eod_sections_survive_and_unknown_heading_fails_closed():
    row = bis.receive([_iface(id=7, brief_type="eod", brief_text=EOD)], {})["upsert"][0]["row"]
    assert "Synthetic detail alpha" in row["brief_text"] and "Synthetic investigation line" in row["brief_text"]
    unknown = bis.receive([_iface(id=8, brief_type="eod", brief_text="<b>BRAND NEW SECTION</b>\n• Synthetic hidden line.\n")], {})
    assert "Synthetic hidden line" not in unknown["upsert"][0]["row"]["brief_text"]


def test_non_public_brief_type_is_withheld_whole():
    row = bis.receive([_iface(id=9, brief_type="evening", brief_text=MORNING)], {})["upsert"][0]["row"]
    assert row["brief_text"] == redact.WITHHELD_PERSONAL


def test_health_snapshot_or_any_extra_column_refuses_the_batch():
    with _Raises(bt.Refused):
        bis.receive([_iface(health_snapshot={"latest_pain_score": 7})], {})
    with _Raises(bt.Refused):
        bis.receive([_iface(created_at="2026-01-01")], {})
    with _Raises(bt.Refused):
        bis.receive([{k: v for k, v in _iface().items() if k != "brief_date"}], {})


def test_interface_output_must_be_list_of_objects():
    for bad in ({"id": 1}, [1], None):
        with _Raises(bt.Refused):
            bis.receive(bad, {})


def test_revision_continuity_same_id_later_revision_supersedes():
    first = _iface()
    held = {42: bt.revision_digest(first)}
    assert bis.receive([first], held)["upsert"] == []                      # unchanged source: nothing written
    revised = _iface(brief_text=redact.brief_text(MORNING + "\n• Synthetic later addition. [ref: EV-0009]", "morning")[0],
                     generated_at="2026-01-01T09:00:00+11:00")
    result = bis.receive([revised], held)
    assert len(result["upsert"]) == 1 and result["upsert"][0]["row"]["id"] == 42        # same brief_id supersedes
    assert result["upsert"][0]["digest"] != held[42]
    assert "Synthetic later addition" in result["upsert"][0]["row"]["brief_text"]


def test_publisher_line_in_interface_output_is_withheld_by_second_pass():
    raw_like = _iface(brief_text="MORNING BRIEF synthetic\n<b>EXECUTIVE ASSESSMENT</b>\n• Synthetic wire item at theguardian.com/example-2 [ref: EV-0005]\n")
    text = bis.receive([raw_like], {})["upsert"][0]["row"]["brief_text"]
    assert "theguardian" not in text and redact.WITHHELD_PUBLISHER in text


def test_removed_briefs_are_listed_and_large_loss_refused():
    held = {1: "a", 2: "b", 3: "c", 4: "d", 5: "e"}
    with _Raises(bt.Refused):
        bis.receive([_iface(id=1)], held)
    result = bis.receive([_iface(id=i) for i in (1, 2, 3, 4)], held)
    assert result["delete"] == [5]


def test_summary_carries_no_text():
    result = bis.receive([_iface(id=1), _iface(id=2, brief_type="eod", brief_text=EOD)], {})
    summary = json.dumps({"n": len(result["upsert"]), "reports": result["reports"]})
    assert "Synthetic" not in summary


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as exc:  # noqa: BLE001 - report every failure
                failed += 1
                print("FAIL", name, type(exc).__name__, exc)
    print(f"{failed} failed")
    sys.exit(1 if failed else 0)
