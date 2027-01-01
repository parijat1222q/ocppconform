"""What the suite registers against what the document of one edition carries.

A run reports on the cases its target document contains. The filter that does that is silent: a
registered case the edition does not carry simply does not appear in the run, and a document case
the suite does not implement never appears at all. Neither is wrong on its own - one edition retires
a case another adds - but a reader of a report has no way to see either, so this module names both
lists for whoever asks, and a test pins them so a change has to be looked at rather than absorbed.

Case ids only. Nothing here reads or reproduces any text of the document.
"""

from __future__ import annotations

from . import coverage


def registered() -> set[str]:
    """Every charging-station case the suite registers for 2.0.1, from its own registry."""
    from .cases import all_cases

    return {case.id for case in all_cases()}


def documented(edition: int) -> set[str]:
    """The charging-station cases the held inventory of one edition carries."""
    return {one for one in coverage.edition_ids(edition) if one.endswith("_CS")}


def audit(registered_ids: set[str], documented_ids: set[str]) -> dict:
    """The two lists, from two sets, with nothing dropped and nothing decided.

    `registered_not_documented` is what a run of this edition would silently leave out;
    `documented_not_registered` is what the document asks for and the suite has nothing for.
    """
    return {
        "registered_not_documented": sorted(set(registered_ids) - set(documented_ids)),
        "documented_not_registered": sorted(set(documented_ids) - set(registered_ids)),
        "both": sorted(set(registered_ids) & set(documented_ids)),
    }


def edition_audit(edition: int) -> dict:
    """The audit of one edition, using the suite's own registry and the held inventory."""
    result = audit(registered(), documented(edition))
    result["edition"] = int(edition)
    result["registered"] = len(set(registered()))
    result["documented"] = len(documented(edition))
    return result
