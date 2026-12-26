"""TC_K_40_CS: the composite schedule comparison, without the timing luck.

The case failed on CI twice and passed on a third run with the same code, because the profile's
startSchedule is cut to the minute and scheduleStart carries whole seconds: a correct station can
land a boundary a second either side of the arithmetic depending on the fractional second the case
happened to run at. These tests hold the exact inputs those runs produced, so the comparison is
exercised at the boundary on purpose and cannot be lucky.
"""

from __future__ import annotations

import unittest

from ocppconform.cases.k_edition4 import composite_periods_match

#: The profile the case sends: startSchedule cut to the minute, boundaries at 100s and 150s.
PROFILE_START = "2026-12-26T21:37:07Z"
#: The answer CI run 52012239240 produced: scheduleStart at a whole second, 40s after the profile.
COMPOSITE_START = "2026-12-26T21:37:47Z"


def check(periods, *, profile_start=PROFILE_START, composite_start=COMPOSITE_START):
    return composite_periods_match(
        periods,
        profile_start_schedule=profile_start,
        composite_start=composite_start,
    )


class CompositeBoundaryTest(unittest.TestCase):
    def test_the_exact_boundaries_pass(self):
        ok, expected, shift = check([(0, 7.0), (60, 9.0), (110, 8.0)])
        self.assertTrue(ok)
        self.assertEqual(expected, [(0, 7.0), (60, 9.0), (110, 8.0)])
        self.assertEqual(shift, 40)

    def test_the_boundary_ci_actually_reported_passes(self):
        # run 52012239240: periods 59 and 109 against an expectation of 60 and 110, shift=40s.
        # The station is right; the fractional second is not knowable from the two timestamps.
        ok, _, _ = check([(0, 7.0), (59, 9.0), (109, 8.0)])
        self.assertTrue(ok)

    def test_a_boundary_a_second_the_other_way_passes(self):
        ok, _, _ = check([(0, 7.0), (61, 9.0), (111, 8.0)])
        self.assertTrue(ok)

    def test_a_boundary_two_seconds_out_fails(self):
        # A whole second of slack is what the timestamps lose; two is the station being wrong.
        ok, _, _ = check([(0, 7.0), (58, 9.0), (108, 8.0)])
        self.assertFalse(ok)

    def test_a_step_out_of_order_fails(self):
        ok, _, _ = check([(0, 7.0), (110, 9.0), (60, 8.0)])
        self.assertFalse(ok)

    def test_a_wrong_limit_fails_even_on_the_right_boundary(self):
        # The lowest limit wins at every step; a station that keeps 9.0 where 7.0 applies is wrong.
        ok, _, _ = check([(0, 9.0), (60, 9.0), (110, 8.0)])
        self.assertFalse(ok)

    def test_a_missing_step_fails(self):
        ok, _, _ = check([(0, 7.0), (60, 9.0)])
        self.assertFalse(ok)

    def test_an_extra_step_fails(self):
        ok, _, _ = check([(0, 7.0), (60, 9.0), (110, 8.0), (200, 6.0)])
        self.assertFalse(ok)

    def test_a_period_without_a_start_fails_rather_than_crashing(self):
        ok, _, _ = check([(None, 7.0), (60, 9.0), (110, 8.0)])
        self.assertFalse(ok)

    def test_the_shift_follows_the_timestamps_the_station_reports(self):
        # A composite that starts 100s after the profile puts the first stacked boundary at 0.
        ok, expected, shift = check(
            [(0, 7.0), (0, 9.0), (50, 8.0)],
            composite_start="2026-12-26T21:38:47Z",
        )
        self.assertEqual(shift, 100)
        self.assertEqual(expected, [(0, 7.0), (0, 9.0), (50, 8.0)])
        self.assertTrue(ok)

    def test_unreadable_timestamps_leave_the_shift_at_zero(self):
        ok, expected, shift = check([(0, 7.0), (100, 9.0), (150, 8.0)], composite_start=None)
        self.assertEqual(shift, 0)
        self.assertEqual(expected, [(0, 7.0), (100, 9.0), (150, 8.0)])
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
