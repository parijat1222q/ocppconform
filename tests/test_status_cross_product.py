"""Every consumer of a case status must handle every status.

A status is not one fact with one reader. The block summary counts it, the profile table sorts it
into an obligation, the report page paints a pill for it, the JUnit file picks an element, the
exit code decides whether it is red, and the pre-certification report decides whether the case
was tested at all. Each of those was written at a different time, and each new status was added
to whichever ones its author happened to remember: station_lost broke the report writer,
instrument_failed broke the profile table, and station_lost again broke the fault matrix.

This test walks the cross product. When it fails it names the pair - the status and the reader -
so the fix is the pair and not a hunt.
"""

import unittest

from ocppconform import ci, precert, profiles, report
from ocppconform.case import Case
from ocppconform.runner import CASE_STATUSES, CaseResult, SuiteResult, VERDICT_UNTRUSTED

STATUSES = sorted(CASE_STATUSES)

#: The statuses that mean the case produced no verdict about the device. The pre-certification
#: report has to name these under "not tested"; the rest were tested.
UNTESTED = ("inconclusive", "instrument_failed", "not_run", "skip", "station_lost")


def _case(case_id: str = "TC_A_01_CS") -> Case:
    return Case(
        id=case_id, title="a case", part6="Part 6", purpose="to exist",
        run=lambda ctx: None, block="A",
    )


def _result(status: str, case_id: str = "TC_A_01_CS") -> CaseResult:
    return CaseResult(case=_case(case_id), status=status, duration_s=0.1)


def _suite(status: str) -> SuiteResult:
    return SuiteResult(
        cases=[_result(status)],
        started_at="2026-01-01T00:00:00Z",
        finished_at="2026-01-01T00:00:01Z",
        duration_s=1.0,
        target="a station",
        faults=[],
        case_timeout_s=60.0,
    )


class StatusCrossProductTest(unittest.TestCase):
    def test_every_status_has_a_meaning(self) -> None:
        for status in STATUSES:
            meaning = CASE_STATUSES[status]
            with self.subTest(status=status):
                self.assertTrue(meaning.label.strip(), f"{status}: no label")
                self.assertTrue(meaning.counter.strip(), f"{status}: no counter key")
                self.assertIn(meaning.junit, ("", "failure", "error", "skipped"),
                              f"{status}: junit element {meaning.junit!r} is not one a pipeline reads")

    def test_the_block_summary_counts_every_status(self) -> None:
        for status in STATUSES:
            counter = CASE_STATUSES[status].counter
            summary = _suite(status).summary
            with self.subTest(status=status):
                self.assertIn(counter, summary, f"{status}: summary has no {counter!r} key")
                self.assertEqual(1, summary[counter], f"{status}: counted {summary[counter]} times")

    def test_the_summary_adds_up_to_its_total(self) -> None:
        for status in STATUSES:
            summary = _suite(status).summary
            counted = sum(summary[CASE_STATUSES[s].counter] for s in STATUSES)
            with self.subTest(status=status):
                self.assertEqual(summary["total"], counted,
                                 f"{status}: the counters add up to {counted} of {summary['total']}")

    def test_the_profile_table_sorts_every_status(self) -> None:
        counters = [CASE_STATUSES[s].counter for s in STATUSES]
        for status in STATUSES:
            buckets = profiles.by_obligation("2.1", [_result(status)])
            with self.subTest(status=status):
                self.assertIsNotNone(buckets, "no 2.1 obligation matrix")
                named = ("mandatory", "conditional", "not_in_part5")
                holding = [name for name in named if buckets[name]["total"] == 1]
                self.assertEqual(1, len(holding), f"{status}: in {len(holding)} buckets, not one")
                bucket = buckets[holding[0]]
                counted = sum(bucket.get(key, 0) for key in counters)
                self.assertEqual(1, counted,
                                 f"{status}: bucket {holding[0]} counts it {counted} times "
                                 f"(total {bucket['total']})")

    def test_the_report_page_paints_every_status(self) -> None:
        for status in STATUSES:
            label = CASE_STATUSES[status].label
            page = report.render_html(_suite(status))
            with self.subTest(status=status):
                self.assertEqual(status, report._status_class(status))
                self.assertIn(label, page, f"{status}: the page never prints {label!r}")

    def test_the_junit_file_maps_every_status(self) -> None:
        for status in STATUSES:
            kind = CASE_STATUSES[status].junit
            xml = ci.render_junit(_suite(status))
            with self.subTest(status=status):
                if kind:
                    self.assertIn(f"<{kind}", xml, f"{status}: junit has no <{kind}> element")
                else:
                    for element in ("<failure", "<error", "<skipped"):
                        self.assertNotIn(element, xml, f"{status}: junit wrote a {element}> element")

    def test_the_precert_report_names_every_untested_status(self) -> None:
        for status in STATUSES:
            report_data = precert._not_tested(_suite(status).to_dict())
            classes = report_data["classes"]
            named = [name for name, entries in classes.items() if entries]
            with self.subTest(status=status):
                if status in UNTESTED:
                    self.assertEqual(1, len(named),
                                     f"{status}: listed under {named or 'nothing'}, not one class")
                else:
                    self.assertEqual([], named, f"{status}: reported as untested under {named}")

    def test_the_exit_code_never_passes_an_unmeasured_run(self) -> None:
        from ocppconform.cli import EXIT_NO_RESULT, EXIT_UNUSABLE, _trust_exit

        for status in STATUSES:
            suite = _suite(status)
            earned = 1 if status in ("fail", "error") else 0
            code, reasons = _trust_exit(suite, earned, "none")
            with self.subTest(status=status):
                if status in ("station_lost", "instrument_failed"):
                    self.assertEqual(EXIT_UNUSABLE, code,
                                     f"{status}: exits {code} with reasons {reasons}")
                elif status in ("skip", "not_run", "inconclusive"):
                    # No verdict about the device: the run measured nothing it can stand
                    # behind, and --fail-on none is about which findings gate a pipeline, not
                    # permission to exit 0 over cases that produced no verdict at all.
                    self.assertEqual(EXIT_NO_RESULT, code, f"{status}: exits {code}")
                else:
                    # --fail-on none is about which case findings gate a pipeline: a failed case
                    # may leave 0 there, and must not under any other setting.
                    self.assertEqual(0, code, f"{status}: exits {code} under fail-on none")
                    code_all, _ = _trust_exit(suite, earned, "all")
                    self.assertEqual(earned, code_all, f"{status}: exits {code_all} under fail-on all")

    def test_the_per_block_summary_counts_every_status(self) -> None:
        for status in STATUSES:
            counter = CASE_STATUSES[status].counter
            blocks = _suite(status).blocks()
            with self.subTest(status=status):
                bucket = blocks["A"]
                self.assertIn(counter, bucket, f"{status}: the block has no {counter!r} key")
                self.assertEqual(1, bucket[counter], f"{status}: counted {bucket[counter]} times")
                counted = sum(bucket[CASE_STATUSES[s].counter] for s in STATUSES)
                self.assertEqual(bucket["total"], counted,
                                 f"{status}: the block's counters add up to {counted} of {bucket['total']}")

    def test_the_document_comparison_reads_every_status(self) -> None:
        empty = {"cases": [], "run": {}, "suite": {}, "summary": {}}
        for status in STATUSES:
            document = _suite(status).to_dict()
            with self.subTest(status=status):
                added = ci.compare_documents(empty, document)
                self.assertEqual(["TC_A_01_CS"], list(added.added),
                                 f"{status}: a new case of this status is not reported as added")
                same = ci.compare_documents(document, document)
                self.assertTrue(same.ok, f"{status}: a run compared with itself is not equal: "
                                         f"{same.regressions or same.fixes}")


class OneTableForStatusVerdictAndCode(unittest.TestCase):
    """The status table is the only place a status's meaning is written down.

    The verdict name and the exit code were kept in the runner, in the report and in three
    tests, and each new status found a different copy: an instrument-failed run exited 3 in
    one path and 2 in another, and a run of inconclusive cases read as a pass. This test reads
    the table and nothing else, so a new status is one row.
    """

    def test_the_table_says_what_each_status_is(self) -> None:
        for status, meaning in CASE_STATUSES.items():
            with self.subTest(status=status):
                self.assertIsInstance(meaning.verdict, bool, f"{status}: verdict not classified")
                self.assertIsInstance(meaning.unusable, bool, f"{status}: unusable not classified")
                # A status that carries no verdict cannot also make the run unusable by itself
                # unless it is one of the two that do: the flags are independent, but a status
                # that is unusable must not claim to be a verdict.
                if meaning.unusable:
                    self.assertFalse(meaning.verdict, f"{status}: unusable and a verdict at once")

    def test_the_run_reads_the_table(self) -> None:
        from ocppconform.cli import EXIT_NO_RESULT, EXIT_UNUSABLE, _trust_exit

        for status, meaning in CASE_STATUSES.items():
            suite = _suite(status)
            with self.subTest(status=status):
                if meaning.unusable:
                    self.assertEqual(VERDICT_UNTRUSTED, suite.verdict)
                    self.assertEqual(EXIT_UNUSABLE, _trust_exit(suite, 1, "none")[0])
                elif not meaning.verdict:
                    self.assertEqual(VERDICT_UNTRUSTED, suite.verdict)
                    self.assertEqual(EXIT_NO_RESULT, _trust_exit(suite, 0, "none")[0])
                elif status == "pass":
                    self.assertEqual("pass", suite.verdict)
                else:
                    self.assertEqual("fail", suite.verdict)
