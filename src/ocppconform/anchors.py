"""Where a case sits in the Part 6 document it comes from, and what that document names.

``part6_anchors.json`` is generated from the published PDFs by
``scripts/gen_part6_anchors.py``. It is a locator table: for each case id and each
edition of its document, the page the case starts on, the table number (Edition 3
numbers its cases by table; Edition 4 and 2.1 do not), and the ``Requirement(s)``
row of the case itself.

The table exists so a report can say where a case came from without a reader
having to trust the case's own prose. Two facts it settles that the case cannot:

* the page and table the case is printed at, per edition, and
* whether the document's ``Requirement(s)`` row names anything at all. A case
  whose row is empty must say so; it must not borrow a requirement id from a
  neighbouring case to look complete.

It does not replace the case's own ``requirements`` field: a case may declare a
different list, and that disagreement is worth seeing rather than smoothing over.
:func:`requirement_disagreement` returns it.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).with_name("part6_anchors.json")

#: The errata corrections, applied on top of the printed rows.
ERRATA_PATH = Path(__file__).with_name("errata_2026_11.json")


@lru_cache(maxsize=1)
def errata_table() -> dict:
    """The errata corrections, by protocol, then case id.

    ``part6_anchors.json`` records what the printed document says. Where an errata moved a
    row, the printed value is what a reader of that printing would find, so it stays; the
    correction lives here with the section and page it comes from, and the 2.1 rows are
    read through it. A correction with no page is not a correction we can defend.
    """
    try:
        loaded = json.loads(ERRATA_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {str(loaded.get("protocol", "2.1")): loaded}


def errata_for(protocol: str, case_id: str) -> dict | None:
    """This case's errata correction for this protocol, or None."""
    table = errata_table().get(str(protocol))
    if not table:
        return None
    entry = (table.get("cases") or {}).get(case_id)
    if not entry:
        return None
    if not entry.get("page") or not entry.get("section"):
        raise ValueError(
            f"errata correction for {case_id} names no section and page, so it cannot be "
            f"traced to the errata printing"
        )
    return entry


#: The edition each protocol's runs are tested against by default.
DEFAULT_EDITION = {"2.0.1": 4, "2.1": 2}

#: Case ids the table does not carry, with the reason. A case that is not in the
#: document cannot have a page; it must be named here rather than passed over.
NOT_IN_DOCUMENT = {
    "TC_B_08_CS": (
        "2.0.1 Edition 4 gives the table number Edition 3 used for this case to a "
        "CSMS-side case, so the charge-point case is not in the 2025-12-03 list"
    ),
    "TC_A_FR25_CS": "a 2.1 extension case: it asserts a requirement the 2.1 document has no case for",
    "TC_A_112_CS": "from OCA Errata 2026-11 p.28, which is not part of the 2.1 Ed2 document",
}


@lru_cache(maxsize=1)
def table() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def inventory() -> dict[str, str]:
    """case id -> the Requirement(s) line the 2023-06-30 Edition 3 prints.

    The case metadata was written from that edition, which this repository does not hold;
    ``part6_inventory.json`` is the transcription it was written from. It is the third voice
    in a disagreement: a case that differs from the edition a run is testing against, but
    matches this row, is an edition difference and not a mistake in the case.
    """
    path = PATH.with_name("part6_inventory.json")
    if not path.exists():
        return {}
    rows = json.loads(path.read_text(encoding="utf-8"))
    return {row["id"]: row.get("requirements") or "" for row in rows}


def matches_inventory(case_id: str, declared: str | None) -> bool:
    """Whether a case's declaration is exactly the 2023-06-30 row it was written from."""
    row = inventory().get(case_id)
    if row is None:
        return False
    return _as_set(row) == _as_set(declared)


def editions(protocol: str) -> dict:
    """The editions the table carries for a protocol, keyed by edition number as text."""
    document = table()["documents"].get(protocol)
    return dict(document["editions"]) if document else {}


def entry(protocol: str, edition: int | None, case_id: str) -> dict | None:
    """The table's row for one case in one edition, or None when it has none."""
    document = table()["documents"].get(protocol)
    if not document:
        return None
    if edition is None:
        edition = DEFAULT_EDITION.get(protocol)
    row = document["cases"].get(case_id)
    if not row:
        return None
    return row.get(str(edition))


def describe(protocol: str, edition: int | None, case_id: str) -> str | None:
    """A one-line locator: edition and date, page, and the table where the edition numbers one."""
    if edition is None:
        edition = DEFAULT_EDITION.get(protocol)
    meta = editions(protocol).get(str(edition)) or {}
    row = entry(protocol, edition, case_id)
    if row is None:
        reason = NOT_IN_DOCUMENT.get(case_id)
        if reason:
            return f"not in this document: {reason}"
        return None
    head = meta.get("title") or f"Edition {edition}"
    parts = [head]
    if row.get("table") is not None:
        parts.append(f"Table {row['table']}")
    if row.get("page") is not None:
        parts.append(f"page {row['page']}")
    return ", ".join(parts)


def requirements(protocol: str, edition: int | None, case_id: str) -> list[str] | None:
    """The Requirement(s) row the document prints for this case.

    None means the table has no row for the case at all; an empty list means the
    document has the case but its row names no requirement, which a report has to
    say rather than fill in.
    """
    row = entry(protocol, edition, case_id)
    if row is None:
        return None
    correction = errata_for(protocol, case_id)
    if correction is not None and correction.get("requirements") is not None:
        return list(correction["requirements"])
    return list(row.get("requirements") or [])


#: A requirement id, in either spelling the documents print.
#:
#: The 2.1 document prints some blocks as "C12_FR_02" where the rest of the same document
#: prints "C12.FR.02", and a case written the other way is not a different requirement. The
#: comparison is on the id, not on the punctuation an edition happened to use.
REQUIREMENT_ID = re.compile(r"\b([A-Z]\d{2})[._]FR[._](\d+)\b")


def normalise_id(text: str) -> str:
    return REQUIREMENT_ID.sub(r"\1.FR.\2", text.strip())


def _as_set(text: str | None) -> set[str]:
    """The requirement ids in a declaration, and nothing else.

    A few documents put prose in the Requirement(s) row ("Chapter Referenced Components and
    Variables") and a case that copies that prose is not asserting an id the document does not
    name. Only ids count on either side; prose is compared as nothing, so a case cannot be
    counted as disagreeing over a sentence the document itself wrote.
    """
    if not text:
        return set()
    return {normalise_id(match.group(0)) for match in REQUIREMENT_ID.finditer(str(text))}


def table_disagreement(
    protocol: str, edition: int | None, case_id: str, part6_text: str | None
) -> tuple[int, int] | None:
    """(the table the case cites, the table the held document prints), or None if they agree.

    Not a defect to be corrected by whoever notices it. The 2.0.1 case metadata was written
    from a version of Edition 3 whose tables are numbered differently from the reprint we
    hold, so the two numbers are evidence of which file a case was read from. A report says
    both rather than picking one, and the count is a ratchet so it can only be corrected
    deliberately.
    """
    row = entry(protocol, edition, case_id)
    if row is None or row.get("table") is None or not part6_text:
        return None
    match = re.search(r"Table (\d+)", str(part6_text))
    if not match:
        return None
    cited = int(match.group(1))
    printed = int(row["table"])
    if cited == printed:
        return None
    return cited, printed


def requirement_disagreement(
    protocol: str, edition: int | None, case_id: str, declared: str | None
) -> tuple[list[str], list[str]] | None:
    """(named by the document but not declared, declared but not named), or None if they agree.

    None also when the table has no row: a case outside the document has nothing to
    disagree with. A prose value such as "N/a" counts as a declaration of nothing, so
    it shows up as a disagreement only when the document names something.
    """
    named = requirements(protocol, edition, case_id)
    if named is None:
        return None
    declared_set = _as_set(declared)
    if declared_set == {"N/a"}:
        declared_set = set()
    named_set = {normalise_id(one) for one in named}
    if named_set == declared_set:
        return None
    return sorted(named_set - declared_set), sorted(declared_set - named_set)
