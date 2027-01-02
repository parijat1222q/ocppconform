"""Coverage of the OCPP 2.1 charge-point case list.

The 2.1 test cases are part 6 of the OCPP 2.1 specification, Edition 2
(2025-12-03). That document lists the cases for both roles; the ones whose id ends
in ``_CS`` test the charging station and are the only ones in this list. The
``_CSMS`` cases in the same document test the other side and are out of scope,
exactly as for 2.0.1 and 1.6.

The inventory is parsed from the document's own case headings, so it is the
document's list and not a list of what this suite happens to implement. Errata
2026-11 adds TC_A_112_CS (page 28: "TC_A_111_CSMS & TC_A_112_CS/CSMS - Test cases
added"), which has no heading in Part 6 Edition 2 and is carried in the inventory from
the errata, so the list is 579 charge-point cases and not the 578 the part alone lists.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import coverage16

INVENTORY_PATH = Path(__file__).parent / "part21_inventory.json"

DOCUMENT = "OCPP 2.1 Part 6 - Test Cases, Edition 2 (2025-12-03), with Errata 2026-11"
SOURCE = "https://openchargealliance.org/downloads/"


def inventory() -> list[dict]:
    return json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))


def csms_case_count() -> int:
    """How many cases in the same document test the CSMS side, which this suite does not run.

    Read from the inventory's document facts, where the count is recorded next to the printing
    and page count, so the report's prose, the README and the coverage object cannot disagree.
    """
    document = json.loads(INVENTORY_PATH.with_suffix(".document.json").read_text(encoding="utf-8"))["document"]
    return int(document.get("csms_cases") or 0)


def build(implemented: list[str], excluded: dict[str, str] | None = None) -> dict:
    """Reconcile the document's list against the case ids the suite registers.

    A case the errata removed is excluded even though it is still registered: it is accounted for
    rather than missing, and it is not counted as implemented, because the document no longer asks
    anyone to pass it.
    """
    from .cases21.withdrawn import exclusions

    excluded = dict(excluded or exclusions())
    implemented = [case_id for case_id in implemented if case_id not in excluded]
    report = coverage16.build(
        implemented,
        excluded,
        inventory_path=INVENTORY_PATH,
        document=DOCUMENT,
        source=SOURCE,
    )
    report["counts"]["csms_cases"] = csms_case_count()
    return report


def render_markdown(report: dict) -> str:
    return coverage16.render_markdown(report)
