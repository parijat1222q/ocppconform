"""What external mode cannot prove, in one place, because two places must agree.

The README's limits and a run's own report say the same numbers. They are read from here so
a run cannot quote a figure the documentation has moved past, and a test fails when the
README and this module disagree.

The numbers are measured, not estimated: scripts/external_coverage.py derives the split from
the cases' own reads, and the count of cases blocked by a refused device-model write comes
from a full 2.0.1 sweep against a station that refuses every SetVariables.
"""

from __future__ import annotations

#: The 2.0.1 cases that skip in external mode, and why, measured at head adbbabc.
EXTERNAL_SKIPS = 154
EXTERNAL_RIG = 86
EXTERNAL_NO_MESSAGE = 68

#: Cases a full 2.0.1 sweep could not run because the station refused a device-model write,
#: and the variables that account for them, most cases first. Measured against a station that
#: refuses every SetVariables, so this is the ceiling of the class, not a prediction for any
#: one product.
REFUSED_WRITE_CASES = 148
REFUSED_WRITE_SWEEP = 422
REFUSED_WRITE_VARIABLES: tuple[tuple[str, int], ...] = (
    ("OCPPCommCtrlr.RetryBackOffWaitMinimum", 40),
    ("OCPPCommCtrlr.RetryBackOffRandomRange", 34),
    ("AuthCtrlr.LocalPreAuthorize", 33),
    ("TxCtrlr.TxStartPoint", 32),
    ("OCPPCommCtrlr.OfflineThreshold", 31),
    ("AuthCacheCtrlr.Enabled", 31),
    ("TxCtrlr.TxStopPoint", 29),
    ("LocalAuthListCtrlr.Enabled", 24),
    ("AuthCtrlr.OfflineTxForUnknownIdEnabled", 23),
)


def variable_list() -> str:
    return ", ".join(f"`{name}` ({count})" for name, count in REFUSED_WRITE_VARIABLES)


def external_scope_lines() -> list[str]:
    """The two sentences a report prints about what an external run cannot prove."""
    return [
        f"External mode cannot prove every case: {EXTERNAL_SKIPS} of the 578 OCPP 2.0.1 cases "
        f"skip against a station that dials in, {EXTERNAL_RIG} because the case needs a physical "
        f"action on a rig, and {EXTERNAL_NO_MESSAGE} because the case asserts something no OCPP "
        "message reports - what the station's cache holds, what its display shows, what it "
        "stored. Those 68 are a limit of this approach, not a fault in the station: a rig, or a "
        "change in what the suite can observe, is what would move them.",
        f"A station that refuses a device-model write blocks the case that needs it. Measured "
        f"against a station that refuses every SetVariables, {REFUSED_WRITE_CASES} of "
        f"{REFUSED_WRITE_SWEEP} cases were blocked that way and are reported INCONCLUSIVE, not "
        f"passed and not failed. The variables that account for them, most cases first: "
        f"{variable_list()}. That run is a harness exercise, not a conformance verdict on the "
        "station it drove.",
    ]
