"""A check whose condition is a literal must carry its evidence.

Six checks in the 2.1 A block sat after a successful parse with the condition `True` and no detail
at all, so the report showed a fact whose support was a try/except three lines above. The decision
then was that the condition may stay literal - the branch has already decided the fact - but the
detail must show what was observed. This test is that decision, enforced: a literal-True check with
no detail fails, and a future one cannot be written.

A literal `False` is the same rule from the other side. It is how a case records a failure the
branch has already established - the except that caught a refused connection, the `if not calls`
that found nothing on the wire - and it is legitimate for exactly that reason. What it may not be
is bare: a check that fails with no detail tells a reader nothing about what was seen, and a
manufacturer cannot act on it.
"""

import ast
import pathlib
import unittest

SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "ocppconform"


def _calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name == "check":
                yield node


class LiteralTrueChecksTest(unittest.TestCase):
    def test_every_literal_condition_shows_what_it_saw(self) -> None:
        offenders = []
        for path in sorted(SRC.rglob("*.py")):
            if "cases" not in str(path):
                continue
            try:
                tree = ast.parse(path.read_text())
            except SyntaxError:  # pragma: no cover - a broken module fails elsewhere
                continue
            for call in _calls(tree):
                if len(call.args) < 2:
                    continue
                condition = call.args[1]
                if not (isinstance(condition, ast.Constant) and condition.value in (True, False)):
                    continue
                detail = call.args[2] if len(call.args) >= 3 else None
                if detail is None or (isinstance(detail, ast.Constant) and not str(detail.value).strip()):
                    label = call.args[0].value if isinstance(call.args[0], ast.Constant) else "<dynamic>"
                    offenders.append(f"{path.relative_to(SRC)}:{call.lineno} {label}")
        self.assertEqual([], offenders, "a literal-True check with no evidence:\n" + "\n".join(offenders))


class CipherVerdictTest(unittest.TestCase):
    """A widened acceptance announces itself; a suite nobody accepts says so."""

    def test_a_listed_suite_says_it_is_listed(self) -> None:
        from ocppconform import tls

        ok, sentence = tls.cipher_verdict("TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256")
        self.assertTrue(ok)
        self.assertIn("in the table's list", sentence)

    def test_a_tls13_suite_says_it_is_widened(self) -> None:
        from ocppconform import tls

        ok, sentence = tls.cipher_verdict("TLS_AES_256_GCM_SHA384")
        self.assertTrue(ok)
        self.assertIn("not in the table's list", sentence)
        self.assertIn("widened", sentence)

    def test_an_ecdhe_rsa_suite_says_it_is_widened(self) -> None:
        from ocppconform import tls

        ok, sentence = tls.cipher_verdict("TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384")
        self.assertTrue(ok)
        self.assertIn("widened", sentence)

    def test_a_suite_nobody_accepts_is_refused_with_its_name(self) -> None:
        from ocppconform import tls

        ok, sentence = tls.cipher_verdict("TLS_RSA_WITH_AES_128_CBC_SHA")
        self.assertFalse(ok)
        self.assertIn("TLS_RSA_WITH_AES_128_CBC_SHA", sentence)
