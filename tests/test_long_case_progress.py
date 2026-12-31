"""A long case says it is running, so silence in the log is not read as a hang.

TC_I_116_CS and TC_I_119_CS each watch a real sixty-second cost window and declare a
200-second budget. In a terminal the run went quiet for two minutes in the middle, which a
customer reads as a hang even though the budget is enforced and named when it is hit.
"""

import contextlib
import io
import unittest

from ocppconform.case import Case
from ocppconform.cli import _print_case
from ocppconform.runner import LONG_CASE_SECONDS, CaseResult, announce_long_case


def _case(timeout: float | None = None) -> Case:
    return Case(
        id="TC_I_116_CS", title="a long case", part6="Part 6", purpose="to take its time",
        run=lambda ctx: None, block="I", timeout=timeout,
    )


class LongCaseProgressTest(unittest.TestCase):
    def _announce(self, budget: float) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            announce_long_case(_case(), budget, on_case=lambda result: None)
        return out.getvalue()

    def test_a_long_case_names_itself_and_its_budget_before_it_starts(self) -> None:
        text = self._announce(200.0)
        self.assertIn("TC_I_116_CS", text)
        self.assertIn("budget 200s", text)

    def test_a_short_case_stays_quiet(self) -> None:
        self.assertEqual("", self._announce(LONG_CASE_SECONDS))

    def test_quiet_runs_stay_quiet(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            announce_long_case(_case(), 200.0, on_case=None)
        self.assertEqual("", out.getvalue())

    def test_a_long_case_says_how_long_it_took(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            _print_case(CaseResult(case=_case(), status="pass", duration_s=84.2))
        self.assertIn("finished in 84.2s", out.getvalue())

    def test_a_short_case_prints_no_duration(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            _print_case(CaseResult(case=_case(), status="pass", duration_s=1.5))
        self.assertNotIn("finished in", out.getvalue())
