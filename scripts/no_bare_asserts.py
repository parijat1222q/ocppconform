"""Refuse a bare assert in code a case reaches.

An assert is not a check. It never reaches the report, so a manufacturer reading a failure cannot
see it, and python -O removes it entirely. Three cases asserted the station's Accepted answer inside
one helper's assert, which meant the check they claimed did not exist and no fault could ever fail
it: a false pass with nothing to catch.

    python3 scripts/no_bare_asserts.py --check

A guard that is genuinely not a check - a fixture invariant, a precondition of a helper that raises
rather than reports - is declared in scripts/no_bare_asserts.exceptions.json with a reason, and the
file may only shrink.
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "ocppconform"
EXCEPTIONS = ROOT / "scripts" / "no_bare_asserts.exceptions.json"


def asserts() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        lines = source.split("\n")
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                text = lines[node.lineno - 1].strip()
                try:
                    name = str(path.relative_to(ROOT))
                except ValueError:  # a package outside the repo, as in the gate's own tests
                    name = str(path)
                found.append((name, node.lineno, text[:100]))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 on an undeclared bare assert")
    args = parser.parse_args(argv)

    declared = json.loads(EXCEPTIONS.read_text(encoding="utf-8")) if EXCEPTIONS.exists() else {}
    allowed = {key: value for key, value in declared.items() if not key.startswith("_")}

    findings, seen = [], set()
    for path, line, text in asserts():
        key = f"{path}:{line}"
        if key in allowed:
            seen.add(key)
            continue
        findings.append(f"{key}: {text}")
    stale = sorted(set(allowed) - seen)

    for key in stale:
        print(f"  STALE EXCEPTION {key}: no assert on that line any more, delete the line", file=sys.stderr)
    for message in findings:
        print(f"  BARE ASSERT {message}", file=sys.stderr)
    print(f"{len(seen) + len(findings)} asserts in the package, {len(seen)} declared, {len(findings)} findings, {len(stale)} stale")
    if args.check and (findings or stale):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
