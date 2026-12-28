"""A check names the requirement it tests, and a check that does not is still a check.

The case already declares which requirements it covers. That is not the same as saying where each
one is measured: a manufacturer reading a failure wants the line the failed check tests, not the
set the case is about. These tests pin the mechanism and the fact that it is optional, so the
citations can be added one case at a time without breaking the rest.
"""

import unittest

from ocppconform.case import CaseContext, Check


class CheckCitationTest(unittest.TestCase):
    def test_a_check_carries_the_requirement_it_tests(self):
        check = Check(name="x", ok=True, fr="B05.FR.09")
        self.assertEqual(check.to_dict()["fr"], "B05.FR.09")

    def test_a_check_without_a_citation_is_unchanged(self):
        check = Check(name="x", ok=False, detail="d")
        self.assertEqual(check.to_dict(), {"name": "x", "ok": False, "detail": "d", "fr": ""})

    def test_the_context_passes_the_citation_through_every_helper(self):
        ctx = CaseContext.__new__(CaseContext)
        ctx.checks = []
        ctx.check("a", True, fr="B01.FR.01")
        ctx.check_equal("b", 1, 1, fr="B01.FR.02")
        ctx.check_in("c", 1, [1], fr="B01.FR.03")
        ctx.check_field("d", {"x": 1}, "x", 1, fr="B01.FR.04")
        ctx.check_present("e", {"x": 1}, "x", fr="B01.FR.05")
        ctx.check_absent("f", {}, "x", fr="B01.FR.06")
        self.assertEqual(
            [c.fr for c in ctx.checks],
            ["B01.FR.01", "B01.FR.02", "B01.FR.03", "B01.FR.04", "B01.FR.05", "B01.FR.06"],
        )


if __name__ == "__main__":
    unittest.main()
