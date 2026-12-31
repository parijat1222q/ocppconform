"""List every check that names no requirement, with the case it belongs to and its anchor.

The ratchet (scripts/citation_ratchet.py) counts these per file and refuses to let the
count grow. This lists them one by one, with the Part 6 anchor of the case they serve, so a
citation can be written from the document rather than from memory.

The count it prints must equal the ratchet's: it uses the ratchet's own rule for which calls
count (a `check*` call outside an undecorated underscore-named helper, the payload validators
excepted), so the two cannot drift.

    python3 scripts/citation_targets.py                 # every uncited check
    python3 scripts/citation_targets.py --file k_edition4.py
    python3 scripts/citation_targets.py --json
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from ocppconform import anchors  # noqa: E402
from citation_ratchet import _is_helper_module  # noqa: E402

CASE_ROOTS = (
    ROOT / "src" / "ocppconform" / "cases",
    ROOT / "src" / "ocppconform" / "cases21",
    ROOT / "src" / "ocppconform" / "cases16",
)
EXEMPT = {"check_station_payloads", "check_schema"}


def protocol_of(path: pathlib.Path) -> str:
    if "cases21" in path.parts:
        return "2.1"
    if "cases16" in path.parts:
        return "1.6"
    return "2.0.1"


def _registered_case(tree: ast.Module) -> dict[str, str]:
    """function name -> the case id it registers, from a decorator or a factory call."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call):
                    continue
                for keyword in decorator.keywords:
                    if keyword.arg == "id" and isinstance(keyword.value, ast.Constant):
                        if isinstance(keyword.value.value, str):
                            found[node.name] = keyword.value.value
        # case(...)(func_name): the factory applied to an already defined function.
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Call) and node.args:
            target = node.args[0]
            if isinstance(target, ast.Name):
                for keyword in node.func.keywords:
                    if keyword.arg == "id" and isinstance(keyword.value, ast.Constant):
                        if isinstance(keyword.value.value, str):
                            found[target.id] = keyword.value.value
    return found


def _helper_nodes(tree: ast.Module) -> set[int]:
    """The ratchet's rule: an undecorated underscore-named function is a setup helper."""
    nodes: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("_") or any(isinstance(d, ast.Call) for d in node.decorator_list):
            continue
        nodes.update(id(inner) for inner in ast.walk(node))
    return nodes


def _owner_of_calls(tree: ast.Module) -> dict[int, str]:
    """call node id -> the function it sits in."""
    owner: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for inner in ast.walk(node):
                owner[id(inner)] = node.name
    return owner


def _body_case(tree: ast.Module, case_of: dict[str, str]) -> dict[str, str]:
    """body name -> the case that calls it, when exactly one case does.

    A registered case is often a thin function that calls a named body where the checks
    live (``tc_a_12_cs`` calls ``run_a_12_cs``). Citing a body's check to one of two cases
    that share it would be a false attribution, so a shared body is left unowned here.
    """
    callers: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name):
                callers.setdefault(inner.func.id, set()).add(node.name)
    out: dict[str, str] = {}
    for body, names in callers.items():
        ids = {case_of[name] for name in names if name in case_of}
        if len(ids) == 1:
            out[body] = ids.pop()
    return out


def uncited_in(path: pathlib.Path) -> list[dict]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    case_of = _registered_case(tree)
    helper_nodes = _helper_nodes(tree)
    owner = _owner_of_calls(tree)
    body_case = _body_case(tree, case_of)
    rows: list[dict] = []
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or id(call) in helper_nodes:
            continue
        name = getattr(call.func, "attr", getattr(call.func, "id", ""))
        if not name.startswith("check") or name in EXEMPT:
            continue
        # Only the case's own assertions: the reference station has methods that begin with
        # "check" too, and the ratchet's count is the one this tool must equal.
        if not (
            isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "ctx"
        ):
            continue
        if any(keyword.arg == "fr" for keyword in call.keywords):
            continue
        function = owner.get(id(call), "")
        case_id = case_of.get(function, "") or body_case.get(function, "")
        label = ""
        if call.args and isinstance(call.args[0], ast.Constant):
            label = str(call.args[0].value)
        rows.append(
            {
                "file": path.name,
                "line": call.lineno,
                "function": function,
                "case": case_id,
                "check": label,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", help="only this module name, e.g. k_edition4.py")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    rows: list[dict] = []
    for root in CASE_ROOTS:
        for path in sorted(root.rglob("*.py")):
            if _is_helper_module(path):
                continue
            if args.file and path.name != args.file:
                continue
            protocol = protocol_of(path)
            edition = anchors.DEFAULT_EDITION.get(protocol)
            for row in uncited_in(path):
                row["protocol"] = protocol
                row["anchor"] = anchors.describe(protocol, edition, row["case"]) if row["case"] else None
                rows.append(row)

    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    print(f"{len(rows)} uncited checks")
    for row in rows:
        owner = row["case"] or f"{row['function']} (no case)"
        print(f"{row['file']}:{row['line']:<5} {owner:<16} {row['check'][:60]}")
        if row["anchor"]:
            print(f"    anchor: {row['anchor']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
