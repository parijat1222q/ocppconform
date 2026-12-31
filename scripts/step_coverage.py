"""Refuse a case body that runs fewer of its table's station steps than its table has.

A body that stops before its table does is a false pass: the station is never asked to do the
thing the table asks for, so a station that cannot do it reads green. K_04 was one - six steps
in the table, two in the body, and the four that never ran were the report the case is about.

The rule counts only the steps where the Charging Station is the actor. A station cannot fail
"the Test System sends a request", so demanding a citation for those steps would force an
exception entry for every case that is not wrong, and an exception list covering most of a
block stops being a count of what is broken.

The station steps are not typed in by hand. They are derived from the held Part 6 text by this
same script (--derive), which reads each numbered step's own words, and the derived set is
written to scripts/step_coverage.json with the sha256 of the text it came from. CI does not have
the document, so CI checks the code side (every derived station step is cited by the body, or
declared in the exception file with a reason); a run that has the text passes --part6-text and
the gate re-derives and refuses if the committed set disagrees with the fresh reading. A gate
that cannot see the document must not pretend it verified against it, and this one says which
of the two checks it ran.

    python3 scripts/step_coverage.py --derive --part6-text /path/to/part6-edition4.txt --write
    python3 scripts/step_coverage.py --check
    python3 scripts/step_coverage.py --check --part6-text /path/to/part6-edition4.txt

The exception file may only shrink: an entry whose steps are all cited now is refused, because a
list that keeps fixed cases on it stops being a count of what is wrong. Cases the rule cannot see
at all are declared as blind spots and printed, so their absence from the exception list cannot
read as clean.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DECLARED = ROOT / "scripts" / "step_coverage.json"
EXCEPTIONS = ROOT / "scripts" / "step_coverage.exceptions.json"
CASE_ROOTS = (
    ROOT / "src" / "ocppconform" / "cases",
    ROOT / "src" / "ocppconform" / "cases21",
    ROOT / "src" / "ocppconform" / "cases16",
)

STEP = re.compile(r"\bsteps? (\d+)(?: and (\d+))?")


def derive_station_steps(text: str) -> dict[str, list[int]]:
    """The steps of each table where the Charging Station is the actor, read from the step's words."""
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.split("\n"):
        match = re.match(r"^(TC_\w+?_CS): ", line)
        if match:
            current = match.group(1)
            blocks[current] = []
            continue
        if current:
            if line.startswith("Post scenario validations"):
                current = None
                continue
            blocks[current].append(line)

    derived: dict[str, list[int]] = {}
    for case_id, lines in blocks.items():
        joined = "\n".join(lines)
        parts = joined.split("Main (Test scenario)", 1)
        scenario = (parts[1] if len(parts) > 1 else joined).split("Tool validations")[0]
        steps: list[int] = []
        for line in scenario.split("\n"):
            match = re.match(r"^\s*(\d{1,2})\.\s+(\S.*)$", line)
            if not match:
                continue
            head = match.group(2).strip()[:40]
            if re.match(r"^(The )?Charging ?Station\b", head):
                steps.append(int(match.group(1)))
        derived[case_id] = sorted(set(steps))
    return derived


def registered_cases():
    """Every registered case, keyed by id, as a list of (file, node, functions).

    A case id is registered once per protocol, so the 2.1 twin of a 2.0.1 case shares its id. Keeping
    only the last one seen silently substituted the twin's body for the one the table describes.
    """
    found: dict[str, list] = {}
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                print(f"  WILL NOT PARSE {path}: {exc}", file=sys.stderr)
                continue
            functions = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            for node in functions.values():
                case_id = None
                for decorator in node.decorator_list:
                    if isinstance(decorator, ast.Call):
                        name = getattr(decorator.func, "id", getattr(decorator.func, "attr", ""))
                        if name in ("case", "case21"):
                            for keyword in decorator.keywords:
                                if keyword.arg == "id" and isinstance(keyword.value, ast.Constant):
                                    case_id = str(keyword.value.value)
                if case_id:
                    found.setdefault(case_id, []).append((str(path), node, functions))
    return found


def cited_steps(entry) -> set[int]:
    _path, node, functions = entry
    nodes = [node]
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id in functions:
            nodes.append(functions[sub.func.id])
    steps: set[int] = set()
    for item in nodes:
        for sub in ast.walk(item):
            if not isinstance(sub, ast.Call):
                continue
            for keyword in sub.keywords:
                if keyword.arg != "fr":
                    continue
                if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                    for match in STEP.finditer(keyword.value.value):
                        for group in match.groups():
                            if group:
                                steps.add(int(group))
    return steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 on an undeclared short body or a stale exception")
    parser.add_argument("--derive", action="store_true", help="read the held Part 6 text and write the station steps")
    parser.add_argument("--write", action="store_true", help="write the derived set to scripts/step_coverage.json")
    parser.add_argument("--part6-text", help="path to the held Part 6 text, for --derive or to verify the committed set")
    args = parser.parse_args(argv)

    if args.derive:
        if not args.part6_text:
            print("--derive needs --part6-text", file=sys.stderr)
            return 2
        text = pathlib.Path(args.part6_text).read_text(encoding="utf-8", errors="replace")
        derived = derive_station_steps(text)
        payload = {"source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                   "source_name": pathlib.Path(args.part6_text).name,
                   "cases": {case: steps for case, steps in sorted(derived.items())}}
        if args.write:
            DECLARED.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(f"wrote {len(derived)} derived cases")
            return 0
        print(json.dumps(payload["cases"], sort_keys=True))
        return 0

    declared_payload = json.loads(DECLARED.read_text(encoding="utf-8"))
    declared = declared_payload.get("cases") or {}
    exceptions_payload = json.loads(EXCEPTIONS.read_text(encoding="utf-8"))
    exceptions = {k: v for k, v in exceptions_payload.items() if not k.startswith("_")}
    blind_spots = exceptions_payload.get("_blind_spots") or {}

    findings: list[str] = []
    stale: list[str] = []

    if args.part6_text:
        text = pathlib.Path(args.part6_text).read_text(encoding="utf-8", errors="replace")
        fresh = derive_station_steps(text)
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != declared_payload.get("source_sha256"):
            findings.append("the committed set was derived from a different text than the one given to --part6-text")
        missing = object()
        for case_id in sorted(set(fresh) | set(declared)):
            if fresh.get(case_id, missing) != declared.get(case_id, missing):
                findings.append(f"{case_id}: the committed station steps {declared.get(case_id)} disagree with the text's {fresh.get(case_id)}")
        checked_against = "the held text"
    else:
        checked_against = "the committed derivation (no text in this environment)"

    scope = (exceptions_payload.get("_scope") or {}).get("files") or []
    cases = registered_cases()

    def in_scope_entries(case_id):
        entries = cases.get(case_id) or []
        if not scope:
            return entries
        return [entry for entry in entries if any(entry[0].endswith(name) for name in scope)]

    in_scope = {cid for cid in cases if in_scope_entries(cid)}
    out_of_scope = sorted(set(cases) - in_scope)
    for case_id in sorted(declared):
        station = set(declared[case_id])
        entry = exceptions.get(case_id) or {}
        skipped = set(entry.get("missing") or [])
        if skipped - station:
            findings.append(f"{case_id}: the exception names steps {sorted(skipped - station)} the table does not give the station")
        if case_id not in cases:
            findings.append(f"{case_id}: declared but no registered case carries that id")
            continue
        if case_id not in in_scope:
            continue
        covered = set()
        for body_entry in in_scope_entries(case_id):
            covered |= cited_steps(body_entry)
        short = sorted((station - skipped) - covered)
        if short:
            findings.append(f"{case_id}: no check cites the station step(s) {short}; the table gives the station {sorted(station)}")
        if entry:
            if not skipped:
                stale.append(f"{case_id}: names no step it is still missing, delete the line")
            elif skipped <= covered:
                stale.append(f"{case_id}: every step it names is cited now, delete the line")

    for case_id in sorted(set(exceptions) - set(declared)):
        stale.append(f"{case_id}: names a case with no derived table, delete the line")

    unread = sorted(set(cases) - set(declared))
    print(f"checked against {checked_against}")
    print(f"scope: {', '.join(scope) if scope else 'every registered case'}")
    print(f"{len(declared)} cases derived, {len(cases)} distinct case ids in the trees, "
          f"{len(unread)} of them with no derived table, {len(out_of_scope)} outside the gate's scope, "
          f"{len(in_scope)} in scope")
    print(f"{len(exceptions)} exceptions, {len(blind_spots)} blind spots, {len(findings)} findings, {len(stale)} stale")
    for case_id, reason in sorted(blind_spots.items()):
        print(f"  blind spot {case_id}: {reason}")
    for message in stale:
        print(f"  STALE EXCEPTION {message}", file=sys.stderr)
    for message in findings:
        print(f"  SHORT BODY {message}", file=sys.stderr)
    if args.check and (findings or stale):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
