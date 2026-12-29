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
        for match in re.finditer(r"[\"'](TC_[A-Z0-9_]+_CS)[\"']", text):
            case_id = match.group(1)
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
