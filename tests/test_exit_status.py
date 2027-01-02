"""The exit status is the one thing a pipeline reads, so it answers one question: is this run a
statement about the device?

0 the run completed and every case passed. 1 it completed and at least one case failed - a
finding a client acts on. 2 it cannot say what the device did: the station was lost, an
instrument failed, a restore step raised, the declaration refused it, or the pre-certification
verdict is INCONCLUSIVE. 3 nothing ran at all. 5 the baseline comparison found a regression.

1 and 2 must never collapse into each other. A red run is a charger to fix; an unusable run is a
re-run, and a gate that cannot tell them apart teaches its readers to ignore the code.

These tests run the CLI and read the process status, because a mapping is only worth what the
process actually exits with: `precert` printed INCONCLUSIVE and exited 0 for as long as it has
existed, and a unit test over the mapping would have agreed with it.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: The CLI half of a station-loss run. The only thing shortened is the 90 s allowance the runner
#: gives a station to come back, because the station in this test never comes back; everything
#: else - the socket, the detection, the station_lost and not_run cases, the report and the
#: process exit status - is the code a real run uses.
STATION_DIES = """
import sys
from ocppconform import runner

original = runner.SuiteRunner._await_station_return

async def impatient(self, csms, cp, timeout):
    return await original(self, csms, cp, 0.5)

runner.SuiteRunner._await_station_return = impatient

from ocppconform.cli import main

sys.exit(main(sys.argv[1:]))
"""

from ocppconform.runner import VERDICT_UNTRUSTED


def free_port() -> int:
    import socket

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


def serve_station(url: str, die: "threading.Event") -> None:
    """A station that dials in, answers, and goes away when the test tells it to.

    This is the external path - a station the suite did not create, dialling into the CSMS the
    run is listening on - because that is the only path where a station can stop existing
    mid-run. In simulated mode the station is the run's own object and cannot die.
    """
    import asyncio
    from dataclasses import replace

    from ocppconform import runner as runner_mod
    from ocppconform.cp import ReferenceChargePoint

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    config = replace(runner_mod.SuiteRunner(case_timeout=5).cp_config, security_profile=1)
    station = ReferenceChargePoint(config)

    async def go():
        for _ in range(400):
            try:
                await station.connect(url)
                break
            except Exception:
                await asyncio.sleep(0.05)
        for _ in range(400):
            try:
                await station.boot(reason="PowerUp")
                break
            except Exception:
                await asyncio.sleep(0.05)
        while not die.is_set():
            await asyncio.sleep(0.02)
        station._closing = True
        station._online.clear()
        if station.peer is not None:
            await station.peer.close()
        await asyncio.sleep(0.3)

    try:
        loop.run_until_complete(go())
    finally:
        loop.close()


def run(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    return subprocess.run(
        [sys.executable, "-m", "ocppconform", *args],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )


class RunExitStatusTest(unittest.TestCase):
    def test_a_passing_run_exits_zero(self) -> None:
        out = pathlib.Path(tempfile.mkdtemp()) / "report"
        completed = run("run", "--case", "TC_B_01_CS", "--out", str(out), "--quiet")
        self.assertEqual(0, completed.returncode, completed.stdout[-3000:] + completed.stderr[-2000:])
        document = json.loads((out / "suite.json").read_text(encoding="utf-8"))
        self.assertEqual("pass", document["verdict"])

    def test_a_failing_run_exits_one(self) -> None:
        out = pathlib.Path(tempfile.mkdtemp()) / "report"
        # A real failed check, not a case cut off by its budget: the fault makes the station send
        # a StatusNotification before its BootNotification, which the case's own checks catch.
        completed = run(
            "run", "--case", "TC_B_01_CS", "--fault", "status_before_boot",
            "--out", str(out), "--quiet",
        )
        self.assertEqual(1, completed.returncode, completed.stdout[-3000:] + completed.stderr[-2000:])
        document = json.loads((out / "suite.json").read_text(encoding="utf-8"))
        self.assertEqual("fail", document["verdict"], "a red run is a finding about the device")

    def test_a_taken_port_is_a_named_error_and_not_a_traceback(self) -> None:
        """A run that cannot bind its address never started, and says so in one line.

        The address comes from the caller, and a caller that probes a free port can lose the race
        to another process between the probe and the run. That is a fact about the machine: the
        run has to refuse in one line and exit 2, not die with an OSError traceback that reads as
        a defect in the suite and hides whether anything was tested.
        """
        import socket

        out = pathlib.Path(tempfile.mkdtemp()) / "report"
        held = socket.socket()
        held.bind(("127.0.0.1", 0))
        held.listen(1)
        try:
            port = held.getsockname()[1]
            completed = run(
                "run", "--protocol", "1.6", "--case", "TC_019_CS", "--wait", "1",
                "--external", f"ws://127.0.0.1:{port}/CP001", "--out", str(out),
            )
        finally:
            held.close()
        self.assertEqual(
            2, completed.returncode, completed.stdout[-2000:] + completed.stderr[-2000:]
        )
        self.assertIn("could not listen on", completed.stderr)
        self.assertIn("address already in use", completed.stderr)
        self.assertNotIn("Traceback", completed.stderr, "a bind failure is not our defect")
        self.assertFalse(
            (out / "suite.json").exists(), "a run that never listened wrote a report"
        )

    def test_a_run_that_loses_the_station_exits_two(self) -> None:
        import threading

        out = pathlib.Path(tempfile.mkdtemp()) / "report"
        url = f"ws://127.0.0.1:{free_port()}/CP001"
        die = threading.Event()
        threading.Thread(target=serve_station, args=(url, die), daemon=True).start()
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        process = subprocess.Popen(
            [
                sys.executable, "-u", "-c", STATION_DIES,
                "run", "--external", url, "--concurrency", "1", "--case-timeout", "8",
                "--out", str(out),
                "--case", "TC_B_06_CS", "--case", "TC_B_07_CS", "--case", "TC_B_32_CS",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        # A watchdog, so a run that hangs fails this test instead of the whole suite.
        watchdog = threading.Timer(100.0, lambda: (die.set(), process.kill()))
        watchdog.start()
        lines: list[str] = []
        try:
            for line in process.stdout:
                lines.append(line)
                # The station goes away as soon as a case has finished, so the run still has
                # cases left to lose: the timing does not depend on how fast this machine is.
                if " checks  " in line:
                    die.set()
            code = process.wait(timeout=120)
        finally:
            watchdog.cancel()
            die.set()
            if process.poll() is None:
                process.kill()
        printed = "".join(lines)
        self.assertEqual(2, code, printed[-3000:])
        document = json.loads((out / "suite.json").read_text(encoding="utf-8"))
        # The status has to come from a run that really lost the station, not from a run that
        # ended some other way and also exits 2.
        self.assertEqual(VERDICT_UNTRUSTED, document["verdict"])
        statuses = [case["status"] for case in document["cases"]]
        self.assertIn("station_lost", statuses, printed[-3000:])
        self.assertNotIn("error", statuses, "a station that died is a finding, not our code raising")
        # And the run says so where a person reads it, not only in the exit status.
        self.assertIn("STATION LOST", printed)


class PrecertExitStatusTest(unittest.TestCase):
    """The report command printed its verdict and exited 0, whatever the verdict said."""

    def test_an_inconclusive_report_exits_two(self) -> None:
        run_dir = pathlib.Path(tempfile.mkdtemp()) / "report"
        done = run("run", "--case", "TC_B_01_CS", "--out", str(run_dir), "--quiet")
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        precert_out = pathlib.Path(tempfile.mkdtemp()) / "precert"
        report = run("precert", "--run", str(run_dir), "--out", str(precert_out))
        self.assertIn("verdict: INCONCLUSIVE", report.stdout, report.stdout[-2000:])
        self.assertEqual(2, report.returncode, report.stdout[-2000:] + report.stderr[-2000:])

    def test_every_verdict_has_its_own_status(self) -> None:
        from ocppconform import cli

        expected = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2, "NOT RUN": 3}
        for verdict, code in expected.items():
            self.assertEqual(code, cli._precert_exit({"S1": {"verdict": verdict}}), verdict)
        # A verdict the table does not know is not evidence either.
        self.assertEqual(2, cli._precert_exit({"S1": {"verdict": "SOMETHING NEW"}}))
        self.assertEqual(2, cli._precert_exit({}))


if __name__ == "__main__":
    unittest.main()
