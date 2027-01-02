"""What a station's refusal of a request a case needs means: skip, fail, or inconclusive.

Three states, decided from the declaration and never from convenience:

- the declaration says the station does not carry the variable: not applicable, a skip that
  names the declaration;
- the declaration says it does, or the profile being certified makes the case mandatory: a
  failure, because the station has said it cannot do what the document requires;
- no declaration to consult: inconclusive, with the refusal recorded verbatim. A maker's
  charger that refuses SetVariables is not "untested" and it is not a pass, and a suite that
  cannot say whether the feature was owed must not pick the colour that reads best.
"""

from __future__ import annotations

import unittest

from ocppconform.external import StationRefused
from ocppconform.runner import refusal_verdict


class _Case:
    def __init__(self, case_id: str) -> None:
        self.id = case_id


VARIABLE = "TxCtrlr.TxStartPoint"
DETAIL = (
    "the station refused SetVariables for TxCtrlr.TxStartPoint = 'Authorized' "
    "(CALLERROR NotImplemented)."
)


def refusal() -> StationRefused:
    return StationRefused("SetVariables", DETAIL, variable=VARIABLE, code="NotImplemented")


def mandatory_case() -> str:
    """A case Part 5 makes mandatory in Core, read from the matrix rather than remembered."""
    from ocppconform import profiles

    data = profiles.matrix("2.0.1")
    for row in data["rows"]:
        if (row.get("cs") or "").strip() == profiles.MANDATORY and row.get("profile") == "Core":
            return row["id"] + "_CS"
    raise AssertionError("no mandatory Core row in the 2.0.1 matrix")


class RefusalVerdictTest(unittest.TestCase):
    def test_declared_absent_is_not_applicable(self) -> None:
        status, reason = refusal_verdict(
            _Case("TC_C_14_CS"), refusal(), {"variables": {VARIABLE: False}}, "2.0.1"
        )
        self.assertEqual("skip", status)
        self.assertIn("not applicable", reason)
        self.assertIn(VARIABLE, reason)

    def test_declared_present_is_a_failure(self) -> None:
        status, reason = refusal_verdict(
            _Case("TC_C_14_CS"), refusal(), {"variables": {VARIABLE: True}}, "2.0.1"
        )
        self.assertEqual("fail", status)
        self.assertIn("CALLERROR NotImplemented", reason)

    def test_no_declaration_is_inconclusive(self) -> None:
        status, reason = refusal_verdict(_Case("TC_C_14_CS"), refusal(), None, "2.0.1")
        self.assertEqual("inconclusive", status)
        self.assertIn(VARIABLE, reason)
        self.assertIn("no PICS declaration", reason)

    def test_a_mandatory_case_in_a_claimed_profile_is_a_failure_without_a_variable_answer(self) -> None:
        declaration = {"variables": {}, "profiles": {"Core": True}}
        status, _ = refusal_verdict(_Case(mandatory_case()), refusal(), declaration, "2.0.1")
        self.assertEqual("fail", status)

    def test_a_case_no_claimed_profile_owes_stays_inconclusive(self) -> None:
        declaration = {"variables": {}, "profiles": {"Core": True}}
        status, reason = refusal_verdict(_Case("TC_C_14_CS"), refusal(), declaration, "2.0.1")
        self.assertEqual("inconclusive", status)
        self.assertIn("neither a pass nor a failure", reason)


class WorkbookVariablesTest(unittest.TestCase):
    """The OCA PICS declares device-model variables through its optional features.

    The feature text names the variable in parentheses, and a grouped feature answers each
    value separately, which is the granularity a case needs: C-09.2 is TxStartPoint
    'Authorized', and a case asking for Authorized is asking about that suboption, not about
    the variable as a whole.
    """

    def sheets(self) -> dict[str, list[list[str]]]:
        return {
            "Optional features": [
                ["Id", "Core Features", "Supported / Present", ""],
                ["C-09", "Supported Transaction Start points (TxStartPoint)",
                 "(At least one of the suboptions below is required)", ""],
                ["C-09.1", "Start transaction options - EVConnected", "No", ""],
                ["C-09.2", "Start transaction options - Authorized", "No", ""],
                ["C-09.4", "Start transaction options - PowerPathClosed", "Yes", ""],
                ["C-49", "Support for Authorization Cache (AuthCacheEnabled)", "Yes", ""],
                ["C-70", "A feature that names no variable", "Yes", ""],
            ],
            "Profile selection": [],
            "Additional questions": [],
            "Hardware Feature set": [],
        }

    def test_a_variable_named_by_a_feature_is_declared(self) -> None:
        from ocppconform import pics_form

        sheets = self.sheets()
        variables = pics_form.variables(sheets, pics_form.declaration(sheets))
        self.assertIs(True, variables.get("AuthCacheEnabled"))
        self.assertIs(False, variables.get("TxStartPoint=Authorized"))
        self.assertIs(True, variables.get("TxStartPoint=PowerPathClosed"))
        self.assertIs(True, variables.get("TxStartPoint"))

    def test_a_variable_the_workbook_never_names_is_not_declared(self) -> None:
        from ocppconform import pics_form

        sheets = self.sheets()
        variables = pics_form.variables(sheets, pics_form.declaration(sheets))
        self.assertNotIn("AlignedDataCtrlr", variables)
        self.assertNotIn("Interval", variables)


class TheLimitsAreStatedTheSameWayTwice(unittest.TestCase):
    """The README's limits and a run's report quote one set of numbers, from limits.py."""

    def test_the_readme_quotes_the_measured_numbers(self) -> None:
        from pathlib import Path

        from ocppconform import limits

        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        for number in (limits.EXTERNAL_SKIPS, limits.EXTERNAL_RIG, limits.EXTERNAL_NO_MESSAGE,
                       limits.REFUSED_WRITE_CASES, limits.REFUSED_WRITE_SWEEP):
            with self.subTest(number=number):
                self.assertIn(str(number), readme)
        for name, count in limits.REFUSED_WRITE_VARIABLES:
            with self.subTest(variable=name):
                self.assertIn(f"`{name}` ({count})", readme)

    def test_the_report_prints_the_same_sentences(self) -> None:
        from ocppconform import limits

        lines = limits.external_scope_lines()
        self.assertEqual(2, len(lines))
        self.assertIn(str(limits.EXTERNAL_SKIPS), lines[0])
        self.assertIn(str(limits.EXTERNAL_NO_MESSAGE), lines[0])
        self.assertIn(str(limits.REFUSED_WRITE_CASES), lines[1])
        self.assertIn("INCONCLUSIVE", lines[1])
