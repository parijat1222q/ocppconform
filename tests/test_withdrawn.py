"""The two cases errata 2026-11 removed are accounted for, not run and not missing.

TC_C_100_CS and TC_R_101_CS were removed from the 2.1 document (6.2.18 page 184 and 6.2.65 page
881). They stay registered so the coverage count can name them, they are not run, and the count
reads them as excluded rather than not implemented - a reader comparing our list with the document
finds them accounted for.
"""

from __future__ import annotations

import asyncio
import unittest

from ocppconform import runner21
from ocppconform.cases21.withdrawn import WITHDRAWN, exclusions


class TheWithdrawnCases(unittest.TestCase):
    def test_both_are_recorded_with_their_errata_section_and_page(self) -> None:
        self.assertEqual({"TC_C_100_CS", "TC_R_101_CS"}, set(WITHDRAWN))
        for case_id, entry in WITHDRAWN.items():
            self.assertTrue(entry["section"], case_id)
            self.assertTrue(entry["page"], case_id)
            self.assertIn("errata 2026-11", entry["reason"], case_id)

    def test_neither_is_run_and_the_skip_says_why(self) -> None:
        cases = {case.id: case for case in runner21.register_all()}
        runner = runner21.SuiteRunner21(case_timeout=30)
        for case_id in WITHDRAWN:
            result = asyncio.run(runner.run_case(cases[case_id]))
            self.assertEqual("skip", result.status, case_id)
            self.assertIn("withdrawn by errata 2026-11", result.error or "", case_id)
            self.assertEqual([], result.checks, case_id)

    def test_the_coverage_count_reads_them_as_excluded_not_missing(self) -> None:
        coverage = runner21.SuiteRunner21(case_timeout=30)._coverage()
        self.assertEqual(2, coverage["counts"]["excluded"])
        self.assertEqual(0, coverage["counts"]["not_implemented"])
        excluded = {case["id"] for case in coverage["cases"] if case["status"] == "excluded"}
        self.assertEqual({"TC_C_100_CS", "TC_R_101_CS"}, excluded)
        self.assertEqual(set(WITHDRAWN), set(exclusions()))
