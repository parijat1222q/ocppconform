"""Regenerate the transcripts docs/quickstart.md shows, by running the tool.

The page shows what `ocppconform run` prints. When it was hand-written, a change to a case's
check count made the page disagree with the tool and the only fix was to notice and retype it.
This script runs each command the page shows and writes back what the tool printed, so the page
is generated rather than remembered. Run it after any change that moves a transcript, then run
tests/test_docs.py, which compares the two.

    python scripts/refresh_quickstart_transcripts.py            # rewrite docs/quickstart.md
    python scripts/refresh_quickstart_transcripts.py --check    # exit 1 if the page is stale
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUICKSTART = ROOT / "docs" / "quickstart.md"
TIMING = re.compile(r"\d+\.\d+\s*s")
#: Run ids and their timestamps differ every run and are not part of what the page teaches.
RUN_ID = re.compile(r"\d{8}T\d{6}Z-\d+")
BLOCK = re.compile(r"```([a-z]*)\n(.*?)```", re.S)


def blocks(text: str) -> list[re.Match]:
    return list(BLOCK.finditer(text))


def pairs(text: str) -> list[tuple[re.Match, re.Match]]:
    """Each `ocppconform run` command block with the output block that follows it."""
    found = blocks(text)
    out = []
    for index, match in enumerate(found[:-1]):
        command = match.group(2).strip()
        if not re.match(r"^ocppconform run ", command) or "\n" in command:
            # The whole-document `ci` transcript is a forty-second run and moves with the
            # registry; the single-case `run` transcripts are the ones a change hits first.
            continue
        out.append((match, found[index + 1]))
    return out


def run(command: str) -> str:
    workdir = Path(tempfile.mkdtemp())
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    completed = subprocess.run(
        [sys.executable, "-m", "ocppconform", *command.split()[1:]],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
    )
    printed = (completed.stdout or "") + (completed.stderr or "")
    # Durations differ between machines; everything else has to match.
    return RUN_ID.sub("<run>", TIMING.sub("<duration> s", printed)).strip()


def main(argv: list[str]) -> int:
    check = "--check" in argv
    text = QUICKSTART.read_text(encoding="utf-8")
    stale = []
    for command_match, output_match in pairs(text):
        command = command_match.group(2).strip()
        shown = RUN_ID.sub("<run>", TIMING.sub("<duration> s", output_match.group(2).strip()))
        printed = run(command)
        if shown != printed:
            stale.append(command)
    if check:
        for command in stale:
            print(f"stale transcript: {command}", file=sys.stderr)
        return 1 if stale else 0
    for command_match, output_match in pairs(text):
        command = command_match.group(2).strip()
        printed = run(command)
        text = text.replace(output_match.group(2), printed + "\n", 1)
    QUICKSTART.write_text(text, encoding="utf-8")
    print(f"rewrote {QUICKSTART.relative_to(ROOT)} ({len(pairs(text))} transcripts)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
