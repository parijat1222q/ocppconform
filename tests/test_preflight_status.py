"""The liveness question, asked by a command instead of by memory.

`pgrep -f preflight.sh` matches the command line of the shell that runs it, so it answered
RUNNING for a preflight that had been dead for three quarters of an hour. The push looked like it
was waiting its turn while nothing was running. These tests pin the states a caller has to tell
apart, and the one that matters most is DEAD WITHOUT A VERDICT, because that is the state that
was mistaken for progress.
"""

import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATUS = ROOT / "scripts" / "preflight-status.sh"
PREFLIGHT = ROOT / "scripts" / "preflight.sh"


def run_status(log: pathlib.Path, pidfile: pathlib.Path, *extra):
    env = dict(os.environ, PREFLIGHT_PIDFILE=str(pidfile))
    return subprocess.run(
        ["bash", str(STATUS), str(log), *extra],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(ROOT),
        timeout=60,
    )


class PreflightStatusTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self.log = self.tmp / "preflight.log"
        self.pidfile = self.tmp / "preflight.pid"

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_finished_green_run_reads_as_green(self):
        self.log.write_text("== external-coverage table matches the code\nPREFLIGHT OK\n")
        result = run_status(self.log, self.pidfile)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("FINISHED GREEN", result.stdout)

    def test_a_finished_red_run_names_the_failed_step(self):
        self.log.write_text(
            "== unit and case tests (the same discovery CI runs)\n"
            "FAILED: unit and case tests (the same discovery CI runs)\n"
            "PREFLIGHT FAILED: fix the steps above before pushing.\n"
        )
        result = run_status(self.log, self.pidfile)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FINISHED RED", result.stdout)
        self.assertIn("unit and case tests", result.stdout)

    def test_no_process_and_no_verdict_is_dead_not_slow(self):
        # Exactly the 05:25 state: the log stops mid-suite, the pid is gone, nothing said why.
        self.log.write_text("== unit and case tests (the same discovery CI runs)\n.s...........")
        result = run_status(self.log, self.pidfile)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("DEAD WITHOUT A VERDICT", result.stdout)
        self.assertIn("Relaunch", result.stdout)

    def test_a_stale_pid_file_does_not_read_as_running(self):
        # A pid file left behind by a killed run must not answer RUNNING for its successor.
        self.pidfile.write_text("999999999\n")
        self.log.write_text("== unit and case tests (the same discovery CI runs)\n")
        result = run_status(self.log, self.pidfile)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)

    def test_a_live_process_with_a_fresh_log_reads_as_running(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.pidfile.write_text(f"{child.pid}\n")
            self.log.write_text("== unit and case tests (the same discovery CI runs)\n.")
            result = run_status(self.log, self.pidfile)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("RUNNING: pid", result.stdout)
        finally:
            child.kill()
            child.wait()

    def test_a_live_process_with_a_frozen_log_reads_as_a_hang(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.pidfile.write_text(f"{child.pid}\n")
            self.log.write_text("== unit and case tests (the same discovery CI runs)\n")
            old = time.time() - 3600
            os.utime(self.log, (old, old))
            result = run_status(self.log, self.pidfile, "--stale-seconds", "600")
            self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
            self.assertIn("RUNNING BUT QUIET", result.stdout)
        finally:
            child.kill()
            child.wait()

    def test_a_missing_log_is_not_mistaken_for_a_finished_run(self):
        result = run_status(self.log, self.pidfile)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("NO LOG", result.stdout)


class PreflightPidFileTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self.pidfile = self.tmp / "preflight.pid"

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_second_preflight_is_refused_while_one_is_running(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.pidfile.write_text(f"{child.pid}\n")
            env = dict(os.environ, PREFLIGHT_PIDFILE=str(self.pidfile))
            result = subprocess.run(
                ["bash", str(PREFLIGHT), "--fast"],
                capture_output=True,
                text=True,
                env=env,
                cwd=str(ROOT),
                timeout=120,
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("another preflight is already running", result.stdout)
            # The refusal must not touch the running run's pid file.
            self.assertEqual(self.pidfile.read_text().strip(), str(child.pid))
        finally:
            child.kill()
            child.wait()

    def test_a_fast_preflight_says_ok_and_clears_its_pid_file(self):
        env = dict(os.environ, PREFLIGHT_PIDFILE=str(self.pidfile))
        result = subprocess.run(
            ["bash", str(PREFLIGHT), "--fast"],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(ROOT),
            timeout=600,
        )
        self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr[-2000:])
        self.assertIn("PREFLIGHT OK", result.stdout)
        self.assertFalse(self.pidfile.exists(), "the pid file must not outlive the run")


class PreflightGateShapeTest(unittest.TestCase):
    """A gate whose exit status is read through a pipe is a gate that cannot fail.

    The coverage check "passed" locally on 28 Dec because it was run as
    `python3 scripts/external_coverage.py --check | tail -5; echo $?` - the status printed was
    tail's, not the gate's. The same command inside CI failed, and the difference was the pipe.
    preflight.sh must therefore run every gate directly, never through a pipe, so a gate added
    tomorrow cannot inherit that bug.
    """

    def test_every_gate_runs_without_a_pipe(self):
        script = (ROOT / "scripts" / "preflight.sh").read_text().splitlines()
        offenders = []
        for index, line in enumerate(script):
            if not line.strip().startswith("step "):
                continue
            # The command may continue on the next line.
            invocation = line
            if invocation.rstrip().endswith("\\"):
                invocation += " " + script[index + 1]
            if "|" in invocation:
                offenders.append(f"{index + 1}: {invocation.strip()}")
        self.assertEqual(offenders, [], "a gate piped into another command reports that command's status")


if __name__ == "__main__":
    unittest.main()
