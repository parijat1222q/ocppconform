"""Targets for scripts/flake.py's own tests.

The name does not start with "test", so unittest discovery never imports this module: a
deliberately failing test lives here and cannot fail the suite it is used to measure.
"""

import unittest


class AlwaysPasses(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(True)


class AlwaysFails(unittest.TestCase):
    def test_broken(self):
        self.assertEqual("pass", "fail")
