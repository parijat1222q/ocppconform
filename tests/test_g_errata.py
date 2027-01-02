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
