"""One edition label, one case list - and a gate for the day it stops being true.

The artefacts in this package each claim to be derived from one edition of a document, and they say
which edition in their own words. Two of them can then disagree while both looking right: the
inventory says the 2023-06-30 document has 230 charging-station cases and the anchor table says the
edition it calls the same date has 421. A reader has no way to see that, and a run silently picks one.

This module reads the labels and the case ids out of an artefact, groups artefacts by label, and
reports every label that resolves to more than one case list. The collisions that exist today are
listed in edition_labels.json with why they are open; a new one fails the test beside this module.

Case ids and labels only. Nothing here reads or reproduces any text of a document.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

_HERE = Path(__file__).parent
KNOWN_PATH = _HERE / "edition_labels.json"
LABEL = re.compile(
    r"(Edition\s*\d+[^\"\n,;]{0,40}?\d{4}-\d{2}-\d{2}|FINAL[^\"\n,;]{0,20}?\d{4}-\d{2}-\d{2}|\d{4}-\d{2}-\d{2})"
)
CASE = re.compile(r"\bTC_[A-Z0-9]+_\d+_(?:CS|CSMS)\b")
PART = re.compile(r"\bPart\s*(\d)\b")


def labels_and_cases(path: Path) -> dict:
    """The edition labels an artefact names and the case ids it carries."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    labels = {re.sub(r"\s+", " ", one).strip(" ,;:.") for one in LABEL.findall(text)}
    cases = frozenset(CASE.findall(text))
    # Two documents share a date, so a label alone groups Part 5 with Part 6 and calls every pair a
    # collision. The part the artefact names is what makes the label mean one document.
    parts = sorted(set(PART.findall(text)))
    return {"file": Path(path).name, "labels": sorted(labels), "parts": parts, "cases": cases}


def digest(cases) -> str:
    """A stable fingerprint of one case list, so two lists can be compared without printing them."""
    joined = "\n".join(sorted(cases))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def collisions(paths) -> dict:
    """Every label carried by more than one artefact, with the distinct case lists behind it."""
    by_label: dict[str, list[dict]] = {}
    for path in paths:
        entry = labels_and_cases(Path(path))
        if not entry["cases"]:
            continue
        for label in entry["labels"]:
            key = f"Part {entry['parts'][0] if len(entry['parts']) == 1 else '?'}: {label}"
            by_label.setdefault(key, []).append(entry)
    found = {}
    for label, entries in sorted(by_label.items()):
        digests = {digest(entry["cases"]) for entry in entries}
        if len(digests) > 1:
            found[label] = [
                {"file": entry["file"], "cases": len(entry["cases"]), "digest": digest(entry["cases"])}
                for entry in entries
            ]
    return found


def unlabelled(paths) -> list[str]:
    """Artefacts that carry case ids and name no edition at all.

    A list with no edition on it cannot collide with anything, which is how one can sit beside
    another for months and disagree with it. They are recorded so a new one is noticed.
    """
    return sorted(
        entry["file"]
        for entry in (labels_and_cases(Path(path)) for path in paths)
        if entry["cases"] and not entry["labels"]
    )


def known() -> dict:
    """The collisions that exist today, each with the reason it is still open."""
    try:
        return json.loads(KNOWN_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"known_collisions": {}}
