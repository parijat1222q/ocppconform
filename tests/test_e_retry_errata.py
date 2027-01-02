"""The 2.1 retry cases run the scenario errata 2026-11 (6.2.23) rewrote.

The errata moved the retry onto the TransactionEvent sent when the EV suspends energy transfer:
step 1 is triggerReason SignedDataReceived, step 3 is triggerReason ChargingStateChanged with
chargingState SuspendedEVSE, and the retries are counted on that step-3 message.

The 2.1 cases ran the pre-errata scenario, because the branch that selects the rewritten one tested
the Part 6 edition number and a 2.1 run records none. These tests hold the scenario itself: the
checks that name the errata's literals are present in a 2.1 run, and the retry count is taken from
the step-3 messages rather than from every message the station sent after the suspend.
"""

from __future__ import annotations

import asyncio
import unittest

from ocppconform import runner21


def _case(case_id: str):
    return next(case for case in runner21.register_all() if case.id == case_id)


class TheErrattaRetryScenarioRunsFor21(unittest.TestCase):
    def test_the_case_checks_the_errata_literals(self) -> None:
        result = asyncio.run(runner21.SuiteRunner21(case_timeout=90).run_case(_case("TC_E_42_CS")))
        self.assertEqual("pass", result.status, [check.name for check in result.failed_checks])
        names = [check.name for check in result.checks]
        self.assertTrue(any("triggerReason ChargingStateChanged" in name for name in names), names)
        self.assertTrue(any("chargingState SuspendedEVSE" in name for name in names), names)
        self.assertTrue(any("the suspend scenario's step 1 event" in name for name in names), names)

    def test_the_selector_prefers_the_errata_for_a_21_run(self) -> None:
        from types import SimpleNamespace

        from ocppconform.cases.e_transactions import _errata_retry

        self.assertTrue(_errata_retry(SimpleNamespace(case=SimpleNamespace(protocol="2.1"), part6_edition=None)))
        self.assertTrue(_errata_retry(SimpleNamespace(case=SimpleNamespace(protocol="2.0.1"), part6_edition=4)))
        self.assertFalse(_errata_retry(SimpleNamespace(case=SimpleNamespace(protocol="2.0.1"), part6_edition=3)))
