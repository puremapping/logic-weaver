"""Integration tests for Milestone 3: FastAPI Backend & WebUI A/B Blind Test."""

import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from logic_weaver.web.app import create_app


class TestWebAPI(unittest.TestCase):
    def test_webui_and_ab_blind_vote(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(tmp)
            client = TestClient(app)

            r = client.get("/")
            self.assertEqual(r.status_code, 200)
            self.assertIn("LogicWeaver", r.text)

            r = client.post("/api/parse", json={"text": "电网系统正常运行。因此城市供电保持稳定。", "auto_complete": True})
            self.assertEqual(r.status_code, 200)
            self.assertGreaterEqual(len(r.json()["snapshot"]["propositions"]), 2)

            r = client.post("/api/backend/switch", json={"backend": "unified"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["backend"], "unified")

            r = client.post("/api/ab/compare", json={"text": "自动化测试覆盖核心路径。因此主干分支稳定。"})
            self.assertEqual(r.status_code, 200)
            self.assertIn("unified", r.json())
            self.assertIn("dual_layer", r.json())

            r = client.post("/api/ab/vote", json={"winner": "dual_layer", "blind_mode": True})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["metrics"]["by_backend"]["dual_layer"]["readability"]["blind_test_wins"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
