"""Case packs load from outside the repository, and the suite is unchanged without them.

The point of a pack is that a case set which may not be published can still be run: the
public tree carries the loader and nothing else. These tests use a fixture pack whose one
case is invented - no standard text, no real id - so the loader is proven without putting
anything protected in the repository.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from ocppconform import packs
from ocppconform.case import CASES
from ocppconform.cases21 import CASES21
from ocppconform.cli import _cases_for

FIXTURE = Path(__file__).parent / "fixtures" / "demo_pack"
PACK_CASE = "TC_DEMO_01_CS"


def _drop_pack_cases() -> None:
    """Undo what loading the fixture registered, so the rest of the process sees the 579 registered 2.1 P6 lines again."""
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
        from ocppconform import coverage21

        # The document's charge-point cases plus the one extension case the suite wrote itself.
        documented = len(coverage21.inventory())
        self.assertEqual(len(ids), documented + 1)
        self.assertEqual(len([case_id for case_id in ids if not case_id.startswith("TC_A_FR25")]), documented)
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

    def test_a_pack_can_declare_a_fault(self) -> None:
        from ocppconform import cli

        packs.reset()
        with tempfile.TemporaryDirectory() as tmp:
            code = cli.main(
                [
                    "run", "--protocol", "2.1", "--part6-edition", "4",
                    "--case", PACK_CASE,
                    "--case-pack", str(FIXTURE),
                    "--fault", "pack_demo_fault",
                    "--quiet", "--out", tmp,
                ]
            )
        # The fault has to be known: a KeyError here would mean the run resolved fault names
        # before the pack that declares one was loaded.
        self.assertIn(code, (0, 1))

    def test_a_broken_pack_is_a_message_not_a_traceback(self) -> None:
        from ocppconform import cli

        packs.reset()
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            pack_dir.mkdir()
            (pack_dir / "pack.json").write_text(
                json.dumps({"name": "broken", "protocol": "2.1", "modules": ["missing.py"]}),
                encoding="utf-8",
            )
            noise = io.StringIO()
            with redirect_stderr(noise):
                code = cli.main(["run", "--protocol", "2.1", "--case-pack", str(pack_dir), "--quiet", "--out", tmp])
        self.assertEqual(code, 2)
        self.assertIn("missing.py", noise.getvalue())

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
