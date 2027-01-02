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


class TheScopedPushJobAsksTheSameQuestion(unittest.TestCase):
    """The push job's selection goes through the same predicate as the full matrix.

    The push job at head 49e38562 chose ev_connect_timeout_stop_skipped_21, whose expected case is
    TC_C_100_CS, and went red with "undetected: the case passed" for a case the errata withdrew and
    the runner skips. The predicate that refuses that pairing lived inside the fault-matrix command;
    this job built its list straight from the catalogue and never asked it.
    """

    def _script(self):
        import importlib.util
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location(
            "fault_matrix_scoped", root / "scripts" / "fault_matrix_scoped.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_a_withdrawn_fault_is_never_chosen_by_the_push_selection(self) -> None:
        module = self._script()
        # A commit that touched the module the withdrawn case is declared in, which is what the
        # push job saw.
        module._changed = lambda base: ["src/ocppconform/cases21/c_authorization.py"]
        chosen, notes, _ = module.select("2.1", "unused", 100000)
        self.assertTrue(chosen, "the selection found nothing at all")
        self.assertEqual({}, _unselectable_fault_targets(chosen, "2.1"))
        self.assertNotIn("ev_connect_timeout_stop_skipped_21", chosen)
        self.assertTrue(
            any("not selected ev_connect_timeout_stop_skipped_21" in note for note in notes),
            notes,
        )

    def test_the_cap_fills_with_faults_that_can_run(self) -> None:
        module = self._script()
        module._changed = lambda base: ["src/ocppconform/cases21/c_authorization.py"]
        chosen, _, _ = module.select("2.1", "unused", 5)
        self.assertEqual(5, len(chosen))
        self.assertEqual({}, _unselectable_fault_targets(chosen, "2.1"))
