"""A station that declares one network slot breaks B09.FR.06, and that has to show red.

B09.FR.05 makes a station reject a SetNetworkProfile for a slot that is not in
NetworkConfigurationPriority.valuesList, so a case that installs a profile in a second slot needs
a station that offers one. B09.FR.06 requires at least two. Before this test the only trace of a
station that offers one was the case skipping, and a requirement that can only ever produce a skip
never shows a manufacturer a red - so the station count is asserted and a single-slot station
fails the case, with the requirement named.
"""

from __future__ import annotations

import asyncio
import unittest
from dataclasses import replace

from ocppconform.cases import all_cases
from ocppconform.cases21 import all_cases21
from ocppconform.cp import ChargePointConfig, ReferenceChargePoint
from ocppconform.runner import SuiteRunner

SLOT_CHECK = "B09.FR.06: the station declares at least two network configuration slots"


def station_with(*, slots: tuple[int, ...], priority: str):
    class Configured(ReferenceChargePoint):
        def __init__(self, config=None, faults=None):
            base = config or ChargePointConfig()
            super().__init__(
                replace(
                    base,
                    network_profile_slots=slots,
                    variables={
                        **base.variables,
                        ("OCPPCommCtrlr", "NetworkConfigurationPriority"): priority,
                    },
                ),
                faults,
            )

    return Configured


def run(case, station):
    class Runner(SuiteRunner):
        cp_class = station

    return asyncio.run(Runner(case_timeout=60).run_case(case))


def case_20(cases):
    return next(c for c in cases if c.id == "TC_A_20_CS")


class NetworkSlotCountTest(unittest.TestCase):
    def test_a_one_slot_station_fails_the_case_on_the_requirement(self):
        for cases, edition in ((all_cases(), "2.0.1"), (all_cases21(), "2.1")):
            with self.subTest(edition=edition):
                result = run(
                    case_20(cases), station_with(slots=(), priority="1")
                )
                self.assertEqual("fail", result.status)
                names = [check.name for check in result.failed_checks]
                self.assertIn(SLOT_CHECK, names)
                detail = next(c.detail for c in result.failed_checks if c.name == SLOT_CHECK)
                self.assertIn("'1'", detail)

    def test_a_two_slot_station_still_passes_the_case(self):
        for cases, edition in ((all_cases(), "2.0.1"), (all_cases21(), "2.1")):
            with self.subTest(edition=edition):
                result = run(case_20(cases), station_with(slots=(1, 20), priority="1,20"))
                self.assertEqual("pass", result.status, [c.name for c in result.failed_checks])

    def test_the_case_writes_the_slot_the_station_lists(self):
        # Not the suite's reserved slot: B09.FR.05 makes the station reject a slot it does not
        # list, so a case that writes one is testing the station's refusal instead of its subject.
        result = run(case_20(all_cases21()), station_with(slots=(1, 20), priority="1,20"))
        notes = " ".join(check.name for check in result.checks)
        self.assertIn("this case writes slot 20", notes)


if __name__ == "__main__":
    unittest.main()
