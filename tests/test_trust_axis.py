"""A run that stopped being evidence about the station is not a pass.

Two things make a finished run untrustworthy without making any case fail: the station went
away and did not come back, and a restore step raised so the cases after it started from a
state the suite did not put back. Both used to leave a report saying PASS and an exit status
of 0, which is a false pass over cases that were never measured against a station the suite
controlled. The verdict, the JSON, the three report formats and the exit code all refuse it.
"""

from __future__ import annotations

import unittest

from ocppconform import cli, report
from ocppconform.case import Case, Check
from ocppconform.runner import CaseResult, SuiteResult, VERDICT_UNTRUSTED


def _passing_case() -> Case:
    async def run(ctx) -> None:
        ctx.check("the case ran", True)

    return Case(id="TC_T_01_CS", title="passes", part6="test", purpose="test", run=run)


def _result(station_lost: bool = False, restore_failures: list[str] | None = None) -> SuiteResult:
    """A finished run with one passing case, plus the untrustworthy state under test."""
    case = _passing_case()
    return SuiteResult(
        cases=[CaseResult(case=case, status="pass", duration_s=0.01, checks=[Check("the case ran", True)])],
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:00:01+00:00",
        duration_s=1.0,
        target="test station",
        faults=[],
        case_timeout_s=10.0,
        mode="external",
        station_lost=station_lost,
        restore_failures=list(restore_failures or []),
    )


class TrustAxisTest(unittest.TestCase):
    def test_a_lost_station_is_not_a_pass(self) -> None:
        result = _result(station_lost=True)
        self.assertEqual(result.summary["passed"], 1)
        self.assertEqual(result.verdict, VERDICT_UNTRUSTED)
        self.assertEqual(result.to_dict()["verdict"], VERDICT_UNTRUSTED)
        self.assertTrue(result.untrusted_reasons)

    def test_a_failed_restore_is_not_a_pass(self) -> None:
        result = _result(restore_failures=["Reset: the station never answered"])
        self.assertEqual(result.verdict, VERDICT_UNTRUSTED)
        self.assertEqual(result.to_dict()["verdict"], VERDICT_UNTRUSTED)
        self.assertIn("restore", " ".join(result.untrusted_reasons))

    def test_a_clean_run_is_still_a_pass(self) -> None:
        result = _result()
        self.assertEqual(result.verdict, "pass")
        self.assertEqual(result.untrusted_reasons, [])

    def test_markdown_refuses_to_print_pass_and_says_why(self) -> None:
        result = _result(station_lost=True)
        markdown = report.render_markdown(result)
        self.assertIn("NO RESULT (untrusted)", markdown)
        self.assertNotIn("Verdict: PASS", markdown)
        self.assertIn("This run is not a pass", markdown)
        self.assertIn("station was lost", markdown)

    def test_html_refuses_to_print_pass_and_says_why(self) -> None:
        result = _result(restore_failures=["Reset: the station never answered"])
        html = report.render_html(result)
        self.assertNotIn("PASS -", html)
        self.assertIn("NO RESULT", html)
        self.assertIn("this run is not evidence about the station", html)

    def test_the_exit_code_is_not_zero(self) -> None:
        for result in (_result(station_lost=True), _result(restore_failures=["boom"])):
            self.assertNotEqual(cli._exit_for(result), 0)
            self.assertEqual(cli._exit_for(result), cli.EXIT_UNUSABLE)

    def test_fail_on_none_cannot_zero_an_untrusted_run(self) -> None:
        code, reasons = cli._trust_exit(_result(station_lost=True), 0, "none")
        self.assertEqual(code, cli.EXIT_UNUSABLE)
        self.assertTrue(reasons)

    def test_fail_on_none_still_zeroes_a_clean_run(self) -> None:
        code, reasons = cli._trust_exit(_result(), 1, "none")
        self.assertEqual(code, 0)
        self.assertEqual(reasons, [])

    def test_an_untrusted_run_exits_two_even_when_a_case_also_failed(self) -> None:
        # 1 says "the run completed and the device failed", and a run that lost its station or
        # a restore did not complete. 1 is a finding a client acts on; 2 is a re-run, and a
        # pipeline has to be able to tell them apart, so the unusable code wins.
        code, reasons = cli._trust_exit(_result(restore_failures=["boom"]), 1, "all")
        self.assertEqual(code, cli.EXIT_UNUSABLE)
        self.assertTrue(reasons)

    def test_a_run_where_nothing_ran_is_not_green(self) -> None:
        # Every case skipped: no untrusted reason fires, so this used to keep exit 0 and print
        # "result: green" over zero executed cases.
        result = _result()
        result.cases = [type(result.cases[0])(case=result.cases[0].case, status="skip", duration_s=0.0)]
        # One name for every run that produced no verdict about the device: nothing measured
        # and a run that stopped being evidence are both untrusted. The exit code is what keeps
        # them apart, and that is asserted on the next line.
        self.assertEqual(result.verdict, VERDICT_UNTRUSTED)
        code, reasons = cli._trust_exit(result, 0, "all")
        self.assertEqual(code, cli.EXIT_NO_RESULT)
        self.assertTrue(reasons)
        code, _ = cli._trust_exit(result, 0, "none")
        self.assertEqual(code, cli.EXIT_NO_RESULT, "fail-on none cannot make a no-result run green")


    def test_the_codes_a_pipeline_reads_are_distinct(self) -> None:
        # The whole point of the mapping: a green run, a red run and an unusable run cannot
        # share a status, and the codes that mean "no evidence" are not 1.
        codes = {
            "pass": 0,
            "fail": 1,
            "unusable": cli.EXIT_UNUSABLE,
            VERDICT_UNTRUSTED: cli.EXIT_NO_RESULT,
            "regression": cli.EXIT_REGRESSION,
        }
        self.assertEqual(len(set(codes.values())), len(codes), codes)
        self.assertNotEqual(codes["unusable"], codes["fail"])


    def test_a_station_lost_case_renders_in_every_format(self) -> None:
        # The status was added to the runner and not to the report's own tables, so a run that
        # lost its station raised KeyError('station_lost') halfway through writing its report:
        # the exit status a pipeline saw was a traceback's 1, not the 2 this run owed. Every
        # format now reads the one table that defines what a status is called.
        from ocppconform import ci

        result = _result()
        result.cases[0].status = "station_lost"
        result.cases[0].error = "the station went away and did not come back"
        result.station_lost = True
        markdown = report.render_markdown(result)
        rendered_html = report.render_html(result)
        junit = ci.render_junit(result)
        self.assertIn("STATION LOST", markdown)
        self.assertIn("STATION LOST", rendered_html)
        self.assertIn("the station went away", junit)
        # A pipeline sees it as an error, not as a failed assertion and not as a grey skip:
        # the case produced no verdict about the device, and a skip would read as "not
        # applicable" over a charger that dropped its connection.
        self.assertIn("<error", junit)
        self.assertNotIn("<failure", junit)
        self.assertNotIn("<skipped", junit)
        self.assertIn('errors="1"', junit)
        # The message leads with the case id, because a CI page shows it beside the test name.
        self.assertIn('<error message="TC_T_01_CS: ', junit)

    def test_every_status_sits_on_one_side_of_the_verdict_axis(self) -> None:
        """A status either carries a verdict about the device or it does not.

        The set was spelled out here, so every new status failed this test for the wrong
        reason - the spelling - and the question it was really asking went unanswered. The
        axis is the question: a case that produced a verdict (pass, fail, error) is evidence
        about the device; one that did not (skip, not_run, station_lost, instrument_failed,
        inconclusive) is not, and belongs with the untested ones. Inconclusive is on the
        no-verdict side: the station refused a request and nothing says whether it should
        have supported it, which is silence about the device, not a finding.
        """
        from ocppconform.runner import CASE_STATUSES

        carries_a_verdict = {"pass", "fail", "error"}
        no_verdict = {"skip", "not_run", "station_lost", "instrument_failed", "inconclusive"}
        self.assertEqual(no_verdict | carries_a_verdict, set(CASE_STATUSES))
        self.assertIn("inconclusive", no_verdict)
        self.assertNotIn("inconclusive", carries_a_verdict)
        # And the position is real, not just declared here: a run of nothing but inconclusive
        # cases has produced no verdict, so it must not read as a pass.
        suite = SuiteResult(
            cases=[CaseResult(case=_passing_case(), status="inconclusive", duration_s=0.0)],
            started_at="2026-01-01T00:00:00Z",
            finished_at="2026-01-01T00:00:01Z",
            duration_s=1.0,
            target="a station",
            faults=[],
            case_timeout_s=60.0,
        )
        self.assertEqual(VERDICT_UNTRUSTED, suite.verdict)
        with self.assertRaises(ValueError):
            CaseResult(case=_passing_case(), status="something_new", duration_s=0.0)


if __name__ == "__main__":
    unittest.main()
