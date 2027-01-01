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
import unittest

from ocppconform import runner21
from ocppconform.cases21 import all_cases21

#: The 2.1 cases in the load-sensitive class. TC_E_108_CS and TC_I_116_CS are the long
#: collect-window ones: one run of them is longer than every other case here put together,
#: and a collect window is exactly where a check that silently skips hides, so they are in.
CASES = (
    "TC_B_02_CS",
    "TC_B_03_CS",
    "TC_B_21_CS",
    "TC_B_24_CS",
    "TC_B_27_CS",
    "TC_B_101_CS",
    "TC_B_104_CS",
    "TC_E_108_CS",
    "TC_I_116_CS",
    "TC_K_125_CS",
    "TC_R_104_CS",
    "TC_N_105_CS",
    "TC_N_106_CS",
    "TC_N_108_CS",
    "TC_N_109_CS",
)


def _cases():
    registered = {case.id: case for case in all_cases21()}
    missing = [case_id for case_id in CASES if case_id not in registered]
    if missing:
        raise AssertionError(f"not in the 2.1 registry: {missing}")
    return [registered[case_id] for case_id in CASES]


def run_at(concurrency: int):
    async def main():
        runner = runner21.SuiteRunner21(case_timeout=90.0)
        return await runner.run_parallel(_cases(), concurrency)

    return asyncio.run(main())


class SameAssertionsUnderLoadTest(unittest.TestCase):
    def test_each_case_runs_the_same_assertion_names_at_concurrency_8_and_16(self) -> None:
        quiet = {result.case.id: result for result in run_at(8).cases}
        busy = {result.case.id: result for result in run_at(16).cases}
        for case_id in CASES:
            with self.subTest(case=case_id):
                q, b = quiet[case_id], busy[case_id]
                self.assertEqual("pass", q.status, f"{case_id} at concurrency 8: {q.status}")
                self.assertEqual("pass", b.status, f"{case_id} at concurrency 16: {b.status}")
                self.assertEqual(
                    [check.name for check in q.checks],
                    [check.name for check in b.checks],
                    f"{case_id} ran a different set of assertions under load",
                )


if __name__ == "__main__":
    unittest.main()
