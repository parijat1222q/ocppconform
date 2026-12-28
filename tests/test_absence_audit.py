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


class TheOpaqueAbsenceTest(unittest.TestCase):
    """The second rule: an absence whose negation names a variable or a helper call.

    The first rule reads the check's own expression, so it sees `not ctx.cp_calls(...)` and nothing
    else. The same defect hides when the collection is read into a name first, or behind a helper
    that reads it for the check - and a check like that passes a station that sends the frame late,
    which is the whole defect. These tests pin which shapes the second rule reports and which it
    leaves alone, including the shapes it must not report.
    """

    def _scan(self, source: str):
        with tempfile.TemporaryDirectory() as tmp:
            module = pathlib.Path(tmp) / "x.py"
            module.write_text(textwrap.dedent(source))
            original = audit.CASES21
            audit.CASES21 = pathlib.Path(tmp)
            try:
                return audit.scan_opaque()
            finally:
                audit.CASES21 = original

    def test_the_tree_and_the_opaque_ledger_agree(self):
        found = {f"{case} :: {label}" for case, label, _, _, _ in audit.scan_opaque()}
        ledger = set(audit.read_opaque_ledger())
        self.assertEqual(found - ledger, set(), "an opaque absence check is not in the ledger")
        self.assertEqual(ledger - found, set(), "the opaque ledger lists a check that is no longer there")

    def test_an_absence_naming_a_variable_read_from_the_frame_stream_is_found(self):
        source = '''
            @case21(id="TC_X_07_CS")
            async def tc_x_07_cs(ctx):
                await ctx.settle(0.5)
                events = ctx.payloads("TransactionEvent")
                stopped = [event for event in events if event.get("eventType") == "Ended"]
                ctx.check("the transaction keeps running", not stopped, "it was ended")
        '''
        found = self._scan(source)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][0], "TC_X_07_CS")
        self.assertEqual(found[0][4], "not stopped")

    def test_an_absence_naming_a_helper_that_reads_the_frame_stream_is_found(self):
        source = '''
            def _started(ctx):
                return any(p.get("eventType") == "Started" for p in ctx.payloads("TransactionEvent"))

            @case21(id="TC_X_08_CS")
            async def tc_x_08_cs(ctx):
                await ctx.settle(0.4)
                ctx.check("no transaction starts", not _started(ctx), "it started")
        '''
        found = self._scan(source)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][4], "not _started()")

    def test_an_absence_naming_the_rigs_own_state_is_not_a_finding(self):
        # ctx.cp.online and ctx.cp.transactions are our own simulated CP. No late frame from the
        # station can make them pass, so they are not the false pass this audit is for.
        source = '''
            @case21(id="TC_X_09_CS")
            async def tc_x_09_cs(ctx):
                await ctx.settle(0.4)
                ctx.check("the station is offline", not ctx.cp.online, "still online")
                ctx.check("no transaction is running", not ctx.cp.transactions, "one is")
        '''
        self.assertEqual(self._scan(source), [])

    def test_a_name_the_file_never_assigns_is_left_alone(self):
        # A name that cannot be followed is not reported: guessing at it would turn the rule into
        # noise, and a reader can still see the check.
        source = '''
            @case21(id="TC_X_10_CS")
            async def tc_x_10_cs(ctx):
                await ctx.settle(0.4)
                ctx.check("nothing arrived", not something_from_elsewhere, "it arrived")
        '''
        self.assertEqual(self._scan(source), [])

    def test_a_windowed_read_naming_a_variable_is_not_a_finding(self):
        source = '''
            @case21(id="TC_X_11_CS")
            async def tc_x_11_cs(ctx):
                stopped = await common.absent(ctx, "TransactionEvent", predicate=lambda p: p.get("eventType") == "Ended")
                await ctx.settle(0.5)
                ctx.check("the transaction keeps running", not stopped, "it was ended")
        '''
        self.assertEqual(self._scan(source), [])

    def test_a_citation_above_an_opaque_check_does_not_change_the_answer(self):
        plain = '''
            @case21(id="TC_X_12_CS")
            async def tc_x_12_cs(ctx):
                await ctx.settle(0.5)
                events = ctx.payloads("TransactionEvent")
                stopped = [event for event in events if event.get("eventType") == "Ended"]
                ctx.check("the transaction keeps running", not stopped, "it was ended")
        '''
        cited = '''
            @case21(id="TC_X_12_CS")
            async def tc_x_12_cs(ctx):
                await ctx.settle(0.5)
                events = ctx.payloads("TransactionEvent")
                stopped = [event for event in events if event.get("eventType") == "Ended"]
                ctx.check(
                    "the transaction keeps running",
                    not stopped,
                    "it was ended",
                    fr="Part 6 TC_X_12_CS, step 1 (the transaction keeps running)",
                )
        '''
        self.assertEqual(len(self._scan(plain)), 1)
        self.assertEqual(len(self._scan(cited)), 1, "a citation must not change the answer")

    def test_a_citation_that_reads_like_prose_is_not_the_check(self):
        # The value is a plain comparison; the fr= text happens to contain a frame word ("is sent")
        # and a "not" ("is not reported"). Reading the two together reported this check as an
        # unguarded absence the moment its citation was added.
        source = """
            @case21(id="TC_X_13_CS")
            async def tc_x_13_cs(ctx):
                await ctx.settle(0.6)
                limits = [p.get("transactionInfo", {}).get("transactionLimit") or {} for p in ctx.payloads("TransactionEvent")]
                ctx.check(
                    "a limit above the CSMS limit is not reported",
                    all(float(limit.get("maxEnergy") or 0) <= 20000 for limit in limits),
                    f"limits={limits}",
                    fr="Part 6 TC_X_13_CS, step 11 tool validation (if a LimitSet event is sent, its maxEnergy must be 20000: a limit above the CSMS's is not reported)",
                )
        """
        self.assertEqual(self._scan(source), [])



if __name__ == "__main__":
    unittest.main()
