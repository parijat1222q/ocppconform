"""The fault-declaration gate must check the cases a diff touches, not a whole module.

Run 572's push had its preflight killed by the command window three times: the gate read every
case id in a changed file, and b_provisioning.py holds sixty-one of them, so a one-case change
ran sixty-one cases with their faults. Scoping it to the touched blocks brought the whole fast
preflight from over two minutes to sixty seconds.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fault_declarations import _case_blocks, _module_functions  # noqa: E402


MODULE = '''"""A module."""


def helper() -> None:
    return None


@case21(
    id="TC_X_01_CS",
)
async def one(ctx):
    await ctx.send("BootNotification", {})


@case21(
    id="TC_X_02_CS",
)
async def two(ctx):
    await ctx.send("BootNotification", {})
'''


class ModuleFunctions(unittest.TestCase):
    def test_a_line_inside_a_helper_names_that_helper(self) -> None:
        helper_line = MODULE.splitlines().index("    return None") + 1
        self.assertEqual(_module_functions(MODULE, [helper_line]), {"helper"})

    def test_a_line_inside_a_case_is_not_credited_to_the_helper_above_it(self) -> None:
        lines = MODULE.splitlines()
        case_line = lines.index('    id="TC_X_01_CS",') + 1
        self.assertNotIn("helper", _module_functions(MODULE, [case_line]))


class CaseBlocks(unittest.TestCase):
    def test_each_case_is_one_block(self) -> None:
        blocks = _case_blocks(MODULE)
        self.assertEqual([case for case, _, _ in blocks], ["TC_X_01_CS", "TC_X_02_CS"])

    def test_a_helper_line_is_outside_every_block(self) -> None:
        blocks = _case_blocks(MODULE)
        helper_line = MODULE.splitlines().index("def helper() -> None:") + 1
        self.assertFalse(
            any(first <= helper_line <= last for _, first, last in blocks),
            f"line {helper_line} was counted as inside a case",
        )

    def test_a_line_inside_one_case_is_not_inside_the_other(self) -> None:
        blocks = _case_blocks(MODULE)
        lines = MODULE.splitlines()
        second_case_line = lines.index('    id="TC_X_02_CS",') + 1
        inside = [case for case, first, last in blocks if first <= second_case_line <= last]
        self.assertEqual(inside, ["TC_X_02_CS"])


if __name__ == "__main__":
    unittest.main()
