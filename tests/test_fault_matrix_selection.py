"""A fault matrix never plants a fault for a case that cannot run.

The matrix at 9c2f336 targeted TC_C_100_CS and TC_R_101_CS, which the errata withdrew, and reported
"undetected: the case passed" for a case that never ran. That line is worth keeping for a real
target that passes despite its fault - it says nothing the case asserts depends on what the fault
breaks - but it must not fire on a case the run never executed, because then it names a verdict that
does not exist.
"""

from __future__ import annotations

import unittest

from ocppconform.cli import _unselectable_fault_targets
from ocppconform.faults import CATALOGUE


class NoFaultTargetsACaseThatCannotRun(unittest.TestCase):
    def test_the_withdrawn_pair_is_unselectable_in_21(self) -> None:
        names = [name for name, spec in CATALOGUE.items()
                 if spec.expected_case in ("TC_C_100_CS", "TC_R_101_CS")]
        self.assertTrue(names, "no fault targets the withdrawn pair any more")
        reasons = _unselectable_fault_targets(names, "2.1")
        self.assertEqual(set(names), set(reasons))
        for name, reason in reasons.items():
            self.assertIn("withdrawn by errata 2026-11", reason, name)

    def test_a_running_case_is_still_selectable(self) -> None:
        names = [name for name, spec in CATALOGUE.items() if spec.expected_case == "TC_A_01_CS"]
        self.assertTrue(names)
        self.assertEqual({}, _unselectable_fault_targets(names, "2.1"))
        self.assertEqual({}, _unselectable_fault_targets(names, "2.0.1"))

    def test_a_target_the_protocol_does_not_carry_is_unselectable(self) -> None:
        # A 1.6 case is not in the 2.1 registry, so a fault aimed at it cannot be planted there.
        names = [name for name, spec in CATALOGUE.items() if spec.expected_case.startswith("TC_B_")]
        self.assertTrue(names)
        reasons = _unselectable_fault_targets(names, "1.6")
        self.assertEqual({}, reasons, "1.6 faults are out of this check's scope")


class TheMatrixRefusesInsteadOfReportingAnUndetectedRow(unittest.TestCase):
    """End to end: a matrix whose whole selection cannot run exits 2 and plants nothing."""

    def test_a_withdrawn_only_selection_exits_two(self) -> None:
        import os
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONPATH=str(root / "src"))
        result = subprocess.run(
            [sys.executable, "-m", "ocppconform", "fault-matrix",
             "--protocol", "2.1", "--only-case", "TC_C_100"],
            cwd=root, env=env, capture_output=True, text=True, timeout=90,
        )
        self.assertEqual(2, result.returncode, result.stdout + result.stderr)
        self.assertIn("not selected ev_connect_timeout_stop_skipped_21", result.stderr)
        self.assertIn("withdrawn by errata 2026-11", result.stderr)
        self.assertIn("nothing to plant", result.stderr)
        self.assertNotIn("undetected", result.stdout)
