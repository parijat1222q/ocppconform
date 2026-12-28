"""flake.py measures a rate, and a measurement that lies is worse than none.

Two tests of the measuring instrument itself: a test that always passes reads as 0 failures, and a
test that always fails reads as 100% with the failing check named. The second is the one that
matters, because "it passed when I ran it" is exactly the report this script exists to replace.
"""

import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FLAKE = ROOT / "scripts" / "flake.py"


#: The targets live in tests/flake_target.py, whose name keeps discovery from importing a test
#: that is meant to fail.
PASSING = "tests.flake_target.AlwaysPasses.test_ok"
FAILING = "tests.flake_target.AlwaysFails.test_broken"


def run_flake(test: str, runs: int = 2):
    completed = subprocess.run(
        [sys.executable, str(FLAKE), "--test", test, "--runs", str(runs), "--json"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    body = completed.stdout
    start = body.index("{")
    return json.loads(body[start:]), completed.returncode


class FlakeMeasurementTest(unittest.TestCase):
    def test_a_passing_test_reads_as_no_failures(self):
        summary, code = run_flake(PASSING, runs=2)
        self.assertEqual(code, 0)
        self.assertEqual(summary["runs"], 2)
        self.assertEqual(summary["failures"], 0)
        self.assertEqual(summary["failure_rate_percent"], 0.0)

    def test_a_failing_test_reads_as_a_hundred_percent_with_its_check_named(self):
        summary, code = run_flake(FAILING, runs=2)
        self.assertEqual(code, 0, "a measurement is not a verdict, so the exit stays 0")
        self.assertEqual(summary["failures"], 2)
        self.assertEqual(summary["failure_rate_percent"], 100.0)
        self.assertTrue(summary["failed_checks"], "the failing test must be named")
        self.assertIn("test_broken", summary["failed_checks"][0])

    def test_strict_turns_a_failure_into_a_non_zero_exit(self):
        completed = subprocess.run(
            [
                sys.executable,
                str(FLAKE),
                "--test",
                FAILING,
                "--runs",
                "1",
                "--strict",
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(completed.returncode, 1)


if __name__ == "__main__":
    unittest.main()
