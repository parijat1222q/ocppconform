"""Cases the 2.1 errata removed from the document, and what the suite does with them.

Errata 2026-11 removes two charge-point cases: TC_C_100_CS, because the document says it duplicates
TC_E_05_CS, and TC_R_101_CS, whose device-model validations the document moved into TC_B_53_CS. Both
are still registered here, because a case that disappears from the registry silently would make the
coverage count read them as missing rather than as withdrawn - and a reader comparing our list with
the document's would find two cases unaccounted for.

They are not run. Asserting against a case the document has removed measures text that no longer
exists, and a green line for it would be a claim about a requirement nobody has to meet.
"""

from __future__ import annotations

#: case id -> why the document no longer contains it, with the errata section and page.
WITHDRAWN: dict[str, dict[str, str]] = {
    "TC_C_100_CS": {
        "section": "6.2.18",
        "page": "184",
        "reason": (
            "withdrawn by errata 2026-11 (6.2.18, page 184): the document removed the case as a "
            "duplicate of TC_E_05_CS, which this suite runs"
        ),
    },
    "TC_R_101_CS": {
        "section": "6.2.65",
        "page": "881",
        "reason": (
            "withdrawn by errata 2026-11 (6.2.65, page 881): the document removed the case and "
            "moved its device-model validations into TC_B_53_CS, which this suite runs"
        ),
    },
}


def withdrawn_reason(case_id: str) -> str | None:
    """The reason a case is not run, or None when it is still in the document."""
    entry = WITHDRAWN.get(case_id)
    return entry["reason"] if entry else None


def exclusions() -> dict[str, str]:
    """The coverage map: a withdrawn case is accounted for, not missing."""
    return {case_id: entry["reason"] for case_id, entry in WITHDRAWN.items()}
