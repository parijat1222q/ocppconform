"""The report a manufacturer acts on.

A run report answers "which cases failed". That is not the question a charger maker has. They
need, per failure: which requirement the station broke, what the station actually did, what the
document asks for instead, and what to go and change. This module turns a run - or a curated
findings file from an interop run - into that, and nothing else: no score, no percentage, and no
conformance claim, because the suite is not an OCA test lab.

The citation is the spine. Every check can carry the requirement line it rests on (the `fr`
field the cases fill in), so a failure can name the document, the edition and the line rather
than pointing at our own case id and asking the reader to trust it.
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, field

#: Where to start looking, by block. This is guidance, not a diagnosis: it names the part of a
#: station that usually owns the behaviour, and the report says so in as many words.
BLOCK_ADVICE = {
    "A": "the station's certificate handling and security-profile logic - check which "
    "certificate it presents, which profile it accepts, and what it does when the profile "
    "changes",
    "B": "the station's device model and its configuration handling - check that the variable "
    "exists, is readable, and that its declared characteristics match what the station does",
    "C": "the station's authorisation path - local list, cache and the CSMS answer, and which of "
    "them decides",
    "D": "the station's local authorization list handling - version numbering, and what a "
    "send with type Full or Differential replaces",
    "E": "the station's transaction state machine - when a transaction starts and ends, and "
    "which TransactionEvent each transition produces",
    "F": "the station's remote-control handling - what it does with a command it cannot carry "
    "out, and what it reports back",
    "G": "the station's availability handling - which connector status follows each change, and "
    "when a scheduled change is applied",
    "H": "the station's reservation handling - which connector a reservation takes, and when it "
    "is released",
    "I": "the station's tariff and cost calculation - what it prices a session at, and when it "
    "reports the running cost",
    "J": "the station's meter values - the sampled values, their measurands and their context",
    "K": "the station's smart-charging handling - which profile wins, and what it does with a "
    "schedule it cannot follow",
    "L": "the station's firmware handling - the update it accepts, and the status it reports "
    "for each step",
    "M": "the station's ISO 15118 certificate handling - which certificates it installs and "
    "which it reports",
    "N": "the station's monitoring and diagnostics - the monitors it holds, their severity, and "
    "the events it raises",
    "O": "the station's display handling - the messages it keeps and what it shows",
    "P": "the station's data transfer handling",
    "Q": "the station's external-control and payment handling",
    "R": "the station's DER control handling",
    "S": "the station's battery handling",
}


@dataclass
class Failure:
    """One thing the station did wrong, in the terms a manufacturer can act on."""

    case: str
    title: str
    verdict: str
    requirement: str
    observed: str
    expected: str
    advice: str
    #: The case's own note, when it records a deliberate difference from its table: a
    #: contradiction between two tables, a shortened window, a schema the document predates.
    #: A manufacturer failed by such a case is owed the reason on the same page.
    note: str = ""
    checks: list[dict] = field(default_factory=list)


def _block_of(case_id: str) -> str:
    parts = case_id.split("_")
    return parts[1] if len(parts) > 2 else ""


def _expected_from_check(name: str) -> str:
    """The expectation the check states, said as a sentence about the station."""
    text = name.strip()
    for prefix in ("TC_",):
        if text.startswith(prefix):
            break
    if " is " in text:
        subject, _, want = text.partition(" is ")
        return f"{subject.strip()} is {want.strip()}"
    return text


#: The status table's counter name for each status, so this tally cannot drift from the runner.
_COUNTER_FOR = {"skip": "skipped", "inconclusive": "inconclusive", "not_run": "not_run",
                "station_lost": "station_lost", "instrument_failed": "instrument_failed"}


def from_run(result: dict) -> tuple[list[Failure], dict]:
    """Failures and errors from a run's suite.json, with the requirement each check cites."""
    failures: list[Failure] = []
    # Every status the runner can produce gets a counter. A status with none used to fall
    # through the loop below and vanish from the tally, so a run with three inconclusive cases
    # rendered as "Cases run: 10" with no sign that three of them measured nothing.
    counts = {
        "ran": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
        "inconclusive": 0, "not_run": 0, "station_lost": 0, "instrument_failed": 0,
    }
    for case in result.get("cases") or []:
        status = case.get("status")
        if status == "passed":
            counts["passed"] += 1
            counts["ran"] += 1
            continue
        if status == "skipped":
            counts["skipped"] += 1
            continue
        if status not in ("fail", "error"):
            counter = _COUNTER_FOR.get(status)
            if counter:
                counts[counter] += 1
            continue
        counts["ran"] += 1
        counts["failed" if status == "fail" else "errors"] += 1
        broken = [check for check in case.get("checks") or [] if not check.get("ok")]
        citation = next((check.get("fr") for check in broken if check.get("fr")), "")
        observed = " | ".join(
            f"{check.get('name')}: {check.get('detail')}" for check in broken if check.get("detail")
        ) or (case.get("error") or "")
        expected = _expected_from_check(broken[0]["name"]) if broken else "the case's own checks"
        block = _block_of(case.get("id", ""))
        failures.append(
            Failure(
                case=case.get("id", ""),
                title=case.get("title", ""),
                verdict=status,
                requirement=citation or case.get("requirements", ""),
                observed=observed,
                expected=expected,
                advice=BLOCK_ADVICE.get(block, "read the case's own checks for what it asserts"),
                note=case.get("notes", "") or "",
                checks=broken,
            )
        )
    return failures, counts


def _titles() -> dict[str, str]:
    """The case titles the suite registers, so a findings file needs only the case id."""
    try:
        from .cases import all_cases  # noqa: PLC0415 - the registry is heavy and only needed here
    except Exception:  # noqa: BLE001 - a report must render even if the registry cannot load
        return {}
    try:
        return {case.id: case.title for case in all_cases()}
    except Exception:  # noqa: BLE001
        return {}


def _notes() -> dict[str, str]:
    """The registered cases' notes, for a findings file that carries only case ids."""
    try:
        from .cases import all_cases  # noqa: PLC0415 - the registry is heavy and only needed here
    except Exception:  # noqa: BLE001 - a report must render even if the registry cannot load
        return {}
    try:
        return {case.id: case.notes for case in all_cases() if getattr(case, "notes", "")}
    except Exception:  # noqa: BLE001
        return {}


def from_findings(payload: dict) -> tuple[list[Failure], dict]:
    """Failures from a curated interop findings file, which carries its own evidence."""
    failures: list[Failure] = []
    titles = _titles()
    for entry in payload.get("findings") or []:
        case = entry.get("case", "")
        failures.append(
            Failure(
                case=case,
                title=entry.get("title", "") or titles.get(case, ""),
                verdict=entry.get("verdict", "fail"),
                requirement=entry.get("requirement", ""),
                observed=entry.get("evidence", ""),
                expected=entry.get("expected", "") or "what the requirement quoted above says",
                advice=entry.get("advice", "")
                or BLOCK_ADVICE.get(_block_of(case), "read the case's own checks for what it asserts"),
                note=entry.get("note", "") or _notes().get(case, ""),
                checks=[],
            )
        )
    counts = {
        "findings": len(failures),
        "allowed_skips": len(payload.get("allowed_skips") or []),
    }
    return failures, counts


def render_markdown(failures: list[Failure], counts: dict, *, target: str, source: str) -> str:
    """The report itself: one section per failure, and nothing that reads as a score."""
    lines = [
        f"# What this charger does not do yet: {target}",
        "",
        f"Source: {source}.",
        "",
        "This is a pre-certification report. It is not an OCA test-lab result and it is not a",
        "conformance claim: the suite reproduces the published test cases and says what it saw.",
        "Each section below names the requirement line, what the charger did, what the document",
        "asks for instead, and where to look. The evidence is the charger's own messages.",
        "",
    ]
    if counts.get("findings") is not None:
        lines += [
            f"{counts['findings']} finding(s), and {counts.get('allowed_skips', 0)} case(s) that "
            "skipped for a reason the interop file already accounts for.",
            "",
            "| Case | Requirement it breaks | What the charger did |",
            "| --- | --- | --- |",
        ]
    else:
        lines += [
            f"Cases run: {counts.get('ran', 0)}. Passed: {counts.get('passed', 0)}. "
            f"Failed: {counts.get('failed', 0)}. Errored: {counts.get('errors', 0)}. "
            f"Skipped: {counts.get('skipped', 0)}."
            + (
                " Measured nothing about the device: "
                + ", ".join(
                    f"{counts[key]} {label}"
                    for key, label in (
                        ("inconclusive", "inconclusive"),
                        ("not_run", "never run"),
                        ("station_lost", "lost with the station"),
                        ("instrument_failed", "instrument failed"),
                    )
                    if counts.get(key)
                )
                + "."
                if any(counts.get(key) for key in ("inconclusive", "not_run", "station_lost", "instrument_failed"))
                else ""
            ),
            "",
            "| Case | Requirement it breaks | What the charger did |",
            "| --- | --- | --- |",
        ]
    for failure in failures:
        requirement = failure.requirement or "no requirement line recorded for this check"
        lines.append(
            f"| {failure.case} | {_short(requirement, 90)} | {_short(failure.observed, 90)} |"
        )
    lines.append("")
    for index, failure in enumerate(failures, start=1):
        lines += [
            f"## {index}. {failure.case} - {failure.title or 'see the case'}",
            "",
            f"**The requirement.** {failure.requirement or 'No requirement line is recorded for this check.'}",
            "",
            f"**What the charger did.** {failure.observed or 'See the evidence recorded for this case.'}",
            "",
            f"**What the document asks for.** {failure.expected}",
            "",
        ]
        if failure.note:
            lines += [
                "**Why this case reads the document this way.** "
                + " ".join(failure.note.split()),
                "",
            ]
        lines += [
            f"**Where to look.** {failure.advice}.",
            "",
        ]
    lines += [
        "---",
        "",
        "Generated by `ocppconform report` from the run's own evidence. A case that skipped for a",
        "physical action is not a failure: the skip names the action, and `docs/BENCH.md` lists",
        "what a bench has to be able to do for those cases to run.",
        "",
    ]
    return "\n".join(lines)


def _short(text: str, limit: int) -> str:
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


def load(path: str | pathlib.Path) -> dict:
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
