"""Case packs load from outside the repository, and the suite is unchanged without them.

The point of a pack is that a case set which may not be published can still be run: the
public tree carries the loader and nothing else. These tests use a fixture pack whose one
case is invented - no standard text, no real id - so the loader is proven without putting
anything protected in the repository.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from ocppconform import packs
from ocppconform.case import CASES
from ocppconform.cases21 import CASES21
from ocppconform.cli import _cases_for

FIXTURE = Path(__file__).parent / "fixtures" / "demo_pack"
PACK_CASE = "TC_DEMO_01_CS"


def _drop_pack_cases() -> None:
    """Undo what loading the fixture registered, so the rest of the process sees 577."""
    for registry in (CASES21, CASES):
        for case in [case for case in registry if case.id == PACK_CASE]:
            registry.remove(case)
    packs.reset()


class CasePackTest(unittest.TestCase):
    def tearDown(self) -> None:
        _drop_pack_cases()
        os.environ.pop(packs.ENV, None)

    def test_no_pack_means_exactly_the_built_in_cases(self) -> None:
        packs.reset()
        ids = [case.id for case in _cases_for("2.1", None, 4)]
        self.assertEqual(len(ids), 577)
        self.assertNotIn(PACK_CASE, ids)

    def test_a_pack_adds_its_case_and_leaves_the_rest_alone(self) -> None:
        packs.reset()
        before = [case.id for case in _cases_for("2.1", None, 4)]
        packs.configure([str(FIXTURE)])
        after = [case.id for case in _cases_for("2.1", None, 4)]
        self.assertIn(PACK_CASE, after)
        self.assertEqual(len(after), len(before) + 1)
        self.assertEqual([cid for cid in after if cid != PACK_CASE], before)

    def test_the_report_records_what_was_loaded(self) -> None:
        packs.configure([str(FIXTURE)])
        loaded = packs.loaded()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["name"], "demo-pack")
        self.assertEqual(loaded[0]["path"], str(FIXTURE))
        self.assertEqual(loaded[0]["cases"], [PACK_CASE])

    def test_a_broken_pack_is_an_error_that_names_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pack.json").write_text(
                json.dumps({"name": "broken", "protocol": "2.1", "modules": ["missing.py"]}),
                encoding="utf-8",
            )
            packs.configure([tmp])
            with self.assertRaises(packs.PackError) as caught:
                packs.load()
        self.assertIn("missing.py", str(caught.exception))
        self.assertIn(tmp, str(caught.exception))

    def test_a_pack_that_registers_nothing_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pack.json").write_text(
                json.dumps({"name": "empty", "protocol": "2.1", "modules": ["nothing.py"]}),
                encoding="utf-8",
            )
            (Path(tmp) / "nothing.py").write_text("# registers no cases\n", encoding="utf-8")
            packs.configure([tmp])
            with self.assertRaises(packs.PackError) as caught:
                packs.load()
        self.assertIn("registered no cases", str(caught.exception))

    def test_the_environment_variable_adds_a_pack(self) -> None:
        packs.reset()
        os.environ[packs.ENV] = str(FIXTURE)
        packs.configure([])
        self.assertIn(PACK_CASE, [case.id for case in _cases_for("2.1", None, 4)])

    def test_the_cli_flag_runs_a_pack_case(self) -> None:
        from ocppconform import cli

        packs.reset()
        with tempfile.TemporaryDirectory() as tmp:
            code = cli.main(
                [
                    "run",
                    "--protocol", "2.1",
                    "--part6-edition", "4",
                    "--case", PACK_CASE,
                    "--case-pack", str(FIXTURE),
                    "--quiet",
                    "--out", tmp,
                ]
            )
            report = json.loads((Path(tmp) / "suite.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual([case["id"] for case in report["cases"]], [PACK_CASE])
        self.assertEqual(report["run"]["case_packs"][0]["name"], "demo-pack")


if __name__ == "__main__":
    unittest.main()
