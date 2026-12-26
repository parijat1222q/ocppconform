"""A03.FR.25: a renewed certificate that is thrown away is reported as such.

The requirement has no case in either Part 6 edition, so TC_A_FR25_CS is the suite's own. It is
worth its own test because the behaviour it asserts is a station branch: the same validation
failure is an InvalidChargingStationCertificate when it is a first certificate (what TC_A_14_CS
asserts) and a DiscardedRenewedClientCertificate when the station already held one.
"""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from ocppconform import cli, runner21
from ocppconform.faults import build

DISCARD_ASSERTION = "a SecurityEventNotification with type DiscardedRenewedClientCertificate is sent"


def case_by_id(case_id: str):
    return next(case for case in runner21.register_all() if case.id == case_id)


class DiscardedRenewedCertificateTest(unittest.IsolatedAsyncioTestCase):
    async def test_the_renewal_is_discarded_and_reported(self) -> None:
        case = case_by_id("TC_A_FR25_CS")
        result = await runner21.SuiteRunner21(case_timeout=60).run_case(case)
        self.assertEqual(
            "pass", result.status, [check.name for check in result.checks if not check.ok]
        )

    async def test_the_fault_fails_exactly_the_discard_assertion(self) -> None:
        case = case_by_id("TC_A_FR25_CS")
        result = await runner21.SuiteRunner21(
            case_timeout=60, faults=build(["suppress_discarded_renewed_event"])
        ).run_case(case)
        self.assertEqual("fail", result.status)
        self.assertEqual(
            [DISCARD_ASSERTION], [check.name for check in result.checks if not check.ok]
        )

    async def test_a_first_certificate_that_fails_is_not_a_discard(self) -> None:
        """TC_A_14_CS is the same rejection with nothing to discard, so the fault leaves it alone."""
        case = case_by_id("TC_A_14_CS")
        result = await runner21.SuiteRunner21(
            case_timeout=60, faults=build(["suppress_discarded_renewed_event"])
        ).run_case(case)
        self.assertEqual(
            "pass", result.status, [check.name for check in result.checks if not check.ok]
        )

    async def test_the_old_certificate_is_still_the_one_in_use(self) -> None:
        """The point of a discard: the renewal does not replace what the station was using."""
        case = case_by_id("TC_A_FR25_CS")
        result = await runner21.SuiteRunner21(case_timeout=60).run_case(case)
        kept = [check for check in result.checks if check.name ==
                "the discarded renewal did not replace the certificate the station was using"]
        self.assertEqual(1, len(kept))
        self.assertTrue(kept[0].ok, kept[0].detail)


class FaultSelectionTest(unittest.TestCase):
    def test_a_fault_only_a_2_1_case_declares_can_be_selected(self) -> None:
        """The 2.1 case modules were imported after the faults were resolved, so a fault that only
        a 2.1 case declares was 'unknown' for every 2.1 run."""
        with tempfile.TemporaryDirectory() as tmp:
            code = cli.main(
                [
                    "run", "--protocol", "2.1", "--case", "TC_A_FR25_CS",
                    "--fault", "suppress_discarded_renewed_event", "--quiet", "--out", tmp,
                ]
            )
            report = json.loads((pathlib.Path(tmp) / "suite.json").read_text(encoding="utf-8"))
        # A run whose case fails exits 1; the point here is that the fault was accepted and applied
        # at all. An unknown fault exits 2 with no report.
        self.assertEqual(1, code)
        failed = [
            check["name"]
            for case in report["cases"]
            for check in case["checks"]
            if not check["ok"]
        ]
        self.assertEqual([DISCARD_ASSERTION], failed)


if __name__ == "__main__":
    unittest.main()
