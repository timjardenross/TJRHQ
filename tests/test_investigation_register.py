import tempfile
import unittest
from pathlib import Path

from intelligence.investigation_register import InvestigationRegister


class RegisterTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.register = InvestigationRegister(self.path)

    def test_restart_and_recluster_preserve_original_event_links(self):
        self.register.open("inv-1", "emerging", ["event-1", "event-2"], actor="analyst", reason="review")
        self.register.transition("inv-1", "watching", actor="analyst", reason="awaiting indicator")
        restarted = InvestigationRegister(self.path)
        first, current = restarted.history("inv-1")
        self.assertEqual(first.state, "open")
        self.assertEqual(current.state, "watching")
        for incident_members in ({"old-incident": {"event-1"}}, {"new-incident": {"event-1"}}):
            available = set().union(*incident_members.values())
            self.assertEqual(current.unresolved_events(available), ("event-2",))

    def test_records_close_and_reopen_without_touching_judgements(self):
        judgement = self.path / "register.jsonl"
        judgement.write_text("judgement sentinel")
        self.register.open("inv-1", "immediate", ["event-1"], actor="analyst", reason="review")
        with self.assertRaises(ValueError):
            self.register.transition("inv-1", "closed", actor="analyst", reason="")
        self.register.transition("inv-1", "closed", actor="analyst", reason="answered")
        self.register.transition("inv-1", "reopened", actor="analyst", reason="contradiction")
        self.assertEqual([v.state for v in self.register.history("inv-1")], ["open", "closed", "reopened"])
        self.assertEqual(judgement.read_text(), "judgement sentinel")

    def test_rejects_duplicate_identity_and_invalid_state(self):
        self.register.open("inv-1", "long-term", [], actor="analyst", reason="review")
        with self.assertRaises(ValueError):
            self.register.open("inv-1", "long-term", [], actor="analyst", reason="duplicate")
        with self.assertRaises(ValueError):
            self.register.transition("inv-1", "invented", actor="analyst", reason="invalid")
        self.assertEqual(len(self.register.history("inv-1")), 1)
