"""Measure what this suite actually detects, and how often it is wrong.

A conformance suite is a detector, so it has the two numbers every detector has: how much of the
misbehaviour it catches, and how often it cries wolf. Both can be measured here rather than
asserted:

- **Detection.** Every case carries an injected fault that breaks exactly the behaviour the case
  asserts. Run the case plain (it must pass) and again with its fault (it must fail), and the
  detection rate is the share of faults that made their case go red.
- **False findings.** Every finding the suite has raised against a real implementation is in an
  interop findings file, and every one the project later withdrew is recorded there as fixed. The
  false-positive rate is the withdrawn share of everything raised.

The method is the one a good eval harness uses: a deterministic check per requirement, a negative
control for every check, and a recorded rate rather than a claim. What does not transfer from an
LLM-eval harness is the judge: there is no model in the loop here, so there is no judge to
calibrate - every check is code against a message.

Three rules keep the number honest, and each one is here because the easy version was wrong:

- **A catch is a check, not an exit code.** A fault counts only when the case fails on the check
  the fault targets, the rule ``ocppconform fault-matrix`` applies. An exit code alone cannot tell
  detection from a crash, a timeout, or the runner refusing a case it does not list - all three
  look like a red run.
- **A plain run must pass, and a skip is not a pass.** A case that skips proves nothing about its
  fault, so it is counted apart and the measurement fails.
- **The run must be of the target document.** A 2.0.1 case belongs to the Part 6 Edition 3 list or
  the Edition 4 list, never both, so the sample is taken from the target edition's list and the
  runner is given that edition. Sampling the registry and running the default edition asks the
  runner for cases its target does not contain.

    python3 scripts/measure.py --sample 20          # a seeded sample of cases
    python3 scripts/measure.py --case TC_B_06_CS --case TC_C_39_CS
    python3 scripts/measure.py --protocol 2.0.1 --part6-edition 4 --sample 10
    python3 scripts/measure.py --sample 0           # false findings only, no runs

Standard library only, and it shells out to the installed command so it measures what a user
gets, not an import. Run it with the interpreter that has the suite installed.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
FINDINGS = sorted((ROOT / "interop").glob("*.findings.json"))


#: The command to run: the one on PATH if there is one, so a measurement is of what a user gets.
COMMAND = [shutil.which("ocppconform") or sys.executable, "-m", "ocppconform"] if not shutil.which(
    "ocppconform"
) else [shutil.which("ocppconform")]


def _package(protocol: str):
    """The suite's own metadata: which check a fault targets, and which list an edition holds.

    The fault catalogue is filled by the case modules registering their faults, so the protocol's
    case list has to be imported before the catalogue is read. Read first, it is empty, and an
    empty catalogue silently turns every expected check into a miss.
    """
    src = ROOT / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from ocppconform import coverage
    from ocppconform.faults import CATALOGUE

    if protocol == "2.1":
        from ocppconform import runner21

        runner21.register_all()
    elif protocol == "1.6":
        from ocppconform import cases16  # noqa: F401 - importing registers the cases and faults
    else:
        import ocppconform.cases  # noqa: F401 - importing registers the cases and faults

    return CATALOGUE, coverage


def cases_with_faults(protocol: str, edition: int) -> list[tuple[str, str, str]]:
    """(case id, fault name, the check the fault must break) from `ocppconform faults`.

    For 2.0.1 the pairs are narrowed to the target Part 6 edition's case list, because the runner
    executes one edition's list at a time and a case outside it is refused rather than run.
    """
    out = subprocess.run(
        [*COMMAND, "faults", "--protocol", protocol],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    catalogue, coverage = _package(protocol)
    # The document's own list, not the registry: a case pack adds cases and faults at run time,
    # and measuring a pack's case as if it were the document's would put a number on the wrong
    # thing. For 2.0.1 the list is the target edition's.
    if protocol == "2.0.1":
        wanted_ids = coverage.edition_ids(edition)
    elif protocol == "2.1":
        from ocppconform import coverage21

        wanted_ids = {row["id"] for row in coverage21.inventory()}
    else:
        from ocppconform import coverage16

        wanted_ids = {row["id"] for row in coverage16.inventory()}
    pairs: list[tuple[str, str, str]] = []
    for line in out.stdout.splitlines():
        match = re.match(r"\s*(\S+)\s+->\s+(TC_\S+)\s", line)
        if not match:
            continue
        name, case = match.group(1), match.group(2)
        if case not in wanted_ids:
            continue
        spec = catalogue.get(name)
        if spec is None or not spec.expected_check:
            raise RuntimeError(
                f"fault {name!r} has no expected check in the catalogue; a measurement cannot say "
                "whether its case caught it"
            )
        pairs.append((case, name, spec.expected_check))
    return pairs


def run(case: str, fault: str | None, protocol: str, edition: int, out_dir: pathlib.Path) -> dict | None:
    """The suite's own row for the case, or None when the runner did not run it."""
    command = [*COMMAND, "run", "--case", case, "--protocol", protocol, "--out", str(out_dir), "--quiet"]
    if protocol == "2.0.1":
        command += ["--part6-edition", str(edition)]
    if fault:
        command += ["--fault", fault]
    subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    report = out_dir / "suite.json"
    if not report.exists():
        return None
    for row in json.loads(report.read_text(encoding="utf-8")).get("cases") or []:
        if row.get("id") == case:
            return row
    return None


def measure_detection(sample: int, protocol: str, cases: list[str], seed: int, edition: int) -> dict:
    pairs = cases_with_faults(protocol, edition)
    if not pairs:
        return {"cases": 0, "passed_plain": 0, "detected": 0, "missed": [], "not_passed": [], "refused": []}
    if cases:
        wanted = set(cases)
        pairs = [pair for pair in pairs if pair[0] in wanted]
    elif sample:
        pairs = random.Random(seed).sample(pairs, min(sample, len(pairs)))
    detected = 0
    passed_plain = 0
    missed: list[str] = []
    not_passed: list[str] = []
    refused: list[str] = []
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="measure-"))
    try:
        for case, fault, expected_check in pairs:
            plain = run(case, None, protocol, edition, scratch / f"{case}-plain")
            faulted = run(case, fault, protocol, edition, scratch / f"{case}-{fault}")
            if plain is None or faulted is None:
                refused.append(case)
                continue
            status = plain.get("status")
            if status == "pass":
                passed_plain += 1
            else:
                not_passed.append(f"{case} ({status})")
            failed_checks = faulted.get("failed_checks") or []
            hit = bool(expected_check) and any(expected_check in name for name in failed_checks)
            if faulted.get("status") in ("fail", "error") and hit:
                detected += 1
            else:
                missed.append(f"{case} ({fault}) status={faulted.get('status')} failed={failed_checks[:3]}")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return {
        "cases": len(pairs),
        "passed_plain": passed_plain,
        "detected": detected,
        "missed": missed,
        "not_passed": not_passed,
        "refused": refused,
    }


def measure_findings() -> dict:
    raised = 0
    withdrawn = 0
    per_target: list[dict] = []
    for path in FINDINGS:
        payload = json.loads(path.read_text(encoding="utf-8"))
        # A skip is not a finding: TC_N_01_CS is recorded as a precondition the station could not
        # meet, not as a failure, and counting it would inflate both numbers.
        open_now = len([f for f in payload.get("findings") or [] if f.get("verdict") != "skip"])
        note = payload.get("note", "")
        # The withdrawn ones are named in the note, with the commit that fixed them.
        gone = re.findall(r"(TC_[A-Z0-9_]+_CS)[^.]{0,80}(?:was a defect in our case|were entries here and are gone)", note)
        if not gone:
            gone = re.findall(r"(TC_[A-Z0-9_]+_CS)", note.split("were entries here and are gone")[0])
        withdrawn_here = len(gone)
        raised += open_now + withdrawn_here
        withdrawn += withdrawn_here
        per_target.append(
            {"target": payload.get("target", path.name), "open": open_now, "withdrawn": withdrawn_here}
        )
    return {"raised": raised, "withdrawn": withdrawn, "targets": per_target}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--protocol", default="2.1", choices=["2.0.1", "2.1", "1.6"])
    parser.add_argument(
        "--part6-edition",
        type=int,
        default=3,
        choices=[3, 4],
        help="for 2.0.1: which Part 6 edition's case list to measure (default 3)",
    )
    parser.add_argument("--sample", type=int, default=0, help="cases to sample; 0 measures findings only")
    parser.add_argument("--seed", type=int, default=1, help="sample seed, so a measurement repeats")
    parser.add_argument("--case", action="append", default=[], help="measure these cases instead of a sample")
    args = parser.parse_args(argv)

    findings = measure_findings()
    print("False findings")
    for target in findings["targets"]:
        print(f"  {target['target'][:60]}: {target['open']} open, {target['withdrawn']} withdrawn")
    if findings["raised"]:
        print(
            f"  raised {findings['raised']}, withdrawn {findings['withdrawn']} "
            f"({100 * findings['withdrawn'] / findings['raised']:.0f}% of everything raised was our error)"
        )
    print()

    if args.sample or args.case:
        detection = measure_detection(args.sample, args.protocol, args.case, args.seed, args.part6_edition)
        edition = f", Part 6 Edition {args.part6_edition}" if args.protocol == "2.0.1" else ""
        print(f"Detection, {args.protocol}{edition}")
        if not detection["cases"]:
            print(
                f"  no case with a fault for {args.protocol}{edition}: nothing was measured. "
                "Is the suite installed for this interpreter?",
                file=sys.stderr,
            )
            return 2
        print(f"  cases measured: {detection['cases']}")
        print(f"  passed plain: {detection['passed_plain']} of {detection['cases']}")
        print(f"  fault caught on its own check: {detection['detected']} of {detection['cases']}")
        if detection["not_passed"]:
            print(f"  did not pass plain: {', '.join(detection['not_passed'][:10])}")
        if detection["refused"]:
            print(f"  refused by the runner: {', '.join(detection['refused'][:10])}")
        if detection["missed"]:
            print(f"  missed: {', '.join(detection['missed'][:10])}")
        clean = (
            detection["detected"] == detection["cases"]
            and detection["passed_plain"] == detection["cases"]
            and not detection["refused"]
        )
        return 0 if clean else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
