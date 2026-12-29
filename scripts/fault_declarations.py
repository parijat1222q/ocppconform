#!/usr/bin/env python3
"""Check that each fault still fails the check it declares, for the cases this push touches.

Why this exists. Run 550 went red on two fault declarations that named checks I had renamed
while adding a table's step validations: the faults still failed their cases, so the matrix
counted them caught, but they no longer failed the check they claimed to. The slow sweep's
own test catches that, and it takes seventeen minutes - long after the push. A check you have
to remember is the check that fails again tomorrow, so the check runs here, on the cases that
changed, before the push leaves.

    scripts/fault_declarations.py --changed HEAD~1     # the cases a commit touched
    scripts/fault_declarations.py TC_R_100_CS ...      # named cases
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ocppconform.cli import _faults_for  # noqa: E402
from ocppconform.faults import CATALOGUE  # noqa: E402


def _case_blocks(text: str) -> list[tuple[str, int, int]]:
    """(case id, first line, last line) for every case in a module, 1-based and inclusive.

    A block runs from the ``@case21(`` decorator that names the case to the line before the next
    decorator, so a change to one case does not drag the whole file into the check. A change
    outside every block is a module-level helper, which any case can call, and the caller keeps
    the whole file for that.
    """
    starts = [match.start() for match in re.finditer(r"(?m)^@case21\(", text)]
    if not starts:
        return []
    lines = text.splitlines()
    starts.append(len(text))
    blocks: list[tuple[str, int, int]] = []
    for index in range(len(starts) - 1):
        begin, end = starts[index], starts[index + 1]
        chunk = text[begin:end]
        match = re.search(r"[\"'](TC_[A-Z0-9_]+_CS)[\"']", chunk)
        if not match:
            continue
        first = text.count("\n", 0, begin) + 1
        last = text.count("\n", 0, end)
        blocks.append((match.group(1), first, max(first, last)))
    return blocks


def _module_functions(text: str, lines: list[int]) -> set[str]:
    """The module-level functions whose bodies contain the given lines.

    A change outside every case block is usually a helper. Naming it lets the gate keep only the
    cases that call it, instead of every case in the module: b_provisioning.py holds sixty-one, and
    a three-line helper change ran all of them, which is how the fast preflight outgrew the
    command window. Only column-zero ``def`` lines count, so a function defined inside a case is
    never mistaken for one the whole module can call.
    """
    boundaries: list[tuple[int, str | None]] = []
    for match in re.finditer(r"(?m)^(?:async )?def (\w+)\(", text):
        boundaries.append((match.start(), match.group(1)))
    # A decorator ends the function above it: the lines between `@case21(` and the `async def`
    # that follows belong to the case, not to the helper before it.
    for match in re.finditer(r"(?m)^@", text):
        boundaries.append((match.start(), None))
    boundaries.sort()
    names: set[str] = set()
    for line in lines:
        position = 0
        for index, character in enumerate(text):
            if text.count("\n", 0, index) >= line - 1:
                position = index
                break
        else:
            position = len(text)
        current = None
        for start, name in boundaries:
            if start <= position:
                current = name
            else:
                break
        if current:
            names.add(current)
    return names


def _changed_lines(ref: str, path: str) -> list[int]:
    """The new-side line numbers a diff touches in one file, or [] when it cannot be read."""
    try:
        out = subprocess.run(
            ["git", "diff", "-U0", ref, "HEAD", "--", path],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except subprocess.CalledProcessError:
        return []
    lines: list[int] = []
    for match in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", out, re.M):
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        lines.extend(range(start, start + max(count, 1)))
    return lines


def changed_cases(ref: str) -> list[str]:
    try:
        diff = subprocess.run(
            ["git", "diff", "--name-only", ref, "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    except subprocess.CalledProcessError:
        # No such base (the first commit, or a shallow clone): nothing to scope to.
        return []
    ids: list[str] = []
    for path in diff:
        if not path.startswith("src/ocppconform/cases"):
            continue
        try:
            text = open(path, encoding="utf-8").read()
        except OSError:
            continue
        blocks = _case_blocks(text)
        touched_lines = _changed_lines(ref, path)
        outside_lines = [
            line for line in touched_lines
            if not any(first <= line <= last for _, first, last in blocks)
        ]
        if not blocks:
            # A file whose cases this parser cannot find is checked whole rather than not at all.
            touched = [case_id for case_id, _, _ in blocks]
        elif outside_lines:
            # A change outside every case block is a helper or a constant. Keep the cases that
            # mention the changed helper, and the whole file when the change names no function
            # (a constant any case can read).
            source = text.splitlines()
            helpers = _module_functions(text, outside_lines)
            touched = [
                case_id
                for case_id, first, last in blocks
                if any(f"{name}(" in "\n".join(source[first - 1:last]) for name in helpers)
            ]
            if not touched:
                touched = [case_id for case_id, _, _ in blocks]
        else:
            touched = [
                case_id
                for case_id, first, last in blocks
                if any(first <= line <= last for line in touched_lines)
            ]
        for case_id in touched:
            if case_id not in ids:
                ids.append(case_id)
    return ids


def failed_checks(out_dir: str) -> list[str]:
    files = sorted(glob.glob(os.path.join(out_dir, "runs", "*", "suite.json")))
    if not files:
        return []
    payload = json.load(open(files[-1], encoding="utf-8"))
    failed: list[str] = []
    for case in payload.get("cases") or []:
        failed.extend(case.get("failed_checks") or [])
        if not failed:
            failed.extend(check.get("name") or "" for check in case.get("checks") or [] if not check.get("ok"))
    return failed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("cases", nargs="*")
    parser.add_argument("--changed", metavar="REF", help="check the cases this diff touches")
    parser.add_argument("--protocol", default="2.1")
    args = parser.parse_args()

    cases = list(args.cases)
    if args.changed:
        cases.extend(changed_cases(args.changed))
    if not cases:
        print("no changed cases to check")
        return 0

    bad = 0
    checked = 0
    for case_id in cases:
        faults = [name for name in _faults_for(args.protocol) if CATALOGUE[name].expected_case == case_id]
        for name in faults:
            checked += 1
            expected = CATALOGUE[name].expected_check
            with tempfile.TemporaryDirectory() as out:
                subprocess.run(
                    [
                        sys.executable, "-m", "ocppconform", "run",
                        "--case", case_id, "--protocol", args.protocol,
                        "--fault", name, "--out", out, "--quiet",
                    ],
                    capture_output=True,
                )
                failed = failed_checks(out)
            holds = any(expected in check for check in failed)
            print(f"{'ok  ' if holds else 'FAIL'} {case_id} {name} -> {expected}")
            if not holds:
                bad += 1
                if failed:
                    print("       the fault failed other checks instead: " + "; ".join(failed[:4]))
    print(f"{checked - bad}/{checked} fault declarations hold")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
