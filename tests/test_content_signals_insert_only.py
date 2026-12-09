"""content_signals overlay writes are INSERT-only: no merge (UPDATE) and no delete, so the scheduler identity needs only INSERT."""
import io

from intelligence import content_intelligence_service as cis


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _capture(monkeypatch, body=b"[]"):
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["method"] = req.get_method()
        seen["url"] = req.full_url
        seen["headers"] = dict(req.header_items())
        seen["body"] = req.data
        return _Resp(body)

    monkeypatch.setattr(cis, "_SUPABASE_URL", "https://example.invalid")
    monkeypatch.setattr(cis, "_SUPABASE_KEY", "k")
    monkeypatch.setattr(cis.urllib.request, "urlopen", fake_urlopen)
    return seen


def test_insert_only_write_uses_ignore_duplicates_and_never_merges(monkeypatch):
    seen = _capture(monkeypatch, b'[{"event_id_text":"e1"}]')
    out = cis._post("content_signals", {"event_id_text": "e1"}, on_conflict="event_id_text", insert_only=True)
    assert out == {"event_id_text": "e1"}
    assert seen["method"] == "POST"
    prefer = seen["headers"]["Prefer"]
    assert "ignore-duplicates" in prefer and "merge-duplicates" not in prefer
    assert "on_conflict=event_id_text" in seen["url"]


def test_default_post_keeps_merge_for_other_callers(monkeypatch):
    seen = _capture(monkeypatch)
    cis._post("other_table", {"a": 1}, on_conflict="a")
    assert "merge-duplicates" in seen["headers"]["Prefer"]


def test_no_update_or_delete_verbs_are_used(monkeypatch):
    seen = _capture(monkeypatch)
    cis._post("content_signals", {"event_id_text": "e1"}, on_conflict="event_id_text", insert_only=True)
    assert seen["method"] not in ("PATCH", "PUT", "DELETE")


def test_refused_insert_returns_none_and_does_not_raise(monkeypatch):
    def refuse(req, timeout=None):
        raise OSError("HTTP Error 403: Forbidden")
    monkeypatch.setattr(cis, "_SUPABASE_URL", "https://example.invalid")
    monkeypatch.setattr(cis, "_SUPABASE_KEY", "k")
    monkeypatch.setattr(cis.urllib.request, "urlopen", refuse)
    assert cis._post("content_signals", {"event_id_text": "e1"}, insert_only=True) is None


def test_duplicate_is_distinct_from_failure(monkeypatch):
    seen = _capture(monkeypatch, b"[]")
    assert cis._post("content_signals", {"event_id_text": "e1"}, on_conflict="event_id_text", insert_only=True) == {}
    assert seen["method"] == "POST"
