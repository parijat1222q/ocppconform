"""The measurement script's own checks: a measurement that cannot say what it measured is worse
than none.

Each test here stands for a way the first version of ``scripts/measure.py`` reported a number it
had not measured:

- a 2.0.1 sample was drawn from the whole registry while the runner executed one edition's list,
  so a case outside that list was refused and its refusal scored as a catch;
- a catch was a red exit code, so a refusal, a crash and a detection were the same event;
- with no suite installed the script found no cases, measured nothing, and exited 0.

None of these need a case to run: they are properties of the selection and of the guard.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "measure.py"


def load_measure():
    spec = importlib.util.spec_from_file_location("ocppconform_measure", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MeasureScriptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.measure = load_measure()

    def test_every_fault_names_the_check_that_must_catch_it(self) -> None:
        for protocol in ("2.1", "2.0.1", "1.6"):
            with self.subTest(protocol=protocol):
                pairs = self.measure.cases_with_faults(protocol, 3)
                self.assertTrue(pairs, f"no case with a fault for {protocol}: nothing to measure")
                for case, fault, expected_check in pairs:
                    self.assertTrue(
                        expected_check, f"{case}'s fault {fault} names no check, so a red run proves nothing"
                    )

    def test_a_2_0_1_sample_is_one_editions_list(self) -> None:
        from ocppconform import coverage

        for edition in (3, 4):
            with self.subTest(edition=edition):
                pairs = self.measure.cases_with_faults("2.0.1", edition)
                self.assertTrue(pairs)
                allowed = coverage.edition_ids(edition)
                outside = sorted({case for case, _fault, _check in pairs if case not in allowed})
                self.assertEqual(outside, [], f"cases outside the Edition {edition} list: {outside}")

    def test_the_edition_filter_is_not_a_no_op(self) -> None:
        third = {case for case, _f, _c in self.measure.cases_with_faults("2.0.1", 3)}
        fourth = {case for case, _f, _c in self.measure.cases_with_faults("2.0.1", 4)}
        self.assertNotEqual(third, fourth, "the two editions hold the same faulted cases, so the filter did nothing")
        # A case only Edition 4 carries is the case the first version ran under Edition 3 and
        # counted as caught when the runner refused it.
        self.assertIn("TC_N_12_CS", fourth)
        self.assertNotIn("TC_N_12_CS", third)

    def test_no_cases_is_an_error_not_a_clean_zero(self) -> None:
        original = self.measure.cases_with_faults
        self.measure.cases_with_faults = lambda protocol, edition: []
        try:
            detection = self.measure.measure_detection(1, "2.1", [], 1, 3)
            self.assertEqual(detection["cases"], 0)
            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = self.measure.main(["--protocol", "2.1", "--sample", "1"])
        finally:
            self.measure.cases_with_faults = original
        self.assertEqual(code, 2, "an empty case list exited as if it had measured something")
        self.assertIn("nothing was measured", err.getvalue())

    def test_a_refusal_is_not_a_catch(self) -> None:
        """The catch rule is the check, so a run that produced no row for the case is a refusal."""
        rows = {}

        def fake_run(case, fault, protocol, edition, out_dir):
            return rows.get((case, fault))

        original = self.measure.run
        self.measure.run = fake_run
        original_pairs = self.measure.cases_with_faults
        self.measure.cases_with_faults = lambda protocol, edition: [("TC_X_01_CS", "a_fault", "the check")]
        try:
            detection = self.measure.measure_detection(0, "2.1", ["TC_X_01_CS"], 1, 3)
        finally:
            self.measure.run = original
            self.measure.cases_with_faults = original_pairs
        self.assertEqual(detection["detected"], 0)
        self.assertEqual(detection["refused"], ["TC_X_01_CS"])


if __name__ == "__main__":
    unittest.main()
