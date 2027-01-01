"""A case must read the premise its table declares.

`docs/CASE-PREMISE-SWEEP.md` says a case that declares a device premise must read it, and a
station that does not implement the feature is a station the table does not reach: the case
skips with the device's own answer instead of judging it. Four families declare such a premise
and, before this sweep, every one of them judged a station it was not written for.

The check is a run, not a source scan. A source scan here is easy to fool - the 2.1 cases are
thin wrappers over the 2.0.1 bodies, and `inspect.getsource` on a decorated case returns its
decorator block - so this runs every case that declares a premise against a station that does
not have the capability and requires each one to skip with the device-prerequisite marker, then
runs the same cases against the reference station and requires none of them to skip. A case
added tomorrow without the read fails here.

The last class covers the other way a premise goes unread: the station *refuses* the question.
A CALLERROR is not an answer about the feature, and reporting it as "the device does not support
this" would turn a problem in the run into a fact about the device and hide it behind a skip.
"""

from __future__ import annotations

import asyncio
import unittest

from ocppconform import runner
from ocppconform import runner21
from ocppconform.cases import _common as common
from ocppconform.cases import all_cases
from ocppconform.cases21 import all_cases21
from ocppconform.case import CaseSkipped

MARKER = "device prerequisite not met"
UNCHECKED = "premise could not be checked"

#: (label, premise the cases declare, component to remove, variable to set false, protocols)
#:
#: The tariff and smart-charging feature families exist only in the 2.1 tree: the 2.0.1 tables
#: that would declare them are not written yet, so there is nothing there to guard.
FAMILIES = (
    ("monitoring", "the station implements device model monitoring", "MonitoringCtrlr", None, ("2.0.1", "2.1")),
    (
        "reservation-available",
        "the station implements ReservationCtrlr with ReservationAvailable true",
        "ReservationCtrlr",
        None,
        ("2.0.1", "2.1"),
    ),
    (
        "reservation-non-evse-specific",
        "ReservationNonEvseSpecific is true",
        None,
        ("ReservationCtrlr", "NonEvseSpecific"),
        ("2.0.1", "2.1"),
    ),
    (
        "local-authorization-list",
        "the station implements the Local Authorization List",
        "LocalAuthListCtrlr",
        None,
        ("2.0.1", "2.1"),
    ),
    (
        "tariff-enabled",
        "TariffCostCtrlr.Enabled[Tariff] is true",
        "TariffCostCtrlr",
        None,
        ("2.1",),
    ),
    (
        "randomized-delay",
        "SmartChargingCtrlr.SupportsFeature[RandomizedDelay] is true",
        None,
        ("SmartChargingCtrlr", "SupportsFeature[RandomizedDelay]"),
        ("2.1",),
    ),
    (
        "dynamic-profiles",
        "SmartChargingCtrlr.SupportsFeature[DynamicProfiles] is true",
        None,
        ("SmartChargingCtrlr", "SupportsFeature[DynamicProfiles]"),
        ("2.1",),
    ),
)


def _station(base, component, variable):
    """A station of the same class, without the capability the family is written for."""

    class WithoutCapability(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            if component:
                for key in [
                    key for key in self.device_model._entries if key.component.name == component
                ]:
                    del self.device_model._entries[key]
            if variable:
                name, _, instance = variable[1].partition("[")
                self.device_model.set_value(
                    variable[0], name, "false", instance.rstrip("]") or None
                )

    return WithoutCapability


def _run(runner_class, cases):
    async def main():
        return await runner_class(case_timeout=60.0).run_parallel(cases, 8)

    return asyncio.run(main())


def _declaring(registry, premise):
    return [case for case in registry if case.preconditions.strip() == premise]


class TheDeclaredPremiseIsReadTest(unittest.TestCase):
    def test_every_case_declaring_a_premise_skips_on_a_station_without_it(self) -> None:
        for label, premise, component, variable, trees in FAMILIES:
            for protocol, registry, base in (
                ("2.0.1", all_cases(), runner.SuiteRunner),
                ("2.1", all_cases21(), runner21.SuiteRunner21),
            ):
                if protocol not in trees:
                    continue
                cases = _declaring(registry, premise)
                self.assertTrue(cases, f"no {protocol} case declares the {label} premise any more")
                runner_class = type(f"Without_{label}", (base,), {"cp_class": _station(base.cp_class, component, variable)})
                result = _run(runner_class, cases)
                for case in result.cases:
                    with self.subTest(family=label, protocol=protocol, case=case.case.id):
                        self.assertEqual(
                            "skip",
                            case.status,
                            f"{protocol} {case.case.id} judged a station that does not have the "
                            f"capability its table declares: {case.status} {case.error or ''}",
                        )
                        self.assertIn(MARKER, case.error or "", "the skip does not carry the premise marker")

    def test_every_case_declaring_a_premise_still_judges_a_station_with_it(self) -> None:
        for label, premise, _component, _variable, trees in FAMILIES:
            for protocol, registry, runner_class in (
                ("2.0.1", all_cases(), runner.SuiteRunner),
                ("2.1", all_cases21(), runner21.SuiteRunner21),
            ):
                if protocol not in trees:
                    continue
                cases = _declaring(registry, premise)
                self.assertTrue(
                    cases, f"no {protocol} case declares the {label} premise any more"
                )
                result = _run(runner_class, cases)
                for case in result.cases:
                    with self.subTest(family=label, protocol=protocol, case=case.case.id):
                        self.assertNotEqual(
                            "skip",
                            case.status,
                            "the premise guard turned a case on a station that has the capability "
                            f"into a skip: {case.error or ''}",
                        )


class _RefusingStation:
    """A context whose station refuses GetVariables, the way an unregistered one does."""

    def __init__(self, *, refusals=99):
        self.sent = 0
        self.refusals = refusals
        self.cp = type("CP", (), {"registration_status": "Accepted"})()

    async def send(self, action, payload, *, timeout=5.0):
        self.sent += 1
        if self.sent > self.refusals:
            return {
                "getVariableResult": [
                    {"attributeStatus": "Accepted", "attributeValue": "true"}
                ]
            }
        return {"__error__": "SecurityError", "__description__": "Charging station is not registered"}

    async def wait_until(self, done, timeout=5.0, interval=0.05):
        return done()


class APremiseThatCannotBeReadTest(unittest.TestCase):
    def test_a_refused_question_is_not_reported_as_a_missing_capability(self) -> None:
        ctx = _RefusingStation()
        with self.assertRaises(CaseSkipped) as caught:
            asyncio.run(
                common.require_capability(
                    ctx, "ReservationCtrlr", "Available", marker=common.DEVICE_PREREQUISITE
                )
            )
        reason = str(caught.exception)
        self.assertIn(UNCHECKED, reason)
        self.assertNotIn(MARKER, reason, "a refused question was reported as a missing capability")
        self.assertIn("SecurityError", reason)
        self.assertEqual(2, ctx.sent, "the read was not retried once before giving up")

    def test_a_retry_that_is_answered_reads_the_capability(self) -> None:
        ctx = _RefusingStation(refusals=1)
        value = asyncio.run(common.require_capability(ctx, "ReservationCtrlr", "Available"))
        self.assertEqual("true", value)
        self.assertEqual(2, ctx.sent, "the refused read was not retried")


if __name__ == "__main__":
    unittest.main()
