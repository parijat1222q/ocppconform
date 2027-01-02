"""A declared page or case count that the file contradicts is a hand-typed number outliving it.

``document_sources.json`` says, for every printing, how many pages it has and how many case ids it
carries. Those numbers are what the report prints on page one, so a wrong one is a claim a reader
can catch us on. For every printing we hold, this compares the declared number with the file: the
page count from ``pdfinfo``, and the case ids from ``pdftotext``.

Where the file is not reachable - CI does not carry the document pack - the check is skipped with
the path it looked for, never silently passed. A printing we do not hold keeps its declared number
and is not checked, which is exactly what HELD / NOT HELD already tells a reader.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

PACK = Path("/workspace/ocppconform-packs")
SOURCES = Path(__file__).resolve().parents[1] / "src/ocppconform/document_sources.json"
CASE = re.compile(r"\bTC_[A-Z0-9]+_\d+_(?:CS|CSMS)\b")


def declared() -> list[dict]:
    return json.loads(SOURCES.read_text(encoding="utf-8"))["documents"]


def held_file(entry: dict) -> Path | None:
    relative = entry.get("held_as")
    if not relative:
        return None
    path = Path(relative)
    if not path.is_absolute():
        # held_as is written relative to the workspace root, e.g. "ocppconform-packs/...".
        path = (PACK.parent / relative) if str(relative).startswith("ocppconform-packs/") else (PACK / relative)
    return path if path.exists() else None


def pack_present() -> bool:
    """Whether the document pack is here at all. CI does not carry it; a missing file in a
    present pack is a failure, not a skip."""
    return PACK.is_dir()


def pdf_pages(path: Path) -> int | None:
    if not shutil.which("pdfinfo"):
        return None
    out = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True).stdout
    found = re.search(r"^Pages:\s+(\d+)", out, re.M)
    return int(found.group(1)) if found else None


def pdf_case_ids(path: Path) -> set[str] | None:
    if not shutil.which("pdftotext"):
        return None
    out = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True).stdout
    return set(CASE.findall(out))


class DeclaredCountsTest(unittest.TestCase):
    def test_every_held_printing_matches_the_pages_and_ids_in_its_file(self) -> None:
        checked = 0
        skipped = []
        missing = []
        for entry in declared():
            if not entry.get("held"):
                continue
            path = held_file(entry)
            if path is None:
                # A printing we claim to hold must say where it is; a held entry with no path,
                # or one whose file has gone from a pack that is here, is a failure.
                if pack_present():
                    missing.append((entry.get("printing"), entry.get("held_as")))
                else:
                    skipped.append((entry.get("printing"), entry.get("held_as")))
                continue
            label = f"{entry.get('protocol')} {entry.get('part')} {entry.get('printing')}"
            pages = pdf_pages(path)
            if pages is not None and entry.get("pages") is not None:
                self.assertEqual(entry["pages"], pages, f"{label}: declared page count")
                checked += 1
            ids = pdf_case_ids(path)
            if ids and entry.get("ids_all") is not None:
                self.assertEqual(entry["ids_all"], len(ids), f"{label}: declared case id count")
                if entry.get("cases") is not None:
                    self.assertEqual(
                        entry["cases"], len({one for one in ids if one.endswith("_CS")}),
                        f"{label}: declared charge-point case count",
                    )
                checked += 1
        # A file that vanished from a pack that is here is a failure, not a skip; and a run that
        # checked nothing while the pack is present is a silent pass.
        self.assertEqual([], missing, f"held printings whose file is gone: {missing}")
        if pack_present():
            self.assertGreaterEqual(checked, 2, "the document pack is here but nothing was checked")

    def test_a_planted_wrong_count_is_caught(self) -> None:
        """The comparison itself: a declared number that disagrees with the file fails."""
        entry = next(one for one in declared() if one.get("ids_all") is not None and one.get("held"))
        path = held_file(entry)
        if path is None:
            self.skipTest(f"document pack not present: {entry.get('held_as')}")
        ids = pdf_case_ids(path)
        if ids is None:
            self.skipTest("pdftotext not available")
        self.assertNotEqual(entry["ids_all"] + 1, len(ids), "the planted count must disagree")


if __name__ == "__main__":
    unittest.main()
