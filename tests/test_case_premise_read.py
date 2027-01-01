"""A case must read the premise its table declares.

`docs/CASE-PREMISE-SWEEP.md` says a test fails when a case declares a device premise without
reading it. There was no such test, and two N-block cases declared "the station implements
device model monitoring" without reading it: `TC_N_38_CS` through the shared 2.0.1 body, and
`TC_N_17_CS` in its own 2.1-only body. A station with no monitoring was judged on requirements
that do not reach it, which is a false pass with a report behind it.

The check is a run, not a source scan. A source scan here is easy to fool - the 2.1 cases are
thin wrappers over the 2.0.1 bodies, and `inspect.getsource` on a decorated case returns its
decorator block - so this runs every case that declares the premise against a station whose
device model has no `MonitoringCtrlr` at all and requires each one to skip with the
device-prerequisite marker, then runs the same cases against the reference station and
requires none of them to skip. A case added tomorrow without the read fails here.
"""

from __future__ import annotations

import asyncio
import unittest

from ocppconform import runner
from ocppconform import runner21
from ocppconform.cases import all_cases
from ocppconform.cases21 import all_cases21

PREMISE = "the station implements device model monitoring"
MARKER = "device prerequisite not met"


def _without_monitoring(base):
    """A station of the same class, with every MonitoringCtrlr variable removed."""

    class NoMonitoringStation(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            for key in [key for key in self.device_model._entries if key.component.name == "MonitoringCtrlr"]:
                del self.device_model._entries[key]

    return NoMonitoringStation


class _Without201(runner.SuiteRunner):
    cp_class = _without_monitoring(runner.SuiteRunner.cp_class)


class _Without21(runner21.SuiteRunner21):
    cp_class = _without_monitoring(runner21.SuiteRunner21.cp_class)


def _run(runner_class, cases):
    async def main():
        return await runner_class(case_timeout=60.0).run_parallel(cases, 8)

    return asyncio.run(main())


def _declaring(registry):
    return [case for case in registry if case.preconditions.strip() == PREMISE]


class TheDeclaredPremiseIsReadTest(unittest.TestCase):
    def test_every_case_declaring_the_premise_skips_on_a_station_without_it(self) -> None:
        for protocol, cases, runner_class in (
            ("2.0.1", _declaring(all_cases()), _Without201),
            ("2.1", _declaring(all_cases21()), _Without21),
        ):
            self.assertTrue(cases, f"no {protocol} case declares the premise any more")
            result = _run(runner_class, cases)
            for case in result.cases:
                with self.subTest(protocol=protocol, case=case.case.id):
                    self.assertEqual(
                        "skip",
                        case.status,
                        f"{protocol} {case.case.id} judged a station that does not implement device "
                        f"model monitoring: {case.status} {case.error or ''}",
                    )
                    self.assertIn(MARKER, case.error or "", "the skip does not carry the premise marker")
                    self.assertIn(
                        "MonitoringCtrlr", case.error or "", "the skip does not name the variable"
                    )

    def test_every_case_declaring_the_premise_still_judges_a_station_with_it(self) -> None:
        for protocol, cases, runner_class in (
            ("2.0.1", _declaring(all_cases()), runner.SuiteRunner),
            ("2.1", _declaring(all_cases21()), runner21.SuiteRunner21),
        ):
            result = _run(runner_class, cases)
            for case in result.cases:
                with self.subTest(protocol=protocol, case=case.case.id):
                    self.assertNotEqual(
                        "skip",
                        case.status,
                        "the premise guard turned a case on a station that has the capability into a "
                        f"skip: {case.error or ''}",
                    )


if __name__ == "__main__":
    unittest.main()
