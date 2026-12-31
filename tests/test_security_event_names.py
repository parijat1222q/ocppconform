"""The SecurityEvent type an untrusted CSMS certificate gets, per edition.

1.6 (OCTT 2026-02 table 99 TC_078_CS, and table 190 TC_078_CSMS) names it
InvalidCentralSystemCertificate; 2.0.1 and 2.1 name it InvalidCsmsCertificate. The 1.6 case and
the 1.6 reference station both used the 2.0.1 spelling, so they agreed with each other, disagreed
with the document, and would have failed a conformant 1.6 station. These tests pin both names so a
later tidy-up cannot unify them by accident.
"""

import unittest

from ocppconform import cp16
from ocppconform.runner import CASE_STATUSES  # noqa: F401  (keeps the import path warm for the suite)


class SecurityEventNamesTest(unittest.TestCase):
    def test_16_names_the_event_the_way_its_document_does(self) -> None:
        self.assertEqual("InvalidCentralSystemCertificate", cp16.INVALID_CSMS_CERTIFICATE_EVENT)

    def test_the_16_station_records_that_name(self) -> None:
        source = __import__("pathlib").Path(cp16.__file__).read_text()
        self.assertIn('record_security_event(INVALID_CSMS_CERTIFICATE_EVENT', source,
                      "the 1.6 station no longer records the constant")
        self.assertNotIn('record_security_event("InvalidCsmsCertificate"', source,
                         "the 1.6 station is back on the 2.0.1 spelling")

    def test_the_20x_trees_keep_the_20x_name(self) -> None:
        # The 2.0.1 and 2.1 cases must not be pulled onto the 1.6 spelling by a tidy-up either.
        import pathlib

        for module in ("cases/a_security.py", "cases21/a_security.py"):
            path = pathlib.Path(__file__).resolve().parent.parent / "src/ocppconform" / module
            self.assertIn("InvalidCsmsCertificate", path.read_text(), f"{module} lost the 2.0.1 name")
