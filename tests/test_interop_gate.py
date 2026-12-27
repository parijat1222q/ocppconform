"""The interop gate: a green run means nothing changed, and nothing else.

A conformance runner pointed at a station that does not conform is always red, so the job's
colour has to mean something narrower: this target's known failures are unchanged. These tests
hold that meaning in both directions - the file cannot excuse a new red, and a target that
starts passing a listed case turns the job red so the entry is removed on purpose.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "interop_gate.py"

FINDINGS = {
    "target": "a test target",
    "observed_in": "a test run",
    "findings": [
        {
            "case": "TC_A_11_CS",
            "verdict": "fail",
            "requirement": "the document asks for a CSR",
            "evidence": "the station rejects the trigger",
        },
        {
            "case": "TC_A_20_CS",
            "verdict": "skip",
            "requirement": "B09.FR.06 asks for two slots",
            "evidence": "the station lists one",
        },
    ],
    "allowed_skips": [{"case": "TC_E_01_CS", "reason": "rig: a physical action"}],
}


def suite(*statuses: tuple[str, str]) -> dict:
    return {
        "cases": [{"id": case_id, "status": status} for case_id, status in statuses],
        "summary": {"ran": len(statuses), "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "checks": 0},
    }


def run_gate(report: dict) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / "suite.json"
        findings_path = Path(tmp) / "findings.json"
        report_path.write_text(json.dumps(report))
        findings_path.write_text(json.dumps(FINDINGS))
        finished = subprocess.run(
            [sys.executable, str(SCRIPT), str(report_path), "--findings", str(findings_path)],
            capture_output=True,
            text=True,
        )
    return finished.returncode, finished.stdout + finished.stderr


class InteropGateTest(unittest.TestCase):
    def test_a_run_that_matches_the_file_is_green(self):
        code, out = run_gate(
            suite(("TC_A_11_CS", "fail"), ("TC_A_20_CS", "skip"), ("TC_E_01_CS", "skip"), ("TC_B_09_CS", "pass"))
        )
        self.assertEqual(0, code, out)
        self.assertIn("nothing changed", out)
        self.assertIn("the document asks for a CSR", out)

    def test_a_new_red_fails_the_job(self):
        code, out = run_gate(
            suite(("TC_A_11_CS", "fail"), ("TC_A_20_CS", "skip"), ("TC_E_01_CS", "skip"), ("TC_O_01_CS", "fail"))
        )
        self.assertEqual(1, code, out)
        self.assertIn("TC_O_01_CS has verdict fail and is not in the findings file", out)

    def test_a_listed_finding_that_passes_fails_the_job(self):
        # The target conforms now: the entry has to be removed with a reason, not left to rot.
        code, out = run_gate(
            suite(("TC_A_11_CS", "pass"), ("TC_A_20_CS", "skip"), ("TC_E_01_CS", "skip"))
        )
        self.assertEqual(1, code, out)
        self.assertIn("TC_A_11_CS is listed as a fail finding but passed", out)

    def test_a_listed_finding_that_skips_fails_the_job(self):
        code, out = run_gate(
            suite(("TC_A_11_CS", "skip"), ("TC_A_20_CS", "skip"), ("TC_E_01_CS", "skip"))
        )
        self.assertEqual(1, code, out)
        self.assertIn("TC_A_11_CS is listed as a fail finding but its verdict is now skip", out)

    def test_a_listed_finding_outside_the_run_is_not_a_failure(self):
        # A block-by-block run does not cover every finding; --expect is what catches a case the
        # run was given and dropped.
        code, out = run_gate(suite(("TC_A_20_CS", "skip"), ("TC_E_01_CS", "skip")))
        self.assertEqual(0, code, out)
        self.assertIn("not in this run, so not checked: TC_A_11_CS", out)

    def test_an_unlisted_skip_fails_the_job(self):
        # A case that quietly stops running hides a measurement, so its reason belongs in the file.
        code, out = run_gate(
            suite(("TC_A_11_CS", "fail"), ("TC_A_20_CS", "skip"), ("TC_E_01_CS", "skip"), ("TC_K_02_CS", "skip"))
        )
        self.assertEqual(1, code, out)
        self.assertIn("TC_K_02_CS skipped and is neither a finding nor an allowed skip", out)

    def test_an_error_counts_as_a_red(self):
        code, out = run_gate(
            suite(("TC_A_11_CS", "fail"), ("TC_A_20_CS", "skip"), ("TC_E_01_CS", "skip"), ("TC_B_11_CS", "error"))
        )
        self.assertEqual(1, code, out)
        self.assertIn("TC_B_11_CS has verdict error", out)

    def test_a_case_the_run_was_given_but_dropped_fails_the_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "suite.json"
            findings_path = Path(tmp) / "findings.json"
            report_path.write_text(json.dumps(suite(("TC_A_11_CS", "fail"), ("TC_A_20_CS", "skip"))))
            findings_path.write_text(json.dumps(FINDINGS))
            finished = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(report_path),
                    "--findings",
                    str(findings_path),
                    "--expect",
                    "TC_A_11_CS TC_B_09_CS",
                ],
                capture_output=True,
                text=True,
            )
        self.assertEqual(1, finished.returncode)
        self.assertIn("TC_B_09_CS was asked for and is not in the report", finished.stdout)

    def test_a_finding_outside_this_run_is_not_checked_and_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "suite.json"
            findings_path = Path(tmp) / "findings.json"
            report_path.write_text(json.dumps(suite(("TC_A_11_CS", "fail"))))
            findings_path.write_text(json.dumps(FINDINGS))
            finished = subprocess.run(
                [sys.executable, str(SCRIPT), str(report_path), "--findings", str(findings_path)],
                capture_output=True,
                text=True,
            )
        self.assertEqual(0, finished.returncode, finished.stdout)
        self.assertIn("not in this run, so not checked: TC_A_20_CS", finished.stdout)

    def test_an_unreadable_report_is_a_configuration_error_not_a_red(self):
        with tempfile.TemporaryDirectory() as tmp:
            findings_path = Path(tmp) / "findings.json"
            findings_path.write_text(json.dumps(FINDINGS))
            finished = subprocess.run(
                [sys.executable, str(SCRIPT), str(Path(tmp) / "missing.json"), "--findings", str(findings_path)],
                capture_output=True,
                text=True,
            )
        self.assertEqual(2, finished.returncode)


class CheckedInFindingsTest(unittest.TestCase):
    """The file that ships has to be the shape the gate reads, or the job's colour means nothing."""

    def test_the_everest_findings_file_is_well_formed(self):
        path = ROOT / "interop" / "everest-2026.10.1.findings.json"
        data = json.loads(path.read_text())
        self.assertTrue(data["target"])
        self.assertTrue(data["observed_in"])
        cases = [entry["case"] for entry in data["findings"]]
        self.assertEqual(len(cases), len(set(cases)), "a case appears twice")
        for entry in data["findings"]:
            self.assertIn(entry["verdict"], ("fail", "error", "skip"), entry["case"])
            self.assertTrue(entry.get("requirement"), f"{entry['case']} does not name a requirement")
            self.assertTrue(entry.get("evidence"), f"{entry['case']} does not carry evidence")
        allowed = [entry["case"] for entry in data.get("allowed_skips") or []]
        self.assertFalse(set(allowed) & set(cases), "a case is both a finding and an allowed skip")
        for entry in data.get("allowed_skips") or []:
            self.assertTrue(entry.get("reason"), f"{entry['case']} has no reason")


class EvidenceTest(unittest.TestCase):
    """A red in the job log has to say what the case failed, not only that it failed."""

    def test_a_failed_case_names_the_checks_it_failed(self) -> None:
        report = {
            "cases": [
                {
                    "id": "TC_X_01_CS",
                    "status": "fail",
                    "checks": [
                        {"name": "a check that held", "ok": True},
                        {"name": "the value is unchanged", "ok": False},
                        {"name": "the reasonCode is ReadOnly", "ok": False},
                    ],
                },
                {"id": "TC_X_02_CS", "status": "pass", "checks": []},
            ],
            "summary": {"ran": 2, "passed": 1, "failed": 1, "errors": 0, "skipped": 0, "checks": 3},
        }
        code, out = run_gate(report)
        self.assertIn("what did not pass:", out)
        self.assertIn("TC_X_01_CS: fail - failed checks: the value is unchanged; the reasonCode is ReadOnly", out)
        self.assertNotIn("a check that held", out)
        self.assertNotIn("TC_X_02_CS: pass", out)
        self.assertEqual(1, code, out)

    def test_an_error_carries_its_message(self) -> None:
        report = {
            "cases": [{"id": "TC_X_03_CS", "status": "error", "error": "the station went away"}],
            "summary": {"ran": 1, "passed": 0, "failed": 0, "errors": 1, "skipped": 0, "checks": 0},
        }
        _, out = run_gate(report)
        self.assertIn("TC_X_03_CS: error - error: the station went away", out)

    def test_a_long_list_of_failed_checks_is_capped_and_counted(self) -> None:
        checks = [{"name": f"check {i}", "ok": False} for i in range(9)]
        report = {
            "cases": [{"id": "TC_X_04_CS", "status": "fail", "checks": checks}],
            "summary": {"ran": 1, "passed": 0, "failed": 1, "errors": 0, "skipped": 0, "checks": 9},
        }
        _, out = run_gate(report)
        self.assertIn("check 5", out)
        self.assertNotIn("check 6", out)
        self.assertIn("(+3 more)", out)


if __name__ == "__main__":
    unittest.main()
