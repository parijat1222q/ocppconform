"""A run that loses the station says so, and says where it stopped."""

import unittest

from ocppconform import precert
from ocppconform.cases import find
from ocppconform.runner import CaseResult, SuiteResult, SuiteRunner


class StationLostTest(unittest.TestCase):
    def test_the_reason_names_where_the_run_stopped_and_what_the_station_sent(self):
        runner = SuiteRunner()
        runner.station_last_heard_case = "TC_E_02_CS"
        runner.station_last_message = "its last message was TransactionEvent"
        reason = runner._station_lost_reason()
        self.assertIn("TC_E_02_CS", reason)
        self.assertIn("TransactionEvent", reason)
        self.assertIn("not run", reason)

    def test_a_case_the_run_never_reached_is_not_an_error_and_not_a_skip(self):
        case = find(["TC_E_02_CS"])[0]
        result = SuiteResult(
            cases=[
                CaseResult(case=case, status="pass", duration_s=0.1, checks=[]),
                CaseResult(case=case, status="not_run", duration_s=0.0, checks=[],
                           error="the station went away. This case was not run."),
            ],
            started_at="", finished_at="", duration_s=0.1, target="t", faults=[],
            case_timeout_s=40.0, mode="external", station_lost=True,
        )
        summary = result.summary
        self.assertEqual(summary["not_run"], 1)
        self.assertEqual(summary["errors"], 0)
        self.assertEqual(summary["skipped"], 0)
        self.assertEqual(summary["ran"], 2)

    def test_the_report_is_inconclusive_when_the_station_stopped_answering(self):
        suite = {"summary": {"total": 2, "ran": 2, "passed": 1, "failed": 0, "errors": 0,
                             "skipped": 0, "not_run": 1}, "run": {}, "firmware": {}}
        counts = precert._counts(suite)
        verdict, reason = precert._verdict(suite, counts, [])
        self.assertEqual(verdict, "INCONCLUSIVE")
        self.assertIn("never run", reason)
