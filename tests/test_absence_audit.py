"""The absence audit is a rule, so the count is a command's output and not a remembered number.

The count went into a report as "42" and then "44", and neither was reproducible because the scan
behind them was never written down. These tests pin what the script counts, that the ledger and
the tree agree, and that a new unguarded absence check fails the gate instead of being counted by
hand.
"""

import importlib.util
import pathlib
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("absence_audit", ROOT / "scripts" / "absence_audit.py")
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


class AbsenceAuditTest(unittest.TestCase):
    def test_the_tree_and_the_ledger_agree(self):
        found = {f"{case} :: {label}" for case, label, _, _ in audit.scan()}
        ledger = set(audit.read_ledger())
        self.assertEqual(found - ledger, set(), "an unguarded absence check is not in the ledger")
        self.assertEqual(ledger - found, set(), "the ledger lists a check that is no longer there")

    def test_a_bare_settle_before_an_absence_check_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = pathlib.Path(tmp) / "x.py"
            module.write_text(
                textwrap.dedent(
                    '''
                    @case21(id="TC_X_01_CS")
                    async def tc_x_01_cs(ctx):
                        await ctx.send("GetBaseReport", {"requestId": 1})
                        await ctx.settle(0.3)
                        reports = [f.payload or {} for f in ctx.cp_calls("NotifyReport")]
                        ctx.check("no NotifyReportRequest follows", not reports, "a report arrived")
                    '''
                )
            )
            original = audit.CASES21
            audit.CASES21 = pathlib.Path(tmp)
            try:
                found = audit.scan()
            finally:
                audit.CASES21 = original
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "TC_X_01_CS")
        self.assertEqual(found[0][1], "no NotifyReportRequest follows")

    def test_reading_the_absence_over_common_absent_is_not_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = pathlib.Path(tmp) / "x.py"
            module.write_text(
                textwrap.dedent(
                    '''
                    @case21(id="TC_X_02_CS")
                    async def tc_x_02_cs(ctx):
                        await ctx.send("GetBaseReport", {"requestId": 1})
                        ctx.check("no NotifyReportRequest follows", await common.absent(ctx, "NotifyReport"), "")
                    '''
                )
            )
            original = audit.CASES21
            audit.CASES21 = pathlib.Path(tmp)
            try:
                found = audit.scan()
            finally:
                audit.CASES21 = original
        self.assertEqual(found, [], "a check that waits out the window is the fix, not a finding")

    def test_a_presence_check_over_a_settle_is_not_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = pathlib.Path(tmp) / "x.py"
            module.write_text(
                textwrap.dedent(
                    '''
                    @case21(id="TC_X_03_CS")
                    async def tc_x_03_cs(ctx):
                        await ctx.settle(0.5)
                        notifications = [f.payload or {} for f in ctx.cp_calls("NotifyPriorityCharging")]
                        ctx.check("the station notifies the CSMS that priority charging is off", notifications, "")
                    '''
                )
            )
            original = audit.CASES21
            audit.CASES21 = pathlib.Path(tmp)
            try:
                found = audit.scan()
            finally:
                audit.CASES21 = original
        self.assertEqual(found, [], "a check that asserts something arrived is not an absence check")


class TheAuditDoesNotDependOnLineNumbersTest(unittest.TestCase):
    """A citation that adds lines above a check must not change the audit's answer.

    The scan used to look for a check's guard in the twenty lines above it, so adding a citation to
    the check above moved a guarded absence check out of its window and reported it as unguarded.
    That happened twice on 28 Dec 2026 - TC_B_27_CS and the C_15-C_18 offline helper - and both
    times the code was right and the audit was wrong. The guard is now looked for from the start of
    the enclosing function, and this test is what keeps it that way.
    """

    def _scan_source(self, body: str):
        with tempfile.TemporaryDirectory() as tmp:
            module = pathlib.Path(tmp) / "x.py"
            module.write_text(textwrap.dedent(body))
            original = audit.CASES21
            audit.CASES21 = pathlib.Path(tmp)
            try:
                return audit.scan()
            finally:
                audit.CASES21 = original

    def test_a_citation_above_the_check_does_not_make_it_a_finding(self):
        guarded = """
            @case21(id="TC_X_03_CS")
            async def tc_x_03_cs(ctx):
                quiet = await common.absent(ctx, "NotifyReport")
                await ctx.settle(0.3)
                ctx.check("no NotifyReportRequest follows", quiet, "a report arrived")
        """
        cited = """
            @case21(id="TC_X_03_CS")
            async def tc_x_03_cs(ctx):
                quiet = await common.absent(ctx, "NotifyReport")
                await ctx.settle(0.3)
                ctx.check(
                    "no NotifyReportRequest follows",
                    quiet,
                    "a report arrived",
                    fr="Part 6 TC_X_03_CS, step 2 tool validation (no report follows)",
                )
        """
        self.assertEqual(self._scan_source(guarded), [])
        self.assertEqual(self._scan_source(cited), [], "a citation must not turn a guard into a finding")

    def test_the_guard_counts_anywhere_in_the_enclosing_function(self):
        long_body = """
            @case21(id="TC_X_04_CS")
            async def tc_x_04_cs(ctx):
                quiet = await common.absent(ctx, "NotifyReport")
        """ + "".join(f"        ctx.note(\"filler {index}\")\n" for index in range(40)) + """
                await ctx.settle(0.3)
                ctx.check("no NotifyReportRequest follows", quiet, "a report arrived")
        """
        self.assertEqual(self._scan_source(long_body), [])

    def test_an_unguarded_absence_check_is_still_found(self):
        unguarded = """
            @case21(id="TC_X_05_CS")
            async def tc_x_05_cs(ctx):
                await ctx.settle(0.3)
                reports = [f.payload or {} for f in ctx.cp_calls("NotifyReport")]
                ctx.check("no NotifyReportRequest follows", not reports, "a report arrived")
        """
        found = self._scan_source(unguarded)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][0], "TC_X_05_CS")

    def test_a_key_missing_from_a_received_message_is_not_a_wire_absence(self):
        # TC_I_120_CS asserts that a running report carries no chargingPeriods. The message has
        # already arrived, so there is no window that could make it a false pass: it is content,
        # not a frame that might turn up late.
        content = """
            @case21(id="TC_X_06_CS")
            async def tc_x_06_cs(ctx):
                await ctx.settle(0.3)
                reports = [f.payload or {} for f in ctx.cp_calls("NotifyReport")]
                ctx.check("the running report carries no chargingPeriods", "chargingPeriods" not in reports[0], "present")
        """
        self.assertEqual(self._scan_source(content), [])


if __name__ == "__main__":
    unittest.main()
