"""G_11 and G_17 as Errata 2026-11 leaves them.

6.2.24 (page 354) adds one post-scenario validation to TC_G_11_CS - a message reporting a
connector's state has been received for all connectors of the configured EVSE - and marks the
early report for connectors not in use optional. 6.2.26 (page 363) removes that validation
from TC_G_17_CS and removes the step 7 validations for the other connectors of the same EVSE:
a connector-level change does not report Unavailable for its neighbours.

The two cases are the same request at two levels and the errata pulls them apart, which is
exactly the shape a shared body loses. These tests hold the difference.
"""

from __future__ import annotations

import unittest

from ocppconform import runner21


def _case(case_id: str):
    return next(case for case in runner21.register_all() if case.id == case_id)


class GErrataTest(unittest.TestCase):
    def test_g11_asks_for_every_connector_of_the_evse(self) -> None:
        case = _case("TC_G_11_CS")
        self.assertIn(
            "a status has been reported for every connector of the configured EVSE",
            case.assertions,
        )
        self.assertIsNotNone(case.configure, "G_11 needs an EVSE with two connectors to check it")

    def test_g17_does_not_ask_for_its_neighbours(self) -> None:
        case = _case("TC_G_17_CS")
        joined = " ".join(case.assertions).lower()
        self.assertNotIn("every connector", joined)
        self.assertNotIn("other connectors", joined)
        self.assertIn("6.2.26", case.notes, "the case does not record that the errata removed them")

    def test_g11_does_not_require_the_optional_early_report(self) -> None:
        # The errata marks the early status for connectors not in use optional. Nothing in the
        # case may require it: a station that waits until the transaction ends is conformant.
        case = _case("TC_G_11_CS")
        for assertion in case.assertions:
            self.assertNotIn("before the transaction ends", assertion.lower())


class L07ErrataTest(unittest.TestCase):
    """Errata 2026-11 6.2.36 (page 610) rewrites the request TC_L_07_CS offers.

    The location is mutated to "does_not_exist_download" + <configured location> +
    "_does_not_exist", and both timestamps are two hours in the past. The 2.0.1 body offers
    the configured location unchanged, so the 2.1 case sends its own request - and the test
    reads the frames of a real run rather than the source, because the request is what a
    station sees.
    """

    def test_the_offered_location_is_mutated_and_the_times_are_past(self) -> None:
        import asyncio
        import re

        from ocppconform.runner import SuiteRunner

        case = _case("TC_L_07_CS")
        result = asyncio.run(SuiteRunner(case_timeout=30).run_case(case))
        sent = [
            frame.payload
            for frame in result.frames
            if frame.direction == "csms->cp" and frame.action == "UpdateFirmware"
        ]
        self.assertTrue(sent, "the case sent no UpdateFirmware")
        firmware = sent[0]["firmware"]
        self.assertTrue(firmware["location"].startswith("does_not_exist_download"), firmware["location"])
        self.assertTrue(firmware["location"].endswith("_does_not_exist"), firmware["location"])
        for field in ("retrieveDateTime", "installDateTime"):
            self.assertRegex(firmware[field], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            year = int(re.match(r"(\d{4})", firmware[field]).group(1))
            self.assertLess(year, 2030, f"{field} is not two hours in the past: {firmware[field]}")


class CBlockErrataTest(unittest.TestCase):
    """The C-block configuration states the errata names.

    6.2.13 (pages 119-161) adds AuthCtrlr.AuthorizeRemoteStart = true to nineteen cases.
    6.2.14 (pages 143-167) requires TxCtrlr.TxStartPoint to contain Authorized or
    PowerPathClosed and not ParkingBayOccupancy or EVConnected in the master-pass cases.
    6.2.15 (page 147) removes the IdTokenCached memory state from TC_C_38_CS and disables the
    cache there.
    """

    REMOTE_START_CASES = (
        "TC_C_08_CS", "TC_C_09_CS", "TC_C_10_CS", "TC_C_11_CS", "TC_C_12_CS", "TC_C_13_CS",
        "TC_C_27_CS", "TC_C_28_CS", "TC_C_29_CS", "TC_C_30_CS", "TC_C_31_CS", "TC_C_32_CS",
        "TC_C_33_CS", "TC_C_34_CS", "TC_C_36_CS", "TC_C_37_CS", "TC_C_46_CS", "TC_C_57_CS",
        "TC_C_58_CS",
    )

    def test_every_named_case_configures_authorize_remote_start(self) -> None:
        from ocppconform.config import ChargePointConfig

        for case_id in self.REMOTE_START_CASES:
            case = _case(case_id)
            with self.subTest(case=case_id):
                self.assertIsNotNone(case.configure, f"{case_id} configures nothing")
                config = case.configure(ChargePointConfig())
                self.assertEqual(
                    "true",
                    config.variables.get(("AuthCtrlr", "AuthorizeRemoteStart")),
                    f"{case_id} does not set AuthorizeRemoteStart",
                )

    def test_the_master_pass_cases_constrain_the_start_point(self) -> None:
        from ocppconform.config import ChargePointConfig

        for case_id in ("TC_C_45_CS", "TC_C_47_CS", "TC_C_48_CS", "TC_C_49_CS"):
            case = _case(case_id)
            with self.subTest(case=case_id):
                value = case.configure(ChargePointConfig()).variables.get(("TxCtrlr", "TxStartPoint"))
                self.assertIn(value, ("Authorized", "PowerPathClosed"))

    def test_c38_disables_the_cache_and_seeds_nothing(self) -> None:
        from ocppconform.config import ChargePointConfig

        case = _case("TC_C_38_CS")
        config = case.configure(ChargePointConfig())
        self.assertEqual("false", config.variables.get(("AuthCacheCtrlr", "Enabled")))
        self.assertIn("6.2.15", case.notes)


class TheReportSpeaksTheSameVocabularyAsTheRunner(unittest.TestCase):
    """The failure report a maker signs off on uses the runner's states, not its own words.

    The pre-certification report has OCA's verdict words (PASS / FAIL / INCONCLUSIVE / NOT RUN),
    which are the laboratory's, not the suite's - but the case states it counts have to be the
    runner's, and a case the runner classes inconclusive must not be counted or described as a
    skip. This holds the two together.
    """

    def test_the_precert_counts_carry_every_status_the_runner_can_produce(self) -> None:
        from ocppconform import precert
        from ocppconform.runner import CASE_STATUSES

        counts = precert._counts({"summary": {}})
        for status, meaning in CASE_STATUSES.items():
            if status == "pass":
                continue
            with self.subTest(status=status):
                self.assertIn(
                    meaning.counter,
                    counts,
                    f"{status} is a case status and the pre-cert report has no count for it",
                )

    def test_an_inconclusive_case_makes_the_report_inconclusive(self) -> None:
        from ocppconform import precert

        counts = {"total": 1, "run": 1, "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
                  "inconclusive": 1, "not_run": 0, "station_lost": 0, "instrument_failed": 0}
        verdict, reason = precert._verdict({"summary": counts, "cases": []}, counts, [], None)
        self.assertEqual("INCONCLUSIVE", verdict)
        self.assertIn("inconclusive", reason)

    def test_the_spec_names_every_class_the_report_can_emit(self) -> None:
        from pathlib import Path

        from ocppconform import precert

        spec = (Path(__file__).resolve().parents[1] / "docs" / "PRECERT-REPORT-SPEC.md").read_text(encoding="utf-8")
        classes = precert._not_tested({"cases": [], "not_run": []})["classes"]
        for name in classes:
            with self.subTest(class_=name):
                self.assertIn(f"`{name}`", spec, f"the report can emit class {name} and the spec does not name it")
