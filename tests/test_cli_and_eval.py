"""Unit & integration tests for Milestone 2: Telemetry, LLM Gateway, Eval Suite & CLI."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from click.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from logic_weaver.cli import main as cli_main


class TestCliAndEval(unittest.TestCase):
    def test_cli_full_lifecycle_and_eval(self):
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "demo_proj"
            res = runner.invoke(cli_main, ["--project-dir", str(pdir), "init", "demo_proj", "--backend", "dual_layer"])
            self.assertEqual(res.exit_code, 0, res.output)

            sample_txt = Path(tmp) / "input.txt"
            sample_txt.write_text("电网系统正常运行。因此城市供电保持稳定。除非发生极端雷暴导致主变电站跳闸。", encoding="utf-8")

            res = runner.invoke(cli_main, ["--project-dir", str(pdir), "parse", str(sample_txt), "--auto-complete", "--json"])
            self.assertEqual(res.exit_code, 0, res.output)
            parsed = json.loads(res.output)
            self.assertGreaterEqual(parsed["apply"]["added_propositions"], 3)

            res = runner.invoke(cli_main, ["--project-dir", str(pdir), "export", "--format", "prose"])
            self.assertEqual(res.exit_code, 0, res.output)
            self.assertIn("城市供电", res.output)

            res = runner.invoke(cli_main, ["--project-dir", str(pdir), "migrate", "--to", "unified"])
            self.assertEqual(res.exit_code, 0, res.output)

            res = runner.invoke(cli_main, ["--project-dir", str(pdir), "eval", "--json"])
            self.assertEqual(res.exit_code, 0, res.output)
            eval_data = json.loads(res.output)
            self.assertEqual(len(eval_data["cases"]), 4)
            self.assertIn("unified", eval_data["summary"]["by_backend"])
            self.assertIn("dual_layer", eval_data["summary"]["by_backend"])

            res = runner.invoke(cli_main, ["--project-dir", str(pdir), "llm", "test"])
            self.assertEqual(res.exit_code, 0, res.output)
            self.assertTrue(json.loads(res.output)["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
