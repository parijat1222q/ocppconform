"""What a check name may say, so a report reads the same way twice.

A check name is the only sentence a manufacturer reads when a case fails, and the suite has 2,266
of them written by hand plus 208 built at run time. The failure this guards against is not a wrong
verdict - the condition decides that - but a name that states nothing: "ok", "works", "as expected".
Those are the names a reader cannot act on, and a name like that in a paid report is worse than a
missing one because it looks like a judgement.

Measured when this was written: 0 of the 2,266 names carried one of those words, so this test has
nothing to fix today. It is here to keep it that way.
"""

from __future__ import annotations

import ast
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CASE_DIRS = ("cases", "cases16", "cases21")

#: Words that make a name a shrug rather than a statement. Kept short on purpose: a long list
#: starts flagging names that are fine ("the station correctly reports ..." is a claim with a
#: subject), and a gate that cries wolf gets switched off.
VAGUE = re.compile(r"\b(works?|ok|okay|fine|good|as expected|seems?|looks? (?:right|good))\b", re.I)


def check_names(verbs: tuple[str, ...] = ("check", "check_equal", "check_in", "check_schema")) -> list[tuple[str, int, str]]:
    """Every literal check name in the case modules, with the file and line it is written on."""
    found: list[tuple[str, int, str]] = []
    for directory in CASE_DIRS:
        for path in sorted((ROOT / "src" / "ocppconform" / directory).glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                    continue
                if node.func.attr not in verbs:
                    continue
                if not node.args:
                    continue
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    found.append((f"{directory}/{path.name}", node.lineno, first.value))
    return found


class CheckNameTest(unittest.TestCase):
    def test_a_check_name_says_something(self) -> None:
        names = check_names()
        self.assertGreater(len(names), 2000, "the scan found almost nothing, so it is not reading the cases")
        vague = [(where, line, name) for where, line, name in names if VAGUE.search(name)]
        self.assertEqual([], vague, f"check names that state nothing: {vague[:5]}")

    def test_a_check_name_is_a_sentence_and_not_a_label(self) -> None:
        # check_schema's first argument is a message name - "BootNotificationRequest" - and the
        # check builds its own sentence around it, so the sentence rule is for the others.
        short = [
            (where, line, name)
            for where, line, name in check_names(("check", "check_equal", "check_in"))
            if len(name.split()) < 3 or len(name.strip()) < 12
        ]
        self.assertEqual([], short, f"check names too short to state a fact: {short[:5]}")


if __name__ == "__main__":
    unittest.main()
