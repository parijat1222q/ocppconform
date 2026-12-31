"""No module may define the same name twice.

A second definition of a method does not fail, it wins: Python keeps the last one and the first
is gone with no warning. That is how a duplicate _on_change_transaction_tariff silently replaced
a working handler and took the NoCurrencyChange refusal, the TariffChanged report and the
driver-tariff store with it. An AST walk sees the shape everywhere in the tree, in a second, and
it cannot be fooled by the two definitions being far apart.
"""

import ast
import pathlib
import unittest

SRC = pathlib.Path(__file__).resolve().parent.parent / "src"

#: A name defined twice on purpose, and the decorator that makes it deliberate.
ALLOWED_DECORATORS = ("overload", "setter", "deleter", "getter", "register")


def _decorator_names(node: ast.AST) -> set[str]:
    names = set()
    for decorator in getattr(node, "decorator_list", []) or []:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute):
            names.add(target.attr)
        elif isinstance(target, ast.Name):
            names.add(target.id)
    return names


def _duplicates(nodes, where: str) -> list[str]:
    seen: dict[str, int] = {}
    allowed: set[str] = set()
    for node in nodes:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        seen[node.name] = seen.get(node.name, 0) + 1
        if _decorator_names(node) & set(ALLOWED_DECORATORS):
            allowed.add(node.name)
    return [
        f"{where}.{name} is defined {count} times"
        for name, count in sorted(seen.items())
        if count > 1 and name not in allowed
    ]


class NoShadowedNamesTest(unittest.TestCase):
    def test_no_module_defines_a_name_twice(self) -> None:
        problems: list[str] = []
        files = sorted(SRC.rglob("*.py"))
        self.assertTrue(files)
        for path in files:
            tree = ast.parse(path.read_text(), filename=str(path))
            rel = path.relative_to(SRC)
            problems.extend(_duplicates(tree.body, str(rel)))
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    problems.extend(_duplicates(node.body, f"{rel}::{node.name}"))
        self.assertEqual([], problems, "\n".join(problems))
