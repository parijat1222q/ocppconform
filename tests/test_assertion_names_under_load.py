"""A case must run the same assertions however busy the run is.

A check that reads a list before the message it is about has arrived does not fail: it
silently does not run, so the suite reports one assertion fewer and still a pass. That is
how TC_B_03_CS's schema check for the startup SecurityEventNotification disappeared at
concurrency 16 (9444 assertions) while the same commit reported 9445 at concurrency 8 and
both runs were green.

This runs the 2.1 cases whose reads were fixed to wait for the message they are about, at
concurrency 8 and again at 16, and compares the assertion names each case ran. It is those
cases rather than the whole suite because the whole suite twice is minutes of wall clock,
and these are the cases whose reads depend on a message arriving.
"""

from __future__ import annotations

import asyncio
import os
import unittest

from ocppconform import runner21
from ocppconform.cases21 import all_cases21

#: The 2.1 cases in the load-sensitive class that are cheap enough for every push: one run of
#: the pair below takes about fifty seconds.
CASES = (
    "TC_B_02_CS",
    "TC_B_03_CS",
    "TC_B_21_CS",
    "TC_B_24_CS",
    "TC_B_27_CS",
    "TC_B_101_CS",
    "TC_B_104_CS",
    "TC_K_125_CS",
    "TC_R_104_CS",
    "TC_N_105_CS",
    "TC_N_106_CS",
    "TC_N_108_CS",
    "TC_N_109_CS",
)

#: The long collect-window cases. A collect window is exactly where a check that silently skips
#: hides, so they belong in this test - but one run of them is longer than every case above put
#: together (TC_I_116_CS waits out two sixty-five second windows), and the every-push job has a
#: wall to stay inside. They run in the slow job, which sets OCPPCONFORM_SLOW=1.
LONG_CASES = ("TC_E_108_CS", "TC_I_116_CS")


def _cases(case_ids):
    registered = {case.id: case for case in all_cases21()}
    missing = [case_id for case_id in case_ids if case_id not in registered]
    if missing:
        raise AssertionError(f"not in the 2.1 registry: {missing}")
    return [registered[case_id] for case_id in case_ids]


def run_at(concurrency: int, case_ids=CASES):
    async def main():
        runner = runner21.SuiteRunner21(case_timeout=90.0)
        return await runner.run_parallel(_cases(case_ids), concurrency)

    return asyncio.run(main())


class SameAssertionsUnderLoadTest(unittest.TestCase):
    def assert_same_assertions(self, case_ids) -> None:
        quiet = {result.case.id: result for result in run_at(8, case_ids).cases}
        busy = {result.case.id: result for result in run_at(16, case_ids).cases}
        for case_id in case_ids:
            with self.subTest(case=case_id):
                q, b = quiet[case_id], busy[case_id]
                self.assertEqual("pass", q.status, f"{case_id} at concurrency 8: {q.status}")
                self.assertEqual("pass", b.status, f"{case_id} at concurrency 16: {b.status}")
                self.assertEqual(
                    [check.name for check in q.checks],
                    [check.name for check in b.checks],
                    f"{case_id} ran a different set of assertions under load",
                )

    def test_each_case_runs_the_same_assertion_names_at_concurrency_8_and_16(self) -> None:
        self.assert_same_assertions(CASES)

    @unittest.skipUnless(
        os.environ.get("OCPPCONFORM_SLOW") == "1",
        "the long collect-window cases: four minutes on a quiet machine; set OCPPCONFORM_SLOW=1 "
        "to run them",
    )
    def test_the_long_collect_window_cases_run_the_same_assertion_names(self) -> None:
        self.assert_same_assertions(LONG_CASES)


if __name__ == "__main__":
    unittest.main()
