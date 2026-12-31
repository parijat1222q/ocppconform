#!/usr/bin/env python3
"""Generate the per-edition Part 6 anchor table from the documents themselves.

A case anchor has to name the edition it was tested against and that edition's own
locator. The two editions of OCPP 2.0.1 Part 6 do not share a locator scheme: Edition 3
numbers every test case as a table ("Table 16. Test Case Id: TC_B_01_CS") and Edition 4
has no table numbers at all, only page numbers. OCPP 2.1 Part 6 (Edition 2) is page
numbered too.

So the locators cannot be written by hand into the case source: one case runs under both
editions of 2.0.1, and a hand-written table number is wrong the moment the same case runs
under Edition 4. This script reads the PDFs once and writes the table the suite ships:

    python scripts/gen_part6_anchors.py \
        --doc 2.0.1:3:2023-06-30:/path/part6-edition3.pdf \
        --doc 2.0.1:4:2025-12-03:/path/part6-edition4.pdf \
        --doc 2.1:2:2025-12-03:/path/part6-2.1-edition2.pdf \
        --out src/ocppconform/part6_anchors.json

Each document is parsed from `pdftotext -layout` output. Every case gets its page number,
and where the document states them, its requirement ids. The case count per document is
printed so a parse that silently loses cases is visible instead of shipping a table with
holes in it.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REQUIREMENT = re.compile(r"\b[A-Z]\d{2}[._]FR[._]\d+(?!\d)")
PAGE_FOOTER = re.compile(r"^\s*(\d+)/(\d+)\s*$")
INLINE_FOOTER = re.compile(r"(\d+)/(\d+)\s+Part 6 - Test Cases")
ED3_TABLE = re.compile(r"^Table (\d+)\.\s+Test Case Id:\s+(TC_[A-Z]+_\d+_[A-Z]+)\s*$")
EDITION_LINE = re.compile(r"Edition \d+[^\n]*")
ED4_HEADING = re.compile(r"^(TC_[A-Z]+_\d+_[A-Z]+):\s+\S")
REQ_LINE = re.compile(r"^Requirement\(s\)\s+(.*)$")
USE_CASE_LINE = re.compile(r"^Use case Id\(s\)\s+(.*)$")


def text_of(pdf: Path) -> str:
    with tempfile.NamedTemporaryFile("r", suffix=".txt") as handle:
        subprocess.run(
            ["pdftotext", "-layout", str(pdf), handle.name],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        return Path(handle.name).read_text(encoding="utf-8", errors="replace")


def edition_title(lines: list[str]) -> str:
    """The edition line the document prints about itself, e.g. "Edition 3 FINAL, 2024-05-06".

    Read from the document rather than taken from the command line: the file this suite ships
    was labelled 2023-06-30 for months while the PDF it was generated from is the 2024-05-06
    reprint, and a table that says the wrong edition is worse than no table.
    """
    for line in lines[:12]:
        match = EDITION_LINE.search(line)
        if match:
            return match.group(0).strip()
    return ""


def page_numbers(lines: list[str]) -> list[int]:
    """For every line, the page it is on (from the nearest footer above or below)."""
    page_at: list[int | None] = [None] * len(lines)
    for index, line in enumerate(lines):
        inline = INLINE_FOOTER.search(line)
        plain = PAGE_FOOTER.match(line)
        if inline:
            page_at[index] = int(inline.group(1))
        elif plain:
            page_at[index] = int(plain.group(1))
    # A footer sits at the bottom of its page, so a line belongs to the next footer at or
    # below it, not the one above: reading upward numbers every case one page early.
    upcoming: int | None = None
    for index in range(len(lines) - 1, -1, -1):
        if page_at[index] is not None:
            upcoming = page_at[index]
        else:
            page_at[index] = upcoming
    last = next((value for value in reversed(page_at) if value is not None), 1)
    for index in range(len(page_at)):
        if page_at[index] is None:
            page_at[index] = last
    return [value for value in page_at]


def _drop_truncated(ids: list[str]) -> list[str]:
    """Remove a fragment that is a prefix of a longer id in the same row.

    A row wrapped across a page break prints "A00.FR.50" at the end of one page and
    "8,A00.FR.511" at the start of the next, and with the footer between them the join does not
    repair it. A truncated id is never a requirement of its own, so a prefix of another id in the
    same row is the fragment and goes.
    """
    unique = set(ids)
    return sorted(one for one in unique if not any(other != one and other.startswith(one) for other in unique))


def parse_edition3(lines: list[str], pages: list[int]) -> dict[str, dict]:
    cases: dict[str, dict] = {}
    for index, line in enumerate(lines):
        match = ED3_TABLE.match(line)
        if not match:
            continue
        table, case_id = int(match.group(1)), match.group(2)
        # The requirement ids of an Edition 3 case are stated under "Requirements" in the
        # table that follows; read until the next table heading.
        requirements: list[str] = []
        for offset, follow in enumerate(lines[index + 1 : index + 80]):
            if ED3_TABLE.match(follow):
                break
            row = REQ_LINE.match(follow)
            if not row:
                continue
            text = row.group(1)
            # Joined without a separator: the row wraps mid-id, printing "A00.FR.50" at the
            # end of one line and "8,A00.FR.511" at the start of the next, and reading line by
            # line turns that into a requirement id the document does not have.
            for extra in lines[index + 2 + offset : index + 6 + offset]:
                stripped = extra.strip()
                if not stripped or stripped.startswith(
                    ("Test", "Use", "System", "Description", "Purpose", "Prerequisite")
                ):
                    break
                text += stripped
            requirements.extend(REQUIREMENT.findall(text))
            break
        cases[case_id] = {
            "table": table,
            "page": pages[index],
            "requirements": _drop_truncated(requirements),
        }
    return cases


def parse_page_edition(lines: list[str], pages: list[int]) -> dict[str, dict]:
    cases: dict[str, dict] = {}
    index = 0
    while index < len(lines):
        match = ED4_HEADING.match(lines[index])
        if not match:
            index += 1
            continue
        case_id = match.group(1)
        requirements: list[str] = []
        use_case = ""
        cursor = index + 1
        while cursor < len(lines) and cursor < index + 40:
            line = lines[cursor]
            if ED4_HEADING.match(line) or INLINE_FOOTER.search(line):
                break
            req = REQ_LINE.match(line)
            if req:
                row = req.group(1)
                for extra in lines[cursor + 1 : cursor + 5]:
                    stripped = extra.strip()
                    if not stripped or stripped.startswith(
                        ("Test", "Use", "System", "Description", "Purpose", "Prerequisite")
                    ):
                        break
                    row += stripped
                requirements.extend(REQUIREMENT.findall(row))
            use = USE_CASE_LINE.match(line)
            if use:
                use_case = use.group(1).strip().split()[0] if use.group(1).strip() else ""
            cursor += 1
        cases[case_id] = {
            "page": pages[index],
            "requirements": _drop_truncated(requirements),
            "use_case": use_case,
        }
        index = cursor
    return cases


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--doc",
        action="append",
        required=True,
        metavar="VERSION:EDITION:DATE:PDF",
        help="one document edition, e.g. 2.0.1:4:2025-12-03:/tmp/part6-ed4.pdf",
    )
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    table: dict[str, dict] = {"documents": {}}
    for spec in args.doc:
        version, edition, date, pdf = spec.split(":", 3)
        path = Path(pdf)
        if not path.exists():
            print(f"missing PDF: {path}", file=sys.stderr)
            return 2
        lines = text_of(path).splitlines()
        pages = page_numbers(lines)
        total_pages = max(pages)
        cases = parse_edition3(lines, pages) if version == "2.0.1" and edition == "3" else parse_page_edition(lines, pages)
        locator = "table" if cases and "table" in next(iter(cases.values())) else "page"
        document = table["documents"].setdefault(version, {"editions": {}, "cases": {}})
        document["editions"][edition] = {
            "date": date,
            "title": edition_title(lines),
            "locator": locator,
            "pages": total_pages,
            "cases": len(cases),
        }
        for case_id, anchor in cases.items():
            document["cases"].setdefault(case_id, {})[edition] = anchor
        without_requirements = sum(1 for anchor in cases.values() if not anchor["requirements"])
        print(
            f"{version} edition {edition} ({edition_title(lines) or date}): {len(cases)} cases, "
            f"{total_pages} pages, locator={locator}, {without_requirements} with no requirement id"
        )

    args.out.write_text(json.dumps(table, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
