"""xo-response (local XO chat) was retired 8 Dec 2026: the router no longer offers it and the bots never call it."""
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "core" / "model-router"))
sys.path.insert(0, str(REPO_ROOT))

import app


class XoResponseRetiredTest(unittest.TestCase):
    def test_router_has_no_xo_response_task_or_route(self):
        self.assertNotIn("xo-response", app.TASK_POLICY)
        self.assertNotIn("/api/model/xo-response", app.ROUTE_TO_TASK if hasattr(app, "ROUTE_TO_TASK") else {})
        self.assertNotIn("/api/model/xo-response", (REPO_ROOT / "core/model-router/app.py").read_text())

    def test_bot_router_tier_sends_nothing(self):
        from telegram_bots import llm
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("request sent")):
            self.assertIsNone(llm._call_router("hello", "system"))

    def test_other_tasks_keep_their_long_timeouts(self):
        self.assertEqual(app.TASK_POLICY["classify-document"]["timeout"], 300)


if __name__ == "__main__":
    unittest.main()
