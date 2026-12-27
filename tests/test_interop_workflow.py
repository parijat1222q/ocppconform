"""The interop workflow's station supervisor, tested the way the workflow runs it.

Run 52067889498 lost its station on the first Reset and 18 of 27 cases errored with "the
station went away ... and did not come back within 90s". The supervisor existed, but as an
inline `while true` loop inside a workflow step, and GitHub Actions runs a step with
`bash -e`: the first non-zero exit from the station script killed the loop before it could
restart anything, so the run's own log ends at "manager is exiting" with no restart line.

These tests run the script that replaced that loop, under `bash -e`, against a station that
exits non-zero - the case that broke the inline version.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUPERVISOR = ROOT / "scripts" / "station_supervisor.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "everest-2.1-interop.yml"


def run_supervisor(tmp_path: Path, station_body: str, seconds: float = 1.0) -> str:
    """Run the supervisor under `bash -e` for a while and return its log."""
    workdir = tmp_path / "station"
    workdir.mkdir()
    station = workdir / "station.sh"
    station.write_text(station_body)
    station.chmod(0o755)
    log = tmp_path / "station.log"
    env = dict(os.environ, STATION_RESTART_DELAY="0")
    process = subprocess.Popen(
        ["bash", "-e", str(SUPERVISOR), str(workdir), "./station.sh", str(log)],
        env=env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(seconds)
    finally:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
    return log.read_text() if log.exists() else ""


class StationSupervisorTest(unittest.TestCase):
    def test_a_station_that_exits_non_zero_is_restarted_under_bash_e(self) -> None:
        """The failure that ended run 52067889498: -e killing the loop on the first crash."""
        with tempfile.TemporaryDirectory() as directory:
            log = run_supervisor(Path(directory), "#!/bin/sh\necho ran\nexit 1\n")
        self.assertGreaterEqual(log.count("ran"), 3, log)
        self.assertGreaterEqual(log.count("--- station exited with status 1, restarting in 0s ---"), 2, log)

    def test_the_station_runs_in_the_directory_it_is_given(self) -> None:
        """EVerest's run script is relative to everest-core, so the supervisor must cd there."""
        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            log = run_supervisor(tmp_path, "#!/bin/sh\npwd\nsleep 5\n", seconds=0.5)
            self.assertIn(str(tmp_path / "station"), log)

    def test_the_workflow_uses_the_script_and_not_an_inline_loop(self) -> None:
        text = WORKFLOW.read_text()
        self.assertIn("station_supervisor.sh", text)
        self.assertNotIn("while true", text, "an inline loop under bash -e dies on the first crash")

    def test_the_workflow_invokes_the_script_through_bash(self) -> None:
        """The exec bit is not dependable here: core.fileMode=false meant it was never in git.

        Run 52073783692 failed in the step that starts the station with "Permission denied",
        so the invocation goes through bash and does not depend on the mode being recorded.
        """
        text = WORKFLOW.read_text()
        for line in text.splitlines():
            if "station_supervisor.sh" in line and not line.lstrip().startswith("#"):
                self.assertIn("bash scripts/station_supervisor.sh", line, line)


if __name__ == "__main__":
    unittest.main()


CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


class SuiteJobBudgetTest(unittest.TestCase):
    """The suite job's timeout has to sit outside the work, not inside it.

    The job runs 800-903s on every Python, and a 15m wall cancelled the 3.13 job on three
    heads with every step green. A cancelled job reads as a red project, so the guard here
    is that the wall stays at least twenty minutes out.
    """

    def test_the_suite_job_has_headroom_over_the_work_it_runs(self) -> None:
        text = CI_WORKFLOW.read_text()
        start = text.index("\n  suite:\n")
        rest = text[start + 1 :]
        end = min(
            (rest.index(f"\n  {name}:") for name in ("part6-edition-3", "part6-edition-4", "packaging")),
            default=len(rest),
        )
        block = rest[:end]
        found = [int(value) for value in re.findall(r"timeout-minutes:\s*(\d+)", block)]
        self.assertEqual(len(found), 1, block)
        self.assertGreaterEqual(found[0], 20, "the suite job runs 800-903s; 15m cancels it mid-work")


PREFLIGHT = ROOT / "scripts" / "preflight.sh"


class PreflightTest(unittest.TestCase):
    """The local pre-push command has to cover the gate CI keeps catching us on.

    docs/EXTERNAL-COVERAGE.md is generated from the code, so a case that starts or stops
    skipping changes it. That gate failed four pushes on 27 Dec before anyone local ran it;
    a check that lives only in CI is a check that fails on the next push, so preflight.sh
    runs it and .git/hooks/pre-push runs preflight.sh.
    """

    def test_preflight_runs_the_external_coverage_gate(self) -> None:
        text = PREFLIGHT.read_text()
        self.assertIn("scripts/external_coverage.py --check", text)

    def test_the_push_script_runs_preflight_before_pushing(self) -> None:
        """Hooks are disabled in this checkout, so the push script is the guard."""
        text = (ROOT / "scripts" / "push.sh").read_text()
        self.assertIn("scripts/preflight.sh", text)
        self.assertLess(text.index("preflight.sh"), text.index("git push"), "preflight must run first")
