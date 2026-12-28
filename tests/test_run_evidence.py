"""A run keeps its evidence, and an unfinished case is never a pass.

Two things went wrong on 28 Dec 2026 in the same moment: one case reported an error with every
assertion held, and the only place its error text lived - ``reports/suite.json`` - was overwritten
by the next invocation before anyone read it. These tests pin both halves of the fix:

* every invocation writes its own directory under ``<out>/runs/`` and never reuses one, with the
  reports copied in and every errored case's full error text kept beside them;
* a case whose status is ``error`` is counted as an error and not as a pass, whatever its checks
  say, so a report a manufacturer reads cannot show it as finished.
"""

import json
import tempfile
import unittest
from pathlib import Path

from ocppconform import cli
from ocppconform.case import CaseContext, Check
from ocppconform.report import render_markdown, write_markdown
from ocppconform.runner import CaseResult, SuiteResult


def _case_result(case_id: str, status: str, error: str | None = None, checks=None) -> CaseResult:
    from ocppconform.cases import all_cases

    found = next(case for case in all_cases() if case.id == case_id)
    return CaseResult(case=found, status=status, duration_s=0.1, checks=checks or [], error=error)


def _suite(*results: CaseResult) -> SuiteResult:
    return SuiteResult(
        cases=list(results),
        started_at="2026-12-28T00:00:00Z",
        finished_at="2026-12-28T00:00:01Z",
        duration_s=1.0,
        target="test",
        faults=[],
        case_timeout_s=60.0,
        ocpp_version="2.1",
    )


class AnErroredCaseIsNotAPassTest(unittest.TestCase):
    def test_an_error_with_every_assertion_held_is_counted_as_an_error(self) -> None:
        held = [Check(name="a", ok=True), Check(name="b", ok=True)]
        result = _suite(
            _case_result("TC_B_12_CS", "pass", checks=[Check(name="a", ok=True)]),
            _case_result("TC_B_13_CS", "error", error="the case did not finish", checks=held),
        )
        summary = result.summary
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(result.verdict, "fail")

    def test_the_markdown_report_labels_an_errored_case_as_an_error(self) -> None:
        result = _suite(
            _case_result("TC_B_13_CS", "error", error="the case did not finish",
                         checks=[Check(name="a", ok=True)]),
        )
        text = render_markdown(result)
        self.assertIn("ERROR", text)
        self.assertNotIn("PASS", text)

    def test_the_reports_say_the_same_thing_on_disk(self) -> None:
        result = _suite(
            _case_result("TC_B_13_CS", "error", error="the case did not finish",
                         checks=[Check(name="a", ok=True)]),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_markdown(result, Path(tmp) / "suite.md")
            self.assertIn("ERROR", path.read_text(encoding="utf-8"))


class ARunKeepsItsEvidenceTest(unittest.TestCase):
    def test_two_invocations_get_two_directories_and_keep_their_errors(self) -> None:
        first = _suite(
            _case_result("TC_B_13_CS", "error", error="first run: the case did not finish",
                         checks=[Check(name="a", ok=True)]),
        )
        second = _suite(
            _case_result("TC_B_12_CS", "pass", checks=[Check(name="a", ok=True)]),
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            written_first = cli._write_reports(first, out, ["json", "md"], "suite")
            written_second = cli._write_reports(second, out, ["json", "md"], "suite")
            run_dirs = sorted(p for p in (out / "runs").iterdir() if p.is_dir())
            self.assertEqual(len(run_dirs), 2, "each invocation keeps its own directory")

            # The canonical report is the second run's, as before; the first run's evidence is
            # still on disk in its own directory.
            first_dir = Path(written_first[-1]).parent
            second_dir = Path(written_second[-1]).parent
            self.assertNotEqual(first_dir, second_dir)

            errors = json.loads((first_dir / "errors.json").read_text(encoding="utf-8"))
            self.assertEqual(errors[0]["case"], "TC_B_13_CS")
            self.assertEqual(errors[0]["error"], "first run: the case did not finish")
            self.assertIn("first run: the case did not finish",
                          (first_dir / "errors.txt").read_text(encoding="utf-8"))
            self.assertTrue((first_dir / "suite.json").exists(), "the report is copied in")
            self.assertEqual(
                json.loads((second_dir / "errors.json").read_text(encoding="utf-8")), []
            )

    def test_the_run_directory_says_which_invocation_it_was(self) -> None:
        result = _suite(_case_result("TC_B_12_CS", "pass", checks=[Check(name="a", ok=True)]))
        with tempfile.TemporaryDirectory() as tmp:
            written = cli._write_reports(result, Path(tmp), ["json"], "suite")
            record = json.loads(Path(written[-1]).read_text(encoding="utf-8"))
            self.assertEqual(record["summary"]["passed"], 1)
            self.assertTrue(record["argv"])
            self.assertEqual(record["reports"], ["suite.json"])

    def test_old_run_directories_are_pruned_and_new_ones_are_kept(self) -> None:
        result = _suite(_case_result("TC_B_12_CS", "pass", checks=[Check(name="a", ok=True)]))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            runs = out / "runs"
            runs.mkdir(parents=True)
            for index in range(5):
                old = runs / f"20260101T00000{index}Z-1"
                old.mkdir()
            cli._write_reports(result, out, ["json"], "suite")
            cli._prune_run_dirs(out, keep=3)
            kept = sorted(p.name for p in runs.iterdir() if p.is_dir())
            self.assertEqual(len(kept), 3, kept)
            self.assertTrue(any(name.startswith("20") and name.endswith("-1") for name in kept))


if __name__ == "__main__":
    unittest.main()
