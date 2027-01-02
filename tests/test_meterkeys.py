"""The signing key is bound to the station at the run level, not per record.

A per-record check verifies a signed meter value against the key the message itself carries,
so a station signing with a throwaway key passes it. These tests are about the run-level
check that closes that: one key for the whole run, and that key in the register the run was
given.
"""

from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path

from ocppconform import meterkeys, ocmf_station, x509

DER_KEY = Path(__file__).parent / "fixtures" / "ocmf" / "station-key.pub.der"
OTHER_CERT = Path(__file__).parent.parent / "src" / "ocppconform" / "certs" / "contract-cert-other-emaid.pem"

from ocppconform.runner import VERDICT_UNTRUSTED


def _pem_public_key(spki: bytes) -> str:
    body = base64.encodebytes(spki).decode("ascii")
    return f"-----BEGIN PUBLIC KEY-----\n{body}-----END PUBLIC KEY-----\n"


class KeyBindingTest(unittest.TestCase):
    def setUp(self) -> None:
        # reset() starts a new run and keeps the register, so the register is cleared here
        # too: a test that inherits the previous test's register would not be testing what
        # it says it is.
        meterkeys.reset()
        meterkeys.configure([])

    def tearDown(self) -> None:
        meterkeys.reset()
        meterkeys.configure([])

    def test_no_signed_records_is_not_exercised(self) -> None:
        summary = meterkeys.summary()
        self.assertEqual(summary["verdict"], "not-exercised")
        self.assertEqual(summary["records"], 0)

    def test_one_key_in_the_register_is_bound(self) -> None:
        meterkeys.configure([str(DER_KEY)])
        meterkeys.note(ocmf_station.PUBLIC_KEY_DER)
        meterkeys.note(ocmf_station.PUBLIC_KEY_DER)
        summary = meterkeys.summary()
        self.assertEqual(summary["verdict"], "bound")
        self.assertEqual(summary["records"], 2)
        self.assertTrue(summary["same_key"])

    def test_a_key_that_changes_mid_run_fails(self) -> None:
        meterkeys.configure([str(DER_KEY)])
        meterkeys.note(ocmf_station.PUBLIC_KEY_DER)
        meterkeys.note(x509.parse_certificate(x509.pem_blocks(OTHER_CERT.read_text())[0][1]).spki)
        summary = meterkeys.summary()
        self.assertEqual(summary["verdict"], "failed")
        self.assertFalse(summary["same_key"])
        self.assertIn("2 different keys", summary["detail"])

    def test_a_key_outside_the_register_fails(self) -> None:
        meterkeys.configure([str(OTHER_CERT)])
        meterkeys.note(ocmf_station.PUBLIC_KEY_DER)
        summary = meterkeys.summary()
        self.assertEqual(summary["verdict"], "failed")
        self.assertIn("not in the station key register", summary["detail"])

    def test_no_register_says_the_key_was_not_bound(self) -> None:
        meterkeys.note(ocmf_station.PUBLIC_KEY_DER)
        summary = meterkeys.summary()
        self.assertEqual(summary["verdict"], "unbound")
        self.assertIn("no station key register", summary["detail"])
        self.assertIn("throwaway key", summary["detail"])

    def test_a_pem_public_key_file_is_a_register(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "station.pem"
            path.write_text(_pem_public_key(ocmf_station.PUBLIC_KEY_DER), encoding="utf-8")
            meterkeys.configure([str(path)])
        self.assertEqual(meterkeys.BINDING.register, [meterkeys.fingerprint(ocmf_station.PUBLIC_KEY_DER)])

    def test_a_file_with_no_key_in_it_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nothing.pem"
            path.write_text("not a key\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                meterkeys.keys_in_file(path)

    def test_a_run_binds_the_station_key_and_a_wrong_register_fails_it(self) -> None:
        from ocppconform import cli

        with tempfile.TemporaryDirectory() as tmp:
            code = cli.main(
                [
                    "run", "--case", "TC_E_11_CS",
                    "--station-key", str(DER_KEY),
                    "--quiet", "--out", tmp,
                ]
            )
            report = json.loads((Path(tmp) / "suite.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 0, report["ocmf_key_binding"])
        self.assertEqual(report["ocmf_key_binding"]["verdict"], "bound")
        self.assertEqual(report["verdict"], "pass")

        with tempfile.TemporaryDirectory() as tmp:
            code = cli.main(
                [
                    "run", "--case", "TC_E_11_CS",
                    "--station-key", str(OTHER_CERT),
                    "--quiet", "--out", tmp,
                ]
            )
            report = json.loads((Path(tmp) / "suite.json").read_text(encoding="utf-8"))
        self.assertEqual(report["ocmf_key_binding"]["verdict"], "failed")
        self.assertEqual(report["verdict"], VERDICT_UNTRUSTED, "a throwaway key must not read as a pass")
        self.assertNotEqual(code, 0, "an untrusted run does not exit 0")


if __name__ == "__main__":
    unittest.main()
