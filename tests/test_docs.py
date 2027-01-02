"""The docs site is checked the way the README is: its transcripts are run.

The quickstart shows commands and the output a reader will get from them. That is a
promise someone tests within a minute of reading the page, so it is run here, and the
page is compared against what the tool actually printed. The site's own structure is
checked too, because a page that is in `docs/` but in neither the nav nor `not_in_nav`
builds as a warning under `--strict`, and a page in the nav that no longer exists is a
404 in the sidebar.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
QUICKSTART = DOCS / "quickstart.md"
MKDOCS = ROOT / "mkdocs.yml"
DOCS_WORKFLOW = ROOT / ".github" / "workflows" / "docs.yml"

#: Durations and run ids differ between runs; everything else in a transcript has to match.
TIMING = re.compile(r"\d+\.\d+\s*s")
RUN_ID = re.compile(r"\d{8}T\d{6}Z-\d+")


def normalise(text: str) -> str:
    """What docs/quickstart.md stores: timings and run ids replaced by placeholders."""
    return RUN_ID.sub("<run>", TIMING.sub("<duration> s", text))


def _blocks(text: str) -> list[str]:
    return re.findall(r"```[a-z]*\n(.*?)```", text, re.S)


def _transcripts() -> list[tuple[str, str]]:
    """Each `ocppconform run`/`ci` command block, with the output block that follows it."""
    blocks = _blocks(QUICKSTART.read_text(encoding="utf-8"))
    pairs = []
    for index, block in enumerate(blocks[:-1]):
        command = block.strip()
        if not re.match(r"^ocppconform (run|ci) ", command) or "\n" in command:
            continue
        pairs.append((command, blocks[index + 1].strip()))
    return pairs


def _slow() -> bool:
    return os.environ.get("OCPPCONFORM_SLOW") == "1"


class QuickstartTranscriptTest(unittest.TestCase):
    """The two single-case transcripts run every time; the whole document does not.

    A whole-document run is forty seconds, four times over in CI, and it is the one
    transcript whose numbers move when the registry changes, so it runs in the nightly
    job with the other sweeps. The page's case count is checked against the registry
    here instead, which is the part that goes stale without a run.
    """

    def test_the_page_shows_the_commands_this_test_runs(self) -> None:
        commands = [command for command, _ in _transcripts()]
        self.assertGreaterEqual(len(commands), 3, commands)
        self.assertIn("ocppconform run --case TC_A_01_CS --concurrency 1 --out reports/clean", commands)
        self.assertIn(
            "ocppconform run --case TC_A_01_CS --fault basic_auth_wrong_username --concurrency 1 --out reports/fault",
            commands,
        )

    def test_every_single_case_transcript_is_what_the_tool_prints(self) -> None:
        for command, shown in _transcripts():
            if " ci " in command + " ":
                continue
            with self.subTest(command=command):
                workdir = Path(tempfile.mkdtemp())
                env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
                completed = subprocess.run(
                    [sys.executable, "-m", "ocppconform", *command.split()[1:]],
                    cwd=workdir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=600,
                )
                printed = normalise(completed.stdout + completed.stderr)
                # A failing case makes the CLI exit 1; that is the failure the page shows.
                self.assertIn(completed.returncode, (0, 1), completed.stderr)
                for line in shown.splitlines():
                    if not line.strip():
                        continue
                    with self.subTest(line=line.strip()):
                        self.assertIn(
                            normalise(line.strip()),
                            printed,
                            self.diagnosis(workdir),
                        )

    def test_the_generated_page_does_not_depend_on_the_machines_concurrency(self) -> None:
        """The documented command pins --concurrency 1, so a config file cannot change the page.

        The transcript used to record whatever the machine chose - 1 here, 4 on the CI runner -
        and the page went red for a reason no reader could act on. The pin is in the command, so
        the same command prints the same line everywhere, and this test proves the pin wins over
        a configuration file that says otherwise.
        """
        command = next(
            one for one, _ in _transcripts()
            if one.startswith("ocppconform run --case TC_A_01_CS ")
        )
        self.assertIn("--concurrency 1", command)
        printed = []
        for configured in (None, 4):
            workdir = Path(tempfile.mkdtemp())
            if configured is not None:
                (workdir / "ocppconform.toml").write_text(
                    f"[run]\nconcurrency = {configured}\n", encoding="utf-8"
                )
            env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
            completed = subprocess.run(
                [sys.executable, "-m", "ocppconform", *command.split()[1:]],
                cwd=workdir, env=env, capture_output=True, text=True, timeout=600,
            )
            printed.append(
                # The configuration line names where the settings came from, which is the one thing
                # that should differ when a config file exists; everything after it must not.
                re.sub(r"^configuration: .*? \| ", "configuration: <source> | ", normalise(completed.stdout + completed.stderr), flags=re.M)
            )
        self.assertEqual(printed[0], printed[1], "the transcript moved with the machine's concurrency")

    @staticmethod
    def diagnosis(workdir: Path) -> str:
        """Which case failed, and on which check, when a transcript does not match.

        A whole-document run is the one transcript that can come out different from the
        page, and the useful thing to know is the case id rather than the count.
        """
        reports = sorted(workdir.rglob("suite.json"))
        if not reports:
            return f"no report under {workdir}"
        import json

        report = json.loads(reports[-1].read_text(encoding="utf-8"))
        failed = []
        for case in report.get("cases", []):
            if case.get("status") == "pass":
                continue
            checks = [c.get("name") for c in case.get("checks", []) if not c.get("ok")]
            failed.append(f"{case.get('id')} {case.get('status')}: {checks}")
        return "failed cases: " + ("; ".join(failed) or "none")


    def test_the_whole_document_transcript_is_what_the_tool_prints(self) -> None:
        if not _slow():
            self.skipTest(
                "whole-document transcript: about forty seconds, so it runs in the "
                "nightly job; set OCPPCONFORM_SLOW=1 to run it here"
            )
        for command, shown in _transcripts():
            if " ci " not in command + " ":
                continue
            with self.subTest(command=command):
                workdir = Path(tempfile.mkdtemp())
                env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
                completed = subprocess.run(
                    [sys.executable, "-m", "ocppconform", *command.split()[1:]],
                    cwd=workdir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=900,
                )
                printed = normalise(completed.stdout + completed.stderr)
                self.assertEqual(completed.returncode, 0, printed)
                for line in shown.splitlines():
                    if line.strip():
                        with self.subTest(line=line.strip()):
                            self.assertIn(TIMING.sub("<time>", line.strip()), printed)

    def test_the_page_case_count_is_the_registrys(self) -> None:
        """The page's count is what the command it shows actually runs.

        It used to be ``len(all_cases())``, which is the whole 2.0.1 registry. That number cannot
        be what a transcript shows: the page's command is a ``--part6-edition 4`` run, the Edition 4
        list names 423 cases, and 422 of them are registered - ``TC_N_63_CS`` needs a field only 2.1
        defines, and ``TC_B_08_CS`` is in the registry but not in the Edition 4 list. Comparing
        against the registry let a line nobody had run pass for a transcript. The count is now the
        registry filtered by the edition the page's own command names, so a registry change still
        moves it.
        """
        from ocppconform import coverage
        from ocppconform.cases import all_cases

        text = QUICKSTART.read_text(encoding="utf-8")
        shown = re.search(r"(\d+) cases, \1 passed, 0 failed, 0 errors, 0 skipped, (\d+)/\2 assertions", text)
        self.assertIsNotNone(shown, "the page no longer shows a whole-document summary")
        edition = re.search(r"--part6-edition (\d+)", text)
        self.assertIsNotNone(
            edition,
            "the summary has no edition on its command, so there is no list to count it against",
        )
        ids = coverage.edition_ids(int(edition.group(1)))
        runs = [case for case in all_cases() if case.id in ids]
        self.assertEqual(int(shown.group(1)), len(runs))
        # The assertion total cannot be recomputed without running the suite: the nightly
        # transcript test runs this very command and compares the whole line, which is what pins
        # the number. Here the arithmetic that can be checked is checked - every case makes at
        # least one assertion, and the line's two halves are the same total.
        self.assertGreaterEqual(int(shown.group(2)), len(runs))


class SiteStructureTest(unittest.TestCase):
    def test_every_page_is_in_the_nav_or_named_as_deliberately_out_of_it(self) -> None:
        text = MKDOCS.read_text(encoding="utf-8")
        listed = set(re.findall(r"[A-Za-z0-9_./-]+\.md", text))
        patterns = [pattern.lstrip("/") for pattern in re.findall(r"^\s+/(\S+)\*", text, re.M)]
        for page in sorted(DOCS.rglob("*.md")):
            relative = page.relative_to(DOCS).as_posix()
            covered = relative in listed or any(
                relative.startswith(pattern) for pattern in patterns
            )
            with self.subTest(page=relative):
                self.assertTrue(
                    covered,
                    f"docs/{relative} is in neither the nav nor not_in_nav, so "
                    "`mkdocs build --strict` warns about it",
                )

    def test_every_page_the_nav_names_exists(self) -> None:
        text = MKDOCS.read_text(encoding="utf-8")
        for name in sorted(set(re.findall(r"[A-Za-z0-9_./-]+\.md", text))):
            with self.subTest(page=name):
                self.assertTrue((DOCS / name).is_file(), f"the nav names {name}, which is missing")

    def test_the_site_url_is_this_repositorys_pages_url(self) -> None:
        text = MKDOCS.read_text(encoding="utf-8")
        repo = re.search(r"^repo_url: https://github\.com/([^/]+)/([^/\s]+)", text, re.M)
        site = re.search(r"^site_url: (\S+)", text, re.M)
        self.assertIsNotNone(repo)
        self.assertIsNotNone(site)
        owner, name = repo.group(1), repo.group(2)
        self.assertEqual(site.group(1).rstrip("/"), f"https://{owner}.github.io/{name}")

    def test_the_docs_workflow_builds_strictly_and_publishes(self) -> None:
        text = DOCS_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("mkdocs build --strict", text)
        self.assertIn("actions/deploy-pages", text)
        self.assertIn("pages: write", text)
        self.assertIn("- 'docs/**'", text, "a docs change has to rebuild the site")

    def test_the_site_builder_is_pinned(self) -> None:
        requirements = (DOCS / "requirements.txt").read_text(encoding="utf-8")
        for line in requirements.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            with self.subTest(requirement=line):
                self.assertIn("==", line, f"{line} is not pinned")


if __name__ == "__main__":
    unittest.main()


class ManufacturerReportTest(unittest.TestCase):
    """The report a manufacturer acts on: what failed, the line it breaks, what to change.

    The suite's own run report answers "which cases failed", which is not the question a charger
    maker has. This one is built from the same evidence and answers the question they do have,
    with the requirement line quoted so the reader can check it rather than trust us.
    """

    def _run(self) -> dict:
        return {
            "cases": [
                {
                    "id": "TC_G_17_CS",
                    "title": "Change Availability Connector - With ongoing transaction",
                    "status": "fail",
                    "checks": [
                        {"name": "G17: ChangeAvailabilityResponse status is Scheduled", "ok": True,
                         "detail": "", "fr": "Part 6 Table 175"},
                        {"name": "the connector is reported Unavailable once the transaction has ended",
                         "ok": False, "detail": "statuses=[(1, 1, 'Available')]",
                         "fr": "Part 6 2023-06-30 Table 175, step 9"},
                    ],
                },
                {"id": "TC_A_01_CS", "title": "ok", "status": "passed", "checks": []},
                {"id": "TC_B_47_CS", "title": "skipped", "status": "skipped", "checks": []},
            ]
        }

    def test_a_failure_names_the_requirement_and_the_evidence(self) -> None:
        from ocppconform import manufacturer

        failures, counts = manufacturer.from_run(self._run())
        self.assertEqual(["TC_G_17_CS"], [failure.case for failure in failures])
        failure = failures[0]
        self.assertEqual("Part 6 2023-06-30 Table 175, step 9", failure.requirement)
        self.assertIn("statuses=[(1, 1, 'Available')]", failure.observed)
        self.assertEqual(1, counts["failed"])
        self.assertEqual(1, counts["passed"])
        self.assertEqual(1, counts["skipped"])

    def test_the_report_says_it_is_not_a_conformance_claim(self) -> None:
        from ocppconform import manufacturer

        failures, counts = manufacturer.from_run(self._run())
        text = manufacturer.render_markdown(failures, counts, target="a charger", source="a run")
        self.assertIn("not a", text)
        self.assertIn("conformance claim", text)
        self.assertIn("The requirement.", text)
        self.assertIn("Where to look.", text)

    def test_a_case_note_reaches_the_report(self) -> None:
        """A case that reads its document against its own table says so on the failure page.

        TC_K_135_CS is the live case: its table says Rejected, the requirement it cites says
        the station ignores the field, and a manufacturer failed by it is owed that sentence
        rather than a bare verdict.
        """
        from ocppconform import manufacturer

        run = self._run()
        run["cases"][0]["notes"] = "Part 2 2.1.2: the requirements have precedence over the table."
        failures, counts = manufacturer.from_run(run)
        text = manufacturer.render_markdown(failures, counts, target="a charger", source="a run")
        self.assertIn("Why this case reads the document this way.", text)
        self.assertIn("requirements have precedence", text)

    def test_a_findings_file_renders_with_its_own_evidence(self) -> None:
        from ocppconform import manufacturer

        payload = {
            "target": "a charger",
            "observed_in": "interop run 1",
            "findings": [
                {
                    "case": "TC_A_04_CS",
                    "verdict": "fail",
                    "requirement": "Part 6 step 9",
                    "evidence": "no NotifyEventRequest at all",
                }
            ],
        }
        failures, counts = manufacturer.from_findings(payload)
        text = manufacturer.render_markdown(failures, counts, target="a charger", source="interop run 1")
        self.assertIn("no NotifyEventRequest at all", text)
        self.assertIn("Part 6 step 9", text)
        self.assertEqual(1, counts["findings"])
