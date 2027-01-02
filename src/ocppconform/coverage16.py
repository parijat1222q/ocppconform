"""Coverage of the OCPP 1.6 charge-point case list.

The 1.6 test case document (OCPP 1.6 Test case document OCTT, 2026-02) contains
107 charge-point cases: the ones whose id ends in ``_CS``. The ``_CSMS`` cases in
the same document test the other side and are not in this list.

This module reconciles that list against the 1.6 cases the suite registers, with
the same three outcomes as the 2.0.1 coverage: implemented, excluded with a stated
reason, or not implemented, which is a gap and is counted as one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

INVENTORY_PATH = Path(__file__).parent / "part16_inventory.json"

DOCUMENT = "OCPP 1.6 Test case document OCTT, 2026-02"
SOURCE = "https://openchargealliance.org/wp-content/uploads/2026/03/CompliancyTestTool-TestCaseDocument.pdf"


@dataclass
class Entry:
    id: str
    name: str
    status: str  # implemented | excluded | not_implemented
    reason: str = ""


def inventory() -> list[dict]:
    return json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))


def build(
    implemented: list[str],
    excluded: dict[str, str] | None = None,
    *,
    inventory_path: Path | None = None,
    document: str | None = None,
    source: str | None = None,
) -> dict:
    """Reconcile a document's case list against the case ids the suite registers.

    The defaults are this module's own 1.6 document; another protocol passes its
    own inventory path, document name and source so one implementation serves all
    of them and the three outcomes mean the same thing everywhere.
    """
    excluded = excluded or {}
    have = set(implemented)
    entries: list[Entry] = []
    rows = json.loads(inventory_path.read_text(encoding="utf-8")) if inventory_path else inventory()
    for row in rows:
        case_id = row["id"]
        if case_id in have:
            entries.append(Entry(case_id, row["name"], "implemented"))
        elif case_id in excluded:
            entries.append(Entry(case_id, row["name"], "excluded", excluded[case_id]))
        else:
            entries.append(Entry(case_id, row["name"], "not_implemented"))
    counts = {
        "document": len(entries),
        "implemented": sum(1 for e in entries if e.status == "implemented"),
        "excluded": sum(1 for e in entries if e.status == "excluded"),
        "not_implemented": sum(1 for e in entries if e.status == "not_implemented"),
    }
    counts["accounted"] = counts["implemented"] + counts["excluded"]
    return {
        "document": document or DOCUMENT,
        "source": source or SOURCE,
        "counts": counts,
        "cases": [e.__dict__ for e in entries],
    }


def counts_line(counts: dict) -> str:
    """One sentence, three counts, each named for what it counts.

    The document's list is the denominator. A case the errata withdrew is registered and
    accounted for, but it is not implemented: the document no longer asks anyone to pass it.
    Every count of cases anywhere in the docs says which of these it is.
    """
    line = (
        f"{counts['document']} charge-point cases in the document; "
        f"{counts['implemented']} implemented (registered and runnable), "
        f"{counts['excluded']} withdrawn by the errata (registered, not implemented), "
        f"{counts['not_implemented']} not implemented."
    )
    if counts.get("csms_cases"):
        # The same document carries cases for the CSMS side. They are out of scope because this
        # suite drives a charge point, and the count is printed so a reader comparing our list
        # with the document's finds them accounted for rather than missing.
        line += (
            f" The same document lists {counts['csms_cases']} cases for the CSMS side (ids ending "
            "_CSMS); this suite drives a charge point, so they are out of scope and are not in the "
            "counts above."
        )
    return line


def render_markdown(report: dict) -> str:
    c = report["counts"]
    lines = [
        f"# Coverage: charge-point cases of {report['document']}",
        "",
        f"Source: {report['source']}",
        "",
        counts_line(c),
        "",
        "| Case | Title | Status | Reason |",
        "| --- | --- | --- | --- |",
    ]
    for case in report["cases"]:
        lines.append(f"| {case['id']} | {case['name']} | {case['status']} | {case['reason']} |")
    return "\n".join(lines) + "\n"
