#!/usr/bin/env python3
"""Run, on a push, the faults whose case source the commit touched.

The full matrix runs on a dispatch and takes twenty minutes. A check renamed without its FaultSpec
is found there, hours later. This job runs only the faults that could have been broken by this
commit - the ones whose expected case is defined in a file the commit changed - plus a small
always-on core of faults that are cheap and have gone stale before, and it says which shape a miss
is, so a red push names the case and the reason without anyone opening a log.

It is capped. A push job that grows to twenty minutes gets disabled by someone eventually, and
then nothing runs on push at all; when the cap bites, the job says so and names what it left for
the dispatch.

    scripts/fault_matrix_scoped.py --protocol 2.1 --base HEAD~1 --cap 25
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

#: Faults cheap enough to run on every push and stale often enough to be worth it. Each is one
#: case, a few seconds, and each has been wrong at least once.
ALWAYS_ON = {
    "2.0.1": ("composite_uses_highest_limit", "composite_ignores_stacking", "firmware_downloading_not_reported"),
    "2.1": ("composite_uses_highest_limit_21", "composite_ignores_stacking_21",
            "trigger_firmware_downloading_ignored_21"),
}

CASE_DIRS = ("cases", "cases16", "cases21")


def _changed(base: str) -> list[str]:
    try:
        out = subprocess.run(
            ["git", "diff", "--name-only", base, "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    except subprocess.CalledProcessError:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def _case_ids_in(path: Path) -> set[str]:
    """The case ids a module declares, by decorator keyword or by a factory's table."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            if value.startswith("TC_") and value.endswith("_CS"):
                found.add(value)
    return found


def select(protocol: str, base: str, cap: int) -> tuple[list[str], list[str], list[str]]:
    """(chosen fault names, notes about the selection, changed files that mattered)."""
    from ocppconform import cli
    from ocppconform import faults as faults_mod

    names = cli._faults_for(protocol)
    catalogue = {name: faults_mod.CATALOGUE[name] for name in names}
    changed = _changed(base)
    case_files = [p for p in changed if any(f"src/ocppconform/{d}/" in p for d in CASE_DIRS)]
    touched_ids: set[str] = set()
    for relative in case_files:
        touched_ids |= _case_ids_in(ROOT / relative)

    notes: list[str] = []
    chosen: list[str] = []
    for name in names:
        spec = catalogue[name]
        if spec.expected_case in touched_ids:
            chosen.append(name)
    # A file in a case directory that declares no case id is a shared helper, not a case: its
    # change moves every case that calls it, and matching by case id cannot see that. It is the
    # same situation as a change to the station, so it gets the same answer - the dispatch is the
    # verdict - and saying so is better than a green that measured three unrelated faults.
    helpers = [p for p in case_files if not _case_ids_in(ROOT / p)]
    if helpers:
        notes.append(
            "this commit changed a shared case helper ("
            + ", ".join(helpers)
            + "), so any case that calls it could have moved; the full matrix on the dispatch is "
            "the verdict and this job only ran the core"
        )
    # A change to the station or the fault machinery can move any fault, so the whole matrix is
    # the dispatch's job; the core still runs here.
    if any(p.endswith(("faults.py", "cp.py", "cp21.py", "case.py", "case16.py")) for p in changed):
        notes.append(
            "this commit changed the station or the fault machinery, so every fault could have "
            "moved; the full matrix on the dispatch is the verdict and this job only ran the core"
        )
    for name in ALWAYS_ON.get(protocol, ()):
        if name in catalogue and name not in chosen:
            chosen.append(name)
    # A fault whose expected case cannot run here would report "undetected: the case passed" for a
    # case the run never executed. The full matrix drops those rows through this same predicate;
    # this job built its list straight from the catalogue and never asked, so a push that touched a
    # withdrawn case's file planted its fault and went red on a verdict that does not exist.
    unselectable = cli._unselectable_fault_targets(chosen, protocol)
    if unselectable:
        for name, reason in unselectable.items():
            notes.append(f"not selected {name}: {reason}")
        chosen = [name for name in chosen if name not in unselectable]
    if not chosen:
        notes.append("no faulted case's source changed and the core is empty for this protocol")
    if len(chosen) > cap:
        notes.append(
            f"capped at {cap}: {len(chosen) - cap} fault(s) left for the dispatch, and this job's "
            "green says nothing about them"
        )
        chosen = chosen[:cap]
    return chosen, notes, case_files


def _annotate(message: str) -> None:
    print(f"::error title=Fault matrix (scoped)::{message}")


async def _run(names: list[str], protocol: str) -> list[dict]:
    from ocppconform import cli
    from ocppconform import faults as faults_mod

    args = argparse.Namespace(protocol=protocol, scope="expected", case_timeout=60.0, out=None, concurrency=1)
    rows = []
    for name in names:
        spec = faults_mod.CATALOGUE[name]
        _, _, result = await cli._run_fault(name, args)
        expected = next((c for c in result.cases if c.case.id == spec.expected_case), None)
        failed = [check.name for check in expected.failed_checks] if expected else []
        caught = faults_mod.fault_caught(
            expected.status if expected else None, failed, spec.expected_check
        )
        if caught:
            kind = None
        elif expected is not None and expected.status in ("fail", "error"):
            kind = "miswired: the case failed, but not on the check this fault declares"
        elif expected is not None and expected.status == "station_lost":
            # The station left and the declared check is not among the failures: no verdict.
            kind = ("undetected: the case lost its station before the check this fault declares "
                    "could fail, so it returned no verdict on this fault")
        elif expected is not None:
            kind = "undetected: the case passed, so nothing it asserts depends on this fault"
        else:
            kind = "undetected: the case did not run at all"
        rows.append({"fault": name, "case": spec.expected_case, "check": spec.expected_check,
                     "caught": caught, "miss_kind": kind,
                     # Kept for the same reason the matrix keeps it: a one-off cannot be named
                     # without the message, and reproducing it costs a matrix run.
                     "error": expected.error if expected is not None else None})
    return rows


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", default="2.1", choices=("1.6", "2.0.1", "2.1"))
    parser.add_argument("--base", default="HEAD~1")
    parser.add_argument("--cap", type=int, default=25)
    args = parser.parse_args(argv[1:])

    chosen, notes, case_files = select(args.protocol, args.base, args.cap)
    print(f"fault matrix (scoped): {len(chosen)} fault(s) chosen; changed case files: {case_files or 'none'}")
    for note in notes:
        print(f"fault matrix (scoped): note: {note}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("## Fault matrix (scoped to this commit)\n\n")
            handle.write(f"- faults run: {len(chosen)}\n")
            for note in notes:
                handle.write(f"- note: {note}\n")
    if not chosen:
        return 0
    rows = asyncio.run(_run(chosen, args.protocol))
    missed = [row for row in rows if not row["caught"]]
    for row in rows:
        mark = "caught" if row["caught"] else "MISSED"
        print(f"{mark:7s} {row['fault']:32s} expected {row['case']}: {row['check']}")
        if row["miss_kind"]:
            print(f"        {row['miss_kind']}")
            if row.get("error"):
                print(f"        error={row['error']}")
            _annotate(f"{row['fault']} -> {row['case']}: {row['miss_kind']}")
    print(f"fault matrix (scoped): {len(rows) - len(missed)} of {len(rows)} fault(s) caught")
    return 0 if not missed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
