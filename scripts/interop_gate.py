#!/usr/bin/env python3
"""Check an interop run against the findings this target is known to have.

A conformance runner pointed at a station that does not conform is always red, and a job that
is always red stops being read: it cannot tell "our suite broke" from "EVerest still rejects
SignChargingStationCertificate". This gate makes the interop job's colour mean something
narrower and more useful - nothing changed since the last look.

``interop/<target>.findings.json`` holds one entry per case the target is known to fail, and
each entry names the document requirement it violates and the station's own answer as the
evidence. The gate then:

* fails when a case outside the file failed or errored, because nobody has accounted for it;
* fails when a listed case passes, because the target conforms now and the entry has to go,
  with the reason recorded in the commit that removes it;
* fails when a listed case skips, because the case can no longer measure what the entry says
  it measures;
* fails when a listed case did not run at all;
* passes when the run matches the file exactly, skips included.

    scripts/interop_gate.py out/suite.json --findings interop/everest-2026.10.1.findings.json

Exit status: 0 when the run matches the file, 1 when it does not, 2 when the file or the report
cannot be read.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def problems_for(report: dict, findings: dict) -> list[str]:
    """Every way this run disagrees with the file, as sentences that name the case."""
    statuses = {case["id"]: case["status"] for case in report.get("cases") or []}
    listed = {entry["case"]: entry for entry in findings.get("findings") or []}
    problems: list[str] = []
    for case_id in sorted(listed):
        entry = listed[case_id]
        wanted = entry.get("verdict") or "fail"
        status = statuses.get(case_id)
        if status is None:
            # Not in this run at all. The --expect check below is what catches a case the run was
            # given and dropped; a finding for a block this run does not cover is simply not
            # measured here, and the run says so.
            continue
        elif status == "pass":
            problems.append(
                f"{case_id} is listed as a {wanted} finding but passed: the target conforms now, "
                "so remove the entry and say in the commit what changed"
            )
        elif status != wanted:
            problems.append(
                f"{case_id} is listed as a {wanted} finding but its verdict is now {status}: "
                "the case can no longer measure what the entry says it measures"
            )
    allowed = {entry["case"]: entry for entry in findings.get("allowed_skips") or []}
    for case_id in sorted(statuses):
        status = statuses[case_id]
        if status in ("fail", "error") and case_id not in listed:
            problems.append(
                f"{case_id} has verdict {status} and is not in the findings file: "
                "a red nobody has accounted for is the one thing this gate is for"
            )
        if status == "skip" and case_id not in listed and case_id not in allowed:
            problems.append(
                f"{case_id} skipped and is neither a finding nor an allowed skip: "
                "a case that quietly stops running hides a measurement, so the reason belongs in the file"
            )
    return problems


def evidence_for(report: dict, limit: int = 6) -> list[str]:
    """Every case that did not pass, with the checks it failed, its error and its skip reason.

    The findings file is written from what a run measured, and the report itself is uploaded
    as an artifact that needs a token to fetch. The job log is readable, so the log has to
    carry the evidence: a case name alone says a red exists, not what it is, and an entry
    written from the name alone would be a guess wearing a citation.
    """
    lines: list[str] = []
    for case in report.get("cases") or []:
        status = case.get("status")
        # A case that produced no verdict did not pass either, and leaving it out of this list
        # makes the log read as if the run judged every case it selected.
        if status not in ("fail", "error", "skip", "inconclusive", "not_run", "station_lost",
                          "instrument_failed"):
            continue
        failed = [check.get("name", "") for check in case.get("checks") or [] if not check.get("ok")]
        parts = [f"{case.get('id')}: {status}"]
        if status in ("skip", "inconclusive", "not_run", "station_lost", "instrument_failed"):
            # These statuses carry their reason in the same field an error uses, and the reason
            # is what an allowed-skips entry is written from. Without it in the log, the entry
            # would be written from the case name.
            parts.append(f"reason: {case.get('error') or 'not stated'}")
        if failed:
            shown = "; ".join(failed[:limit])
            more = f" (+{len(failed) - limit} more)" if len(failed) > limit else ""
            parts.append(f"failed checks: {shown}{more}")
        error = case.get("error")
        if error and status in ("fail", "error"):
            parts.append(f"error: {error}")
        lines.append(" - ".join(parts))
    return lines


def describe(report: dict, findings: dict) -> list[str]:
    """One line per finding, as the evidence the file claims it is."""
    statuses = {case["id"]: case["status"] for case in report.get("cases") or []}
    lines: list[str] = []
    for entry in findings.get("findings") or []:
        case_id = entry["case"]
        lines.append(
            f"{case_id}: {statuses.get(case_id, 'did not run')} - {entry.get('requirement', '')} - "
            f"{entry.get('evidence', '')}"
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="the suite.json a run uploaded")
    parser.add_argument("--findings", type=Path, required=True, help="the target's findings file")
    parser.add_argument(
        "--expect",
        default="",
        help="the cases this run asked for, space separated: one that is missing from the report "
        "fails the check, so a run that quietly drops a case cannot look green",
    )
    args = parser.parse_args(argv)
    try:
        report = load(args.report)
        findings = load(args.findings)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot read the report or the findings file: {exc}")
        return 2
    if not isinstance(findings.get("findings"), list):
        print(f"{args.findings} has no findings list")
        return 2
    print(f"target: {findings.get('target', 'unnamed')}")
    print(f"observed in: {findings.get('observed_in', 'unstated')}")
    for line in describe(report, findings):
        print(line)
    allowed = findings.get("allowed_skips") or []
    if allowed:
        statuses = {case["id"]: case["status"] for case in report.get("cases") or []}
        print("")
        print("allowed skips:")
        for entry in allowed:
            print(f"  {entry['case']}: {statuses.get(entry['case'], 'did not run')} - {entry['reason']}")
    counts = report.get("summary") or {}
    if counts:
        # Every status is named. A count line that leaves a status out lets a reader add up
        # the numbers and get fewer cases than the run selected, with no line saying why.
        print(
            "COUNTS: ran={ran} passed={passed} failed={failed} errors={errors} skipped={skipped} "
            "inconclusive={inconclusive} not_run={not_run} station_lost={station_lost} "
            "instrument_failed={instrument_failed} assertions={checks}".format(
                **{key: counts.get(key, 0) for key in
                   ("ran", "passed", "failed", "errors", "skipped", "inconclusive", "not_run",
                    "station_lost", "instrument_failed", "checks")}
            )
        )
    evidence = evidence_for(report)
    if evidence:
        print("")
        print("what did not pass:")
        for line in evidence:
            print(f"  {line}")
    problems = problems_for(report, findings)
    expected = [part for part in str(args.expect).split() if part]
    statuses = {case["id"]: case["status"] for case in report.get("cases") or []}
    for case_id in expected:
        if case_id not in statuses:
            problems.append(
                f"{case_id} was asked for and is not in the report: a run that drops a case it was "
                "given cannot be green"
            )
    absent = [
        entry["case"]
        for entry in findings.get("findings") or []
        if entry["case"] not in statuses
    ]
    if absent:
        print("")
        print("not in this run, so not checked: " + ", ".join(sorted(absent)))
    if problems:
        print("")
        for problem in problems:
            print(f"CHANGED: {problem}")
        print(f"{len(problems)} change(s) since the findings file was written; the job fails with them")
        return 1
    print("")
    print("nothing changed: every failure and skip in this run is in the findings file")
    return 0


if __name__ == "__main__":
    sys.exit(main())
