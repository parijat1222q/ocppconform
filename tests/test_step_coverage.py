"""The step-coverage gate refuses a short body, and refuses a stale exception.

Planted failures rather than assertions about the gate's own output: a table whose station acts at
steps 2 and 4, a body that cites only step 2, and an exception that names step 4. The gate must go
red without the exception, green with it, and red again once the body cites step 4 as well.
"""

from __future__ import annotations

import importlib.util
import io
import json
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

TABLE = """TC_X_01_CS: a case
Main (Test scenario)
Charging Station                                 Test System
                                                 1. The Test System sends a GetRequest
2. The Charging Station responds with a
                                                 3. The Test System sends a second GetRequest
4. The Charging Station responds with a
Tool validations
* Step 2:
Message GetResponse
- status Accepted
"""

BODY_CITES_STEP_2 = '''
from ..case import case
@case(id="TC_X_01_CS")
async def tc_x_01_cs(ctx):
    ctx.check("a", True, "", fr="Part 6, TC_X_01_CS, step 2: the response")
'''

BODY_CITES_BOTH = '''
from ..case import case
@case(id="TC_X_01_CS")
async def tc_x_01_cs(ctx):
    ctx.check("a", True, "", fr="Part 6, TC_X_01_CS, step 2: the response")
    ctx.check("b", True, "", fr="Part 6, TC_X_01_CS, step 4: the second response")
'''


def load_gate():
    spec = importlib.util.spec_from_file_location("step_coverage_under_test", ROOT / "scripts" / "step_coverage.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StepCoverageTest(unittest.TestCase):
    def setUp(self):
        self.gate = load_gate()
        self.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.tmp.name)
        self.cases = base / "cases"
        self.cases.mkdir()
        self.declared = base / "step_coverage.json"
        self.exceptions = base / "step_coverage.exceptions.json"
        self.gate.DECLARED = self.declared
        self.gate.EXCEPTIONS = self.exceptions
        self.gate.CASE_ROOTS = (self.cases,)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, body: str, exceptions: dict, text: str = TABLE):
        (self.cases / "x.py").write_text(body, encoding="utf-8")
        self.declared.write_text(json.dumps({
            "source_sha256": __import__("hashlib").sha256(text.encode()).hexdigest(),
            "source_name": "table.txt",
            "cases": {"TC_X_01_CS": [2, 4]},
        }), encoding="utf-8")
        self.exceptions.write_text(json.dumps(exceptions), encoding="utf-8")
        return text

    def test_a_body_that_cites_only_one_station_step_is_refused(self):
        text = self.write(BODY_CITES_STEP_2, {})
        self.assertEqual(self.gate.main(["--check", "--part6-text", self._text_file(text)]), 1)

    def test_the_same_body_passes_once_the_exception_names_the_missing_step(self):
        text = self.write(BODY_CITES_STEP_2, {"TC_X_01_CS": {"missing": [4], "reason": "not run yet"}})
        self.assertEqual(self.gate.main(["--check", "--part6-text", self._text_file(text)]), 0)

    def test_an_exception_whose_step_is_cited_now_is_refused(self):
        text = self.write(BODY_CITES_BOTH, {"TC_X_01_CS": {"missing": [4], "reason": "not run yet"}})
        self.assertEqual(self.gate.main(["--check", "--part6-text", self._text_file(text)]), 1)

    def test_a_tampered_text_disagrees_with_the_committed_derivation(self):
        text = self.write(BODY_CITES_STEP_2, {"TC_X_01_CS": {"missing": [4], "reason": "not run yet"}})
        path = pathlib.Path(self._text_file(text))
        path.write_text(text.replace("4. The Charging Station responds", "4. The Test System responds"), encoding="utf-8")
        self.assertEqual(self.gate.main(["--check", "--part6-text", str(path)]), 1)

    def _text_file(self, text: str) -> str:
        path = pathlib.Path(self.tmp.name) / "table.txt"
        path.write_text(text, encoding="utf-8")
        return str(path)


if __name__ == "__main__":
    unittest.main()
