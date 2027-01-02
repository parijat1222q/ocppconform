"""Requirement ids whose source is not the run's own Part 2 Specification.

A case record's `requirements` field normally means "requirement ids of the Part 2 Specification of
the edition this run reports against". Part 6's requirement column cites six ids that the Edition 4
Part 2 Specification does not contain: they are not in that specification, its Appendices v1.5, the
OCPP-J specification, or the 2026-11 errata, and each sits in a gap in its own section's numbering.

The rule this module enforces is that a citation is never presented as Part 2's when Part 2 does not
contain it, and never dropped silently either. A record citing one of these ids carries
`requirements_source` naming Part 6, and the report prints that. The ids come from the documents;
no text of theirs is reproduced here.
"""

from __future__ import annotations

PART6_EDITION4 = "Part 6, Edition 4 (2025-12-03), requirement column"

#: Requirement ids Part 6 cites and the Edition 4 Part 2 Specification does not contain.
PART6_ONLY: dict[str, str] = {
    "A02.FR.09": PART6_EDITION4,
    "E06.FR.17": PART6_EDITION4,
    "E07.FR.03": PART6_EDITION4,
    "E07.FR.13": PART6_EDITION4,
    "H01.FR.13": PART6_EDITION4,
    "M01.FR.02": PART6_EDITION4,
}


def _ids(requirements: str) -> list[str]:
    return [part.strip() for part in str(requirements or "").replace(";", ",").split(",") if part.strip()]


def source_for(requirements: str) -> str:
    """The document a record's requirement ids come from, when it is not the edition's Part 2.

    Empty means the run's own Part 2 Specification, which is what the field means by default. A
    record citing two documents names both, so a reader is never told the whole list is one
    document's when part of it is another's.
    """
    named = [PART6_ONLY[one] for one in _ids(requirements) if one in PART6_ONLY]
    if not named:
        return ""
    unique = sorted(set(named))
    cited = [one for one in _ids(requirements) if one in PART6_ONLY]
    return (
        f"{', '.join(cited)}: {', '.join(unique)}; the Edition 4 Part 2 Specification does not "
        "contain these ids"
    )


def unbacked(requirements: str) -> list[str]:
    """The ids in a record that no held document backs, for a report to name rather than smooth over."""
    return [one for one in _ids(requirements) if one in PART6_ONLY]
