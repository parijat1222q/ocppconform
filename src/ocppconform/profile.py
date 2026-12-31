"""A lab-style report: the run grouped by certification profile, in the document's order.

A certification profile is a list of features (or optional features with an option id) and the
cases that test each one. The profile file is data, not code: it lives outside this package,
because a profile is derived from the OCA certification documents and this package is Apache-2.0.
This module only reads one and renders it.

Three verdicts matter here and they are not interchangeable:

- pass, fail and error come from the run itself;
- skip means the case did not run, and says why;
- not applicable means the station is not required to pass the case, and carries the conformance
  question and the answer that made it so. A case is never not-applicable without that pair, and
  no path in this module turns a not-applicable into a pass.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import OCPP_VERSION, __version__
from .runner import CASE_STATUSES, CaseResult, SuiteResult

VERDICT = {status: meaning.label for status, meaning in CASE_STATUSES.items()}
VERDICT["not_applicable"] = "N/A"


class ProfileError(ValueError):
    """The profile or the conformance answers cannot be read."""


@dataclass
class Entry:
    """One feature or optional feature, with the cases that test it."""

    name: str
    cases: list[str]
    option_id: str = ""
    level: str = ""
    #: Either one rule for every case in the entry, or a rule per case id:
    #: {"question": "AQ-1", "when": ["no"]}. "when" is the answer that makes the case NOT
    #: applicable, so a case that applies when the station can do something is gated on "no".
    applicability: dict | None = None


@dataclass
class Profile:
    name: str
    entries: list[Entry]
    source: str = ""

    def case_ids(self) -> list[str]:
        return [case for entry in self.entries for case in entry.cases]


def load_profile(path: Path) -> Profile:
    """Read a profile file. Its shape is the pack's, not this package's."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileError(f"cannot read the profile {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ProfileError(f"the profile {path} is not an object")
    items = list(raw.get("features") or []) + list(raw.get("options") or [])
    for group in raw.get("groups") or []:
        items += list(group.get("options") or [])
    if not items:
        raise ProfileError(f"the profile {path} names no features or options")
    entries = []
    for item in items:
        cases = item.get("cases")
        if not isinstance(cases, list) or not all(isinstance(c, str) for c in cases):
            raise ProfileError(f"{path}: an entry has no case list: {item!r}")
        entries.append(
            Entry(
                name=str(item.get("feature") or item.get("name") or item.get("id") or "unnamed"),
                cases=list(cases),
                option_id=str(item.get("id") or ""),
                level=str(item.get("level") or ""),
                applicability=item.get("applicability") or None,
            )
        )
    return Profile(name=str(raw.get("profile") or Path(path).stem), entries=entries,
                   source=str(raw.get("source") or ""))


def load_answers(path: Path) -> dict[str, str]:
    """Read the conformance answers: question id -> answer ("yes", "no", a list, or free text)."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileError(f"cannot read the answers {path}: {exc}") from exc
    answers = raw.get("answers") if isinstance(raw, dict) else None
    if not isinstance(answers, dict):
        raise ProfileError(f"the answers file {path} has no 'answers' object")
    return {str(k): v for k, v in answers.items()}


def _verdicts(result: SuiteResult) -> dict[str, CaseResult]:
    return {case.case.id: case for case in result.cases}


def _not_applicable(profile: Profile, answers: dict[str, str], applicable: dict[str, dict]) -> dict[str, tuple[str, str]]:
    """Case id -> (question, answer) for the cases the answers make inapplicable.

    ``applicable`` maps a case id to ``{"question": "AQ-4", "when": ["yes"]}`` in the profile file.
    A case whose question has no answer stays a skip: the run says which question is missing
    rather than deciding for the station.
    """
    out: dict[str, tuple[str, str]] = {}
    for case_id, rule in applicable.items():
        question = str(rule.get("question") or "")
        when = rule.get("when") or []
        if not question:
            raise ProfileError(f"the applicability rule for {case_id} names no question")
        answer = answers.get(question)
        if answer is None:
            continue
        wanted = when if isinstance(when, list) else [when]
        if any(str(answer).strip().lower() == str(w).strip().lower() for w in wanted):
            out[case_id] = (question, str(answer))
    return out


def render_profile_markdown(
    result: SuiteResult,
    profile: Profile,
    *,
    answers: dict[str, str] | None = None,
    applicable: dict[str, dict] | None = None,
) -> str:
    """The run as a lab would read it: profile order, then an index in case order."""
    answers = answers or {}
    # A profile entry may carry its own applicability rule; the explicit argument wins.
    rules = dict(applicable or {})
    for entry in profile.entries:
        if not entry.applicability:
            continue
        rule = entry.applicability
        if "question" in rule:
            for case_id in entry.cases:
                rules.setdefault(case_id, rule)
        else:
            # Keyed by case id, so one entry can gate some of its cases and not others.
            for case_id, per_case in rule.items():
                if case_id in entry.cases:
                    rules.setdefault(case_id, per_case)
    applicable = rules
    na = _not_applicable(profile, answers, applicable)
    by_id = _verdicts(result)
    lines: list[str] = []
    lines.append(f"# {profile.name} - certification profile report")
    lines.append("")
    lines.append("| | |")
    lines.append("| --- | --- |")
    lines.append(f"| Profile | {profile.name} |")
    lines.append(f"| Station under test | {result.target} |")
    lines.append(f"| Mode | {result.mode} |")
    lines.append(f"| Run started | {result.started_at or 'not recorded'} |")
    lines.append(f"| Run finished | {result.finished_at or 'not recorded'} |")
    lines.append(f"| Duration | {result.duration_s:.1f}s |")
    document = (result.coverage or {}).get("document")
    # OCPP_VERSION is the package's default, not this run's protocol: a 2.1 run must not be
    # labelled 2.0.1 in a document someone files.
    lines.append(f"| Suite | ocppconform {__version__} |")
    lines.append(f"| Document | {document} |" if document else f"| OCPP version | {OCPP_VERSION} |")
    lines.append(f"| Cases in this profile | {len(set(profile.case_ids()))} |")
    if profile.source:
        lines.append(f"| Profile source | {profile.source} |")
    if result.faults:
        lines.append(f"| Faults injected | {', '.join(result.faults)} |")
    lines.append("")
    counts = {"PASS": 0, "FAIL": 0, "ERROR": 0, "SKIP": 0, "N/A": 0, "not run": 0}
    seen: set[str] = set()
    #: A case can test more than one feature, so it appears in more than one row. The totals
    #: count each case once, or a report of four cases reads as six passes.
    counted: set[str] = set()
    for entry in profile.entries:
        label = f"### {entry.name}"
        if entry.option_id:
            label += f" ({entry.option_id}"
            label += f", {entry.level})" if entry.level else ")"
        lines.append(label)
        lines.append("")
        if not entry.cases:
            lines.append("_No case in this suite covers this feature._")
            lines.append("")
            continue
        # A feature whose cases were all outside the run says so in one line: a table of rows
        # that all read "not run" buries the cases that did run.
        if all(case_id not in by_id and case_id not in na for case_id in entry.cases):
            lines.append(f"_{len(entry.cases)} case(s) in this profile, none of them part of this run._")
            lines.append("")
            for case_id in entry.cases:
                seen.add(case_id)
                if case_id not in counted:
                    counts["not run"] += 1
                    counted.add(case_id)
            continue
        lines.append("| Case | Verdict | Detail |")
        lines.append("| --- | --- | --- |")
        for case_id in entry.cases:
            seen.add(case_id)
            if case_id in na:
                question, answer = na[case_id]
                if case_id not in counted:
                    counts["N/A"] += 1
                    counted.add(case_id)
                lines.append(f"| {case_id} | N/A | not applicable: {question} answered {answer} |")
                continue
            case = by_id.get(case_id)
            if case is None:
                if case_id not in counted:
                    counts["not run"] += 1
                    counted.add(case_id)
                lines.append(f"| {case_id} | not run | the case was not part of this run |")
                continue
            verdict = VERDICT.get(case.status, case.status.upper())
            if case_id not in counted:
                counts[verdict if verdict in counts else "ERROR"] += 1
                counted.add(case_id)
            detail = case.error or ""
            if not detail and case.failed_checks:
                detail = case.failed_checks[0].name
            if not detail and verdict == "PASS":
                held = sum(1 for check in case.checks if check.ok)
                detail = f"{held} assertion{'s' if held != 1 else ''} held"
            if not detail:
                detail = "the case did not run" if verdict == "SKIP" else "-"
            lines.append(f"| {case_id} | {verdict} | {detail.replace('|', '/')} |")
        lines.append("")
    lines.append("## Totals")
    lines.append("")
    lines.append(" | ".join(f"{k}: {v}" for k, v in counts.items() if v))
    lines.append("")
    lines.append(f"Counted once per case: {len(counted)} cases, some of which test more than one "
                 f"feature and so appear in more than one row above.")
    lines.append("")
    lines.append("A case reported N/A is not a pass: the station was not required to pass it, and the "
                 "question and answer that made it so are in the row.")
    lines.append("")
    lines.append("## Case order index")
    lines.append("")
    lines.append("| Case | Verdict |")
    lines.append("| --- | --- |")
    for case_id in sorted(seen):
        if case_id in na:
            lines.append(f"| {case_id} | N/A ({na[case_id][0]}) |")
            continue
        case = by_id.get(case_id)
        lines.append(f"| {case_id} | {VERDICT.get(case.status, case.status) if case else 'not run'} |")
    lines.append("")
    return "\n".join(lines)


def write_profile_markdown(result: SuiteResult, profile: Profile, path: Path, **kwargs) -> Path:
    path.write_text(render_profile_markdown(result, profile, **kwargs), encoding="utf-8")
    return path
