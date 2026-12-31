#!/usr/bin/env python3
"""Import every module in the package, in seconds, before anything is pushed.

Twice in one day a helper was deleted by an edit that removed a block next to it:
``_closed_cleanly`` in csms.py and ``BOOT_ANSWER_BUDGET`` in cases/_common.py. Both
shipped, both were found by CI rather than locally, and both had the same shape: the
code that used the name imported fine because the use was inside a function, so only a
case that reached that line raised, and the cases that ran locally were the ones just
changed rather than the tree.

A module that cannot be imported at all is the same class of failure and is cheap to
catch: this walks every module under ``ocppconform``, imports each one, and reports the
ones that raise. It runs in seconds, it does not execute a case, and it does not depend
on which cases somebody happened to run.

``--undefined`` is the part that actually catches the two deletions: an import sweep
alone does not, because the use sits inside a function body and only raises when a case
reaches that line. This pass parses every module and reports a name that a function loads
and nothing ever binds - no import, no module-level assignment, no parameter, no local, no
builtin. It is a narrow check on purpose: a module with a star import is skipped, because
nothing here can say what that star brought in.

``--collect`` additionally asks both case registries for every case and its checks
without running them, which catches a body that fails while it is being built rather
than while it is being executed.
"""

from __future__ import annotations

import argparse
import ast
import builtins
import importlib
import pkgutil
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"


def modules() -> list[str]:
    package = SRC / "ocppconform"
    names = []
    for info in pkgutil.walk_packages([str(package)], prefix="ocppconform."):
        names.append(info.name)
    return sorted(names)


def _bindings(tree: ast.Module) -> set[str]:
    """Every name the module binds at top level, plus what it imports."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
    return names


def undefined_names(path: Path) -> list[tuple[int, str]]:
    """Names a function loads that nothing in the module or the builtins binds."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    if any(isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names) for node in ast.walk(tree)):
        return []
    module_dunders = {"__file__", "__name__", "__doc__", "__package__", "__spec__", "__loader__",
                      "__builtins__", "__debug__", "__path__", "__all__"}
    bound = _bindings(tree) | set(dir(builtins)) | module_dunders
    missing: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in bound:
            missing.append((node.lineno, node.id))
    return missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="also build every registered case")
    parser.add_argument("--undefined", action="store_true", help="also report names nothing binds")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(SRC))
    failures: list[tuple[str, str]] = []
    names = modules()
    for name in names:
        try:
            importlib.import_module(name)
        except Exception:  # noqa: BLE001 - the point is to report anything at all
            failures.append((name, traceback.format_exc(limit=3)))

    if args.collect:
        try:
            from ocppconform.cases import all_cases
            from ocppconform.runner21 import register_all

            for registry in (all_cases(), register_all()):
                for case in registry:
                    _ = (case.id, case.title, len(getattr(case, "assertions", ()) or ()))
        except Exception:  # noqa: BLE001
            failures.append(("case registries", traceback.format_exc(limit=3)))

    if args.undefined:
        for path in sorted((SRC / "ocppconform").rglob("*.py")):
            for lineno, name in undefined_names(path):
                failures.append((f"{path.relative_to(ROOT)}:{lineno}", f"undefined name: {name}"))

    if failures:
        for name, error in failures:
            print(f"IMPORT FAILED: {name}")
            print(error)
        print(f"{len(failures)} module(s) failed to import of {len(names)}")
        return 1

    print(f"{len(names)} modules imported; no import-time failure")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
