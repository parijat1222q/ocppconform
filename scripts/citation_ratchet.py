"""Count the checks that name no requirement, and refuse to let the count grow.

A check without a citation is a check a manufacturer cannot act on: the report says a behaviour is
wrong but not which line of which document says so. There are a lot of them - 2,539 of 2,937 when
this was written - so the answer cannot be "add them all now". It can be "never add another one",
which is what this does: a per-file ledger records today's count, and a file that goes up fails.

    python3 scripts/citation_ratchet.py            # print the table
    python3 scripts/citation_ratchet.py --check    # exit 1 when a file got worse
    python3 scripts/citation_ratchet.py --write    # record today's counts (only ever lower)

The ledger may only shrink. A file that drops off it entirely is a file with no uncited check left,
and it stays gone: an entry that comes back is an increase, and the check refuses it.

Why this and not the private citation audit: this one needs nothing but the code, so it runs in
CI. Whether a citation is *true* needs the document, which cannot be in this repo; that audit lives
in the private pack.
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LEDGER = ROOT / "scripts" / "citation_ledger.json"
CASE_ROOTS = (
    ROOT / "src" / "ocppconform" / "cases",
    ROOT / "src" / "ocppconform" / "cases21",
    ROOT / "src" / "ocppconform" / "cases16",
)


def uncited_per_file() -> dict[str, int]:
    """file -> checks in it that carry no fr= citation."""
    counts: dict[str, int] = {}
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            count = 0
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if not name.startswith("check"):
                    continue
                # check_station_payloads and check_schema validate payloads against the
                # message definitions; they assert nothing about a requirement, so they
                # carry no citation by design. Counting them as uncited would inflate the
                # backlog with one entry per case and hide the checks that do assert.
                if name in ("check_station_payloads", "check_schema"):
                    continue
                if not any(keyword.arg == "fr" for keyword in node.keywords):
                    count += 1
            if count:
                counts[str(path.relative_to(ROOT))] = count
    return counts


def load_ledger() -> dict[str, int]:
    if not LEDGER.exists():
        return {}
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 when a file has more uncited checks than recorded")
    parser.add_argument("--write", action="store_true", help="record today's counts, which may only be lower")
    args = parser.parse_args(argv)

    current = uncited_per_file()
    ledger = load_ledger()
    total = sum(current.values())

    if args.write:
        if args.check:
            parser.error("--write and --check are different jobs; run one")
        if not LEDGER.exists():
            # The first run records the backlog as it stands; from then on it may only shrink.
            LEDGER.write_text(json.dumps(dict(sorted(current.items())), indent=1) + "\n", encoding="utf-8")
            print(f"recorded the backlog: {total} uncited checks in {len(current)} files")
            return 0
        for path, count in current.items():
            if count > ledger.get(path, 0):
                print(
                    f"refusing to record {path}: {count} uncited checks, up from {ledger.get(path, 0)}. "
                    "The ledger may only shrink - cite the check instead.",
                    file=sys.stderr,
                )
                return 2
        LEDGER.write_text(json.dumps(dict(sorted(current.items())), indent=1) + "\n", encoding="utf-8")
        print(f"recorded {total} uncited checks in {len(current)} files")
        return 0

    grown = {path: (ledger.get(path, 0), count) for path, count in current.items() if count > ledger.get(path, 0)}
    fixed = {path: (ledger[path], current.get(path, 0)) for path in ledger if current.get(path, 0) < ledger[path]}

    print(f"uncited checks: {total} in {len(current)} files (ledger: {sum(ledger.values())})")
    for path, (was, now) in sorted(grown.items()):
        print(f"  GREW  {path}: {was} -> {now}")
    for path, (was, now) in sorted(fixed.items()):
        print(f"  shrank {path}: {was} -> {now} (run --write to record it)")
    if args.check and grown:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
