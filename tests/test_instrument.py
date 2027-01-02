"""When the suite's own instrument fails, the case measured nothing about the device.

That is not a finding about the device and it is not a case that errored in its own code: it is
the tool failing to measure, and a run full of it says nothing about the station while looking
like a run that did. These tests hold the five things the design asks for:

* the exception is raised only by the runner's own measuring code, never by a case;
* a case whose instrument failed gets its own status, counted apart from errors;
* the pre-certification report puts it in its own S6 class and says which instrument and which
  action, so the reader knows the fix is ours;
* an INCONCLUSIVE verdict keeps the findings the run did make, and the page does not read as if
  nothing was found;
* the run stops once the instruments keep failing, and the cases it never reached are not_run
  with the reason, not skips.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from ocppconform import precert
from ocppconform.case import Case
from ocppconform.runner import SuiteRunner, VERDICT_UNTRUSTED

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "ocppconform"


def trivial(case_id: str) -> Case:
    async def run(ctx) -> None:
        ctx.check(f"{case_id}: the case ran", True, "")

    return Case(id=case_id, title=case_id, part6=case_id, purpose="", run=run, block="T")


def runner_with_payload_sweep() -> SuiteRunner:
    runner = SuiteRunner(case_timeout=10)
    runner.payload_sweep = True
    return runner


class OnlyMeasuringCodeRaisesItTest(unittest.TestCase):
    """The class has to mean "our instrument", or it becomes a way to file anything as ours."""

    def test_no_case_module_raises_it(self) -> None:
        offenders = []
        for path in SRC.rglob("*.py"):
            relative = path.relative_to(SRC)
            if relative.parts[0] in ("cases", "cases16", "cases21") and "InstrumentFailure" in path.read_text():
                offenders.append(str(relative))
        self.assertEqual([], offenders, "a case may not raise the instrument failure")

    def test_the_report_does_not_raise_it(self) -> None:
        # precert reads the status a run recorded; it never decides that an instrument failed.
        self.assertNotIn("InstrumentFailure", (SRC / "precert.py").read_text())

    def test_the_runner_raises_it(self) -> None:
        self.assertIn("InstrumentFailure", (SRC / "runner.py").read_text())
        self.assertIn("class InstrumentFailure", (SRC / "instrument.py").read_text())


class InstrumentFailureStatusTest(unittest.TestCase):
    def test_a_case_whose_instrument_failed_is_counted_apart_from_errors(self) -> None:
        runner = runner_with_payload_sweep()
        with mock.patch("ocppconform.runner.check_payloads", side_effect=RuntimeError("schema store is gone")):
            result = asyncio.run(runner.run([trivial("TC_T_01_CS")]))

        case = result.cases[0]
        self.assertEqual("instrument_failed", case.status)
        self.assertEqual("the schema store", case.instrument["instrument"])
        self.assertIn("checking the payloads of TC_T_01_CS", case.instrument["action"])
        summary = result.summary
        self.assertEqual(1, summary["instrument_failed"])
        self.assertEqual(0, summary["errors"], "an instrument failure is not an error of the case")
        self.assertEqual(0, summary["failed"])
        # The run is not a pass and not a red: it cannot say what the device did.
        self.assertEqual(VERDICT_UNTRUSTED, result.verdict)
        self.assertIn("the suite's own instrument failed", " ".join(result.untrusted_reasons))
        self.assertEqual(1, len(result.instrument_failures))
        self.assertEqual("TC_T_01_CS", result.instrument_failures[0]["case"])


class InstrumentInTheReportTest(unittest.TestCase):
    """The page has to name the instrument and the action, or the reader opens the wrong log."""

    def _run(self, out: pathlib.Path) -> None:
        script = """
import sys
from unittest import mock
from ocppconform.cli import main

with mock.patch("ocppconform.runner.check_payloads", side_effect=RuntimeError("schema store is gone")):
    sys.exit(main(["run", "--case", "TC_B_06_CS", "--out", sys.argv[1], "--quiet"]))
"""
        import os

        env = dict(os.environ, PYTHONPATH=str(SRC.parent))
        completed = subprocess.run(
            [sys.executable, "-c", script, str(out)],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=300,
        )
        self.assertNotEqual(0, completed.returncode, completed.stdout[-2000:] + completed.stderr[-2000:])

    def test_the_s6_class_and_the_sentence_name_the_instrument(self) -> None:
        out = pathlib.Path(tempfile.mkdtemp()) / "report"
        self._run(out)
        document = json.loads((out / "suite.json").read_text(encoding="utf-8"))
        self.assertEqual(VERDICT_UNTRUSTED, document["verdict"])

        report = precert.build(str(out))
        page = precert.render_markdown(report)
        entries = report["S6"]["classes"]["instrument_failed"]
        self.assertEqual(1, len(entries), report["S6"]["classes"])
        self.assertEqual("the schema store", entries[0]["instrument"])
        self.assertIn("checking the payloads of TC_B_06_CS", entries[0]["action"])
        # The sentence says which instrument, which action and which case, and that the run has
        # to be repeated - because the fix is ours, not the station's.
        self.assertIn("the suite's own instrument failed", report["instrument_sentence"])
        self.assertIn("the schema store", report["instrument_sentence"])
        self.assertIn("TC_B_06_CS", report["instrument_sentence"])
        self.assertIn("until it is repeated", report["instrument_sentence"])
        self.assertIn(report["instrument_sentence"], page)

    def test_an_inconclusive_verdict_does_not_erase_the_findings(self) -> None:
        out = pathlib.Path(tempfile.mkdtemp()) / "report"
        self._run(out)
        report = precert.build(str(out))
        self.assertEqual("INCONCLUSIVE", report["S1"]["verdict"])
        self.assertIn("instrument", report["S1"]["verdict_reason"])
        # The one case that did run is still counted, and the page does not claim everything was
        # measured or that nothing was found.
        self.assertGreaterEqual(report["S1"]["counts"]["instrument_failed"], 1)
        page = precert.render_markdown(report)
        self.assertNotIn("Nothing: every selected case was measured.", page)


class InstrumentStopThresholdTest(unittest.TestCase):
    """A fifth of the cases attempted, once ten have been attempted, and the run gives up."""

    def test_the_threshold_is_a_fifth_of_ten_or_more(self) -> None:
        runner = runner_with_payload_sweep()
        runner.instrument_failures = [{"instrument": "x", "action": "y", "case": "c"}] * 2
        self.assertFalse(runner._instruments_keep_failing(9), "the floor of ten is a floor")
        self.assertFalse(runner._instruments_keep_failing(10), "two in ten is not over a fifth")
        runner.instrument_failures.append({"instrument": "x", "action": "y", "case": "c"})
        self.assertTrue(runner._instruments_keep_failing(10), "three in ten is over a fifth")

    def test_the_run_abandons_and_the_rest_are_not_run(self) -> None:
        runner = runner_with_payload_sweep()
        cases = [trivial(f"TC_T_{index:02d}_CS") for index in range(1, 13)]
        with mock.patch("ocppconform.runner.check_payloads", side_effect=RuntimeError("schema store is gone")):
            result = asyncio.run(runner.run(cases))

        statuses = [case.status for case in result.cases]
        self.assertEqual("instrument_failed", statuses[0])
        self.assertIn("not_run", statuses)
        first_not_run = statuses.index("not_run")
        self.assertEqual(10, first_not_run, "the run stops at the case after the tenth attempt")
        self.assertTrue(all(status == "not_run" for status in statuses[first_not_run:]), statuses)
        abandoned = result.cases[first_not_run]
        # The case the threshold crossed at says what crossed it, and the later ones name it:
        # "abandoned at X" printed on X itself tells a reader nothing.
        self.assertIn(
            "the instrument had failed 10 times in the 10 cases before this one, so the run was "
            "abandoned here",
            abandoned.error or "",
        )
        for later in result.cases[first_not_run + 1:]:
            self.assertIn(f"the run was abandoned at {abandoned.case.id}", later.error or "")
        self.assertEqual(abandoned.case.id, result.abandoned_at)
        # Never a skip: a skip says the case does not apply, and this one was never asked.
        self.assertNotIn("skip", statuses)


if __name__ == "__main__":
    unittest.main()


class ProfileTableCountsTheRunTest(unittest.TestCase):
    """S3 used to be read from the suite's implementation block, so it said nothing ran.

    That block answers "how many mandatory cases exist and how many does the suite implement". It
    has no selected, run, passed or failed in it, so every cell read zero and every profile read
    "unknown" - a table that says nothing ran, in a report over twelve selected cases. The rows
    now come from the cases themselves, and these two tests hold them to the case table.
    """

    def _report(self):
        out = pathlib.Path(tempfile.mkdtemp()) / "report"
        script = """
import sys
from unittest import mock
from ocppconform.cli import main

with mock.patch("ocppconform.runner.check_payloads", side_effect=RuntimeError("schema store is gone")):
    sys.exit(main(["run", "--case", "TC_B_06_CS", "--case", "TC_B_07_CS", "--case", "TC_B_32_CS",
                   "--out", sys.argv[1], "--quiet"]))
"""
        import os

        env = dict(os.environ, PYTHONPATH=str(SRC.parent))
        completed = subprocess.run(
            [sys.executable, "-c", script, str(out)],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=300,
        )
        self.assertNotEqual(0, completed.returncode, completed.stdout[-2000:] + completed.stderr[-2000:])
        return precert.build(str(out))

    def test_every_case_in_the_case_table_is_counted_in_a_profile_row(self) -> None:
        report = self._report()
        rows = report["S3"]["rows"]
        self.assertTrue(rows, "the run carried cases with a Part 5 row")
        counted = {case for row in rows for case in row["cases"]}
        listed = {row["case"] for row in report["S4"]["cases"] if row["part5_flag"] != "not in Part 5"}
        self.assertEqual(listed, counted, "S3 must count every case S4 lists, not fewer")

    def test_each_row_adds_up_to_its_own_selected(self) -> None:
        report = self._report()
        for row in report["S3"]["rows"]:
            self.assertEqual(
                row["selected"],
                row["passed"] + row["failed"] + row["errors"] + row["skipped"]
                + row["instrument_failed"] + row["not_run"],
                row,
            )
            self.assertEqual(row["selected"], row["run"], "every selected case was carried by the run")


class TwoPointOneAndCaseCodeTest(unittest.TestCase):
    """The 2.1 and 1.6 cases call their own schema checkers, so the runner judges by origin."""

    def test_a_two_point_one_schema_checker_failure_is_an_instrument_failure(self) -> None:
        script = """
import json, sys
from unittest import mock
from ocppconform.cli import main

with mock.patch("ocppconform.cases21._schema_checks._violations",
                side_effect=RuntimeError("schema set is unreadable")):
    code = main(["run", "--protocol", "2.1", "--case", "TC_B_01_CS", "--case", "TC_B_02_CS",
                 "--out", sys.argv[1], "--quiet"])
document = json.load(open(sys.argv[1] + "/suite.json"))
print(json.dumps({"code": code, "statuses": [c["status"] for c in document["cases"]],
                  "instrument": document["cases"][0].get("instrument")}))
"""
        import os

        out = pathlib.Path(tempfile.mkdtemp()) / "report"
        env = dict(os.environ, PYTHONPATH=str(SRC.parent))
        completed = subprocess.run(
            [sys.executable, "-c", script, str(out)],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(0, completed.returncode, completed.stdout[-2000:] + completed.stderr[-2000:])
        answer = json.loads(completed.stdout.strip().splitlines()[-1])
        self.assertEqual(["instrument_failed", "instrument_failed"], answer["statuses"])
        self.assertEqual("the 2.1 schema checker", answer["instrument"]["instrument"])
        self.assertIn("checking the payloads of", answer["instrument"]["action"])
        self.assertEqual(2, answer["code"], "a run that measured nothing cannot exit 0")

    def test_a_raise_from_the_cases_own_code_is_still_an_error(self) -> None:
        # The origin test must not become a way for a broken case to file itself as our fault.
        def broken(ctx) -> None:
            raise ZeroDivisionError("the case's own arithmetic")

        case = Case(id="TC_T_90_CS", title="broken", part6="test", purpose="", run=broken, block="T")
        runner = runner_with_payload_sweep()
        result = asyncio.run(runner.run([case]))
        self.assertEqual("error", result.cases[0].status)
        self.assertEqual(1, result.summary["errors"])
        self.assertEqual(0, result.summary["instrument_failed"])


class TheBoundaryTest(unittest.TestCase):
    """A case's own bad payload must never be filed as our instrument failing.

    The origin rule judges an exception by the innermost frame. If an instrument raised on invalid
    input instead of returning it, a case that built a malformed payload itself would file its own
    bug as the suite's instrument failing, and the run would blame our measuring device for the
    case's mistake. The instruments return violations instead, and these two tests hold that.
    """

    def test_the_schema_store_returns_violations_and_never_raises(self) -> None:
        from ocppconform.schema import SchemaStore

        store = SchemaStore(SRC / "schemas")
        for payload in (None, "not an object", [], {"registrationStatus": 7}, {"unexpected": True}):
            violations = store.validate("BootNotificationRequest", payload)
            self.assertIsInstance(violations, list, payload)
            self.assertTrue(violations, f"{payload!r} is not a valid BootNotificationRequest")

    def test_a_case_that_sends_its_own_malformed_payload_ends_as_a_case_failure(self) -> None:
        async def run(ctx) -> None:
            # The case builds the payload itself and then judges it with the suite's own store:
            # invalid input comes back as a list, so the failure is the case's, not the tool's.
            violations = ctx.schemas.validate("BootNotificationRequest", {"not": "a boot"})
            ctx.check("the case's own payload is valid", not violations, "; ".join(violations[:3]))

        case = Case(id="TC_T_91_CS", title="malformed", part6="test", purpose="", run=run, block="T")
        runner = runner_with_payload_sweep()
        result = asyncio.run(runner.run([case]))
        self.assertEqual("fail", result.cases[0].status)
        self.assertEqual(0, result.summary["instrument_failed"])
        self.assertEqual(0, result.summary["errors"])
        self.assertEqual([], result.instrument_failures)


class NoHandlerFilesACaseWithoutAskingTest(unittest.TestCase):
    """The shape that produced the 1.6 gap: a try/except that files a case as "error" without
    asking where the exception came from.

    runner16 had its own handler, the instrument class only reached runner.py, and twelve 1.6
    cases were filed as the case's own code failing while the checker was broken. A fourth run
    path would do the same, so the rule is mechanical rather than remembered: any handler in the
    package that sets ``status = "error"`` must call ``instrument_of`` in that handler.
    """

    def test_every_handler_that_files_a_case_as_an_error_asks_where_it_came_from(self) -> None:
        import ast

        offenders = []
        for path in SRC.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Try):
                    continue
                for handler in node.handlers:
                    # Only a handler that catches everything can swallow an instrument failure by
                    # accident: asyncio.TimeoutError and a case's own "precondition not met" are
                    # known conditions, and they are not our instrument raising.
                    catches_everything = handler.type is None or (
                        isinstance(handler.type, ast.Name)
                        and handler.type.id in ("Exception", "BaseException")
                    )
                    if not catches_everything:
                        continue
                    if any(isinstance(statement, ast.Raise) for statement in handler.body):
                        # A handler that raises is not swallowing: it turns the exception into a
                        # named condition the outer handler reports.
                        continue
                    # Both statuses: "error" is our code failing, and "fail" is a finding about
                    # the device. A generic handler that files a case as "fail" turns our own
                    # code failing into a false finding, which is the same defect wearing a
                    # different word.
                    files_a_verdict = any(
                        isinstance(statement, ast.Assign)
                        and any(
                            isinstance(target, ast.Name) and target.id == "status"
                            for target in statement.targets
                        )
                        and isinstance(statement.value, ast.Constant)
                        and statement.value.value in ("error", "fail")
                        for statement in handler.body
                    )
                    if not files_a_verdict:
                        continue
                    asks = any(
                        isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Name)
                        and call.func.id == "instrument_of"
                        for statement in handler.body
                        for call in ast.walk(statement)
                    )
                    if not asks:
                        offenders.append(f"{path.relative_to(SRC)}:{handler.lineno}")
        self.assertEqual(
            [], offenders,
            "a handler that files a case as an error or a failure must ask instrument_of whether "
            "our own instrument raised, or narrow its catch to the exception it expects",
        )
