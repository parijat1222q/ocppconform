"""The suite's registered 2.0.1 cases against the document of the edition a run reports on.

A run reports on the cases its target document carries, and the filter that enforces that is
silent: a registered case the edition does not carry does not appear in the run, and a document case
the suite does not implement never appears at all. This is the audit of both directions, and the
gate is shown catching a planted removal and a planted addition before its green is trusted.
"""

from __future__ import annotations

import unittest

from ocppconform import caselist


class TheAuditItself(unittest.TestCase):
    """The comparison, shown biting on a document that lost a case and on one that gained one."""

    REGISTERED = {"TC_A_01_CS", "TC_A_02_CS", "TC_A_03_CS"}
    DOCUMENTED = {"TC_A_01_CS", "TC_A_02_CS"}

    def test_a_registered_case_the_document_lost_is_named(self) -> None:
        result = caselist.audit(self.REGISTERED, self.DOCUMENTED - {"TC_A_01_CS"})
        self.assertEqual(["TC_A_01_CS", "TC_A_03_CS"], result["registered_not_documented"])

    def test_a_document_case_with_no_case_behind_it_is_named(self) -> None:
        result = caselist.audit(self.REGISTERED, self.DOCUMENTED | {"TC_Z_99_CS"})
        self.assertEqual(["TC_Z_99_CS"], result["documented_not_registered"])

    def test_a_matching_list_reports_nothing_and_lists_what_both_carry(self) -> None:
        result = caselist.audit(self.DOCUMENTED, self.DOCUMENTED)
        self.assertEqual([], result["registered_not_documented"])
        self.assertEqual([], result["documented_not_registered"])
        self.assertEqual(["TC_A_01_CS", "TC_A_02_CS"], result["both"])


class TheHeldEditions(unittest.TestCase):
    """The two held editions, pinned. A change in either direction fails here and has to be looked at."""

    def test_every_registered_case_appears_in_at_least_one_held_edition(self) -> None:
        """Nothing is registered that no document we hold carries.

        This is the invariant that matters: a case can be absent from one edition because another
        edition added or retired it, but a case absent from every edition we hold is a case with no
        document behind it.
        """
        registered = caselist.registered()
        held = caselist.documented(3) | caselist.documented(4)
        self.assertEqual([], sorted(registered - held))

    def test_edition_4_carries_all_but_the_retired_case_and_asks_for_one_more(self) -> None:
        result = caselist.edition_audit(4)
        self.assertEqual(["TC_B_08_CS"], result["registered_not_documented"])
        self.assertEqual(["TC_N_63_CS"], result["documented_not_registered"])
        self.assertEqual(result["registered"] - 1, len(result["both"]))

    def test_the_audit_bites_on_the_held_edition_when_a_case_is_planted_out_or_in(self) -> None:
        """The gate, run against the real edition 4 list with one case taken out and one put in."""
        registered = caselist.registered()
        documented = caselist.documented(4)
        removed = caselist.audit(registered, documented - {"TC_A_01_CS"})
        self.assertIn("TC_A_01_CS", removed["registered_not_documented"])
        added = caselist.audit(registered, documented | {"TC_ZZ_99_CS"})
        self.assertIn("TC_ZZ_99_CS", added["documented_not_registered"])

    def test_edition_3_carries_a_subset_and_leaves_nothing_it_asks_for_unimplemented(self) -> None:
        result = caselist.edition_audit(3)
        self.assertEqual([], result["documented_not_registered"])
        from ocppconform import coverage
        self.assertEqual(len(coverage.load_inventory()), result["documented"])
        self.assertTrue(set(result["registered_not_documented"]) <= caselist.documented(4))
