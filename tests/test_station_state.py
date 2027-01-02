"""Every case that configures station state, and whether it names it as a variable.

The audit behind the boundary work. A case that changes something on the station which a real
station holds as a writable variable has to name that variable, or the run never sets it on a
station that is not the suite's own - which is how TC_B_107_CS passed here and would have
inherited a previous case's priority list anywhere else.
"""

from __future__ import annotations

import unittest
from dataclasses import replace

from ocppconform import runner21
from ocppconform.cases import all_cases
from ocppconform.cp import ChargePointConfig
from ocppconform.station_state import BOUNDARY_ATTRIBUTES, missing_declarations


def _every_case():
    seen = set()
    for case in list(all_cases()) + list(runner21.register_all()):
        if case.id in seen:
            continue
        seen.add(case.id)
        yield case


class NoCaseConfiguresAStationStateItDoesNotDeclare(unittest.TestCase):
    def test_no_case_changes_a_boundary_setting_without_declaring_the_variable(self) -> None:
        base = ChargePointConfig()
        offenders: list[str] = []
        for case in _every_case():
            if case.configure is None:
                continue
            try:
                configured = case.configure(replace(base))
            except Exception as exc:  # a configure that raises is another test's finding
                offenders.append(f"{case.id}: configure raised {type(exc).__name__}")
                continue
            for problem in missing_declarations(case, base, configured):                offenders.append(f"{case.id}: {problem}")
        self.assertEqual([], offenders)

    def test_the_check_bites_on_the_case_that_started_this(self) -> None:
        """TC_B_107_CS in the shape it had before: the setting is set, the variable is absent.

        The case set the list to the station's own default, so comparing against the default saw
        nothing. The probe is what catches it.
        """
        from dataclasses import replace as _replace

        old_shape = lambda config: _replace(config, network_profile_slots=(1, 20))  # noqa: E731
        base = ChargePointConfig()
        configured = old_shape(base)
        self.assertEqual(getattr(base, "network_profile_slots"), getattr(configured, "network_profile_slots"))
        case = {"id": "TC_B_107_CS", "configure": old_shape}
        problems = missing_declarations(case, base, configured)
        self.assertEqual(1, len(problems), problems)
        self.assertIn("network_profile_slots", problems[0])

    def test_the_same_case_now_declares_it(self) -> None:
        from ocppconform.cases21.b_provisioning import _slot_config

        base = ChargePointConfig()
        configured = _slot_config(base)
        case = {"id": "TC_B_107_CS", "configure": _slot_config}
        self.assertEqual([], missing_declarations(case, base, configured))

    def test_the_mapping_is_not_empty_and_each_entry_names_a_variable(self) -> None:
        self.assertTrue(BOUNDARY_ATTRIBUTES)
        for attribute, variable in BOUNDARY_ATTRIBUTES.items():
            self.assertTrue(attribute)
            self.assertEqual(2, len(variable))
            self.assertTrue(all(variable))
