"""OCPP 2.1 Errata 2026-11: the cases it moves, and the printing each one now cites.

The errata is the sharpest evidence we have that a 2.1 case needs its own body: it is
2.1-only by construction, so anything it changes cannot have been satisfied by copying a
2.0.1 case. Each test here fails without the fix it covers.
"""

from __future__ import annotations

import unittest

from ocppconform import runner21


def case_by_id(case_id: str):
    return next(case for case in runner21.register_all() if case.id == case_id)


def sent_frames(result, action: str):
    """The frames the test system sent to the station for this action."""
    return [
        frame
        for frame in result.frames
        if frame.direction != "cp->csms" and frame.kind == "CALL" and frame.action == action
    ]


class Errata2026Test(unittest.IsolatedAsyncioTestCase):
    async def test_k135_asks_for_a_txdefault_profile_without_a_transaction_id(self) -> None:
        """Errata 2026-11 6.2.43 (pages 592-595): TxProfile to TxDefaultProfile.

        A TxProfile cannot be applied without an active transaction, so the document asks for
        the purpose that applies either way, and a TxDefaultProfile carries no transactionId.
        """
        case = case_by_id("TC_K_135_CS")
        result = await runner21.SuiteRunner21(case_timeout=90).run_case(case)
        self.assertEqual(
            "pass", result.status, [check.name for check in result.checks if not check.ok]
        )
        profiles = sent_frames(result, "SetChargingProfile")
        self.assertTrue(profiles, "the case never sent a SetChargingProfile")
        for frame in profiles:
            profile = (frame.payload or {}).get("chargingProfile") or {}
            self.assertEqual("TxDefaultProfile", profile.get("chargingProfilePurpose"))
            self.assertNotIn("transactionId", profile)

    async def test_a20_accepts_a_station_that_rejects_the_profile(self) -> None:
        """Errata 2026-11 6.2.2 (page 23): a rejected SetNetworkProfile is a permitted outcome.

        The station here answers Rejected, which the document allows and which used to fail the
        case; the case must pass and must record that it took the rejection path.
        """
        from unittest import mock

        from ocppconform.cp21 import ReferenceChargePoint21

        async def reject(self, call):  # noqa: ANN001 - the station's handler signature
            return {"status": "Rejected", "statusInfo": {"reasonCode": "InvalidValue"}}

        case = case_by_id("TC_A_20_CS")
        with mock.patch.object(ReferenceChargePoint21, "_on_set_network_profile", reject):
            result = await runner21.SuiteRunner21(case_timeout=60).run_case(case)
        self.assertEqual(
            "pass", result.status, [check.name for check in result.checks if not check.ok]
        )
        self.assertIn("the path this run took is recorded", [c.name for c in result.checks])
        recorded = [c.name for c in result.checks if c.name.startswith("note:")]
        self.assertTrue(
            any("rejection path" in name for name in recorded),
            f"the run did not record which path it took: {recorded}",
        )

    def test_c17_records_the_errata_trigger_reason_discrepancy(self) -> None:
        """Errata 6.2.12 prints triggerReason SuspendedEVSE, which the 2.1 schema does not have.

        The case keeps asserting the charging state and records why it does not enforce the
        errata's literal triggerReason: enforcing a value outside the enum would fail every
        station that validates its own payloads against the schema.
        """
        import json
        from pathlib import Path

        case = case_by_id("TC_C_17_CS")
        self.assertIn("6.2.12", case.notes)
        self.assertIn("DOCUMENT-CONFLICTS.md", case.notes)
        schema = json.loads(
            (Path(__file__).resolve().parents[1] / "src/ocppconform/schemas21/TransactionEventRequest.json")
            .read_text(encoding="utf-8")
        )
        reasons = schema["definitions"]["TriggerReasonEnumType"]["enum"]
        self.assertNotIn("SuspendedEVSE", reasons)
        self.assertIn("ChargingStateChanged", reasons)

    def test_every_recorded_conflict_names_its_evidence(self) -> None:
        """docs/DOCUMENT-CONFLICTS.md: every row cites a document and a page, and a schema file.

        The file grew two sections that record a document's own gaps rather than a conflict: a
        Part 6 citation Part 2 does not carry, and cases whose requirement line names nothing.
        Their columns differ, so the check is per section: each table's rows have its header's
        cell count and no empty cell, and the conflict table itself still has to cite a page.
        """
        import re
        from pathlib import Path

        text = (Path(__file__).resolve().parents[1] / "docs/DOCUMENT-CONFLICTS.md").read_text(
            encoding="utf-8"
        )
        sections = re.split(r"^## ", text, flags=re.M)
        checked = 0
        for section in sections:
            lines = section.splitlines()
            header = next((line for line in lines if line.startswith("| ") and "---" not in line), None)
            if header is None:
                continue
            width = len([cell for cell in header.strip("|").split("|")])
            for line in lines[lines.index(header):]:
                if not line.startswith("| ") or "---" in line or line == header:
                    continue
                cells = [cell.strip() for cell in line.strip("|").split("|")]
                self.assertEqual(width, len(cells), line)
                self.assertTrue(all(cells), line)
                checked += 1
        self.assertGreaterEqual(checked, 1)
        conflicts = sections[0]
        rows = [line for line in conflicts.splitlines() if line.startswith("| TC_")]
        self.assertGreaterEqual(len(rows), 1)
        for row in rows:
            cells = [cell.strip() for cell in row.strip("|").split("|")]
            self.assertEqual(4, len(cells), row)
            self.assertTrue(
                re.search(r"pages? \d+", cells[1]) or re.search(r"pages? \d+", cells[2]), row
            )
            self.assertTrue(cells[3], row)

    def test_c124_cites_the_corrected_requirement(self) -> None:
        """Errata 2026-11 6.2.22 (page 214): C24.FR.03 corrected to E16.FR.03 and removed."""
        case = case_by_id("TC_C_124_CS")
        self.assertNotIn("C24.FR.03", case.requirements)
        self.assertIn("E16.FR.03", case.requirements)
        self.assertIn("C24.FR.04", case.requirements)

    def test_the_corrected_row_is_what_the_2_1_metadata_agrees_with(self) -> None:
        """The printed row still says C24.FR.03; the errata overlay is what reconciles them."""
        from ocppconform import anchors

        case = case_by_id("TC_C_124_CS")
        self.assertIsNone(anchors.requirement_disagreement("2.1", 2, case.id, case.requirements))
        printed = anchors.entry("2.1", 2, case.id)
        self.assertIn("C24.FR.03", printed.get("requirements") or [])
        correction = anchors.errata_for("2.1", case.id)
        self.assertEqual(214, correction.get("page"))
        self.assertEqual("6.2.22", correction.get("section"))


if __name__ == "__main__":
    unittest.main()


class TheChargingWindow(unittest.TestCase):
    """Errata 2026-11 (6.2.29): charging time runs between the start and end of charging.

    A transaction that spends time not charging has a wider transaction window than a charging
    window, and a case that measured the former would pass a station that charges for the wrong
    part of the session. The window is read from the station's own chargingState transitions,
    and where it reports none the transaction's own boundaries are used and said so.
    """

    def _ctx(self, events: list[dict]):
        from types import SimpleNamespace

        return SimpleNamespace(cp_calls=lambda name: [SimpleNamespace(payload=event) for event in events])

    def test_the_window_is_the_charging_interval_not_the_transaction(self) -> None:
        from ocppconform.cases._common import charging_window

        events = [
            {"eventType": "Started", "timestamp": "2027-01-01T10:00:00Z",
             "transactionInfo": {"chargingState": "EVConnected"}},
            {"eventType": "Updated", "timestamp": "2027-01-01T10:00:30Z",
             "transactionInfo": {"chargingState": "Charging"}},
            {"eventType": "Updated", "timestamp": "2027-01-01T10:01:00Z",
             "transactionInfo": {"chargingState": "SuspendedEV"}},
            {"eventType": "Updated", "timestamp": "2027-01-01T10:01:20Z",
             "transactionInfo": {"chargingState": "Charging"}},
            {"eventType": "Ended", "timestamp": "2027-01-01T10:03:00Z",
             "transactionInfo": {"chargingState": "Charging"}},
        ]
        start, end, basis = charging_window(self._ctx(events))
        self.assertEqual(30.0, (end - start).total_seconds())
        self.assertIn("charging states", basis)

    def test_a_station_that_reports_no_charging_state_falls_back_and_says_so(self) -> None:
        from ocppconform.cases._common import charging_window

        events = [
            {"eventType": "Started", "timestamp": "2027-01-01T10:00:00Z", "transactionInfo": {}},
            {"eventType": "Ended", "timestamp": "2027-01-01T10:02:00Z", "transactionInfo": {}},
        ]
        start, end, basis = charging_window(self._ctx(events))
        self.assertEqual(120.0, (end - start).total_seconds())
        self.assertIn("transaction", basis)
