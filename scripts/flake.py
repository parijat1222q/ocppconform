"""Measure how often a test fails, instead of calling it a flake and moving on.

A test that failed once inside an 880-test run and passes alone is not "probably fine": it is a
measurement nobody took. This runs the same test repeatedly, optionally with the machine under
load - which is the condition a full run creates and a single test does not - and prints the rate
with the failing check names, so the next step is a decision rather than a shrug.

  scripts/flake.py --test tests.test_x.Class.test --runs 10
  scripts/flake.py --test tests.test_x.Class.test --runs 10 --load 4
  scripts/flake.py --test tests.test_x.Class.test --runs 10 --json

Exit status is 0 for a measurement even when runs fail, because a measurement is not a verdict;
--strict makes any failure exit 1 for use as a gate.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILED_CHECK = re.compile(r"^(FAIL|ERROR):\s+(\S+)", re.M)
ASSERTION = re.compile(r"AssertionError:\s*(.+)")


def start_load(count: int) -> list:
    """CPU burners, to reproduce the contention a full suite run puts on a case."""
    burners = []
    for _ in range(count):
        burners.append(
            subprocess.Popen(
                [sys.executable, "-c", "while True: pass"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
    return burners


def stop_load(burners: list) -> None:
    for process in burners:
        process.kill()
    for process in burners:
        process.wait()


def run_once(test: str, timeout: float, load: int) -> dict:
    burners = start_load(load) if load else []
    started = time.time()
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "unittest", test],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=dict(os.environ, PYTHONPATH=f"src:scripts{os.pathsep}{os.environ.get('PYTHONPATH', '')}"),
        )
        output = completed.stdout + completed.stderr
        ok = completed.returncode == 0
    except subprocess.TimeoutExpired:
        output = f"timed out after {timeout}s"
        ok = False
    finally:
        stop_load(burners)
    seconds = round(time.time() - started, 1)
    failed = [f"{kind} {name}" for kind, name in FAILED_CHECK.findall(output)]
    message = (ASSERTION.search(output) or [None, ""])[1] if not ok else ""
    return {"ok": ok, "seconds": seconds, "failed": failed, "message": message, "tail": output[-1500:]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", required=True, help="dotted unittest name")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--load", type=int, default=0, help="CPU burners to run alongside each run")
    parser.add_argument("--timeout", type=float, default=300.0, help="per-run timeout in seconds")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 if any run failed")
    options = parser.parse_args()

    results = []
    for index in range(1, options.runs + 1):
        result = run_once(options.test, options.timeout, options.load)
        results.append(result)
        state = "pass" if result["ok"] else "FAIL"
        detail = f"  {', '.join(result['failed'])}" if result["failed"] else ""
        print(f"run {index:2d}  {state}  {result['seconds']:6.1f}s{detail}", flush=True)

    failures = [r for r in results if not r["ok"]]
    rate = 100.0 * len(failures) / len(results)
    summary = {
        "test": options.test,
        "runs": len(results),
        "failures": len(failures),
        "failure_rate_percent": round(rate, 1),
        "load": options.load,
        "seconds": [r["seconds"] for r in results],
        "failed_checks": sorted({check for r in failures for check in r["failed"]}),
        "messages": sorted({r["message"] for r in failures if r["message"]}),
    }
    if options.json:
        print(json.dumps(summary, indent=2))
    else:
        print()
        print(
            f"{len(failures)}/{len(results)} failed ({rate:.0f}%)"
            + (f" under load {options.load}" if options.load else "")
        )
        for check in summary["failed_checks"]:
            print(f"  failed: {check}")
        for message in summary["messages"]:
            print(f"  says: {message[:200]}")
        if failures and not options.json:
            print()
            print("last failing run, tail:")
            print(failures[-1]["tail"])
    return 1 if (options.strict and failures) else 0


if __name__ == "__main__":
    sys.exit(main())
