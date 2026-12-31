"""The scoped matrix's selection rule, which decides what a push run actually proves."""

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fault_matrix_scoped as scoped  # noqa: E402


class SelectionTest(unittest.TestCase):
    def _select(self, changed, protocol="2.0.1"):
        original = scoped._changed
        scoped._changed = lambda base: changed
        try:
            return scoped.select(protocol, "base", 25)
        finally:
            scoped._changed = original

    def test_a_case_file_selects_its_faults_and_says_what_it_left(self):
        chosen, notes, case_files = self._select(["src/ocppconform/cases/k_charging_profiles.py"])
        self.assertTrue(case_files)
        self.assertIn("remote_start_with_profile_rejected", chosen)

    def test_a_shared_case_helper_says_the_dispatch_is_the_verdict(self):
        # A helper declares no case id, so matching by case id cannot see that it moves cases.
        chosen, notes, _ = self._select(["src/ocppconform/cases/_common.py"])
        self.assertTrue(
            any("shared case helper" in note for note in notes),
            f"a helper change must say the dispatch is the verdict; notes were {notes}",
        )

class CaughtTest(unittest.TestCase):
    """What the matrix counts as the fault being caught, and what it refuses to count."""

    def test_a_station_lost_case_that_failed_the_declared_check_counts(self):
        from ocppconform.cli import _fault_caught

        self.assertTrue(
            _fault_caught("station_lost", ["SetVariablesResponse.attributeStatus is Rejected for the "
                                           "security profile 3 slot"], "SetVariablesResponse.attributeStatus is Rejected")
        )

    def test_a_station_lost_case_that_did_not_fail_the_declared_check_does_not_count(self):
        from ocppconform.cli import _fault_caught

        self.assertFalse(_fault_caught("station_lost", ["some other check"], "the declared check"))

    def test_a_pass_never_counts(self):
        from ocppconform.cli import _fault_caught

        self.assertFalse(_fault_caught("pass", [], "the declared check"))

    def test_a_skip_never_counts(self):
        from ocppconform.cli import _fault_caught

        self.assertFalse(_fault_caught("skip", ["the declared check"], "the declared check"))

    def test_both_matrices_ask_the_same_question(self):
        # The scoped script had its own copy of the predicate and the day the answer changed in
        # cli.py alone, the scoped job went on printing "the case passed" about a case whose
        # declared check had just failed. The predicate is one function now, and both call it.
        import pathlib as _p

        root = _p.Path(__file__).resolve().parent.parent
        for path in (root / "src/ocppconform/cli.py", root / "scripts/fault_matrix_scoped.py"):
            source = path.read_text()
            self.assertIn("fault_caught", source, f"{path} does not use the shared predicate")
            self.assertNotIn('caught = bool(expected) and expected.status in', source,
                             f"{path} still answers the question itself")
