"""Test benchmark scoring, not benchmark-generated product code."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

source = Path(__file__).resolve().parents[1] / "benchmark/run.py"
spec = importlib.util.spec_from_file_location("benchmark_run", source)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class BenchmarkTest(unittest.TestCase):
    def test_independent_acceptance_rejects_initial_fixture(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root) / "fixture"
            bench.make_fixture(work)
            self.assertFalse(bench.verify(work, "copy"))
            self.assertFalse(bench.verify(work, "bug"))
            self.assertFalse(bench.verify(work, "feature"))
            path = work / "src/editor.html"
            path.write_text(path.read_text().replace(">Save<", ">Export video<"))
            self.assertTrue(bench.verify(work, "copy"))
            path.write_text(path.read_text().replace("Clip editor", "Wrong"))
            self.assertFalse(bench.verify(work, "copy"))
            price = work / "src/price.js"
            price.write_text(price.read_text().replace("subtotal - discount", "Math.max(0, subtotal - discount)"))
            self.assertTrue(bench.verify(work, "bug"))

    def test_symlinked_temp_directory_accepts_known_correct_copy(self):
        # Simulate macOS /var -> /private/var: the verifier must allow the
        # real fixture path, rather than silently rejecting valid imports.
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            actual = root / "actual"
            actual.mkdir()
            alias = root / "alias"
            alias.symlink_to(actual, target_is_directory=True)
            work = alias / "fixture"
            bench.make_fixture(work)
            path = work / "src/editor.html"
            path.write_text(path.read_text().replace(">Save<", ">Export video<"))
            verification = bench.verify_details(work, "copy")
            self.assertEqual(verification, {"task_passed": True, "regression_passed": True,
                                           "verification_issue": None, "acceptance_passed": True})

    def test_usage_and_quality_gate(self):
        events = [
            {"type": "item.completed", "item": {"type": "command_execution", "command": "npm test"}},
            {"type": "item.completed", "item": {"type": "command_execution", "command": "npm test"}},
            {"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 500,
                                               "output_tokens": 200, "reasoning_output_tokens": 50}},
        ]
        metrics = bench.parse_events("\n".join(map(json.dumps, events)))
        self.assertEqual(metrics["repeated_test_commands"], 1)
        self.assertEqual(metrics["usage"]["input_tokens"], 1000)
        self.assertIsNone(bench.parse_events("{}")["usage"])
        a = {"task": "bug", "repetition": 1, "arm": "baseline", "operational": True,
             "acceptance_passed": True, "test_files_changed": [], "test_cases_added_estimate": 0,
             "seconds": 10, **metrics}
        b = {**a, "arm": "toolkit", "acceptance_passed": False,
             "usage": {"input_tokens": 600, "output_tokens": 100}}
        self.assertIsNone(bench.summary([a,b])["matched_token_delta_percent"])
        b["acceptance_passed"] = True
        self.assertAlmostEqual(bench.summary([a,b])["matched_token_delta_percent"], -41.67)
        b["verification_issue"] = "node-permission-or-option"
        self.assertEqual(bench.summary([a,b])["pairs"][0]["status"], "invalid")
        self.assertIsNone(bench.summary([a,b])["matched_token_delta_percent"])
        b["operational"] = False
        self.assertIsNone(bench.summary([a,b])["matched_token_delta_percent"])


if __name__ == "__main__":
    unittest.main()
