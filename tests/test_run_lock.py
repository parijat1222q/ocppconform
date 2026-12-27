"""One suite run at a time, refused by name instead of by a port collision.

The suite binds fixed ports - the tests use 9475 to 9531 and the reference CSMS defaults to
9000 - so a second run does not fail cleanly. On 27 Dec it happened twice: once one full-suite
run died with "address already in use" in test_listener_handover, and once two fault-matrix
runs hung instead of finishing. Both times the cost was a red nobody could read, in a run that
had nothing to do with the code being tested.

The lock is a file in the system temp directory holding the pid, the start time and what the
run is. A second run refuses with that information. A lock whose process is gone is taken over,
because a killed run must not lock the suite out.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ocppconform import ports
from ocppconform.ports import RUN_LOCK, RunInProgress, one_run_at_a_time


class OneRunAtATimeTest(unittest.TestCase):
    def setUp(self) -> None:
        if RUN_LOCK.exists():
            RUN_LOCK.unlink()

    def tearDown(self) -> None:
        if RUN_LOCK.exists():
            RUN_LOCK.unlink()

    def test_a_second_run_is_refused_and_names_the_holder_and_the_ports(self) -> None:
        with one_run_at_a_time("fault-matrix run"):
            with self.assertRaises(RunInProgress) as raised:
                with one_run_at_a_time("suite run"):
                    self.fail("a second run was allowed")
        message = str(raised.exception)
        self.assertIn(f"pid {os.getpid()}", message)
        self.assertIn("fault-matrix run", message)
        self.assertIn("9475-9531", message)

    def test_the_lock_is_released_when_the_body_raises(self) -> None:
        with self.assertRaises(ValueError):
            with one_run_at_a_time("suite run"):
                raise ValueError("the case blew up")
        self.assertFalse(RUN_LOCK.exists(), "a failed run left the suite locked out")

    def test_a_lock_whose_process_is_gone_is_taken_over(self) -> None:
        # A pid that cannot be alive: the kernel's pid space here is far below this.
        RUN_LOCK.write_text("999999\n2026-12-27 00:00:00\nsuite run\n")
        with one_run_at_a_time("suite run"):
            self.assertTrue(RUN_LOCK.exists())
        self.assertFalse(RUN_LOCK.exists())

    def test_a_read_only_command_is_not_blocked(self) -> None:
        """`ocppconform list` binds nothing, so a run must not make the CLI unreadable."""
        with one_run_at_a_time("suite run"):
            finished = subprocess.run(
                [sys.executable, "-c", "from ocppconform.cli import main; raise SystemExit(main(['list', '--protocol', '2.1']))"],
                capture_output=True,
                text=True,
                cwd=str(Path(__file__).resolve().parents[1]),
                env={**os.environ, "PYTHONPATH": "src:scripts"},
            )
        self.assertEqual(0, finished.returncode, finished.stderr[-400:])

    def test_the_command_that_binds_ports_is_refused_by_the_cli(self) -> None:
        with one_run_at_a_time("suite run"):
            finished = subprocess.run(
                [sys.executable, "-c", "from ocppconform.cli import main; raise SystemExit(main(['run', '--protocol', '2.1', '--case', 'TC_B_15_CS', '--out', '/tmp/lock-cli', '--quiet']))"],
                capture_output=True,
                text=True,
                cwd=str(Path(__file__).resolve().parents[1]),
                env={**os.environ, "PYTHONPATH": "src:scripts"},
            )
        self.assertEqual(2, finished.returncode, finished.stdout[-400:])
        self.assertIn("already running", finished.stderr)
        self.assertIn("9475-9531", finished.stderr)


if __name__ == "__main__":
    unittest.main()
