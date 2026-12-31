"""The assert gate refuses a bare assert, and refuses an exemption that outlived its line.

Planted failures: a helper that asserts instead of reporting, and an exemption keyed to a line
that no longer holds an assert.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_gate():
    spec = importlib.util.spec_from_file_location("no_bare_asserts_under_test", ROOT / "scripts" / "no_bare_asserts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NoBareAssertsTest(unittest.TestCase):
    def setUp(self):
        self.gate = load_gate()
        self.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.tmp.name)
        self.package = base / "ocppconform"
        self.package.mkdir()
        self.gate.PACKAGE = self.package
        self.gate.EXCEPTIONS = base / "exceptions.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, source: str, exceptions: dict | None = None):
        (self.package / "helper.py").write_text(source, encoding="utf-8")
        self.gate.EXCEPTIONS.write_text(json.dumps(exceptions or {}), encoding="utf-8")

    def test_a_bare_assert_is_refused(self):
        self.write("def f(response):\n    assert response['status'] == 'Accepted'\n")
        self.assertEqual(self.gate.main(["--check"]), 1)

    def test_a_declared_guard_is_allowed(self):
        self.write("def f(response):\n    assert response['status'] == 'Accepted'\n",
                   {f"{self.package / 'helper.py'}:2": "fixture invariant, raised before the case runs"})
        self.assertEqual(self.gate.main(["--check"]), 0)

    def test_an_exemption_whose_line_is_gone_is_refused(self):
        self.write("def f(response):\n    return response\n",
                   {f"{self.package / 'helper.py'}:2": "fixture invariant"})
        self.assertEqual(self.gate.main(["--check"]), 1)


if __name__ == "__main__":
    unittest.main()
