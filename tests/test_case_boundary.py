"""What each case started from, and why the two state-keeping cases need it.

TC_B_107_CS adds and removes a slot in NetworkConfigurationPriority, and TC_C_18_CS
depends on the authorization-cache settings and on StopTxOnInvalidId and
MaxEnergyOnInvalidId. Both assert on state a station keeps, so both declare the
configuration they need rather than inheriting whatever the case before them left.

The run now records the boundary each case started from. These tests hold two things:
the record is there for a case that ran, and the declaration it rests on is not
vacuous - the values those two cases set differ from the station's defaults, so a run
without the boundary would be measuring a different starting state.
"""

from __future__ import annotations

import asyncio
import unittest
from dataclasses import replace

from ocppconform import runner21
from ocppconform.cp import ChargePointConfig


def _case(case_id: str):
    """The case from the 2.1 registry, which is where the two state-keeping cases live."""
    return next(case for case in runner21.register_all() if case.id == case_id)


class TheBoundaryIsRecorded(unittest.TestCase):
    def test_a_case_that_ran_records_the_station_it_started_from(self) -> None:
        case = _case("TC_B_107_CS")
        result = asyncio.run(runner21.SuiteRunner21(case_timeout=90).run_case(case))
        self.assertEqual("pass", result.status)
        self.assertIsNotNone(result.boundary, "the run recorded no boundary for a case that ran")
        self.assertEqual("fresh reference station", result.boundary["mode"])
        # It is in the run's own record, not only on the object.
        self.assertEqual("fresh reference station", result.to_dict()["boundary"]["mode"])


class TheDeclarationIsNotVacuous(unittest.TestCase):
    """Without its own declaration each case would run against a different starting state."""

    def test_both_state_keeping_cases_enforce_their_configuration(self) -> None:
        for case_id in ("TC_B_107_CS", "TC_C_18_CS"):
            case = _case(case_id)
            self.assertTrue(case.enforces_configuration, case_id)

    def test_an_enforcing_case_sends_its_values_even_where_they_match_the_defaults(self) -> None:
        """The bite: without the flag the priority list is never sent, so a dirty one survives."""
        from dataclasses import replace as _replace

        from ocppconform import runner

        case = _case("TC_B_107_CS")
        base = ChargePointConfig()
        configured = case.configure(_replace(base))
        sent = runner._case_configuration_wanted(case, configured, base)
        self.assertTrue(sent, "a case that enforces its configuration sent nothing")
        # The same case in the shape it had before this work - the slot list set on the reference
        # station only, no variable declared - sends nothing at all on a real station, which is
        # exactly how a priority list left dirty by the previous case was inherited.
        from ocppconform.cases21.b_provisioning import _slot_config

        plain = _replace(case, enforces_configuration=False, configure=lambda config: _replace(_slot_config(config), variables={}))
        self.assertEqual(
            {},
            runner._case_configuration_wanted(plain, plain.configure(_replace(base)), base),
            "the old shape of the case would still have sent its priority list",
        )

    def test_the_slot_case_names_the_priority_list_it_asserts_on(self) -> None:
        case = _case("TC_B_107_CS")
        declared = case.configure(replace(ChargePointConfig()))
        key = ("OCPPCommCtrlr", "NetworkConfigurationPriority")
        self.assertIn(key, declared.variables, "the case would inherit whatever list the station had")
        self.assertTrue(str(declared.variables[key]).strip())

    def test_the_offline_case_declares_the_settings_it_asserts_on(self) -> None:
        case = _case("TC_C_18_CS")
        default = ChargePointConfig()
        declared = case.configure(replace(default))
        for component, variable in (
            ("TxCtrlr", "StopTxOnInvalidId"),
            ("TxCtrlr", "MaxEnergyOnInvalidId"),
        ):
            key = (component, variable)
            self.assertIn(key, declared.variables, f"{component}.{variable} is not declared")
            self.assertNotEqual(
                default.variables.get(key),
                declared.variables[key],
                f"{component}.{variable} would be inherited from the station's own setting",
            )
