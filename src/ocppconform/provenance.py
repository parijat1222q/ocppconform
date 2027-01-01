"""What this suite was built from, recorded by the run rather than guessed by the report.

Two facts a readiness report has to show and a run cannot invent afterwards:

* the commit the suite was built from, when it is a checkout, and
* the wheel it was installed from, when the machine still knows which one that was.

Neither is knowable in every case, and the honest answer for the cases where it is not is a
sentence saying why. A report that prints a hash it cannot see is worse than one that says it
cannot see it.
"""

from __future__ import annotations

import json
import subprocess
from importlib import metadata
from pathlib import Path

#: The directory the package is imported from, two levels up: a checkout's root or site-packages.
ROOT = Path(__file__).resolve().parents[2]

NOT_A_CHECKOUT = "unknown (not built from a git checkout)"
#: The reason a run cannot name its wheel, without a wrapper: the report adds that.
NO_WHEEL = (
    "installed from a source tree or a package index, so the wheel file is not on this machine: "
    "only a direct wheel install records which wheel it was"
)


def commit() -> str:
    """The commit this suite was built from, when it is a checkout, and the truth when it is not."""
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return NOT_A_CHECKOUT
    if completed.returncode != 0 or not completed.stdout.strip():
        return NOT_A_CHECKOUT
    return completed.stdout.strip()


def wheel() -> dict:
    """The wheel this suite was installed from: its sha256 and the sentence that says where from.

    A direct wheel install records the file it came from and that file's hash (PEP 610
    ``direct_url.json``). A source checkout has no wheel, and a package-index install keeps no
    copy, so both answer None with the reason. Nothing here reads the wheel: the hash is the one
    the installer recorded, which is the only one this process can honestly claim.
    """
    try:
        distribution = metadata.distribution("ocppconform")
        raw = distribution.read_text("direct_url.json")
    except (metadata.PackageNotFoundError, OSError):
        return {"sha256": None, "source": NO_WHEEL}
    if not raw:
        return {"sha256": None, "source": NO_WHEEL}
    try:
        direct = json.loads(raw)
    except ValueError:
        return {"sha256": None, "source": "the installer's direct_url.json does not parse"}
    archive = direct.get("archive_info") or {}
    recorded = str(archive.get("hash") or "")
    if not recorded.startswith("sha256="):
        return {"sha256": None, "source": NO_WHEEL}
    name = str(direct.get("url") or "").rstrip("/").rsplit("/", 1)[-1] or "a wheel file"
    return {
        "sha256": recorded.split("=", 1)[1],
        "source": f"the wheel this suite was installed from ({name}, recorded by the installer)",
    }
