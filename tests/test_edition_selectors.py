"""No case branch on the Part 6 edition can be dead in the protocol that needs it.

A 2.1 run records no Part 6 edition number, so ``ctx.part6_edition >= 4`` is False there. The 2.1
cases are wrappers around the 2.0.1 bodies, which means every such branch inside a body a 2.1 case
calls was silently taking the older document's path - which is how the four retry cases came to run
the pre-errata scenario.

The rule now: a body reachable from a 2.1 case asks ``common.edition_at_least(ctx, n)``, which is
true for a 2.1 run because its document is later than Edition 4. This test holds that, by name, over
every function a 2.1 module calls.
"""

from __future__ import annotations

import pathlib
import re
import unittest
from types import SimpleNamespace

from ocppconform.cases._common import edition_at_least

CASES = pathlib.Path(__file__).resolve().parents[1] / "src" / "ocppconform" / "cases"
CASES21 = CASES.parent / "cases21"


def _called_from_21() -> set[str]:
    """Every 2.0.1 case body a 2.1 module calls."""
    names: set[str] = set()
    for path in CASES21.glob("*.py"):
        for match in re.finditer(r"\b(\w+)\.(\w+)\(ctx", path.read_text(encoding="utf-8")):
            names.add(match.group(2))
    return names


class TheEditionSelectorIsNotDeadFor21(unittest.TestCase):
    def test_no_body_a_21_case_calls_compares_the_edition_directly(self) -> None:
        called = _called_from_21()
        offenders: list[str] = []
        for path in CASES.glob("*.py"):
            current = ""
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                match = re.match(r"async def (\w+)\(", line)
                if match:
                    current = match.group(1)
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                if "part6_edition" in line and current in called:
                    offenders.append(f"{path.name}:{number} {current}: {line.strip()[:80]}")
        self.assertEqual([], offenders)

    def test_the_selector_is_true_for_a_21_run(self) -> None:
        run_21 = SimpleNamespace(part6_edition=None, case=SimpleNamespace(protocol="2.1"))
        edition_3 = SimpleNamespace(part6_edition=3, case=SimpleNamespace(protocol="2.0.1"))
        edition_4 = SimpleNamespace(part6_edition=4, case=SimpleNamespace(protocol="2.0.1"))
        self.assertTrue(edition_at_least(run_21, 4))
        self.assertFalse(edition_at_least(edition_3, 4))
        self.assertTrue(edition_at_least(edition_4, 4))
        self.assertFalse(edition_at_least(run_21, 5))
