"""The OCPP 2.1 case list, recorded before any of its cases exist."""

from __future__ import annotations

import os
import unittest

from ocppconform import coverage21


class Transport21Test(unittest.TestCase):
    def test_the_station_speaks_the_2_1_subprotocol_and_boots(self) -> None:
        import asyncio

        from ocppconform.cp21 import ReferenceChargePoint21
        from ocppconform.csms21 import MockCSMS21

        async def run() -> tuple[str, str]:
            csms = MockCSMS21()
            cp = ReferenceChargePoint21()
            await csms.start()
            try:
                await cp.connect(csms.url)
                boot = await cp.boot()
                subprotocol = csms.session.subprotocol if csms.session else ""
                return subprotocol, str(boot.get("status"))
            finally:
                await cp.close()
                await csms.stop()

        subprotocol, status = asyncio.run(run())
        self.assertEqual(subprotocol, "ocpp2.1")
        self.assertEqual(status, "Accepted")

    def test_the_action_set_is_the_documents_set(self) -> None:
        from ocppconform.cp21 import ACTIONS_21, action_names, new_in_21

        names = action_names()
        self.assertEqual(len(names), 90)
        self.assertEqual(len(set(names)), 90)
        self.assertEqual(len(new_in_21()), 26)
        for name in new_in_21():
            self.assertIn(name, ACTIONS_21)


class Cases21Test(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("OCPPCONFORM_SLOW") == "1",
        "whole-suite sweep: ten minutes on a quiet machine; set OCPPCONFORM_SLOW=1 to run it",
    )
    def test_every_case_passes_and_its_fault_fails_the_check_it_names(self) -> None:
        """The rule that makes a green case mean something, checked for every 2.1 case."""
        import asyncio

        from ocppconform import runner21
        from ocppconform.cases21.withdrawn import withdrawn_reason
        from ocppconform.faults import build

        # A withdrawn case is registered and never run: the runner answers it with a skip that
        # carries the errata reason. It has no clean pass and no fault to catch, so a sweep that
        # included it reported "TC_C_100_CS did not pass clean" - a red for a case the document
        # removed, which is the same class of mistake as a verdict for a case that never ran.
        cases = [case for case in runner21.register_all() if withdrawn_reason(case.id) is None]
        self.assertTrue(cases)

        async def run() -> list[tuple[str, str, list[str], str]]:
            # Each case gets its own CSMS and station on its own port, so the pairs run
            # side by side; a few at a time keeps the suite quick as the list grows.
            semaphore = asyncio.Semaphore(4)

            async def one(case) -> tuple[str, str, list[str], list[str], str]:
                async with semaphore:
                    # The case's own limit when it declares one: TC_I_101_CS takes 45
                    # seconds and TC_C_121_CS 110, so a flat 30 turns them into errors
                    # and this test could never pass.
                    limit = case.timeout or 60
                    clean = await runner21.SuiteRunner21(case_timeout=limit).run_case(case)
                    clean_failed = [check.name for check in clean.checks if not check.ok]
                    faulted: list[str] = []
                    if case.fault is not None:
                        result = await runner21.SuiteRunner21(
                            case_timeout=limit, faults=build([case.fault.name])
                        ).run_case(case)
                        faulted = [check.name for check in result.checks if not check.ok]
                    expected = case.fault.expected_check if case.fault else ""
                    return case.id, clean.status, clean_failed, faulted, expected

            return await asyncio.gather(*(one(case) for case in cases))

        # Every offender in one pass, not the first one. A sweep that stops at the first broken
        # declaration tells you about one case per run, and with 423 fault-bearing cases that is
        # not something anyone can act on: a dispatch run reported K_103, K_136 and F_17 across
        # two runs and each time the rest of the list stayed unknown.
        problems: list[str] = []
        for case_id, status, clean_failed, failed, expected in asyncio.run(run()):
            if status != "pass":
                problems.append(f"{case_id} did not pass clean: {clean_failed}")
            elif not expected:
                problems.append(f"{case_id} declares no fault")
            elif not any(expected in name for name in failed):
                problems.append(
                    f"{case_id}: the declared fault did not fail {expected!r}; failed checks={failed}"
                )
        if problems:
            # A failing job that cannot name the case is worth less than no job. GitHub Actions
            # surfaces ::error:: lines as annotations and the step summary file as the job page,
            # so the offender is written where a reader without the log can see it.
            import os

            summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
            lines_out = ["### Fault declarations that do not hold", ""]
            for problem in problems:
                print(f"::error title=2.1 case sweep::{problem}", flush=True)
                lines_out.append(f"- {problem}")
            if summary_path:
                try:
                    with open(summary_path, "a", encoding="utf-8") as handle:
                        handle.write(chr(10).join(lines_out) + chr(10))
                except OSError:
                    pass
        self.assertEqual([], problems, "fault declarations that do not hold:\n" + "\n".join(problems))


class Inventory21Test(unittest.TestCase):
    def test_the_inventory_is_the_documents_charge_point_cases(self) -> None:
        rows = coverage21.inventory()
        self.assertEqual(len(rows), len(coverage21.inventory()))
        ids = [row["id"] for row in rows]
        self.assertEqual(len(ids), len(set(ids)), "the inventory repeats a case id")
        for row in rows:
            self.assertTrue(row["id"].startswith("TC_"), row["id"])
            self.assertTrue(row["id"].endswith("_CS"), f"{row['id']} is not a charge-point case")
            self.assertFalse(row["id"].endswith("_CSMS"), f"{row['id']} is a CSMS case")
            self.assertIn(row["block"], "ABCDEFGHIJKLMNOPQRS", row["id"])
            self.assertTrue(row["name"].strip(), row["id"])

    def test_registered_cases_are_the_documents_cases(self) -> None:
        from ocppconform import runner21

        rows = {row["id"] for row in coverage21.inventory()}
        cases = runner21.register_all()
        self.assertTrue(cases)
        for case in cases:
            self.assertEqual(getattr(case, "protocol", ""), "2.1")
            if case.extension:
                # A case the suite wrote for a requirement the document has no case for: it is
                # registered and runnable, and it is not one of the document's rows.
                self.assertNotIn(case.id, rows, f"{case.id} is an extension but the document lists it")
                continue
            self.assertIn(case.id, rows, f"{case.id} is not a charge-point case of the 2.1 document")
        documented = [case.id for case in cases if not case.extension]
        report = coverage21.build(documented)
        self.assertEqual(report["counts"]["document"], len(coverage21.inventory()))
        # Two of the document's cases are withdrawn by the errata: they are accounted for, and
        # they are not implemented, so the implemented count is the document's less those two.
        self.assertEqual(report["counts"]["excluded"], 2)
        self.assertEqual(report["counts"]["implemented"], len(documented) - 2)

    def test_coverage_starts_with_every_case_unimplemented(self) -> None:
        counts = coverage21.build([])["counts"]
        self.assertEqual(counts["document"], len(coverage21.inventory()))
        self.assertEqual(counts["implemented"], 0)
        self.assertEqual(counts["excluded"], 2)
        self.assertEqual(counts["not_implemented"], len(coverage21.inventory()) - 2)

    def test_coverage_accounts_for_every_case_when_all_are_implemented(self) -> None:
        inventory = coverage21.inventory()
        counts = coverage21.build([row["id"] for row in inventory])["counts"]
        # Three numbers, not one: what the document carries, what the suite implements, and what
        # the errata withdrew. A single total would hide a withdrawn case inside "implemented".
        self.assertEqual(counts["document"], len(inventory))
        self.assertEqual(counts["excluded"], 2)
        self.assertEqual(counts["implemented"], len(inventory) - 2)
        self.assertEqual(counts["not_implemented"], 0)
        self.assertEqual(counts["accounted"], len(inventory))


class SchemaClaimTest(unittest.TestCase):
    """A note that explains a skipped schema check names the right schema set.

    TC_A_112_CS said the published OCPP 2.1 schemas lacked V2G20Certificate and
    requestId. They do not: the 2.1 Part 3 package defines both. What lacks them is
    the OCPP 2.0.1 set this suite validates against.
    """

    def bundled(self, name: str) -> dict:
        import json
        from pathlib import Path

        import ocppconform

        path = Path(ocppconform.__file__).resolve().parent / "schemas" / f"{name}.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def test_the_2_0_1_set_is_the_one_without_them(self) -> None:
        schema = self.bundled("SignCertificateRequest")
        self.assertNotIn("requestId", schema["properties"])
        enum = schema["definitions"]["CertificateSigningUseEnumType"]["enum"]
        self.assertNotIn("V2G20Certificate", enum)

    def test_the_note_blames_the_right_schema_set(self) -> None:
        from ocppconform import runner21

        case = next(case for case in runner21.register_all() if case.id == "TC_A_112_CS")
        self.assertIn("OCPP 2.0.1", case.notes)
        self.assertNotIn("published OCPP 2.1 JSON schemas still", case.notes)
        self.assertNotIn("records the contradiction", case.notes)



class ExternalModeFlags21Test(unittest.TestCase):
    """What a 2.1 external run must skip rather than judge."""

    def test_cases_that_script_the_boot_response_need_a_controlled_boot(self) -> None:
        from ocppconform import runner21

        flagged = {case.id for case in runner21.register_all() if case.needs_controlled_boot}
        self.assertEqual(flagged, {"TC_B_02_CS", "TC_B_03_CS", "TC_B_30_CS"})


class V2xPowerTest(unittest.TestCase):
    """The V2X cases check the power the EV asked for, not a number written into the case."""

    def _context(self, *, external: bool, charge: int = 10000, discharge: int = 5000):
        from ocppconform.cases21 import _v2x
        from ocppconform.cp import ChargePointConfig

        class Station:
            cfg = ChargePointConfig(v2x_max_charge_power=charge, v2x_max_discharge_power=discharge)

        Station.external = external

        class Context:
            cp = Station()

        return _v2x, Context()

    def test_the_suite_station_is_held_to_its_configured_power(self) -> None:
        v2x, ctx = self._context(external=False, charge=7400, discharge=3700)
        self.assertTrue(v2x.powers_match(ctx, {"maxChargePower": 7400, "maxDischargePower": 3700}))
        self.assertFalse(v2x.powers_match(ctx, {"maxChargePower": 10000, "maxDischargePower": 5000}))

    def test_a_real_station_is_checked_for_a_forwarded_power_at_all(self) -> None:
        v2x, ctx = self._context(external=True)
        self.assertTrue(v2x.powers_match(ctx, {"maxChargePower": 22000, "maxDischargePower": 11000}))
        self.assertFalse(v2x.powers_match(ctx, {}))
        self.assertFalse(v2x.powers_match(ctx, {"maxChargePower": 22000}))
        self.assertFalse(v2x.powers_match(ctx, {"maxChargePower": 0, "maxDischargePower": 0}))
        self.assertTrue(v2x.powers_match(ctx, {"maxChargePower": 22000}, discharge=False))


if __name__ == "__main__":
    unittest.main()


class ChargingProfileRefusalTest(unittest.TestCase):
    """A refused profile says why.

    A rule that answers with a bare status loses its reason on the way out of the handler, and
    the CSMS is left with "Rejected" and nothing to act on. This pins the case that found it:
    TC_Q_119_CS could not tell a rate unit the station does not take from a frequency curve it
    had judged wrong, because both arrived as a bare Rejected.
    """

    def _station(self):
        from ocppconform.cp21 import ChargePoint21Config, ReferenceChargePoint21

        return ReferenceChargePoint21(ChargePoint21Config(identity="CP001"))

    def test_an_unsupported_rate_unit_names_itself(self) -> None:
        station = self._station()
        error = station._charging_profile_error(
            1,
            {
                "id": 1,
                "chargingProfilePurpose": "TxDefaultProfile",
                "chargingProfileKind": "Absolute",
                "chargingSchedule": {
                    "chargingRateUnit": "W",
                    "chargingSchedulePeriod": [{"startPeriod": 0}],
                },
            },
        )
        self.assertIsInstance(error, dict, error)
        self.assertEqual("Rejected", error["status"])
        self.assertEqual("UnsupportedParam", error["statusInfo"]["reasonCode"])

    def test_an_unknown_evse_names_itself(self) -> None:
        station = self._station()
        error = station._charging_profile_error(
            99,
            {
                "id": 1,
                "chargingProfilePurpose": "TxDefaultProfile",
                "chargingProfileKind": "Absolute",
                "chargingSchedule": {
                    "chargingRateUnit": "A",
                    "chargingSchedulePeriod": [{"startPeriod": 0}],
                },
            },
        )
        self.assertIsInstance(error, dict, error)
        self.assertEqual("UnknownEVSE", error["statusInfo"]["reasonCode"])
