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

    python3 scripts/measure.py --sample 20          # a seeded sample of cases
    python3 scripts/measure.py --case TC_B_06_CS --case TC_C_39_CS
    python3 scripts/measure.py --sample 0           # false findings only, no runs

Standard library only, and it shells out to the installed command so it measures what a user
gets, not an import.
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

ROOT = pathlib.Path(__file__).resolve().parent.parent
FINDINGS = sorted((ROOT / "interop").glob("*.findings.json"))


#: The command to run: the one on PATH if there is one, so a measurement is of what a user gets.
COMMAND = [shutil.which("ocppconform") or sys.executable, "-m", "ocppconform"] if not shutil.which(
    "ocppconform"
) else [shutil.which("ocppconform")]


def cases_with_faults(protocol: str) -> list[tuple[str, str]]:
    """(case id, fault name) for every case that declares a fault, from `ocppconform faults`."""
    out = subprocess.run(
        [*COMMAND, "faults", "--protocol", protocol],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    pairs: list[tuple[str, str]] = []
    for line in out.stdout.splitlines():
        match = re.match(r"\s*(\S+)\s+->\s+(TC_\S+)\s", line)
        if match:
            pairs.append((match.group(2), match.group(1)))
    return pairs


def run(case: str, fault: str | None, protocol: str) -> bool:
    """True when the case passed."""
    command = [*COMMAND, "run", "--case", case, "--protocol", protocol, "--quiet"]
    if fault:
        command += ["--fault", fault]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    return result.returncode == 0


def measure_detection(sample: int, protocol: str, cases: list[str], seed: int) -> dict:
    pairs = cases_with_faults(protocol)
    if cases:
        wanted = set(cases)
        pairs = [pair for pair in pairs if pair[0] in wanted]
    elif sample:
        pairs = random.Random(seed).sample(pairs, min(sample, len(pairs)))
    detected = 0
    missed: list[str] = []
    passed_plain = 0
    for case, fault in pairs:
        if run(case, None, protocol):
            passed_plain += 1
        if not run(case, fault, protocol):
            detected += 1
        else:
            missed.append(f"{case} ({fault})")
    return {
        "cases": len(pairs),
        "passed_plain": passed_plain,
        "detected": detected,
        "missed": missed,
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
        detection = measure_detection(args.sample, args.protocol, args.case, args.seed)
        print(f"Detection, {args.protocol}")
        print(f"  cases measured: {detection['cases']}")
        print(f"  passed plain: {detection['passed_plain']} of {detection['cases']}")
        print(f"  fault caught: {detection['detected']} of {detection['cases']}")
        if detection["missed"]:
            print(f"  missed: {', '.join(detection['missed'][:10])}")
        return 0 if detection["detected"] == detection["cases"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
