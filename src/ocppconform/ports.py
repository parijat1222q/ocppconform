"""A port nothing is listening on, for anything that has to name one.

The tests used to name ports by hand (9000, 9001, 9471-9482). Two test processes, or a
suite run beside a developer's own station, then bind the same port and one of them fails
with "address already in use" - a collision that says nothing about the code under test.
Ask the kernel for a free one instead.

This lives in the package rather than beside the tests because the tests are run two ways:
``python -m unittest discover -s tests`` puts the ``tests`` directory on ``sys.path``, and
``python -m unittest tests.test_16`` puts the repository root there. A module in ``tests/``
resolves under the first and not the second, which is how the 1.6 sweeps broke.
"""

from __future__ import annotations

import atexit
import os
import pathlib
import socket
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


def free_port() -> int:
    """A TCP port the kernel says is free right now.

    The socket is closed before the caller binds it, so the port is free rather than held;
    that is what a test needs, and the window between the two is a few lines of Python.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


#: Where a suite run says it is running. In the system temp directory, because the lock is
#: about this machine and this container, not about the checkout.
RUN_LOCK = Path(tempfile.gettempdir()) / "ocppconform-run.lock"


class ListenFailed(RuntimeError):
    """The run could not bind the address it was given.

    The address is the caller's choice and the machine's state, not a defect in the suite: a
    caller that probes a free port and loses the race to another process gets here, and so does
    one that names an address this machine cannot bind. It is raised with the reason in one line
    instead of letting the OSError out, because a traceback in a report reads as our bug when the
    fact is about the machine, and the run has to say that nothing was tested.
    """

    def __init__(self, url: str, exc: OSError) -> None:
        self.url = url
        self.reason = exc.strerror or str(exc)
        super().__init__(
            f"could not listen on {url}: {self.reason}. Nothing was tested: another process holds "
            "that port, or the address is not one this machine can bind"
        )


class RunInProgress(RuntimeError):
    """Another suite run holds the ports this one needs."""


def _alive(pid: int) -> bool:
    """Is that pid a running process, rather than a zombie that has already exited?

    ``os.kill(pid, 0)`` succeeds for a zombie: the pid is still taken until its parent reaps it.
    A test suite spawns runs and, when one of them is killed or exits without being reaped, its
    zombie holds this lock for as long as the test process lives - so every later run in the same
    process is refused with "another run is already running" although nothing is running at all.
    That is what made a sliced preflight fail in tests that pass on their own, and it is a false
    collision: the ports are free.
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        state = pathlib.Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1][:1]
    except (OSError, IndexError):
        return True
    return state != "Z"


def _holder() -> tuple[int, str, str]:
    try:
        lines = RUN_LOCK.read_text().strip().split("\n")
        return int(lines[0]), lines[1] if len(lines) > 1 else "unknown", (
            lines[2] if len(lines) > 2 else "run"
        )
    except (OSError, ValueError, IndexError):
        return 0, "unknown", "run"


def _owns_lock() -> bool:
    """True when this process holds the lock, so a stray exit does not free somebody else's."""
    return _holder()[0] == os.getpid()


@contextmanager
def one_run_at_a_time(what: str = "suite run"):
    """Refuse a second suite run in this container, and say who holds the first one.

    The suite binds fixed ports - the tests use 9475 to 9531 and the reference CSMS defaults to
    9000 - so two runs do not fail cleanly: one dies with "address already in use" in whichever
    test reached a port second, or hangs. That happened twice on 27 Dec, and both times the cost
    was a red nobody could read, in a run that had nothing to do with the code under test. A
    lock turns it into one line that names the process holding the ports.

    A lock whose process is gone is taken over: a killed run must not lock the suite out, which
    would be a worse failure than the collision it prevents.
    """
    while True:
        try:
            handle = os.open(RUN_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            pid, started, label = _holder()
            if pid and _alive(pid):
                raise RunInProgress(
                    f"another {label} is already running in this container (pid {pid}, started "
                    f"{started}), and it holds the suite's fixed ports (9475-9531, and 9000 for "
                    f"the reference CSMS). Wait for it to finish, or stop it, before starting "
                    f"another {what}."
                )
            try:
                RUN_LOCK.unlink()
            except OSError:
                pass
            continue
        break
    with os.fdopen(handle, "w") as fh:
        fh.write(f"{os.getpid()}\n{time.strftime('%Y-%m-%d %H:%M:%S')}\n{what}\n")
    try:
        yield
    finally:
        if _owns_lock():
            try:
                RUN_LOCK.unlink()
            except OSError:
                pass


atexit.register(lambda: _owns_lock() and RUN_LOCK.unlink())
