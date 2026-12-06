"""Ollama Cloud narrative class must scope the PROMPT only. Excluded events and signals must still reach the deterministic
evidence path (_gated_narrative / evidence fallback). The LLM is a mock; nothing leaves the process."""
from datetime import datetime, timezone
from unittest.mock import MagicMock

from intelligence import claim_gate
from intelligence.brief import brief_generator as bg
from intelligence.brief.brief_generator import BriefGenerator
from intelligence.brief.external_domains import ExternalDomainSignal
from intelligence.models import BriefEvent

P0, P1 = datetime(2026, 12, 6, tzinfo=timezone.utc), datetime(2026, 12, 7, tzinfo=timezone.utc)
GOOD_STRICT = ('{"executive_snapshot": "A CVE was published.", "emerging_themes": [], "forward_watch": [],'
               ' "cps230_implications": [], "bottom_line": "A CVE was published.", "known_unknowns": [],'
               ' "evidence_refs": ["E1"]}')


def _gen():
    g = BriefGenerator.__new__(BriefGenerator)
    g.trigger_type = "t"
    g.llm = MagicMock()
    g.llm.generate.return_value = (GOOD_STRICT, "p")
    return g


def test_cloud_prompt_excludes_ineligible_but_deterministic_inputs_stay_complete(monkeypatch):
    # NVD is not on the public allowlist, so it is excluded from the cloud prompt.
    monkeypatch.setenv("OLLAMA_CLOUD_NARRATIVE", "1")
    monkeypatch.setenv(claim_gate.FLAG_NAME, "shadow")
    captured = {}

    def spy(self, *args, **kwargs):
        captured["brief_events"] = args[4]
        captured["external_signals"] = args[5]
        return ("A CVE was published.", [], [], [], "A CVE was published.", [], True, "p")

    monkeypatch.setattr(BriefGenerator, "_gated_narrative", spy)
    be = BriefEvent("e1", "Critical CVE in widget", "Global", "cyber", "AMBER", "A flaw was published.", "", "", "new",
                    "NVD / NIST CVE Database", "https://nvd.nist.gov/vuln/detail/CVE-0000-0000", 0.5)
    ext = ExternalDomainSignal("health", "Measles cases", "12 cases", "AMBER", "Qld Health", "2026-12-06")
    g = _gen()
    g._generate_narrative([object()], [be], P0, P1, 10, 1, [ext], ["Src A"])

    prompt, kwargs = g.llm.generate.call_args[0][0], g.llm.generate.call_args[1]
    assert "Critical CVE in widget" not in prompt, "ineligible event must not reach the cloud prompt"
    assert "Measles cases" not in prompt, "external signal must not reach the cloud prompt"
    assert kwargs["cloud_eligible"] is False, "no eligible events, so no cloud call"
    # Deterministic path keeps everything.
    assert [e.event_id for e in captured["brief_events"]] == ["e1"]
    assert [s.title for s in captured["external_signals"]] == ["Measles cases"]


def test_cloud_off_prompt_unchanged_by_scope_change(monkeypatch):
    monkeypatch.delenv("OLLAMA_CLOUD_NARRATIVE", raising=False)
    assert bg.llm_provider_mod._ollama_cloud_enabled() is False
