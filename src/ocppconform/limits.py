"""What external mode cannot prove, in one place, because two places must agree.

The README's limits and a run's own report say the same numbers. They are read from here so
a run cannot quote a figure the documentation has moved past, and a test fails when the
README and this module disagree.

The numbers are measured, not estimated: scripts/external_coverage.py derives the split from
the cases' own reads, and the count of cases blocked by a refused device-model write comes
from a full 2.0.1 sweep against a station that refuses every SetVariables.
"""

from __future__ import annotations

#: Case ids that skip in external mode, and why, measured at head adbbabc by
#: scripts/external_coverage.py. The 154 are distinct case ids across BOTH registries - the
#: script counts a case registered in both editions once - so they are never "of the 423":
#: the denominators are printed from the registries at report time, never typed here.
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


def csms_cases() -> int:
    """Cases in the same 2.1 document that test the CSMS side, which this suite does not run.

    One number, read from the coverage module that records it, so the README, the report and the
    coverage object cannot disagree about how many of the document's cases are out of scope.
    """
    from . import coverage21

    return coverage21.csms_case_count()


def variable_list() -> str:
    return ", ".join(f"`{name}` ({count})" for name, count in REFUSED_WRITE_VARIABLES)


def registries() -> tuple[int, int]:
    """(2.0.1 cases, 2.1 cases that run), read from the registries rather than typed."""
    from .cases import all_cases
    from .cases21 import all_cases21
    from .cases21.withdrawn import exclusions

    withdrawn = set(exclusions())
    twenty_one = [case for case in all_cases21() if case.id not in withdrawn]
    return len(all_cases()), len(twenty_one)


def external_scope_lines() -> list[str]:
    """The two sentences a report prints about what an external run cannot prove."""
    twenty_01, twenty_one = registries()
    return [
        f"External mode cannot prove every case: {EXTERNAL_SKIPS} case ids skip against a "
        f"station that dials in, counted across both registries - {twenty_01} OCPP 2.0.1 cases "
        f"and {twenty_one} OCPP 2.1 cases that run - with a case registered in both editions "
        f"counted once. Of the {EXTERNAL_SKIPS}, {EXTERNAL_RIG} need a physical action on a rig "
        f"and {EXTERNAL_NO_MESSAGE} assert something no OCPP message reports - what the "
        "station's cache holds, what its display shows, what it stored. Those "
        f"{EXTERNAL_NO_MESSAGE} are a limit of this approach, not a fault in the station: a rig, "
        "or a change in what the suite can observe, is what would move them.",
        f"A station that refuses a device-model write blocks the case that needs it. Measured "
        f"against a station that refuses every SetVariables, {REFUSED_WRITE_CASES} of "
        f"{REFUSED_WRITE_SWEEP} cases were blocked that way and are reported INCONCLUSIVE, not "
        f"passed and not failed. The variables that account for them, most cases first: "
        f"{variable_list()}. That run is a harness exercise, not a conformance verdict on the "
        "station it drove.",
    ]
