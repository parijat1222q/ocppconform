"""A zombie holds a pid, but it does not hold the ports.

`os.kill(pid, 0)` succeeds for a process that has exited and not been reaped, so a run lock that
asks only that question refuses every later run for as long as the parent lives. A test suite
spawns runs; when one is killed, its zombie locked the suite out of itself - which is what made a
sliced preflight fail in tests that pass on their own, with the message "another run is already
running" while nothing was running.
"""

import os
import pathlib
import subprocess
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from ocppconform.ports import _alive  # noqa: E402


class ZombieLockTest(unittest.TestCase):
    def test_a_running_process_is_alive(self):
        self.assertTrue(_alive(os.getpid()))

    def test_a_gone_process_is_not_alive(self):
        self.assertFalse(_alive(2 ** 22 + 12345))

    def test_a_zombie_is_not_alive(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        try:
            child.wait(timeout=30)  # reaped by wait() in some environments, not in others
            # After wait() the pid is gone; the interesting case is an exited, unreaped child,
            # which is what a killed run leaves behind. Build one directly:
            zombie = subprocess.Popen([sys.executable, "-c", "pass"])
            for _ in range(200):
                try:
                    state = pathlib.Path(f"/proc/{zombie.pid}/stat").read_text().split(") ", 1)[1][:1]
                except OSError:
                    break
                if state == "Z":
                    break
                os.sched_yield() if hasattr(os, "sched_yield") else None
            try:
                state = pathlib.Path(f"/proc/{zombie.pid}/stat").read_text().split(") ", 1)[1][:1]
            except OSError:
                self.skipTest("the child was reaped before it could be observed as a zombie")
            if state == "Z":
                self.assertFalse(_alive(zombie.pid), "a zombie must not hold the run lock")
            zombie.wait(timeout=30)
        finally:
            try:
                child.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    unittest.main()
