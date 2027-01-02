"""The readiness report: ten sections always, and a verdict no better than the evidence."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from ocppconform import precert

SECTIONS = ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S10")


def _suite(**overrides) -> dict:
    # The fixture's Part 6 string says 2.1 because the fixture is a 2.1 suite; a test that changes
    # ocpp_version to 2.0.1 without also changing part6_document leaves a line that names the 2.1
    # document, which no real run can produce. Verified against a real 2.0.1 run: it records
    # "OCPP 2.0.1 Part 6 - Test Cases, Core & Advanced Security, FINAL, 2023-06-30" and the page-one
    # line follows it. Tests that care about the Part 6 string set both fields, as the ones below do.
    suite = {
        "suite": {"name": "ocppconform", "version": "9.9.9", "ocpp_version": "2.1",
                  "part6_document": "OCPP 2.1 Part 6, Edition 2", "part6_edition": "4"},
        "run": {"started_at": "2026-12-31T00:00:00Z", "finished_at": "2026-12-31T00:01:00Z",
                "duration_s": 60.0, "mode": "simulated", "python": "3.11", "platform": "Linux",
                "case_timeout_s": 60, "concurrency": 1},
        "verdict": "pass",
        "summary": {"total": 1, "ran": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0,
                    "checks": 4, "checks_failed": 0},
        "profiles": {"profiles": [{"name": "Core", "total": 1, "run": 1, "passed": 1,
                                   "failed": 0, "errors": 0, "skipped": 0}]},
        "cases": [{"id": "TC_A_01_CS", "block": "A", "title": "t", "status": "pass",
                   "checks": 4, "failed_checks": 0, "duration_s": 0.5, "part5": "M",
                   "part6": "Part 6 Ed 4 TC_A_01_CS", "notes": ""}],
        "performance": {"parameters": [], "caveat": "", "measured_on": "this machine"},
        "not_run": [],
    }
    suite.update(overrides)
    return suite


def _build(suite: dict) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "suite.json"
        path.write_text(json.dumps(suite), encoding="utf-8")
        return precert.build(Path(tmp))


def _write_workbook(path: Path, sheets: dict[str, list[list[str]]]) -> None:
    """A minimal xlsx with the given sheets, so a test can hand the reader a real workbook."""
    import zipfile

    names = list(sheets)
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        + "".join(
            f'<sheet name="{name}" sheetId="{index + 1}" r:id="rId{index + 1}"/>'
            for index, name in enumerate(names)
        )
        + "</sheets></workbook>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{index + 1}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{index + 1}.xml"/>'
            for index in range(len(names))
        )
        + "</Relationships>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        for index, name in enumerate(names, start=1):
            rows = sheets[name]
            body = "".join(
                f'<row r="{row_index}">'
                + "".join(
                    f'<c r="{chr(ord("A") + column)}{row_index}" t="inlineStr">'
                    f'<is><t>{value}</t></is></c>'
                    for column, value in enumerate(row)
                    if value not in (None, "")
                )
                + "</row>"
                for row_index, row in enumerate(rows, start=1)
            )
            archive.writestr(
                f"xl/worksheets/sheet{index}.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{body}</sheetData></worksheet>",
            )


class PrecertReport(unittest.TestCase):
    def test_all_ten_sections_are_always_present(self):
        report = _build(_suite(summary={"total": 0, "ran": 0, "passed": 0, "failed": 0,
                                        "errors": 0, "skipped": 0, "checks": 0, "checks_failed": 0},
                               cases=[], profiles={"profiles": []}))
        for section in SECTIONS:
            self.assertIn(section, report)

    def test_a_green_run_without_continuity_evidence_is_not_pass(self):
        report = _build(_suite())
        self.assertEqual(report["S1"]["verdict"], "INCONCLUSIVE")
        self.assertIn("continuity", report["S1"]["verdict_reason"])
        states = {gate["state"] for gate in report["S1"]["continuity_gates"]}
        self.assertEqual(states, {"unknown"})

    def test_a_green_run_with_all_three_gates_held_is_pass(self):
        run = dict(_suite()["run"])
        run.update({"firmware_version_at_first_boot": "1.4.2",
                    "firmware_version_at_last_boot": "1.4.2",
                    "single_continuous_run": True, "interruptions": 0,
                    "config_snapshot_start_sha256": "a" * 64,
                    "config_snapshot_end_sha256": "a" * 64})
        report = _build(_suite(run=run))
        self.assertEqual(report["S1"]["verdict"], "PASS")

    def test_a_firmware_change_mid_run_voids_the_run(self):
        run = dict(_suite()["run"])
        run.update({"firmware_version_at_first_boot": "1.4.2",
                    "firmware_version_at_last_boot": "1.5.0",
                    "single_continuous_run": True, "interruptions": 0,
                    "config_snapshot_start_sha256": "a" * 64,
                    "config_snapshot_end_sha256": "a" * 64})
        report = _build(_suite(run=run))
        self.assertEqual(report["S1"]["verdict"], "INCONCLUSIVE")
        failed = [gate for gate in report["S1"]["continuity_gates"] if gate["state"] == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertIn("firmware", failed[0]["gate"])

    def test_a_failed_case_is_fail_and_each_failed_check_is_a_defect(self):
        suite = _suite()
        suite["summary"].update({"passed": 0, "failed": 1})
        suite["cases"] = [{
            "id": "TC_B_01_CS", "block": "B", "title": "t", "status": "fail", "checks": 3,
            "failed_checks": 2, "duration_s": 1.0, "part5": "M", "part6": "Part 6 Ed 4 TC_B_01_CS",
            "requirements": "B01.FR.01, B01.FR.02",
            "assertions": ["a1", "a2"],
            "failures": [
                {"check": "c1", "detail": "observed 1", "fr": "Part 6 TC_B_01_CS, step 2 (B01.FR.01)"},
                {"check": "c2", "detail": "observed 2", "fr": "Part 6 TC_B_01_CS, step 4"},
            ],
        }]
        report = _build(suite)
        self.assertEqual(report["S1"]["verdict"], "FAIL")
        defects = report["S5"]["defects"]
        self.assertEqual(len(defects), 2)
        self.assertEqual(defects[0]["requirement_id"], "B01.FR.01")
        self.assertIn("case-level", defects[1]["requirement_id"])
        self.assertEqual(defects[0]["severity"], "blocks_certification")

    def test_every_skip_lands_in_one_of_the_six_classes(self):
        suite = _suite()
        suite["summary"].update({"passed": 0, "skipped": 2})
        suite["cases"] = [
            {"id": "TC_A_01_CS", "block": "A", "status": "skip", "error": "no rig answered the plug",
             "needs_physical_action": True},
            {"id": "TC_A_02_CS", "block": "A", "status": "skip", "error": "edition assertion missing"},
        ]
        report = _build(suite)
        classes = report["S6"]["classes"]
        placed = [case["case"] for entries in classes.values() for case in entries]
        self.assertIn("TC_A_01_CS", placed)
        self.assertIn("TC_A_02_CS", placed)
        self.assertIn("edition_debt", [name for name, entries in classes.items() if entries])


    def test_a_simulated_run_says_on_page_one_that_it_is_not_evidence(self):
        report = _build(_suite())
        self.assertEqual(report["S1"]["mode"], "simulated")
        self.assertIn("reference station", report["S1"]["mode_note"])
        self.assertIn("PASS is unreachable", report["S1"]["mode_note"])
        text = precert.render_markdown(report)
        self.assertIn("**What was tested.**", text)
        self.assertLess(text.index("**What was tested.**"), text.index("| Count | Value |"))

    def test_an_external_run_says_it_was_one_station_held_for_the_run(self):
        run = dict(_suite()["run"])
        run["mode"] = "external"
        report = _build(_suite(run=run))
        self.assertIn("one station held for the whole run", report["S1"]["mode_note"])

    def test_the_config_gate_holds_over_the_readable_set_and_names_the_rest(self):
        run = dict(_suite()["run"])
        run.update({"firmware_version_at_first_boot": "1.4.2",
                    "firmware_version_at_last_boot": "1.4.2",
                    "single_continuous_run": True, "interruptions": 0,
                    "config_snapshot_start_sha256": "a" * 64,
                    "config_snapshot_end_sha256": "a" * 64,
                    "config_snapshot_unreadable": ['{"component": {"name": "OCPPCommCtrlr"}, "variable": {"name": "X"}}']})
        report = _build(_suite(run=run))
        gate = [g for g in report["S1"]["continuity_gates"] if "configuration" in g["gate"]][0]
        self.assertEqual(gate["state"], "held")
        self.assertIn("1 variable(s)", gate["detail"])
        self.assertEqual(report["S1"]["verdict"], "PASS")
        self.assertEqual(len(report["S2"]["time"]["config_snapshot_unreadable"]), 1)


    def _external(self, vendor: str, model: str) -> dict:
        run = dict(_suite()["run"])
        run.update({"mode": "external",
                    "firmware_version_at_first_boot": "1.4.2",
                    "firmware_version_at_last_boot": "1.4.2",
                    "single_continuous_run": True, "interruptions": 0,
                    "config_snapshot_start_sha256": "b" * 64,
                    "config_snapshot_end_sha256": "b" * 64,
                    "station": {"vendor_name": vendor, "model": model, "serial_number": "SN1"}})
        return _suite(run=run)

    def test_a_third_party_device_with_all_gates_held_can_pass(self):
        report = _build(self._external("Acme Chargers", "AC22-7"))
        self.assertEqual(report["S1"]["run_kind"], "external_device")
        self.assertEqual(report["S1"]["verdict"], "PASS")

    def test_the_suites_own_reference_station_cannot_pass_even_in_external_mode(self):
        report = _build(self._external("ocppconform", "ReferenceCP"))
        self.assertEqual(report["S1"]["run_kind"], "external_reference")
        self.assertEqual(report["S1"]["verdict"], "INCONCLUSIVE")
        self.assertIn("reference station", report["S1"]["verdict_reason"])
        self.assertIn("cannot report PASS", report["S1"]["mode_note"])


    def test_a_skip_names_the_bench_action_it_needed(self):
        suite = _suite()
        suite["summary"].update({"passed": 0, "skipped": 1})
        suite["cases"] = [{"id": "TC_E_112_CS", "block": "E", "status": "skip",
                           "error": "needs a physical action at the charge point",
                           "needs_physical_action": True}]
        report = _build(suite)
        entry = report["S6"]["classes"]["physical_action_unavailable"][0]
        self.assertEqual(entry["bench_action"], "cut and restore power to the station")
        self.assertEqual(report["S6"]["bench_actions"]["cut and restore power to the station"], 1)
        text = precert.render_markdown(report)
        self.assertIn("needs: cut and restore power to the station", text)
        self.assertIn("no action API", text)

    def test_the_matrix_says_it_is_evidence_about_the_suite(self):
        text = precert.render_markdown(_build(_suite()))
        self.assertIn("evidence about the suite, not about the device under test", text)

    def test_a_matrix_from_another_commit_is_refused(self):
        import json as _json
        import tempfile as _tempfile

        run = dict(_suite()["run"])
        run["tool_commit"] = "a" * 40
        suite = _suite(run=run)
        with _tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "suite.json"
            path.write_text(_json.dumps(suite), encoding="utf-8")
            matrix = Path(tmp) / "fault-matrix.json"
            matrix.write_text(_json.dumps({"commit": "b" * 40, "run_id": "1",
                                           "faults": [{"fault": "f", "caught": True}]}), encoding="utf-8")
            report = precert.build(Path(tmp), fault_matrix=matrix)
        self.assertEqual(report["S7"]["rows"], [])
        self.assertIn("not attached", report["S7"]["provenance"]["refused"])
        self.assertIn("not attached", precert.render_markdown(report))

    def test_a_matrix_from_the_same_commit_is_attached_with_its_provenance(self):
        import json as _json
        import tempfile as _tempfile

        run = dict(_suite()["run"])
        run["tool_commit"] = "c" * 40
        suite = _suite(run=run)
        with _tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "suite.json"
            path.write_text(_json.dumps(suite), encoding="utf-8")
            matrix = Path(tmp) / "fault-matrix.json"
            matrix.write_text(_json.dumps({"commit": "c" * 40, "run_id": "42",
                                           "faults": [{"fault": "f", "caught": True}]}), encoding="utf-8")
            report = precert.build(Path(tmp), fault_matrix=matrix)
        self.assertEqual(len(report["S7"]["rows"]), 1)
        self.assertEqual(report["S7"]["provenance"]["run_id"], "42")
        self.assertIsNone(report["S7"]["provenance"]["refused"])

    def test_markdown_carries_the_lab_caveat_and_every_section_heading(self):
        text = precert.render_markdown(_build(_suite()))
        for number in range(1, 11):
            self.assertIn(f"## S{number}.", text)
        self.assertIn("No OCA laboratory ran this", text)


if __name__ == "__main__":
    unittest.main()


class DevicePrerequisiteSkipTest(unittest.TestCase):
    """A device that does not meet a table's premise is a fact about the device, not a harness bug.

    TC_K_38_CS is written for a station that does not support smart charging. Against a device that
    does, the case skips carrying the station's own answer; filing that as a harness error would
    blame the suite for a property of the device under test.
    """

    def test_a_device_prerequisite_skip_is_not_a_harness_error(self):
        suite = _suite()
        suite["summary"].update({"passed": 0, "skipped": 1})
        suite["cases"] = [{
            "id": "TC_K_38_CS", "block": "K", "status": "skip",
            "error": "device prerequisite not met: the station supports SmartChargingCtrlr.Enabled "
                     "(attributeStatus=Accepted, value='true'), and this case's prerequisite is a "
                     "station that does not, so the case is not about this device",
        }]
        classes = _build(suite)["S6"]["classes"]
        self.assertEqual([c["case"] for c in classes["device_prerequisite_not_met"]], ["TC_K_38_CS"])
        self.assertEqual(classes["harness_error"], [])
        text = precert.render_markdown(_build(suite))
        self.assertIn("the station supports SmartChargingCtrlr.Enabled", text)


class ThePerEditionAnchorTest(unittest.TestCase):
    """A case is anchored in the edition the run tested, not in the one its metadata was written for.

    The case's own `part6` string was written from one edition. The two editions do not agree, and
    the anchor table holds every edition: TC_K_38_CS cites Table 189 while the held Edition 3
    prints it at Table 285, page 350, and Edition 4 numbers no tables and prints it at page 371. A
    report that repeats the case's own string sends a firmware engineer to a row that does not say
    what the report claims. A case the tested edition does not carry at all says so.
    """

    def _suite(self, edition: str, case_id: str, part6: str) -> dict:
        suite = _suite()
        suite["suite"]["ocpp_version"] = "2.0.1"
        suite["suite"]["part6_document"] = "OCPP 2.0.1 Part 6"
        suite["suite"]["part6_edition"] = edition
        suite["summary"].update({"total": 1, "ran": 1, "passed": 1})
        suite["cases"] = [
            {"id": case_id, "block": case_id[3], "title": "t", "status": "pass", "checks": 1,
             "failed_checks": 0, "duration_s": 0.1, "part5": "M", "part6": part6, "notes": ""}
        ]
        return suite

    def _anchor(self, suite: dict) -> str:
        return _build(suite)["S4"]["cases"][0]["document_anchor"]

    def test_a_case_whose_cited_table_is_the_one_the_document_prints(self) -> None:
        # TC_A_01_CS cites Table 1 and the held Edition 3 prints Table 1: no second number to give.
        anchor = self._anchor(self._suite("3", "TC_A_01_CS", "Part 6 (2023-06-30) Table 1, TC_A_01_CS"))
        self.assertEqual("Edition 3 FINAL, 2024-05-06, Table 1, page 4", anchor)
        self.assertNotIn("the case cites", anchor)

    def test_a_case_whose_cited_table_differs_names_both_numbers(self) -> None:
        anchor = self._anchor(self._suite("3", "TC_K_38_CS", "Part 6 (2023-06-30) Table 189, TC_K_38_CS"))
        self.assertIn("Table 285, page 350", anchor)
        self.assertIn("the case cites Table 189", anchor)

    def test_an_edition_that_numbers_no_tables_prints_no_table_number(self) -> None:
        anchor = self._anchor(self._suite("4", "TC_K_38_CS", "Part 6 (2023-06-30) Table 189, TC_K_38_CS"))
        self.assertEqual("Edition 4, 2025-12-03, page 371", anchor)
        self.assertNotIn("Table", anchor, "an Edition 4 run printed a table number the edition does not print")

    def test_a_case_the_tested_edition_does_not_carry_says_so(self) -> None:
        # TC_B_08_CS is in the 2023-06-30 list; Edition 4 gives its table number to a CSMS case.
        anchor = self._anchor(self._suite("4", "TC_B_08_CS", "Part 6 (2023-06-30) Table 8, TC_B_08_CS"))
        self.assertTrue(anchor.startswith("not in this document:"), anchor)
        self.assertIn("not in the 2025-12-03 list", anchor)


class TheCitationChainTest(unittest.TestCase):
    """A defect names a requirement the document prints for that case, or says why it cannot.

    Three ways a defect can fail to: the check cites a step instead of an id, it cites an id the
    document's row for the case does not name, or the case's row names nothing. They need
    different fixes, so the report states which one it is rather than one vague "no requirement".
    """

    def _suite(self, case_id: str, cited: str, edition: str = "4") -> dict:
        suite = _suite()
        suite["suite"].update({"ocpp_version": "2.0.1", "part6_document": "OCPP 2.0.1 Part 6",
                               "part6_edition": edition})
        suite["summary"].update({"total": 1, "ran": 1, "failed": 1, "passed": 0})
        suite["cases"] = [{
            "id": case_id, "block": case_id[3], "title": "t", "status": "fail", "checks": 1,
            "failed_checks": 1, "duration_s": 0.1, "part5": "M", "notes": "",
            "part6": "Part 6 (2023-06-30) Table 16, " + case_id,
            "requirements": "B01.FR.01",
            "checks": [{"name": "the check", "ok": False, "detail": "saw something else", "fr": cited}],
            "failures": [{"check": "the check", "detail": "saw something else"}],
        }]
        return suite

    def _defect(self, suite: dict) -> dict:
        return _build(suite)["S5"]["defects"][0]

    def test_a_check_citing_a_requirement_the_document_prints_for_the_case(self) -> None:
        # TC_B_01_CS's Edition 4 row names B01.FR.01, B01.FR.05 and B01.FR.09.
        defect = self._defect(self._suite("TC_B_01_CS", "Part 6 (2.0.1) TC_B_01_CS, B01.FR.01: the station provides general information"))
        self.assertEqual("agrees", defect["citation_state"])
        self.assertEqual(["B01.FR.01", "B01.FR.05", "B01.FR.09"], defect["document_requirements"])
        self.assertEqual("page 28", defect["page"])
        self.assertIn("B01.FR.05", defect["citation_chain"]["unnamed_by_check"])

    def test_a_check_citing_a_requirement_the_row_does_not_name_is_flagged(self) -> None:
        defect = self._defect(self._suite("TC_B_01_CS", "Part 6 (2.0.1) TC_B_01_CS, C99.FR.07: not this case's requirement"))
        self.assertEqual("cites_a_requirement_the_document_does_not_name", defect["citation_state"])

    def test_a_check_citing_a_step_and_no_id_says_so(self) -> None:
        defect = self._defect(self._suite("TC_B_01_CS", "Part 6 (2.0.1) section 2.18 reusable state Booted, step 3"))
        self.assertEqual("cites_no_requirement", defect["citation_state"])

    def test_a_case_the_tested_edition_does_not_carry_has_no_row_to_cite(self) -> None:
        defect = self._defect(self._suite("TC_B_08_CS", "Part 6 (2.0.1) TC_B_08_CS, B08.FR.01: something"))
        self.assertEqual("no_document_row", defect["citation_state"])
        self.assertIn("prints no row", defect["page"])


class TheDefectIdentityTest(unittest.TestCase):
    """A defect's id is what the defect is, and its first-seen comes from a stored baseline.

    A counter makes D-001 a different defect in the next run, so two reports cannot be compared and
    "status: new" says nothing. The id is a digest of the case and the failing check, which is what
    a defect is; the first-seen date comes from a baseline file the report reads and a separate flag
    writes, never from whatever the last report happened to leave on disk.
    """

    def _suite(self, *checks: str) -> dict:
        suite = _suite()
        suite["suite"].update({"ocpp_version": "2.0.1", "part6_edition": "4"})
        suite["run"]["started_at"] = "2027-01-01T00:00:00Z"
        suite["summary"].update({"total": 1, "ran": 1, "failed": 1, "passed": 0})
        suite["cases"] = [{
            "id": "TC_B_01_CS", "block": "B", "title": "t", "status": "fail", "checks": len(checks),
            "failed_checks": len(checks), "duration_s": 0.1, "part5": "M", "notes": "",
            "part6": "Part 6 (2023-06-30) Table 16, TC_B_01_CS",
            "checks": [{"name": one, "ok": False, "detail": "no", "fr": "B01.FR.01"} for one in checks],
            "failures": [{"check": one, "detail": "no"} for one in checks],
        }]
        return suite

    def test_the_id_is_the_case_and_the_check_and_nothing_else(self) -> None:
        from ocppconform import precert as module

        one = module.defect_id("TC_B_01_CS", "the check")
        self.assertEqual(one, module.defect_id("TC_B_01_CS", "the check"))
        self.assertNotEqual(one, module.defect_id("TC_B_01_CS", "another check"))
        self.assertNotEqual(one, module.defect_id("TC_B_02_CS", "the check"))
        self.assertTrue(one.startswith("D-") and len(one) == 14, one)

    def test_the_id_does_not_depend_on_the_order_the_defects_come_in(self) -> None:
        first = _build(self._suite("check one", "check two"))["S5"]["defects"]
        second = _build(self._suite("check two", "check one"))["S5"]["defects"]
        self.assertEqual(
            {d["check"]: d["defect_id"] for d in first},
            {d["check"]: d["defect_id"] for d in second},
            "the id moved when the run order changed",
        )

    def test_without_a_baseline_a_defect_is_new_and_says_so(self) -> None:
        defect = _build(self._suite("the check"))["S5"]["defects"][0]
        self.assertEqual("new", defect["status"])
        self.assertEqual("2027-01-01T00:00:00Z", defect["first_seen"])
        text = precert.render_markdown(_build(self._suite("the check")))
        self.assertIn("no baseline carried it", text)

    def test_a_baseline_makes_the_same_defect_known_with_its_first_date(self) -> None:
        import json as _json
        import pathlib as _pathlib
        import tempfile as _tempfile

        from ocppconform import precert as module

        defect = _build(self._suite("the check"))["S5"]["defects"][0]
        with _tempfile.TemporaryDirectory() as tmp:
            baseline = _pathlib.Path(tmp) / "baseline.json"
            module.write_baseline(baseline, [defect], generated_at="2027-01-01T00:00:00Z")
            stored = _json.loads(baseline.read_text(encoding="utf-8"))["defects"]
            self.assertEqual([defect["defect_id"]], list(stored))
            later = module.build(_run_dir(self._suite("the check")), baseline=baseline)
            known = later["S5"]["defects"][0]
            self.assertEqual("known", known["status"])
            self.assertEqual("2027-01-01T00:00:00Z", known["first_seen"])
            # A later run that sees the same defect keeps the earliest date it was recorded with.
            module.write_baseline(baseline, [dict(known, first_seen="2027-02-02T00:00:00Z")],
                                  generated_at="2027-02-02T00:00:00Z")
            again = _json.loads(baseline.read_text(encoding="utf-8"))["defects"]
            self.assertEqual("2027-01-01T00:00:00Z", again[defect["defect_id"]]["first_seen"])


def _run_dir(suite: dict):
    """A directory holding this suite, for the paths that take a run directory rather than a dict."""
    import json as _json
    import pathlib as _pathlib
    import tempfile as _tempfile

    directory = _tempfile.mkdtemp()
    _pathlib.Path(directory, "suite.json").write_text(_json.dumps(suite), encoding="utf-8")
    return directory


class TheContinuityBlockTest(unittest.TestCase):
    """A continuity fact the run could not take says why, and "None" is not a value in a report.

    A simulated run builds a fresh station per case, so there is no single device whose
    configuration could be read at both ends. The run records that reason; the report printed the
    Python literal None for the hash, which a reader takes as a value.
    """

    def _manifest(self, **run) -> dict:
        suite = _suite()
        suite["run"].update(run)
        return _build(suite)["S2"]["time"]

    def test_a_missing_snapshot_prints_the_runs_own_reason(self) -> None:
        time_block = self._manifest(
            config_snapshot_start_sha256=None,
            config_snapshot_end_sha256=None,
            config_snapshot_note="a simulated run has no single station to snapshot",
        )
        self.assertEqual("unknown", time_block["config_snapshot_start_sha256"]["value"])
        self.assertIn("no single station to snapshot", time_block["config_snapshot_start_sha256"]["reason"])
        self.assertNotIn("None", str(time_block["config_snapshot_start_sha256"]))

    def test_a_snapshot_the_run_took_prints_its_hash(self) -> None:
        time_block = self._manifest(config_snapshot_start_sha256="c" * 64,
                                    config_snapshot_end_sha256="c" * 64)
        self.assertEqual("c" * 64, time_block["config_snapshot_start_sha256"])

    def test_the_three_facts_are_printed_as_the_run_recorded_them(self) -> None:
        time_block = self._manifest(single_continuous_run=True, interruptions=0)
        self.assertIs(True, time_block["single_continuous_run"])
        self.assertEqual(0, time_block["interruptions"])


class TheOptionalFeatureAppendixTest(unittest.TestCase):
    """S3's second half: every Part 5 option id, and what the run did with the cases that exercise it.

    A certificate lists each option twice - tested during certification, and supported according to
    the vendor. The first is measurable from the run; the second comes from a PICS declaration the
    run may not carry, and says so rather than guessing. The option list is per document, so a 2.1
    list must not be printed over a 2.0.1 run.
    """

    def _rows(self, protocol: str, statuses: dict) -> dict:
        suite = _suite()
        suite["suite"]["ocpp_version"] = protocol
        suite["cases"] = [
            {"id": case_id, "block": "A", "title": "t", "status": status, "checks": 1,
             "failed_checks": 0, "duration_s": 0.1, "part5": "M", "notes": ""}
            for case_id, status in statuses.items()
        ]
        return {row["option"]: row for row in _build(suite)["S3"]["options"]["rows"]}

    def test_an_option_whose_cases_all_passed_is_tested(self) -> None:
        # AS-1 maps to TC_A_07_CS in the held option list.
        rows = self._rows("2.1", {"TC_A_07_CS": "pass"})
        self.assertEqual("tested", rows["AS-1"]["tested"])

    def test_an_option_whose_case_failed_is_not_reported_as_tested(self) -> None:
        rows = self._rows("2.1", {"TC_A_07_CS": "fail"})
        self.assertIn("failed", rows["AS-1"]["tested"])

    def test_an_option_whose_cases_were_skipped_is_not_tested_and_not_failed(self) -> None:
        rows = self._rows("2.1", {"TC_A_07_CS": "skip"})
        tested = rows["AS-1"]["tested"]
        self.assertIn("not tested", tested)
        self.assertNotIn("failed", tested)  # a skip is neither a pass nor a failure

    def test_the_vendor_column_is_unknown_without_a_declaration(self) -> None:
        rows = self._rows("2.1", {"TC_A_07_CS": "pass"})
        self.assertIn("unknown", rows["AS-1"]["vendor"])

    def test_a_21_option_list_is_not_printed_over_a_201_run(self) -> None:
        """A 2.0.1 run gets the 2.0.1 list now; what must never happen is the 2.1 ids over it."""
        suite = _suite()
        suite["suite"]["ocpp_version"] = "2.0.1"
        appendix = _build(suite)["S3"]["options"]
        self.assertTrue(appendix["rows"])
        self.assertEqual(76, len(appendix["rows"]))
        self.assertNotIn("SC-10 (2.1)", {row["option"] for row in appendix["rows"]})

    def test_a_protocol_whose_list_is_not_held_says_which_list_it_does_hold(self) -> None:
        suite = _suite()
        suite["suite"]["ocpp_version"] = "1.6"
        appendix = _build(suite)["S3"]["options"]
        self.assertEqual([], appendix["rows"])
        self.assertIn("this run tested 1.6", appendix["empty"])

    def test_a_workbook_written_against_another_printing_is_named_not_refused(self) -> None:
        suite = self._with_workbook("VALID", {"C-01": "Yes"}, ["TC_A_01_CS"], spec="2025-06-30")
        suite["suite"]["part6_document"] = (
            "OCPP 2.0.1 Part 6 - Test Cases, Core & Advanced Security, Edition 4, 2025-12-03"
        )
        appendix = _build(suite)["S3"]["options"]
        self.assertTrue(appendix["printing_mismatch"]["spec_differs"])
        text = precert.render_markdown(_build(suite))
        self.assertIn("declares the 2025-06-30 printing", text)
        self.assertIn("this run used the 2025-12-03 printing", text)
        rows = {row["option"]: row for row in appendix["rows"]}
        self.assertIn("comparison against a different printing", rows["C-01"]["vendor"])

    def test_a_workbook_written_against_this_printing_gets_no_mismatch_sentence(self) -> None:
        suite = self._with_workbook("VALID", {"C-01": "Yes"}, ["TC_A_01_CS"], spec="2025-12-03")
        suite["suite"]["part6_document"] = (
            "OCPP 2.0.1 Part 6 - Test Cases, Core & Advanced Security, Edition 4, 2025-12-03"
        )
        self.assertIsNone(_build(suite)["S3"]["options"]["printing_mismatch"])

    def _with_workbook(self, verdict: str, optional: dict, cases: list[str], spec: str = "") -> dict:
        """A suite whose run carried a workbook built here, with the form's own verdict on it."""
        directory = Path(tempfile.mkdtemp())
        path = directory / "pics.xlsx"
        _write_workbook(
            path,
            {
                "Explanation": [
                    ["Protocol Implementation Conformance Statement"],
                    ["PICS Version:", "3.0.6"],
                    ["Date:", "46342"],
                    *([["OCPP Spec Version", f"Edition 4 FINAL, {spec}"]] if spec else []),
                ],
                "Statement of Approval": [
                    ["Statement of Approval", "Statement of Approval is currently:", verdict],
                ],
                "Optional features": [
                    ["Optional features"],
                    ["Id", "Core Features", "Supported / Present"],
                    *[[ident, "feature", answer] for ident, answer in optional.items()],
                ],
                "Charging Station Testcases": [
                    ["The following list contains all test cases"],
                    ["Testcase", "Certification Profile", "Name", "Mandatory / Conditional"],
                    *[[case, "Core", "n", "M"] for case in cases],
                ],
            },
        )
        suite = _suite()
        suite["suite"]["ocpp_version"] = "2.0.1"
        suite["declaration"] = {"path": str(path), "sha256": "0" * 64}
        return suite

    def test_a_filled_workbook_gives_yes_no_and_not_answered_as_three_states(self) -> None:
        suite = self._with_workbook(
            "VALID", {"C-01": "Yes", "C-02": "No", "C-03": ""}, ["TC_A_01_CS"]
        )
        rows = {row["option"]: row for row in _build(suite)["S3"]["options"]["rows"]}
        self.assertEqual("yes", rows["C-01"]["vendor"])
        self.assertEqual("no", rows["C-02"]["vendor"])
        self.assertEqual("not answered in the workbook", rows["C-03"]["vendor"])
        # An option the workbook has no row for at all is a fourth fact, not a "no".
        self.assertEqual("no row for this option in the workbook", rows["C-04"]["vendor"])

    def test_a_template_workbook_declares_nothing_and_is_not_read_as_a_no(self) -> None:
        suite = self._with_workbook(
            "INVALID", {"C-01": "No", "C-02": "No", "C-03": "No"}, ["TC_A_01_CS"]
        )
        appendix = _build(suite)["S3"]["options"]
        self.assertEqual("unfilled", appendix["declaration_state"])
        self.assertEqual(
            {"nothing: the workbook is not a filled-in declaration"},
            {row["vendor"] for row in appendix["rows"]},
        )
        text = precert.render_markdown(_build(suite))
        self.assertIn("Statement of Approval reads INVALID", text)
        # The verdict is the form's own, and the sheets it marks are named.
        self.assertIn("That verdict is the form's, not this report's", text)
        self.assertIn("per-sheet checks that do not read VALID: Statement of Approval", text)

    def test_the_report_names_the_pics_it_read(self) -> None:
        suite = self._with_workbook("INVALID", {"C-01": "No"}, ["TC_A_01_CS"])
        documents = _build(suite)["S2"]["documents"]
        self.assertEqual("3.0.6", documents["pics_version"])
        self.assertEqual("2026-11-16", documents["pics_statement_date"])
        self.assertEqual("INVALID", documents["pics_form_verdict"])
        self.assertIn("Statement of Approval", documents["pics_sections_not_valid"])

    def test_a_run_without_a_workbook_says_which_pics_field_is_unknown_and_why(self) -> None:
        documents = _build(_suite())["S2"]["documents"]
        self.assertIn("does not state its own version", documents["pics_version"]["reason"])

    def test_the_workbook_lag_is_named_with_the_case_it_does_not_explain(self) -> None:
        suite = self._with_workbook("VALID", {"C-01": "Yes"}, ["TC_A_01_CS"])
        lag = _build(suite)["S3"]["options"]["pics_lag"]
        self.assertIn("TC_B_19_CS", lag["in_edition"])
        # Registered but not part of the Edition 4 list: the workbook is not why it is absent.
        self.assertEqual(["TC_B_08_CS"], lag["not_in_edition"])
        text = precert.render_markdown(_build(suite))
        self.assertIn("lags the Edition 4 case list", text)
        self.assertIn("is registered but is not part of the Edition 4 case list", text)


class TheCaseTableSaysWhatEachCaseStartedFrom(unittest.TestCase):
    """S4's last column: fresh station, restored station, or a restore that did not go back."""

    def _row(self, boundary) -> dict:
        suite = _suite()
        suite["cases"][0]["boundary"] = boundary
        return _build(suite)["S4"]["cases"][0]

    def test_a_fresh_station_is_named(self) -> None:
        row = self._row({"mode": "fresh reference station", "detail": "created for this case"})
        self.assertEqual("fresh station", row["boundary"])

    def test_a_restored_station_is_named(self) -> None:
        row = self._row({"mode": "restored station", "restored": True, "restore_failures": []})
        self.assertEqual("restored station", row["boundary"])

    def test_a_restore_that_did_not_go_back_is_visible_on_the_case(self) -> None:
        row = self._row({"mode": "restored station", "restored": False,
                         "restore_failures": ["device model: timed out"]})
        self.assertIn("1 step(s) did not go back", row["boundary"])

    def test_a_run_that_recorded_no_boundary_says_so_rather_than_nothing(self) -> None:
        row = self._row(None)
        self.assertEqual("not recorded", row["boundary"])

    def test_the_report_prints_the_column_and_the_unrestored_cases(self) -> None:
        suite = _suite()
        suite["cases"][0]["boundary"] = {"mode": "restored station", "restored": False,
                                          "restore_failures": ["device model: timed out"]}
        text = precert.render_markdown(_build(suite))
        self.assertIn("| Started from |", text)
        self.assertIn("did not go back", text)
        self.assertIn("A station that did not go back", text)


class TheReproductionSectionTest(unittest.TestCase):
    """S10's command has to be a command, and its artifact list has to cover what the run wrote.

    The recorded argv begins with the file Python was pointed at, so the section printed
    "/path/to/__main__.py, run, --protocol, 2.0.1" - a Reproduction section a reader cannot reproduce
    anything from. And the list held the report files only, not the invocation record that says how
    the run was made.
    """

    def test_the_interpreter_path_becomes_the_command(self) -> None:
        self.assertEqual(
            "ocppconform run --case TC_A_01_CS",
            precert.reproduction_command(["/workspace/x/src/ocppconform/__main__.py", "run", "--case", "TC_A_01_CS"]),
        )
        self.assertEqual(
            "ocppconform run", precert.reproduction_command(["python", "-m", "ocppconform", "run"])
        )

    def test_an_argument_with_a_space_is_quoted(self) -> None:
        command = precert.reproduction_command(["ocppconform", "run", "--out", "/tmp/two words"])
        self.assertIn("'/tmp/two words'", command)

    def test_a_run_with_no_recorded_command_says_so(self) -> None:
        self.assertIn("unknown", precert.reproduction_command([]))

    def test_an_unrecorded_command_does_not_print_the_manifests_unknown_object(self) -> None:
        """The manifest records a missing command as {"value": "unknown", "reason": ...}.

        Passed straight through, S10 printed "value reason" where a command belongs - a reproduction
        section whose command is the keys of the tool's own unknown marker.
        """
        command = precert.reproduction_command({"value": "unknown", "reason": "the run directory holds no invocation.json argv"})
        self.assertEqual("unknown: the run directory holds no invocation.json argv", command)
        self.assertNotIn("value", command)

    def test_the_inputs_the_run_was_given_are_named_with_their_hashes(self) -> None:
        """A reader repeating the run needs the PICS and the image, and neither is in the run directory."""
        suite = _suite()
        suite["declaration"] = {"path": "/held/pics.xlsx", "sha256": "a" * 64}
        suite["firmware"] = {"image": {"name": "station-1.2.3.bin", "sha256": "b" * 64, "bytes": 4096}}
        report = _build(suite)
        names = {one["name"] for one in report["S10"]["inputs"] if one.get("name")}
        self.assertEqual({"pics.xlsx", "station-1.2.3.bin"}, names)
        text = precert.render_markdown(report)
        self.assertIn("| pics.xlsx | " + "a" * 64, text)
        self.assertIn("| station-1.2.3.bin | " + "b" * 64 + " | 4096 |", text)

    def test_a_run_that_was_given_neither_says_so_for_each(self) -> None:
        report = _build(_suite())
        text = precert.render_markdown(report)
        self.assertIn("this run recorded no PICS declaration", text)
        self.assertIn("no firmware image was given to this run", text)
        self.assertEqual(2, len(report["S10"]["inputs"]))

    def test_the_inputs_are_not_mixed_into_the_artifact_list(self) -> None:
        suite = _suite()
        suite["declaration"] = {"path": "/held/pics.xlsx", "sha256": "a" * 64}
        report = _build(suite)
        self.assertNotIn("pics.xlsx", {one["name"] for one in report["S10"]["artifacts"]})

    def test_the_artifact_list_covers_the_invocation_record(self) -> None:
        import json as _json
        import pathlib as _pathlib
        import tempfile as _tempfile

        directory = _pathlib.Path(_tempfile.mkdtemp())
        (directory / "suite.json").write_text(_json.dumps(_suite()), encoding="utf-8")
        run_dir = directory / "runs" / "20270101T000000Z-1"
        run_dir.mkdir(parents=True)
        (run_dir / "invocation.json").write_text(
            _json.dumps({"argv": ["/x/__main__.py", "run", "--case", "TC_A_01_CS"]}), encoding="utf-8"
        )
        artifacts = {one["name"] for one in precert.build(directory)["S10"]["artifacts"]}
        self.assertIn("runs/20270101T000000Z-1/invocation.json", artifacts)
        self.assertIn("suite.json", artifacts)


class TheFaultMatrixAppendixTest(unittest.TestCase):
    """S7's appendix: the matrix's own manifest, its faults, and the ones it missed.

    The table read `expected_case` and `expected_check` while the matrix this suite writes names them
    `case` and `check`, so a real matrix printed None in both columns - a table about nothing. A
    matrix from another commit is refused outright, and a refusal is not a measurement: it must not
    print "0 of 0 faults were caught" as if the suite had been tried.
    """

    def _report(self, matrix: dict, *, commit: str | None = None):
        import json as _json
        import pathlib as _pathlib
        import tempfile as _tempfile

        directory = _pathlib.Path(_tempfile.mkdtemp())
        suite = _suite()
        suite["run"]["tool_commit"] = commit or "a" * 40
        (directory / "suite.json").write_text(_json.dumps(suite), encoding="utf-8")
        path = directory / "fault-matrix.json"
        path.write_text(_json.dumps(matrix), encoding="utf-8")
        return precert.build(directory, fault_matrix=path)

    def _matrix(self, **over) -> dict:
        matrix = {
            "commit": "a" * 40,
            "run_id": "7",
            "faults": [
                {"fault": "status_before_boot", "case": "TC_B_01_CS", "check": "the first message is a BootNotificationRequest", "caught": True, "miss_kind": None},
                {"fault": "no_boot_at_all", "case": "TC_B_02_CS", "check": "the station boots", "caught": False, "miss_kind": "undetected: the case passed"},
            ],
        }
        matrix.update(over)
        return matrix

    def test_a_matrix_this_suite_writes_names_its_cases_and_checks(self) -> None:
        text = precert.render_markdown(self._report(self._matrix()))
        self.assertIn("| status_before_boot | TC_B_01_CS | the first message is a BootNotificationRequest | yes |", text)
        self.assertNotIn("| None |", text)

    def test_a_missed_fault_says_why_it_was_missed(self) -> None:
        text = precert.render_markdown(self._report(self._matrix()))
        self.assertIn("NO - undetected: the case passed", text)

    def test_the_matrix_files_own_hash_is_in_the_report(self) -> None:
        report = self._report(self._matrix())
        self.assertRegex(report["S7"]["file"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertIn(report["S7"]["file"]["sha256"], precert.render_markdown(report))

    def test_a_matrix_from_another_commit_is_refused_and_not_counted(self) -> None:
        report = self._report(self._matrix(commit="b" * 40), commit="a" * 40)
        self.assertIn("not attached", report["S7"]["provenance"]["refused"])
        text = precert.render_markdown(report)
        self.assertNotIn("of 2 faults were caught", text)
        self.assertIn("not attached", text)


class TheThreePremiseClassesTest(unittest.TestCase):
    """A case that did not judge the device says which of three things stopped it.

    They have different consequences and a reader acts differently on each: the device does not
    have the capability the table is written for (the requirement does not reach it), the run could
    not read the premise (repeat the run), or the case needed a rig or an EV that was not there
    (build the bench). Collapsing them into one "skipped" state is how a suite reports a device
    fact, a harness failure and a missing rig as the same thing.
    """

    def _suite_with_one_of_each(self) -> dict:
        suite = _suite()
        suite["summary"].update({"passed": 0, "skipped": 3, "ran": 3, "total": 3})
        suite["cases"] = [
            {
                "id": "TC_K_38_CS", "block": "K", "status": "skip",
                "error": "device prerequisite not met: the station supports SmartChargingCtrlr.Enabled "
                         "(attributeStatus=Accepted, value='true'), and this case's prerequisite is a "
                         "station that does not, so the case is not about this device",
            },
            {
                "id": "TC_H_01_CS", "block": "H", "status": "skip",
                "error": "premise could not be checked: GetVariables for ReservationCtrlr.Available "
                         "answered CALLERROR SecurityError: Charging station is not registered, so the "
                         "premise this case is written for could not be read on this run",
            },
            {
                "id": "TC_E_01_CS", "block": "E", "status": "skip",
                "needs_physical_action": True,
                "error": "this case needs the EV to start and stop the transaction, and no rig answered",
            },
        ]
        return suite

    def test_each_premise_lands_in_its_own_class(self) -> None:
        classes = _build(self._suite_with_one_of_each())["S6"]["classes"]
        self.assertEqual([c["case"] for c in classes["device_prerequisite_not_met"]], ["TC_K_38_CS"])
        self.assertEqual([c["case"] for c in classes["premise_unchecked"]], ["TC_H_01_CS"])
        self.assertEqual([c["case"] for c in classes["physical_action_unavailable"]], ["TC_E_01_CS"])
        self.assertEqual(classes["harness_error"], [])

    def test_the_report_prints_three_distinct_states(self) -> None:
        text = precert.render_markdown(_build(self._suite_with_one_of_each()))
        for heading in ("**device_prerequisite_not_met** (1)", "**premise_unchecked** (1)",
                        "**physical_action_unavailable** (1)"):
            self.assertIn(heading, text, heading)
        # The three sentences a maker acts on, and no two of them say the same thing.
        self.assertIn("the table's requirement does not reach it", text)
        self.assertIn("nothing here is a finding about the device, and nothing here is a pass", text)
        self.assertIn("the device refused the question", text)
        self.assertIn("The run has to be repeated; this is not a finding about the device.", text)
        self.assertIn("no rig supplied it", text)
        self.assertIn("[needs: start and stop energy transfer]", text)

class BenchActionsInStepTest(unittest.TestCase):
    """The package's bench-action table and docs/BENCH.md must say the same thing.

    The report used to read the repository's docs/BENCH.md at report time. From an installed
    package there is no docs/ beside it, so every skip silently lost the action a maker has to
    build; the source tree could not see the failure and the CI suite job could. The mapping now
    travels with the package, and this keeps it equal to the document a bench reads.
    """

    def test_the_mapping_matches_the_document(self):
        import pathlib
        import re

        from ocppconform.bench_actions import BENCH_ACTIONS

        doc = pathlib.Path(__file__).resolve().parent.parent / "docs" / "BENCH.md"
        if not doc.exists():  # an installed package has no docs/ beside the tests
            self.skipTest("docs/BENCH.md is not in this tree")
        mapping: dict[str, str] = {}
        for line in doc.read_text(encoding="utf-8").splitlines():
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 2 or cells[0] in ("Bench action", "---") or set(cells[1]) <= {"-"}:
                continue
            action, cases = cells
            for case_id in re.findall(r"TC_[A-Z0-9_]+_CS", cases):
                mapping[case_id] = action
        self.assertEqual(BENCH_ACTIONS, mapping)


class StationLostSentenceTest(unittest.TestCase):
    """A station that stops responding is a finding with a sentence, not an error count.

    "1 error" tells a client our tool broke. "The station stopped responding during TC_T_01_CS; the
    2 cases after it did not run" tells them what their device did and what the report therefore
    cannot say.
    """

    def test_the_page_names_the_case_the_station_died_during(self):
        suite = _suite()
        suite["summary"].update({"passed": 0, "ran": 3, "not_run": 2, "station_lost": 1})
        suite["cases"] = [
            {"id": "TC_T_01_CS", "block": "T", "status": "station_lost",
             "error": "the station went away and did not come back within 90s"},
            {"id": "TC_T_02_CS", "block": "T", "status": "not_run",
             "error": "the station was gone; this case was not run"},
            {"id": "TC_T_03_CS", "block": "T", "status": "not_run",
             "error": "the station was gone; this case was not run"},
        ]
        report = _build(suite)
        self.assertEqual(report["S1"]["verdict"], "INCONCLUSIVE")
        self.assertIn("TC_T_01_CS", report["station_lost_sentence"])
        self.assertIn("did not run", report["station_lost_sentence"])
        self.assertNotIn("1 error", report["station_lost_sentence"])
        text = precert.render_markdown(report)
        self.assertIn("stopped responding during TC_T_01_CS", text)


def _pics_workbook(path: Path, sheets: dict[str, list[list[str]]]) -> None:
    """A PICS workbook with the given sheets, built here: no OCA workbook is committed."""
    import zipfile

    def cell(ref: str, value: str) -> str:
        text = str(value).replace("&", "&amp;").replace("<", "&lt;")
        return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'

    def sheet(rows: list[list[str]]) -> str:
        body = []
        for row_index, row in enumerate(rows, start=1):
            cells = "".join(
                cell(f"{chr(ord('A') + column)}{row_index}", value)
                for column, value in enumerate(row)
                if value not in (None, "")
            )
            body.append(f'<row r="{row_index}">{cells}</row>')
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData>{"".join(body)}</sheetData></worksheet>'
        )

    names = list(sheets)
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        + "".join(
            f'<sheet name="{name}" sheetId="{index + 1}" r:id="rId{index + 1}"/>'
            for index, name in enumerate(names)
        )
        + "</sheets></workbook>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{index + 1}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{index + 1}.xml"/>'
            for index in range(len(names))
        )
        + "</Relationships>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        for index, name in enumerate(names, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", sheet(sheets[name]))


class ThePerformanceComparisonTest(unittest.TestCase):
    """S8: the measured parameters beside what the vendor declared, and what that comparison is not.

    Two ways this section lies when it is built carelessly. A declared value that is not compared,
    or compared in the wrong direction, turns a parameter that came in above its declared value
    into a quiet "within". And a parameter the PICS declares that the run never measured is the one
    acceptance criterion the procedure states for this section - dropping it for having no
    measurement would hide the only failure this table can report.
    """

    def _suite_with_measurements(self, *parameters: dict) -> dict:
        suite = _suite()
        suite["performance"] = {
            "parameters": list(parameters),
            "caveat": "measured on this machine",
            "measured_on": "the machine that ran the suite",
        }
        return suite

    def _measured(self, name: str, max_ms: float, samples: int = 12) -> dict:
        if not samples:
            return {"name": name, "definition": "measured from this run's frames", "samples": 0,
                    "median_ms": None, "p95_ms": None, "max_ms": None}
        return {
            "name": name,
            "definition": "measured from this run's frames",
            "samples": samples,
            "median_ms": max_ms / 2,
            "p95_ms": max_ms * 0.9,
            "max_ms": max_ms,
        }

    def _build(self, suite: dict, pics=None):
        import tempfile as _tempfile

        directory = Path(_tempfile.mkdtemp())
        (directory / "suite.json").write_text(json.dumps(suite), encoding="utf-8")
        return precert.build(directory, pics=pics)

    def _fixture(self, declared: dict) -> Path:
        import tempfile as _tempfile

        path = Path(_tempfile.mkdtemp()) / "pics-performance-fixture.json"
        path.write_text(json.dumps({"parameters": declared}), encoding="utf-8")
        return path

    def test_a_declared_value_is_compared_and_the_report_says_it_is_a_fixture(self) -> None:
        suite = self._suite_with_measurements(self._measured("Boot time", 900.0))
        fixture = self._fixture({"Boot time": "2 s"})
        report = self._build(suite, pics=fixture)
        row = report["S8"]["rows"][0]
        self.assertEqual(row["declared_in_pics"], "2 s")
        self.assertIn("within", row["measured_vs_declared"])
        self.assertIn("max 900.0 ms against declared 2000 ms", row["measured_vs_declared"])
        self.assertEqual(report["S8"]["declared"]["kind"], "fixture")
        text = precert.render_markdown(report)
        self.assertIn("Fixture-backed", text)
        self.assertIn(fixture.name, text)

    def test_a_measurement_above_the_declared_value_says_over(self) -> None:
        suite = self._suite_with_measurements(self._measured("Boot time", 2500.0))
        report = self._build(suite, pics=self._fixture({"Boot time": "2 s"}))
        self.assertIn("over", report["S8"]["rows"][0]["measured_vs_declared"])
        self.assertNotIn("within", report["S8"]["rows"][0]["measured_vs_declared"])
        self.assertIn("measured and over the declared value: max 2500.0 ms against declared 2000 ms",
                      precert.render_markdown(report))

    def test_a_declared_parameter_the_run_never_measured_is_named(self) -> None:
        suite = self._suite_with_measurements(self._measured("Boot time", 900.0))
        report = self._build(suite, pics=self._fixture({"Boot time": "2 s", "Transaction time": "5 s"}))
        self.assertEqual(report["S8"]["declared"]["not_measured"], ["Transaction time"])
        text = precert.render_markdown(report)
        self.assertIn("Declared and not measured: Transaction time", text)
        self.assertIn("does not meet it", text)

    def test_a_declared_parameter_the_run_has_a_row_for_but_no_sample_is_still_named(self) -> None:
        """The run carries all six parameters as rows, so a declared one with 0 samples matched a row.

        It then read as "no measurement to compare" and never reached the not-measured list - the
        one acceptance criterion this section can fail, hidden by the shape of the run's own data.
        """
        suite = self._suite_with_measurements(self._measured("Boot time", 900.0), self._measured("Response time Authorize", 0, samples=0))
        report = self._build(suite, pics=self._fixture({"Boot time": "2 s", "Response time Authorize": "100 ms"}))
        self.assertEqual(report["S8"]["declared"]["not_measured"], ["Response time Authorize"])
        empty = [row for row in report["S8"]["rows"] if row["parameter"] == "Response time Authorize"][0]
        self.assertIn("not measured", empty["measured_vs_declared"])
        text = precert.render_markdown(report)
        self.assertIn("Declared and not measured: Response time Authorize", text)

    def test_a_column_with_no_measurement_says_so_instead_of_printing_none(self) -> None:
        suite = self._suite_with_measurements(self._measured("Response time Authorize", 0, samples=0))
        text = precert.render_markdown(self._build(suite))
        self.assertNotIn("None", text)
        self.assertIn("| Response time Authorize | 0 | not measured | not measured | not measured |", text)

    def test_the_three_states_read_as_three_different_facts(self) -> None:
        """Within, over and declared-and-not-measured are three facts and get three sentences.

        One shared sentence with a prefix swapped would let a reader skim the column and see one
        thing; the third state is not a measurement at all.
        """
        suite = self._suite_with_measurements(
            self._measured("Boot time", 900.0),
            self._measured("OCPP response time", 5000.0),
            self._measured("Response time Authorize", 0, samples=0),
        )
        report = self._build(
            suite,
            pics=self._fixture({"Boot time": "2 s", "OCPP response time": "2 s", "Response time Authorize": "100 ms"}),
        )
        rows = {row["parameter"]: row["measured_vs_declared"] for row in report["S8"]["rows"]}
        self.assertIn("measured and within the declared value", rows["Boot time"])
        self.assertIn("measured and over the declared value", rows["OCPP response time"])
        self.assertIn("declared and not measured", rows["Response time Authorize"])
        self.assertEqual(3, len({rows["Boot time"], rows["OCPP response time"], rows["Response time Authorize"]}))

    def test_an_unmeasured_declared_parameter_makes_the_verdict_inconclusive_and_names_it(self) -> None:
        """The report said PASS while its own S8 said the acceptance criterion was not met.

        Measuring every parameter the PICS declares is the one acceptance criterion the procedure
        states for that section, so an unmeasured one is a selected thing not measured.
        """
        suite = self._suite_with_measurements(self._measured("Boot time", 900.0), self._measured("Response time Authorize", 0, samples=0))
        report = self._build(suite, pics=self._fixture({"Response time Authorize": "100 ms"}))
        self.assertEqual("INCONCLUSIVE", report["S1"]["verdict"])
        self.assertIn("Response time Authorize", report["S1"]["verdict_reason"])
        self.assertIn("not measured", report["S1"]["verdict_reason"])
        self.assertIn("Response time Authorize", precert.render_markdown(report).split("## S1")[1].split("## S2")[0])

    def test_a_measurement_over_the_declared_value_does_not_move_the_verdict(self) -> None:
        """Over a declared value is not a failed case, so it must not turn a green run red."""
        suite = self._suite_with_measurements(self._measured("Boot time", 9000.0))
        report = self._build(suite, pics=self._fixture({"Boot time": "2 s"}))
        self.assertIn("measured and over the declared value", report["S8"]["rows"][0]["measured_vs_declared"])
        self.assertEqual([], report["S8"]["declared"]["not_measured"])
        self.assertNotIn("performance parameter", report["S1"]["verdict_reason"])

    def test_a_failure_still_beats_an_unmeasured_declared_parameter(self) -> None:
        suite = self._suite_with_measurements(self._measured("Response time Authorize", 0, samples=0))
        suite["summary"]["passed"] = 0
        suite["summary"]["failed"] = 1
        report = self._build(suite, pics=self._fixture({"Response time Authorize": "100 ms"}))
        self.assertEqual("FAIL", report["S1"]["verdict"])

    def test_a_word_where_a_quantity_belongs_is_not_turned_into_a_number(self) -> None:
        suite = self._suite_with_measurements(self._measured("Boot time", 900.0))
        report = self._build(suite, pics=self._fixture({"Boot time": "supported"}))
        comparison = report["S8"]["rows"][0]["measured_vs_declared"]
        self.assertIn("not a quantity in time", comparison)
        self.assertNotIn("within", comparison)

    def test_no_declaration_says_unknown_and_never_claims_a_fixture(self) -> None:
        suite = self._suite_with_measurements(self._measured("Boot time", 900.0))
        report = self._build(suite)
        self.assertEqual(report["S8"]["declared"]["kind"], "none")
        self.assertIn("unknown", report["S8"]["rows"][0]["declared_in_pics"])
        text = precert.render_markdown(report)
        self.assertNotIn("Fixture-backed", text)
        self.assertIn("Declared values: unknown", text)

    def test_a_pics_workbook_is_read_through_the_forms_own_reader(self) -> None:
        import tempfile as _tempfile

        path = Path(_tempfile.mkdtemp()) / "pics.xlsx"
        _pics_workbook(
            path,
            {
                "Performance": [
                    ["Parameter", "Declared value"],
                    ["Boot time", "2 s"],
                    ["Transaction time", "5 s"],
                ],
            },
        )
        suite = self._suite_with_measurements(self._measured("Boot time", 900.0))
        report = self._build(suite, pics=path)
        self.assertEqual(report["S8"]["declared"]["kind"], "workbook")
        self.assertEqual(report["S8"]["declared"]["sheet"], "Performance")
        self.assertIn("within", report["S8"]["rows"][0]["measured_vs_declared"])
        text = precert.render_markdown(report)
        self.assertIn("PICS workbook", text)
        self.assertNotIn("Fixture-backed", text)
        self.assertRegex(report["S8"]["declared"]["sha256"], r"^[0-9a-f]{64}$")

    def test_a_workbook_with_no_performance_sheet_says_so_instead_of_declaring_nothing(self) -> None:
        import tempfile as _tempfile

        path = Path(_tempfile.mkdtemp()) / "pics.xlsx"
        _pics_workbook(path, {"Profile selection": [["Certification profile", "Supported"], ["Core", "Yes"]]})
        suite = self._suite_with_measurements(self._measured("Boot time", 900.0))
        report = self._build(suite, pics=path)
        self.assertEqual(report["S8"]["declared"]["kind"], "workbook")
        self.assertIn("no sheet whose name contains 'performance'", report["S8"]["declared"]["note"])
        self.assertIn("no sheet whose name contains 'performance'", precert.render_markdown(report))


class The201OptionListTest(unittest.TestCase):
    """S3's option appendix is per document: the 2.0.1 Part 5 list, not the 2.1 one.

    The suite held only the 2.1 Part 5, so a 2.0.1 run printed 2.1 ids or nothing. The 2.0.1 edition
    also ties most cases to a feature inside the condition text instead of the feature column, so a
    mapping built from the column alone leaves 52 of its 76 options looking untested - and C-30,
    which 48 of its cases are conditional on, would read "no case exercises it".
    """

    def _report(self, protocol: str, cases: tuple = ()):
        suite = _suite()
        suite["suite"]["ocpp_version"] = protocol
        suite["cases"] = [
            {"id": one, "block": "C", "title": "t", "status": "pass", "checks": 1,
             "failed_checks": 0, "duration_s": 0.1, "part5": "M", "part6": "", "notes": ""}
            for one in cases
        ]
        return _build(suite)

    def test_a_201_run_gets_the_201_list_and_not_the_21_one(self) -> None:
        rows = self._report("2.0.1")["S3"]["options"]["rows"]
        ids = {row["option"] for row in rows}
        self.assertEqual(76, len(rows))
        self.assertIn("C-30", ids)
        self.assertNotIn("SC-10 (2.1)", ids)
        self.assertNotIn("DER-0", ids)

    def test_a_21_run_keeps_its_own_list_and_no_split(self) -> None:
        options = self._report("2.1")["S3"]["options"]
        ids = {row["option"] for row in options["rows"]}
        self.assertEqual(96, len(options["rows"]))
        self.assertIn("SC-10 (2.1)", ids)
        self.assertFalse(options["split"])
        self.assertIsNone(options["rows"][0]["column_cases"])

    def test_c_30_carries_the_cases_its_conditions_name(self) -> None:
        options = self._report("2.0.1")["S3"]["options"]
        row = [one for one in options["rows"] if one["option"] == "C-30"][0]
        self.assertEqual(48, row["cases"])
        self.assertEqual(8, row["column_cases"])
        text = precert.render_markdown(self._report("2.0.1"))
        self.assertIn("| C-30 | 48 (8 named in the feature column) |", text)
        self.assertIn("two places in Part 5", text)

    def test_a_201_run_counts_an_option_against_its_own_cases(self) -> None:
        """The status column has to read the 2.0.1 case ids, not the 2.1 ones."""
        options = self._report("2.0.1", cases=("TC_C_02_CS",))["S3"]["options"]
        row = [one for one in options["rows"] if one["option"] == "C-30"][0]
        self.assertTrue(row["tested"].startswith("partly tested: 1 of 48"))

    def test_a_protocol_with_no_list_still_says_so(self) -> None:
        options = self._report("3.0")["S3"]["options"]
        self.assertEqual([], options["rows"])
        self.assertIn("this run tested 3.0", options["empty"])


class TheSpecAndTheReportAgreeTest(unittest.TestCase):
    """The spec and the report drift apart, and nothing caught it.

    Three times tonight the document promised something the code did not do - S10's command line, S7's
    field names, S5's sentence about a declaration. Each was found by reading, not by a gate. This is
    the gate: the sections the spec names are the sections the report carries, in JSON and in the
    Markdown, and every field name the spec's tables give for a section exists in that section's JSON.
    """

    SPEC = Path(__file__).resolve().parents[1] / "docs" / "PRECERT-REPORT-SPEC.md"

    def _spec_sections(self) -> dict:
        sections: dict[str, list[str]] = {}
        current = None
        for line in self.SPEC.read_text(encoding="utf-8").splitlines():
            match = re.match(r"^## (S\d+)[.\s]", line)
            if match:
                current = match.group(1)
                sections[current] = []
                continue
            if line.startswith("## "):
                current = None
                continue
            if current:
                sections[current].append(line)
        return sections

    def _spec_fields(self, lines: list[str]) -> set[str]:
        """The field names the section's tables name: the first cell of a table row, in backticks."""
        found = set()
        for line in lines:
            match = re.match(r"^\|\s*`([a-z][a-z0-9_]*)`", line.strip())
            if match:
                found.add(match.group(1))
        return found

    def _json_keys(self, node, acc: set[str] | None = None) -> set[str]:
        acc = set() if acc is None else acc
        if isinstance(node, dict):
            for key, value in node.items():
                acc.add(key)
                self._json_keys(value, acc)
        elif isinstance(node, list):
            for value in node:
                self._json_keys(value, acc)
        return acc

    def test_the_spec_names_the_sections_the_report_carries(self) -> None:
        spec = set(self._spec_sections())
        self.assertEqual({f"S{n}" for n in range(1, 11)}, spec, "the spec's own section list")
        report = self._full_report()
        carried = {key for key in report if re.fullmatch(r"S\d+", key)}
        self.assertEqual(spec, carried, "spec sections against the report's JSON sections")
        headings = set(re.findall(r"^## (S\d+)\.", precert.render_markdown(report), re.M))
        self.assertEqual(spec, headings, "spec sections against the report's Markdown headings")

    def _full_report(self) -> dict:
        """A report with every section's rows filled: a failed check, a fault matrix, measurements.

        A minimal run leaves S5, S7 and S8 empty, and an empty section cannot show whether the field
        the spec names is carried - the gate would then pass on nothing.
        """
        suite = _suite()
        suite["summary"].update({"passed": 0, "failed": 1, "checks": 4, "checks_failed": 1})
        suite["cases"][0]["part5"] = {"requirement": "M", "profiles": [{"profile": "Core", "requirement": "M"}]}
        suite["cases"][0].update(
            {
                "status": "fail",
                "failed_checks": 1,
                "failures": [
                    {
                        "check": "the station answers BootNotification",
                        "detail": "no answer within 30 s",
                        "expected": "a BootNotificationResponse",
                        "observed": "nothing",
                        "last_cp_message": "BootNotificationRequest",
                        "requirement_id": "B01.FR.01",
                        "requirement_text": "the station shall answer",
                        "part6": "Part 6 Ed 4 TC_A_01_CS",
                    }
                ],
            }
        )
        suite["performance"] = {
            "parameters": [
                {"name": "Boot time", "definition": "d", "samples": 3, "median_ms": 1.0,
                 "p95_ms": 2.0, "max_ms": 3.0}
            ],
            "caveat": "c",
            "measured_on": "this machine",
        }
        suite["run"]["tool_commit"] = "a" * 40
        directory = Path(tempfile.mkdtemp())
        (directory / "suite.json").write_text(json.dumps(suite), encoding="utf-8")
        matrix = directory / "fault-matrix.json"
        matrix.write_text(
            json.dumps(
                {
                    "commit": "a" * 40,
                    "run_id": "7",
                    "faults": [
                        {"fault": "status_before_boot", "case": "TC_A_01_CS",
                         "check": "the first message is a BootNotificationRequest", "caught": False,
                         "miss_kind": "undetected: the case passed"}
                    ],
                }
            ),
            encoding="utf-8",
        )
        return precert.build(directory, fault_matrix=matrix)

    def test_every_field_the_spec_names_exists_in_that_sections_json(self) -> None:
        report = self._full_report()
        missing = {}
        for section, lines in self._spec_sections().items():
            keys = self._json_keys(report.get(section) or {})
            absent = sorted(field for field in self._spec_fields(lines) if field not in keys)
            if absent:
                missing[section] = absent
        self.assertEqual({}, missing, "fields the spec names that the report's section does not carry")


class TheRedCasesOnPageOneTest(unittest.TestCase):
    """S1 names the cases that did not pass, so a maker does not page through 580 rows to find them."""

    def _report(self, *statuses: str) -> dict:
        suite = _suite()
        suite["cases"] = [
            {"id": f"TC_A_{index:02d}_CS", "block": "A", "title": "t", "status": status,
             "checks": 1, "failed_checks": 0, "duration_s": 0.1, "part5": "M", "part6": "", "notes": ""}
            for index, status in enumerate(statuses, start=1)
        ]
        suite["summary"].update(
            {"total": len(statuses), "ran": len(statuses), "passed": statuses.count("pass"),
             "failed": statuses.count("fail"), "errors": 0, "skipped": 0}
        )
        return _build(suite)

    def test_a_failed_case_is_named_on_page_one(self) -> None:
        report = self._report("pass", "fail", "pass")
        self.assertEqual(["TC_A_02_CS"], report["S1"]["red_cases"]["named"])
        text = precert.render_markdown(report)
        page_one = text.split("## S2")[0]
        self.assertIn("**Which cases:** TC_A_02_CS.", page_one)

    def test_a_green_run_names_nothing_and_prints_no_line(self) -> None:
        report = self._report("pass", "pass")
        self.assertEqual(0, report["S1"]["red_cases"]["total"])
        self.assertNotIn("**Which cases:**", precert.render_markdown(report))

    def test_the_list_is_capped_and_says_how_many_more(self) -> None:
        report = self._report(*(["fail"] * 25))
        red = report["S1"]["red_cases"]
        self.assertEqual(20, len(red["named"]))
        self.assertEqual(5, red["more"])
        self.assertEqual(25, red["total"])
        self.assertIn("and 5 more", precert.render_markdown(report).split("## S2")[0])


class TheDefectOrderTest(unittest.TestCase):
    """S5 is in the document's own order, and says so instead of implying a severity ranking.

    A maker's first question is what to fix first, and answering it would be a claim about their
    device and their certification path. So the order is the document's marking: mandatory Part 5
    cases before conditional ones, then block, then case id, with a sentence that says which.
    """

    def _report(self, cases: list[tuple]) -> dict:
        suite = _suite()
        suite["cases"] = [
            {
                "id": case_id,
                "block": block,
                "title": "t",
                "status": "fail",
                "checks": 1,
                "failed_checks": 1,
                "duration_s": 0.1,
                "part5": obligation,
                "part6": "",
                "notes": "",
                "failures": [{"check": f"a check for {case_id}", "detail": f"observed on {case_id}"}],
            }
            for case_id, block, obligation in cases
        ]
        suite["summary"].update({"total": len(cases), "ran": len(cases), "passed": 0,
                                 "failed": len(cases), "checks": len(cases),
                                 "checks_failed": len(cases)})
        return _build(suite)

    def test_a_mandatory_case_comes_before_a_conditional_one(self) -> None:
        report = self._report([("TC_E_01_CS", "E", "C"), ("TC_A_05_CS", "A", "M")])
        self.assertEqual(["TC_A_05_CS", "TC_E_01_CS"],
                         [one["case"] for one in report["S5"]["defects"]])

    def test_within_one_obligation_the_block_and_then_the_case_id_order_it(self) -> None:
        report = self._report([("TC_E_02_CS", "E", "M"), ("TC_B_09_CS", "B", "M"), ("TC_B_02_CS", "B", "M")])
        self.assertEqual(["TC_B_02_CS", "TC_B_09_CS", "TC_E_02_CS"],
                         [one["case"] for one in report["S5"]["defects"]])

    def test_the_section_says_the_order_is_the_documents_and_not_a_ranking(self) -> None:
        report = self._report([("TC_A_05_CS", "A", "M")])
        text = precert.render_markdown(report)
        section = text.split("## S5")[1].split("## S6")[0]
        self.assertIn("in the document's own order", section)
        self.assertIn("not a ranking of severity", section)


class TheConnectorListTest(unittest.TestCase):
    """S2's connector line comes from the station's own StatusNotification frames.

    It read "unknown (not derived from StatusNotification frames for this run)" while the frames
    that answer it were in the run. A maker reading S2 wants to know which connectors were covered.
    """

    def _report(self, frames: list[dict]) -> dict:
        suite = _suite()
        suite["cases"][0]["frames"] = frames
        return _build(suite)

    def _frame(self, evse, connector) -> dict:
        payload = {"connectorStatus": "Available"}
        if evse is not None:
            payload["evseId"] = evse
        if connector is not None:
            payload["connectorId"] = connector
        return {"direction": "cp->csms", "kind": "CALL", "action": "StatusNotification", "payload": payload}

    def test_the_connectors_the_station_named_are_listed(self) -> None:
        report = self._report([self._frame(1, 1), self._frame(1, 2), self._frame(1, 1)])
        self.assertIn("1/1, 1/2", report["S2"]["station"]["connectors"])
        self.assertIn("StatusNotification", precert.render_markdown(report))

    def test_connector_ids_without_an_evse_are_listed_as_they_arrived(self) -> None:
        report = self._report([self._frame(None, 1), self._frame(None, 2)])
        self.assertEqual("1, 2 (connector ids from StatusNotification frames)",
                         report["S2"]["station"]["connectors"])

    def test_a_run_with_no_such_frame_says_so_and_prints_no_empty_list(self) -> None:
        report = self._report([])
        self.assertIn("unknown", report["S2"]["station"]["connectors"])
        self.assertIn("no StatusNotification frame", report["S2"]["station"]["connectors"])


class TheDocumentsOnPageOneTest(unittest.TestCase):
    """S1's "tested against" line named the Part 6 document and nothing else.

    The spec asks for the protocol, the Part 6 edition and date, the errata version and the Part 5
    profile edition. The errata matters most: it is what changes the case list between two runs of
    the same edition, and a maker reading page one had no way to see which one was in force.
    """

    def _report(self, **documents) -> dict:
        suite = _suite()
        suite["suite"].update(documents.pop("suite", {}))
        suite.update(documents.pop("run", {}))
        return _build(suite)

    def test_the_line_names_all_four_documents(self) -> None:
        line = self._report()["S1"]["documents_tested_against"]
        self.assertIn("protocol 2.1", line)
        self.assertIn("Part 6: OCPP 2.1 Part 6, Edition 2", line)
        self.assertIn("errata:", line)
        self.assertIn("Part 5 profiles:", line)

    def test_an_unknown_keeps_its_reason_in_the_line(self) -> None:
        line = self._report()["S1"]["documents_tested_against"]
        self.assertIn("errata: unknown (the run did not record an errata version)", line)

    def test_the_erratum_is_named_when_the_run_recorded_one(self) -> None:
        suite = _suite()
        suite["run"]["part6_errata"] = "2026-11"
        line = _build(suite)["S1"]["documents_tested_against"]
        self.assertIn("errata: 2026-11", line)
        self.assertNotIn("errata: unknown", line)


class TheOptionListSourceTest(unittest.TestCase):
    """The appendix names the edition of Part 5 it read its ids from.

    Two editions of Part 5 do not carry the same ids, and the report already names the Part 5
    profile edition elsewhere. A reader checking an id has to know which document the row came from.
    """

    def test_the_edition_is_named_under_the_table(self) -> None:
        for protocol, edition in (("2.0.1", "2023-06-30"), ("2.1", "2025-12-03")):
            suite = _suite()
            suite["suite"]["ocpp_version"] = protocol
            text = precert.render_markdown(_build(suite))
            section = text.split("Optional features.")[1].split("## S4")[0]
            self.assertIn("Option list read from:", section)
            self.assertIn(edition, section)


def _first_unheld_part6() -> dict | None:
    """A 2.0.1 Part 6 printing we do not hold, read from document_sources.json."""
    sources = json.loads(
        (Path(precert.__file__).parent / "document_sources.json").read_text(encoding="utf-8")
    )["documents"]
    for entry in sources:
        if (
            entry.get("protocol") == "2.0.1"
            and entry.get("part") == "Part 6"
            and not entry.get("held")
        ):
            return {
                "edition": str(entry.get("edition")),
                "document": f"OCPP 2.0.1 Part 6 - Test Cases, Edition {entry.get('edition')}, {entry.get('printing')}",
            }
    return None


class TheDocumentSourcesTest(unittest.TestCase):
    """Page one names each document by printing, and says which printings this suite actually holds.

    Two printings of the 2.0.1 Part 6 are called Edition 3 in different places, so a document named
    without its printing is a claim a reader cannot check. The block replaces the older mixed-basis
    sentence: it says the same thing once, about every document, with the evidence beside it.
    """

    def _report(self, protocol: str = "2.0.1") -> dict:
        suite = _suite()
        suite["suite"]["ocpp_version"] = protocol
        return _build(suite)

    def test_every_document_the_report_names_has_a_row_with_held_or_not(self) -> None:
        report = self._report()
        rows = {entry["part"] + entry["printing"]: entry for entry in report["S1"]["sources"]}
        self.assertTrue(any(entry["held"] for entry in report["S1"]["sources"]))
        # Whether a mix exists is a fact about which printings we hold, not something a test can
        # assume: once the last unheld printing arrives, an assertion that some row is NOT HELD
        # would fail for the best possible reason.
        self.assertEqual(len(rows), len(report["S1"]["sources"]))
        text = precert.render_markdown(report)
        page_one = text.split("## S2")[0]
        self.assertIn("| Document | Printing | Pages | Cases | Held |", page_one)
        # The expected rows come from document_sources.json, the file the report reads, so a
        # corrected page or case count never has to be edited here as well.
        sources = json.loads(
            (Path(precert.__file__).parent / "document_sources.json").read_text(encoding="utf-8")
        )["documents"]

        def row(part: str, printing: str) -> str:
            entry = next(
                one for one in sources
                if one["protocol"] == "2.0.1" and one["part"] == part and one["printing"] == printing
            )
            pages = "unknown" if entry.get("pages") is None else str(entry["pages"])
            held = "HELD" if entry.get("held") else "NOT HELD"
            return f"| OCPP 2.0.1 {part} | {printing} | {pages} | {entry['cases']} | {held} |"

        self.assertIn(row("Part 6", "2023-06-30"), page_one)
        self.assertIn(row("Part 5", "2025-12-03"), page_one)
        # The unverified marker belongs to unheld rows; it is asserted only while one exists.
        if any(not one.get("held") for one in report["S1"]["sources"]):
            self.assertIn("unverified", page_one)

    def test_the_errata_line_names_the_printing_the_cases_are_reconciled_against(self) -> None:
        """A run records no errata version, so the line says that and then names ours."""
        sources = json.loads(
            (Path(precert.__file__).parent / "document_sources.json").read_text(encoding="utf-8")
        )["documents"]
        for protocol in ("2.0.1", "2.1"):
            entry = next(
                one for one in sources
                if one.get("protocol") == protocol and one.get("part") == "Errata"
            )
            suite = _suite()
            suite["suite"]["ocpp_version"] = protocol
            page_one = precert.render_markdown(_build(suite)).split("## S2")[0]
            self.assertIn("errata: unknown (the run did not record an errata version)", page_one)
            self.assertIn(f"Errata {entry['printing']}, {entry['pages']} pages", page_one)

    def test_a_record_taken_from_an_unheld_printing_says_so(self) -> None:
        unheld = _first_unheld_part6()
        if unheld is None:
            self.skipTest("every 2.0.1 Part 6 printing is held, so no record can come from an unheld one")
        suite = _suite()
        suite["suite"].update({"ocpp_version": "2.0.1", "part6_edition": unheld["edition"],
                               "part6_document": unheld["document"]})
        suite["cases"][0].update({"status": "fail", "failed_checks": 1,
                                  "failures": [{"check": "c", "detail": "d"}]})
        suite["summary"].update({"passed": 0, "failed": 1, "checks_failed": 1})
        report = _build(suite)
        self.assertTrue(report["S5"]["anchor_unheld"])
        self.assertIn("does not hold", precert.render_markdown(report))

    def test_the_old_mixed_basis_sentence_is_gone(self) -> None:
        text = precert.render_markdown(self._report())
        self.assertNotIn("Mixed basis", text)
        self.assertNotIn("mixed_basis", text)


class TheReadThroughFixesTest(unittest.TestCase):
    """The sixteen things a maker's read of a real failing report turned up, each pinned.

    Every one of them was a place a reader with a failing station was stuck: a verdict with no next
    step, a number with no meaning, our own words in his document, or one fact printed twice.
    """

    def _report(self, **overrides) -> dict:
        suite = _suite()
        suite["summary"].update({"passed": 0, "failed": 1, "checks": 4, "checks_failed": 1})
        suite["cases"][0].update(
            {
                "status": "fail",
                "failed_checks": 1,
                "part5": {"requirement": "M", "profiles": [{"profile": "Core", "requirement": "M"}]},
                "failures": [
                    {
                        "check": "the station answers BootNotification",
                        "detail": "expected 'Accepted', got 'Rejected'",
                        "assertion": "the boot is accepted",
                        "part6": "Part 6 (2023-06-30) TC_A_01_CS",
                        "fr": "Part 6 (2023-06-30) TC_A_01_CS, the boot is accepted",
                    }
                ],
            }
        )
        suite.update(overrides)
        return _build(suite)

    def test_page_one_says_what_to_do_with_the_result(self) -> None:
        text = precert.render_markdown(self._report())
        page_one = text.split("## S2")[0]
        self.assertIn("**What to do with this result.**", page_one)
        self.assertIn("defect(s) in S5", page_one)
        self.assertIn("self-test against the suite's own reference station", page_one)

    def test_one_defect_per_check_and_observed_value(self) -> None:
        suite = _suite()
        suite["cases"] = [
            {"id": "TC_A_01_CS", "block": "A", "title": "t", "status": "fail", "checks": 1,
             "failed_checks": 1, "duration_s": 0.1, "part5": "M", "notes": "",
             "failures": [{"check": "same check", "detail": "same observed"}]},
            {"id": "TC_B_02_CS", "block": "B", "title": "t", "status": "fail", "checks": 1,
             "failed_checks": 1, "duration_s": 0.1, "part5": "M", "notes": "",
             "failures": [{"check": "same check", "detail": "same observed"}]},
        ]
        suite["summary"].update({"total": 2, "ran": 2, "passed": 0, "failed": 2})
        report = _build(suite)
        self.assertEqual(1, len(report["S5"]["defects"]))
        defect = report["S5"]["defects"][0]
        self.assertEqual(["TC_A_01_CS", "TC_B_02_CS"], defect["cases"])
        self.assertEqual("D1", defect["ordinal"])
        self.assertIn("cases: TC_A_01_CS, TC_B_02_CS", precert.render_markdown(report))

    def test_a_case_in_no_profile_is_named_and_not_a_row(self) -> None:
        suite = _suite()
        suite["cases"][0]["part5"] = "M"
        report = _build(suite)
        self.assertEqual([], report["S3"]["rows"])
        self.assertEqual(["TC_A_01_CS"], report["S3"]["unprofiled"])
        self.assertIn("belong to no Part 5 certification profile", precert.render_markdown(report))

    def test_the_case_table_drops_the_checks_column_when_it_is_n_a_everywhere(self) -> None:
        suite = _suite()
        suite["cases"][0]["checks"] = 0
        text = precert.render_markdown(_build(suite))
        self.assertNotIn("| Case | Block | Status | Checks |", text)

    def test_no_python_value_reaches_a_readers_table(self) -> None:
        text = precert.render_markdown(self._report())
        self.assertNotIn("| None |", text)
        self.assertNotIn("| {} |", text)
        self.assertNotIn("shuffle_seed | None", text)
        self.assertIn("| shuffle_seed | not set |", text)

    def test_the_raw_argv_is_not_in_the_manifest(self) -> None:
        suite = _suite()
        suite["run"]["argv"] = ["ocppconform", "run", "--case", "TC_A_01_CS"]
        text = precert.render_markdown(_build(suite))
        manifest = text.split("## S2")[1].split("## S3")[0]
        self.assertNotIn("| argv |", manifest)

    def test_a_citation_from_another_edition_is_named_as_such(self) -> None:
        suite = _suite()
        suite["suite"].update({"ocpp_version": "2.0.1", "part6_edition": "4",
                               "part6_document": "OCPP 2.0.1 Part 6 - Test Cases, Edition 4, 2025-12-03"})
        suite["cases"][0].update({
            "status": "fail", "failed_checks": 1,
            "part5": {"requirement": "M", "profiles": [{"profile": "Core", "requirement": "M"}]},
            "failures": [{"check": "the station answers BootNotification",
                          "detail": "expected 'Accepted', got 'Rejected'",
                          "assertion": "the boot is accepted",
                          "part6": "Part 6 (2023-06-30) TC_A_01_CS",
                          "fr": "Part 6 (2023-06-30) TC_A_01_CS, the boot is accepted"}],
        })
        suite["summary"].update({"passed": 0, "failed": 1, "checks_failed": 1})
        report = _build(suite)
        defect = report["S5"]["defects"][0]
        note = defect["citation_note"]
        self.assertIn("is not the tested edition's anchor", note)
        self.assertIn("come from the 2025-12-03 edition", note)
        self.assertIn("is not the locator above", note)
        self.assertIn("2023-06-30", precert.render_markdown(report))

    def test_the_licensing_sentence_appears_once_and_no_empty_citation_line(self) -> None:
        text = precert.render_markdown(self._report())
        self.assertEqual(1, text.count("the OCA's copyrighted specification"))
        self.assertNotIn("citation the check carries: \n", text)
        self.assertNotIn("citation state:", text)

    def test_the_assertion_count_is_explained(self) -> None:
        self.assertIn("An assertion is one check inside one case", precert.render_markdown(self._report()))

    def test_s7_leads_with_the_consequence(self) -> None:
        text = precert.render_markdown(self._report())
        section = text.split("## S7")[1].split("## S8")[0]
        self.assertIn("cannot show the suite was able to fail", section)
        self.assertNotIn("no fault matrix.", section)
