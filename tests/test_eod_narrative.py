"""EOD narrative: flag, eligibility gate, route choice, fallback. Fake provider; nothing leaves the process."""
from intelligence import eod_narrative as en

ALLOWED = "Telstra Service Alerts"    # allowlisted source name is required by the gate; test uses a permitted fixture name
PERMITTED_EVENT = {"source_name": "Cloudflare Status", "title": "Cloudflare: degraded DNS in Sydney",
                   "summary": "Degraded DNS", "canonical_url": "https://www.cloudflarestatus.com/incidents/abc"}
BLOCKED_EVENT = {"source_name": "Nobody Not Allowlisted", "title": "Something", "summary": "x", "canonical_url": "https://x.example/1"}


class FakeProvider:
    def __init__(self, text="Cloudflare reported degraded DNS in Sydney today."):
        self.text, self.calls = text, []

    def generate(self, prompt, use_mistral_pipeline=True, *, local_only=False, cloud_eligible=False):
        self.calls.append({"prompt": prompt, "local_only": local_only, "cloud_eligible": cloud_eligible})
        return self.text, "fake"


def test_flag_off_makes_no_call(monkeypatch):
    monkeypatch.delenv(en.FLAG, raising=False)
    p = FakeProvider()
    assert en.generate([PERMITTED_EVENT], provider=p, cloud_flag=True) is None and p.calls == []


def test_no_eligible_events_makes_no_call(monkeypatch):
    monkeypatch.setenv(en.FLAG, "1")
    p = FakeProvider()
    assert en.generate([BLOCKED_EVENT], provider=p, cloud_flag=True) is None and p.calls == []


def test_eligible_event_uses_cloud_route_only_when_cloud_flag_on(monkeypatch):
    monkeypatch.setenv(en.FLAG, "1")
    p = FakeProvider()
    text = en.generate([PERMITTED_EVENT, BLOCKED_EVENT], provider=p, cloud_flag=True)
    assert text.startswith("Cloudflare")
    assert p.calls[0]["cloud_eligible"] is True and p.calls[0]["local_only"] is False
    assert "Nobody Not Allowlisted" not in p.calls[0]["prompt"]     # ineligible item never reaches the prompt


def test_cloud_flag_off_keeps_local_only(monkeypatch):
    monkeypatch.setenv(en.FLAG, "1")
    p = FakeProvider()
    en.generate([PERMITTED_EVENT], provider=p, cloud_flag=False)
    assert p.calls[0]["cloud_eligible"] is False and p.calls[0]["local_only"] is True


def test_empty_or_failed_answer_falls_back_to_none(monkeypatch):
    monkeypatch.setenv(en.FLAG, "1")
    assert en.generate([PERMITTED_EVENT], provider=FakeProvider(text=None), cloud_flag=True) is None

    class Boom(FakeProvider):
        def generate(self, *a, **k):
            raise RuntimeError("provider down")
    assert en.generate([PERMITTED_EVENT], provider=Boom(), cloud_flag=True) is None


def test_output_is_bounded(monkeypatch):
    monkeypatch.setenv(en.FLAG, "1")
    assert len(en.generate([PERMITTED_EVENT], provider=FakeProvider(text="x" * 5000), cloud_flag=True)) == en.MAX_CHARS
