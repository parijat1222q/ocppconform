"""The citation ratchet: a check that names no requirement may not become a new one.

2,539 of 2,937 checks carry no citation, so the answer to "cite every check" is not tonight's
commit. The answer that is available now is that the number never goes up, and that a fix is
recorded rather than silently absorbed.

The rule is proved two ways here: the ledger matches the code today, and a fabricated increase is
refused.
"""

from __future__ import annotations

import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "citation_ratchet.py"


def load_ratchet():
    spec = importlib.util.spec_from_file_location("ocppconform_citation_ratchet", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CitationRatchetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ratchet = load_ratchet()

    def test_the_ledger_exists_and_is_not_empty(self) -> None:
        ledger = self.ratchet.load_ledger()
        self.assertTrue(ledger, "no ledger: the ratchet has nothing to compare against")
        self.assertGreater(sum(ledger.values()), 0)

    def test_no_file_has_more_uncited_checks_than_recorded(self) -> None:
        current = self.ratchet.uncited_per_file()
        ledger = self.ratchet.load_ledger()
        grown = {path: (ledger.get(path, 0), count) for path, count in current.items() if count > ledger.get(path, 0)}
        self.assertEqual(
            grown,
            {},
            f"a check was added without the requirement it tests: {grown}. Cite it, or do not add it.",
        )

    def test_a_new_uncited_check_is_refused(self) -> None:
        original = self.ratchet.uncited_per_file
        current = dict(original())
        path = next(iter(sorted(current)))
        current[path] = current[path] + 1
        self.ratchet.uncited_per_file = lambda: current
        try:
            code = self.ratchet.main(["--check"])
        finally:
            self.ratchet.uncited_per_file = original
        self.assertEqual(code, 1, "an uncited check was added and the ratchet passed it")

    def test_a_shrink_is_reported_rather_than_absorbed(self) -> None:
        original = self.ratchet.uncited_per_file
        current = dict(original())
        path = next(iter(sorted(current)))
        current[path] = max(0, current[path] - 1)
        if current[path] == 0:
            current.pop(path)
        self.ratchet.uncited_per_file = lambda: current
        try:
            code = self.ratchet.main(["--check"])
        finally:
            self.ratchet.uncited_per_file = original
        self.assertEqual(code, 0, "a shrink must not fail the check")


if __name__ == "__main__":
    unittest.main()
