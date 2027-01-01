"""What the suite was built from: the commit, and the wheel only when the installer recorded one.

A readiness report has to name the build it is about. The commit comes from the checkout the suite
runs in. The wheel's hash comes from the installer's own record (PEP 610), and a run installed from
a source tree or a package index cannot see the wheel file at all - so it says that instead of
printing a hash nothing on the machine can produce.
"""

from __future__ import annotations

import json
import unittest
from unittest import mock

from ocppconform import precert, provenance


class _Distribution:
    def __init__(self, text):
        self._text = text

    def read_text(self, name):
        assert name == "direct_url.json"
        return self._text


class TheWheelIsRecordedOnlyWhenTheInstallerRecordedItTest(unittest.TestCase):
    def test_a_direct_wheel_install_gives_the_hash_the_installer_recorded(self) -> None:
        direct = json.dumps({
            "url": "file:///tmp/ocppconform-2.0.1-py3-none-any.whl",
            "archive_info": {"hash": "sha256=" + "a" * 64},
        })
        with mock.patch.object(provenance.metadata, "distribution", return_value=_Distribution(direct)):
            recorded = provenance.wheel()
        self.assertEqual("a" * 64, recorded["sha256"])
        self.assertIn("ocppconform-2.0.1-py3-none-any.whl", recorded["source"])

    def test_an_install_with_no_recorded_wheel_says_so_and_claims_no_hash(self) -> None:
        with mock.patch.object(provenance.metadata, "distribution", return_value=_Distribution(None)):
            recorded = provenance.wheel()
        self.assertIsNone(recorded["sha256"])
        self.assertIn("only a direct wheel install records", recorded["source"])

    def test_a_record_that_does_not_parse_is_not_read_as_a_hash(self) -> None:
        with mock.patch.object(provenance.metadata, "distribution", return_value=_Distribution("not json")):
            recorded = provenance.wheel()
        self.assertIsNone(recorded["sha256"])
        self.assertIn("does not parse", recorded["source"])

    def test_the_report_prints_the_recorded_hash_and_wraps_a_reason_once(self) -> None:
        base = {
            "suite": {"name": "ocppconform", "version": "9.9.9", "ocpp_version": "2.1",
                      "part6_document": "d", "part6_edition": "4"},
            "run": {"started_at": "2027-01-01T00:00:00Z", "finished_at": "2027-01-01T00:01:00Z",
                    "duration_s": 60.0, "mode": "simulated", "python": "3.11", "platform": "L",
                    "case_timeout_s": 60, "concurrency": 1},
            "verdict": "pass",
            "summary": {"total": 0, "ran": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
                        "checks": 0, "checks_failed": 0},
            "profiles": {"profiles": []},
            "cases": [],
            "performance": {"parameters": [], "caveat": "", "measured_on": "this machine"},
            "not_run": [],
        }
        import pathlib
        import tempfile

        with_record = dict(base, run=dict(base["run"], wheel_sha256="b" * 64,
                                          wheel_source="the wheel this suite was installed from (x.whl)"))
        without = dict(base, run=dict(base["run"], wheel_sha256=None, wheel_source=provenance.NO_WHEEL))
        for suite, expected in ((with_record, "b" * 64),
                                (without, "installed from a source tree")):
            directory = pathlib.Path(tempfile.mkdtemp())
            (directory / "suite.json").write_text(json.dumps(suite), encoding="utf-8")
            report = precert.build(directory)
            self.assertIn(expected, str(report["S2"]["tool"]["wheel_sha256"]))
            rendered = precert.render_markdown(report)
            self.assertNotIn("unknown (unknown", rendered, "the reason was wrapped twice")


if __name__ == "__main__":
    unittest.main()
