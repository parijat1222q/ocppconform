"""No outcome is printed for a case that never produced one.

Two instances of this class shipped: the pre-certification report called a run PASS when
every case was inconclusive, and the scoped fault matrix said "the case passed" about a case
the runner skipped. Both were a figure or a verdict computed over a set that included cases
that measured nothing about the device. These tests hold the three places that do that
arithmetic: the suite summary, the report's verdict line, and the obligation line.
"""

from __future__ import annotations

import unittest

from ocppconform.case import Check
from ocppconform.cases import all_cases
from ocppconform.runner import CaseResult, SuiteResult


def _case(case_id: str = "TC_A_01_CS"):
    return {c.id: c for c in all_cases()}[case_id]


def _result(statuses: list[str], *, mode: str = "simulated") -> SuiteResult:
    cases = [
        CaseResult(
            case=_case(),
            status=status,
            duration_s=0.1,
            checks=[Check(name="a check", ok=status == "pass")],
        )
        for status in statuses
    ]
    return SuiteResult(
        cases=cases,
        started_at="2027-01-02T12:00:00",
        finished_at="2027-01-02T12:01:00",
        duration_s=60.0,
        target="CP001",
        faults=[],
        case_timeout_s=60.0,
        mode=mode,
    )


class TheSummaryCountsOnlyWhatRan(unittest.TestCase):
    def test_a_case_the_run_never_reached_did_not_run(self) -> None:
        summary = _result(["pass", "not_run", "not_run"]).summary
        self.assertEqual(1, summary["ran"], summary)
        self.assertEqual(1, summary["judged"], summary)

    def test_every_status_lands_in_exactly_one_place(self) -> None:
        statuses = ["pass", "fail", "error", "skip", "not_run", "inconclusive",
                    "station_lost", "instrument_failed"]
        summary = _result(statuses).summary
        counted = sum(
            summary[key] for key in
            ("passed", "failed", "errors", "skipped", "not_run", "inconclusive",
             "station_lost", "instrument_failed")
        )
        self.assertEqual(len(statuses), counted, summary)
        # pass, fail and error produced a verdict about the device; the other five did not.
        self.assertEqual(3, summary["judged"])
        self.assertEqual(len(statuses) - 2, summary["ran"])

    def test_only_a_pass_fail_or_error_produced_a_verdict(self) -> None:
        summary = _result(["pass", "fail", "error", "skip", "inconclusive"]).summary
        self.assertEqual(3, summary["judged"])
        self.assertEqual(3, summary["passed"] + summary["failed"] + summary["errors"])


class TheVerdictLineNeverDividesByCasesThatMeasuredNothing(unittest.TestCase):
    def test_the_markdown_line_counts_verdicts_not_cases(self) -> None:
        from ocppconform import report

        text = report.render_markdown(_result(["pass", "pass", "inconclusive", "skip"]))
        self.assertIn("2/2 cases passed", text)
        self.assertNotIn("2/4 cases passed", text)
        self.assertIn("1 skipped", text)
        self.assertIn("1 inconclusive", text)

    def test_the_html_line_counts_verdicts_not_cases(self) -> None:
        from ocppconform import report

        page = report.render_html(_result(["pass", "pass", "inconclusive", "skip"]))
        self.assertIn("2/2 cases passed", page)
        self.assertNotIn("2/4 cases passed", page)


class AnInconclusiveMandatoryCaseIsUntested(unittest.TestCase):
    def test_the_obligation_line_counts_it(self) -> None:
        from ocppconform import report

        # TC_A_01_CS is a mandatory Core case, so the bucket is the mandatory one.
        text = report.red_by_obligation(_result(["inconclusive", "pass"]))
        self.assertIsNotNone(text)
        self.assertIn("1 mandatory case(s) did not run", text)


class TheManufacturerReportNamesWhatMeasuredNothing(unittest.TestCase):
    """A case with no verdict must not vanish from the tally that a maker reads."""

    def test_a_case_that_measured_nothing_is_named_not_dropped(self) -> None:
        from ocppconform import manufacturer

        failures, counts = manufacturer.from_run({
            "cases": [
                {"id": "TC_A_01_CS", "status": "passed"},
                {"id": "TC_A_02_CS", "status": "inconclusive"},
                {"id": "TC_A_03_CS", "status": "not_run"},
                {"id": "TC_A_04_CS", "status": "station_lost"},
            ]
        })
        text = manufacturer.render_markdown(failures, counts, target="X", source="Y")
        self.assertIn("1 inconclusive", text)
        self.assertIn("1 never run", text)
        self.assertIn("1 lost with the station", text)


class APassThatStoppedMeasuringIsNotAFix(unittest.TestCase):
    """The run comparison must not print an improvement for a case that lost its verdict."""

    @staticmethod
    def _doc(status: str) -> dict:
        return {
            "suite": {"version": "test", "part6_document": "d"},
            "cases": [{"id": "TC_A_01_CS", "title": "a case", "status": status, "checks": []}],
            "not_run": [],
        }

    def test_a_pass_that_became_inconclusive_is_a_regression(self) -> None:
        from ocppconform import ci

        comparison = ci.compare_documents(self._doc("pass"), self._doc("inconclusive"))
        self.assertEqual([], comparison.fixes)
        self.assertEqual(1, len(comparison.regressions))
        self.assertEqual("inconclusive", comparison.regressions[0]["to"])

    def test_a_pass_that_became_a_skip_is_a_regression(self) -> None:
        from ocppconform import ci

        comparison = ci.compare_documents(self._doc("pass"), self._doc("skip"))
        self.assertEqual([], comparison.fixes)
        self.assertEqual(1, len(comparison.regressions))

    def test_a_failure_that_became_a_pass_is_still_a_fix(self) -> None:
        from ocppconform import ci

        comparison = ci.compare_documents(self._doc("fail"), self._doc("pass"))
        self.assertEqual([], comparison.regressions)
        self.assertEqual(1, len(comparison.fixes))


class TheInteropGateLogNamesEveryCaseThatDidNotPass(unittest.TestCase):
    """The log is the evidence a findings file is written from; it must not omit a case."""

    @staticmethod
    def _module():
        import importlib.util
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("interop_gate", root / "scripts" / "interop_gate.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_an_inconclusive_case_is_listed_with_its_reason(self) -> None:
        module = self._module()
        report = {"cases": [
            {"id": "TC_A_01_CS", "status": "pass", "checks": []},
            {"id": "TC_A_02_CS", "status": "inconclusive", "checks": [], "error": "the station refused"},
            {"id": "TC_A_03_CS", "status": "not_run", "checks": [], "error": "the run stopped"},
        ]}
        lines = module.evidence_for(report)
        joined = "\n".join(lines)
        self.assertIn("TC_A_02_CS: inconclusive", joined)
        self.assertIn("the station refused", joined)
        self.assertIn("TC_A_03_CS: not_run", joined)


class TheCsmsHalfOfTheDocumentIsNamedAndCounted(unittest.TestCase):
    """A scope that lives only in a code comment reads as a gap to a buyer."""

    def test_the_coverage_object_carries_the_count(self) -> None:
        from ocppconform import coverage21
        from ocppconform import runner21

        report = coverage21.build([case.id for case in runner21.register_all()])
        self.assertEqual(329, report["counts"]["csms_cases"])
        self.assertIn("329 cases for the CSMS side", coverage21.render_markdown(report))

    def test_the_readme_and_the_coverage_module_agree(self) -> None:
        from pathlib import Path

        from ocppconform import limits

        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"{limits.csms_cases()} cases for the", readme)

    def test_the_count_matches_the_held_document_when_it_is_present(self) -> None:
        from pathlib import Path

        from ocppconform import limits

        text = Path("/workspace/ocppconform-packs/analysis/part6-edition2.txt")
        if not text.exists():
            self.skipTest("the held document is not on this machine")
        import re

        found = {m for m in re.findall(r"TC_[A-Z]_\d+_CSMS", text.read_text(encoding="utf-8", errors="ignore"))}
        self.assertEqual(limits.csms_cases(), len(found))
