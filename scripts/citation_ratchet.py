"""Count the checks that name no requirement, and refuse to let the count grow.

A check without a citation is a check a manufacturer cannot act on: the report says a behaviour is
wrong but not which line of which document says so. There are a lot of them - 2,539 of 2,937 when
this was written - so the answer cannot be "add them all now". It can be "never add another one",
which is what this does: a per-file ledger records today's count, and a file that goes up fails.

    python3 scripts/citation_ratchet.py            # print the table
    python3 scripts/citation_ratchet.py --check    # exit 1 when a file got worse
    python3 scripts/citation_ratchet.py --write    # record today's counts (only ever lower)

The ledger may only shrink. A file that drops off it entirely is a file with no uncited check left,
and it stays gone: an entry that comes back is an increase, and the check refuses it.

Why this and not the private citation audit: this one needs nothing but the code, so it runs in
CI. Whether a citation is *true* needs the document, which cannot be in this repo; that audit lives
in the private pack.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LEDGER = ROOT / "scripts" / "citation_ledger.json"
CASE_ROOTS = (
    ROOT / "src" / "ocppconform" / "cases",
    ROOT / "src" / "ocppconform" / "cases21",
    ROOT / "src" / "ocppconform" / "cases16",
)


PARSE_ERRORS: set[str] = set()


def uncited_per_file() -> dict[str, int]:
    """file -> checks in it that carry no fr= citation."""
    counts: dict[str, int] = {}
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            if _is_helper_module(path):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                # A file that will not parse has no countable checks. Skipping it
                # silently made a broken file look like a fully cited one, so a
                # parse failure is now a hard error instead of a zero.
                PARSE_ERRORS.add(f"{path}: {exc}")
                continue
            # Checks inside a helper (a leading underscore, never a registered case)
            # are setup preconditions asserted on behalf of every case that calls it.
            # Citing one to a single case would be a false attribution, so they are
            # not counted as uncited. A real case function is never underscore-named.
            helper_nodes: set[int] = set()
            for helper in ast.walk(tree):
                if not isinstance(helper, (ast.FunctionDef, ast.AsyncFunctionDef)) or not helper.name.startswith("_"):
                    continue
                if any(isinstance(d, ast.Call) for d in helper.decorator_list):
                    # A decorated function that is not a plain case is still not a helper.
                    # The only names skipped here are undecorated setup functions; a
                    # registered case is never underscore-named, and this refuses it if
                    # one ever is, so the skip can never hide a case's own checks.
                    for d in helper.decorator_list:
                        if isinstance(d, ast.Call) and getattr(d.func, "id", getattr(d.func, "attr", "")) == "case":
                            PARSE_ERRORS.add(f"{path}: {helper.name} is a registered case with a helper name")
                            break
                    continue
                helper_nodes.update(id(inner) for inner in ast.walk(helper))
            count = 0
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or id(node) in helper_nodes:
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if not name.startswith("check"):
                    continue
                # Only the case's own assertions count. The reference station has methods that
                # begin with "check" too (check_certificate_status asks the CSMS about OCSP),
                # and counting those as uncited checks put an action in a citation ledger.
                target = node.func
                if not (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "ctx"
                ):
                    continue
                # check_station_payloads and check_schema validate payloads against the
                # message definitions; they assert nothing about a requirement, so they
                # carry no citation by design. Counting them as uncited would inflate the
                # backlog with one entry per case and hide the checks that do assert.
                if name in ("check_station_payloads", "check_schema"):
                    continue
                if not any(keyword.arg == "fr" for keyword in node.keywords):
                    count += 1
            if count:
                counts[str(path.relative_to(ROOT))] = count
    return counts


CROSSREF_PATH = ROOT / "scripts" / "citation_crossrefs.json"


def _case_of_function(name: str) -> str | None:
    """tc_b_41_cs -> TC_B_41_CS; tc_008_2_cs -> TC_008_2_CS; tc_k_119_cs_21 -> TC_K_119_CS."""
    if not name.startswith("tc_"):
        return None
    stem = name[3:]
    for suffix in ("_cs_21", "_cs"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    else:
        return None
    if not stem or not any(char.isdigit() for char in stem):
        return None
    return f"TC_{stem.upper()}_CS"


def _decorated_case_id(func: ast.AST) -> str | None:
    """The id= the case decorator gives this function, when it gives one.

    The function name is only a hint: tc_023_cs registers itself as TC_023_4_CS, so
    taking the owner from the decorator is what makes the check name the right case.
    """
    for decorator in getattr(func, "decorator_list", []):
        if not isinstance(decorator, ast.Call):
            continue
        for keyword in decorator.keywords:
            if keyword.arg != "id":
                continue
            if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                return keyword.value.value.upper()
    return None


def citation_mismatches() -> list[tuple[str, int, str, str]]:
    """Checks whose citation names a case other than the one they sit in.

    A check inside tc_b_41_cs that cites TC_B_26_CS is either a deliberate
    cross-reference or a citation pasted into the wrong case. The first kind is
    rare and has a reason; the second kind is what this catches. Deliberate ones
    are recorded in scripts/citation_crossrefs.json, so a new one has to be
    written down before it passes.
    """
    found: list[tuple[str, int, str, str]] = []
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                # A file that will not parse has no countable checks. Skipping it
                # silently made a broken file look like a fully cited one, so a
                # parse failure is now a hard error instead of a zero.
                PARSE_ERRORS.add(f"{path}: {exc}")
                continue
            rel = str(path.relative_to(ROOT))
            for func in ast.walk(tree):
                if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                owner = _decorated_case_id(func) or _case_of_function(func.name)
                if owner is None:
                    continue
                for node in ast.walk(func):
                    if not isinstance(node, ast.Call):
                        continue
                    name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                    if not name.startswith("check"):
                        continue
                    for keyword in node.keywords:
                        if keyword.arg != "fr":
                            continue
                        text = _literal(keyword.value)
                        for cited in set(re.findall(r"TC_[A-Za-z0-9]+(?:_[0-9]+)?_CS", text)):
                            if cited.upper() != owner:
                                found.append((rel, node.lineno, owner, cited.upper()))
    return found


def _literal(node: ast.AST) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value for part in node.values if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
    return ""


def load_crossrefs() -> dict[str, str]:
    if not CROSSREF_PATH.exists():
        return {}
    return json.loads(CROSSREF_PATH.read_text(encoding="utf-8"))


def load_ledger() -> dict[str, int]:
    if not LEDGER.exists():
        return {}
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def _is_helper_module(path: Path) -> bool:
    """A shared helper module, not a case module: _common.py, _schema_checks.py.

    Its checks are preconditions every calling case inherits, so citing one to a
    single case is the same false attribution as an underscore-named helper
    function. Two guards keep the skip from hiding a case: no registered case may
    live in such a module, and an fr= written inside one is refused outright.
    """
    return path.stem.startswith("_") and not path.stem.startswith("__")


def helper_module_violations() -> list[str]:
    found: list[str] = []
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            if not _is_helper_module(path):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                PARSE_ERRORS.add(f"{path}: {exc}")
                continue
            rel = path.relative_to(ROOT)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for decorator in node.decorator_list:
                        if isinstance(decorator, ast.Call) and getattr(
                            decorator.func, "id", getattr(decorator.func, "attr", "")
                        ) == "case":
                            found.append(f"{rel}:{node.lineno}: registered case {node.name} in a helper module")
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg != "fr":
                        continue
                    # Forwarding a helper's own fr parameter is the one allowed form:
                    # the citation is written at the call site, where the case is
                    # known, and the helper only passes it through. A literal here
                    # would attribute a shared assertion to a case it may not serve.
                    if isinstance(keyword.value, ast.Name) and keyword.value.id == "fr":
                        continue
                    found.append(f"{rel}:{node.lineno}: fr= written inside a helper module")
    return found


def _decorated_case_id(fn: ast.AST) -> str | None:
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    for decorator in fn.decorator_list:
        if not isinstance(decorator, ast.Call):
            continue
        for keyword in decorator.keywords:
            if keyword.arg in ("id", "case_id") and isinstance(keyword.value, ast.Constant):
                return str(keyword.value.value).upper()
        if decorator.args and isinstance(decorator.args[0], ast.Constant):
            value = str(decorator.args[0].value)
            if value.upper().startswith("TC_"):
                return value.upper()
    return None


def _called_names(fn: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                names.add(func.id)
            elif isinstance(func, ast.Attribute):
                names.add(func.attr)
    return names


CASE_ID_IN_CITATION = re.compile(r"TC_[A-Z]+_\d+_[A-Z]+")


def shared_body_findings() -> list[str]:
    """A shared case body may cite only the single registered case that calls it.

    Some modules hold a case body with no decorator of its own: the registered
    case lives in another module and calls it (run_n_63_cs is called by
    TC_N_63_CS in shared_core_conditional.py). The call edge is the only honest
    evidence for the citation, so it is read from the AST:

    - a citation in the body must name every registered case that calls it, and nothing
      else: the set is derived from the registry at check time, so a body with one name
      and two callers fails, and a body whose caller set grows fails until its citation
      grows with it. Refusing the citation instead let a shared body sit uncited forever,
      which is the same defect as a false PASS wearing different clothes;
    Where the body lives does not matter: a module that also registers a case of
    its own does not change whether one registered case calls this body.
    """
    findings: list[str] = []
    callers: dict[str, set[str]] = {}
    modules: dict[Path, ast.Module] = {}
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                PARSE_ERRORS.add(f"{path}: {exc}")
                continue
            modules[path] = tree
            for node in ast.walk(tree):
                case_id = _decorated_case_id(node)
                if case_id is None:
                    continue
                for name in _called_names(node):
                    callers.setdefault(name, set()).add(case_id)
    for path, tree in modules.items():
        if _is_helper_module(path):
            continue
        module_registers_case = any(_decorated_case_id(node) for node in ast.walk(tree))
        # Only module-level functions: a closure inside a case (body, assignment,
        # set_profile) is part of that case and its citation belongs to the case.
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name.startswith("_") or _decorated_case_id(node):
                continue
            cited = [
                keyword.value
                for inner in ast.walk(node)
                if isinstance(inner, ast.Call)
                for keyword in inner.keywords
                if keyword.arg == "fr"
            ]
            if not cited:
                continue
            rel = path.relative_to(ROOT)
            names = callers.get(node.name, set())
            if not names:
                findings.append(
                    f"{rel}:{node.lineno}: {node.name} carries a citation but no registered case calls it"
                )
                continue
            for value in cited:
                text = str(getattr(value, "value", ""))
                named = set(CASE_ID_IN_CITATION.findall(text))
                if named != names:
                    findings.append(
                        f"{rel}:{node.lineno}: {node.name} cites {sorted(named) or 'no case'}, but the "
                        f"registered cases that call it are {sorted(names)}; a citation in a shared body "
                        f"must name every caller exactly"
                    )
    return findings


def malformed_citations() -> list[str]:
    """An fr= whose text has a gap where the check's own words had a value.

    A check title assembled at run time (f"the {kind} is refused") loses its
    interpolated part when a citation is derived from it, leaving a double space:
    "the  is refused". The citation then says something the check does not, and
    nothing else notices, because a citation is never read by an assertion.
    """
    found: list[str] = []
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                PARSE_ERRORS.add(f"{path}: {exc}")
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg != "fr" or not isinstance(keyword.value, ast.Constant):
                        continue
                    text = str(keyword.value.value)
                    if "  " in text:
                        found.append(f"{path.relative_to(ROOT)}:{node.lineno}: fr= has a gap: {text[:90]!r}")
    return found


def misplaced_citations() -> list[str]:
    """fr= on a call to a bare local function.

    The context's check methods are attributes (ctx.check, ctx.check_equal). A
    bare name is a local helper, and a helper named check_something takes its own
    arguments: a citation inserted there raises a TypeError at run time while
    every static count still looks right.
    """
    found: list[str] = []
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                PARSE_ERRORS.add(f"{path}: {exc}")
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                    continue
                if any(keyword.arg == "fr" for keyword in node.keywords):
                    found.append(f"{path.relative_to(ROOT)}:{node.lineno}: fr= on the local function {node.func.id}()")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 when a file has more uncited checks than recorded")
    parser.add_argument("--write", action="store_true", help="record today's counts, which may only be lower")
    args = parser.parse_args(argv)

    current = uncited_per_file()
    if PARSE_ERRORS:
        for message in sorted(PARSE_ERRORS):
            print(f"  WILL NOT PARSE {message}", file=sys.stderr)
        print("refusing to count: a file that will not parse has no countable checks", file=sys.stderr)
        return 3
    helper_problems = helper_module_violations()
    if helper_problems:
        for message in helper_problems:
            print(f"  HELPER MODULE {message}", file=sys.stderr)
        print("refusing to count: a shared helper module carries no case and no citation", file=sys.stderr)
        return 5
    body_problems = shared_body_findings()
    if body_problems:
        for message in body_problems:
            print(f"  SHARED BODY {message}", file=sys.stderr)
        print("refusing to count: a shared body cites only the one case that calls it", file=sys.stderr)
        return 6
    malformed = malformed_citations()
    if malformed:
        for message in malformed:
            print(f"  MALFORMED CITATION {message}", file=sys.stderr)
        print("refusing to count: a citation with a gap names nothing the check says", file=sys.stderr)
        return 7
    misplaced = misplaced_citations()
    if misplaced:
        for message in misplaced:
            print(f"  MISPLACED CITATION {message}", file=sys.stderr)
        print("refusing to count: a citation belongs on a ctx.check call, not on a local helper", file=sys.stderr)
        return 4
    ledger = load_ledger()
    total = sum(current.values())

    crossrefs = load_crossrefs()
    unrecorded = [
        (path, line, owner, cited)
        for path, line, owner, cited in citation_mismatches()
        if f"{owner}->{cited}" not in crossrefs
    ]
    for path, line, owner, cited in unrecorded:
        print(
            f"  CITES ANOTHER CASE {path}:{line}: {owner} cites {cited}. If that is deliberate, record "
            f"{owner}->{cited} in scripts/citation_crossrefs.json with the reason.",
            file=sys.stderr,
        )

    if args.write:
        if args.check:
            parser.error("--write and --check are different jobs; run one")
        if not LEDGER.exists():
            # The first run records the backlog as it stands; from then on it may only shrink.
            LEDGER.write_text(json.dumps(dict(sorted(current.items())), indent=1) + "\n", encoding="utf-8")
            print(f"recorded the backlog: {total} uncited checks in {len(current)} files")
            return 0
        for path, count in current.items():
            if count > ledger.get(path, 0):
                print(
                    f"refusing to record {path}: {count} uncited checks, up from {ledger.get(path, 0)}. "
                    "The ledger may only shrink - cite the check instead.",
                    file=sys.stderr,
                )
                return 2
        LEDGER.write_text(json.dumps(dict(sorted(current.items())), indent=1) + "\n", encoding="utf-8")
        print(f"recorded {total} uncited checks in {len(current)} files")
        return 0

    grown = {path: (ledger.get(path, 0), count) for path, count in current.items() if count > ledger.get(path, 0)}
    fixed = {path: (ledger[path], current.get(path, 0)) for path in ledger if current.get(path, 0) < ledger[path]}

    print(f"uncited checks: {total} in {len(current)} files (ledger: {sum(ledger.values())})")
    for path, (was, now) in sorted(grown.items()):
        print(f"  GREW  {path}: {was} -> {now}")
    for path, (was, now) in sorted(fixed.items()):
        print(f"  shrank {path}: {was} -> {now} (run --write to record it)")
    if args.check and (grown or unrecorded):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
