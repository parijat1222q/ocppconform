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


if __name__ == "__main__":
    unittest.main()
