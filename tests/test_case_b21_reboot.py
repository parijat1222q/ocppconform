"""TC_B_21_CS accepts both reboot moments errata 2026-11 (6.2.3, page 57) allows.

The station may reboot once the transaction has ended, or - where the transaction can end before
the cable is disconnected - once the cable is disconnected. The reference station can be told to
take either path; the case has to judge both by the status each one leaves, Occupied after the
transaction and Available after the cable.
"""

from __future__ import annotations

import asyncio
import unittest

from ocppconform import runner21
from ocppconform.faults import Faults


def _case(case_id: str):
    return next(case for case in runner21.register_all() if case.id == case_id)


class TheRebootMomentIsConditional(unittest.TestCase):
    def test_a_station_that_waits_for_the_cable_is_accepted(self) -> None:
        case = _case("TC_B_21_CS")
        runner = runner21.SuiteRunner21(
            case_timeout=90, faults=Faults(frozenset({"reset_on_idle_waits_for_cable"}))
        )
        result = asyncio.run(runner.run_case(case))
        self.assertEqual("pass", result.status, [c.name for c in result.failed_checks])
        names = [check.name for check in result.checks]
        self.assertTrue(
            any("after the cable was disconnected" in name for name in names),
            "the case did not take the second path the errata allows",
        )
        self.assertTrue(
            any("reported Available because the station rebooted after the cable" in name for name in names),
            names,
        )

    def test_the_default_station_still_takes_the_first_path(self) -> None:
        case = _case("TC_B_21_CS")
        result = asyncio.run(runner21.SuiteRunner21(case_timeout=90).run_case(case))
        self.assertEqual("pass", result.status)
        self.assertTrue(
            any("after the transaction ended" in check.name for check in result.checks),
            [check.name for check in result.checks],
        )
