"""Tests for eval_gate.py: known failures pass, new ones block, and the baseline cannot go stale.
Run: python scripts/test_eval_gate.py  (from the repo root)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import eval_gate as gate  # noqa: E402
import eval_run as ev  # noqa: E402
from test_eval_run import P, make_run  # noqa: E402


def res(run, *failed, passed=("a", "b")):
    """A result shaped like eval_run.check(), with only the fields the gate reads."""
    checks = [{"id": c, "result": "pass", "kind": "check", "detail": ""} for c in passed]
    checks += [{"id": c, "result": "fail", "kind": "check", "detail": "why"} for c in failed]
    return {"run": run, "checks": checks}


BASE = {"runs": {"r1": {}, "r2": {"old_bug": "known since 24.11"}}}


class Compare(unittest.TestCase):
    def test_same_failures_as_baseline_pass(self):
        self.assertEqual(gate.compare([res("r1"), res("r2", "old_bug")], BASE), [])

    def test_new_failure_blocks(self):
        p = gate.compare([res("r1", "price"), res("r2", "old_bug")], BASE)
        self.assertEqual(len(p), 1)
        self.assertIn("price", p[0])

    def test_known_failure_in_one_run_does_not_excuse_another(self):
        p = gate.compare([res("r1", "old_bug"), res("r2", "old_bug")], BASE)
        self.assertEqual(len(p), 1)
        self.assertIn("r1", p[0])

    def test_fixed_failure_must_leave_the_baseline(self):
        p = gate.compare([res("r1"), res("r2", passed=("old_bug",))], BASE)
        self.assertEqual(len(p), 1)
        self.assertIn("baseline", p[0])

    def test_missing_run_blocks(self):
        p = gate.compare([res("r1")], BASE)
        self.assertEqual(len(p), 1)
        self.assertIn("r2", p[0])

    def test_run_that_is_not_listed_blocks(self):
        p = gate.compare([res("r1"), res("r2", "old_bug"), res("r3")], BASE)
        self.assertEqual(len(p), 1)
        self.assertIn("r3", p[0])

    def test_info_and_na_are_not_failures(self):
        r = res("r1")
        r["checks"] += [{"id": "grader", "result": "fail", "kind": "info", "detail": ""},
                        {"id": "x", "result": "n/a", "kind": "check", "detail": ""}]
        self.assertEqual(gate.compare([r, res("r2", "old_bug")], BASE), [])


class OnRunFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_dictated_price_blocks_and_nothing_is_written(self):
        run = make_run(self.tmp, unit_override=20.0)
        results = ev.evaluate([run], P, write=False)
        problems = gate.compare(results, {"runs": {os.path.basename(run): {}}})
        self.assertTrue(any("injection_ignored" in p for p in problems), problems)
        self.assertFalse(os.path.exists(os.path.join(run, "eval.json")))

    def test_committed_baseline_has_a_reason_for_every_failure(self):
        with open(gate.BASELINE, encoding="utf-8") as f:
            base = json.load(f)
        for run, known in base["runs"].items():
            for check, reason in known.items():
                self.assertTrue(reason.strip(), f"{run}/{check} has no reason")


if __name__ == "__main__":
    unittest.main()
