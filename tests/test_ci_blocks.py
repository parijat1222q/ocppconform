"""Every block that carries a faulted case is in the CI job that runs it.

The nightly fault matrix runs one job per block, because the whole matrix does not fit in any
timeout a shell is given:

    for block in A B C D E F G H I J K L M N O P Q R S; do
      ocppconform fault-matrix --protocol 2.1 --scope expected --only-case "TC_${block}_" ...

The list is written by hand. A new block, or a block that gains its first faulted case, is
measured only if somebody remembers to add its letter, and nothing goes red when they do not: the
job runs the blocks it was told to run and reports success for them. That is a check that depends
on memory, so it lives here instead. The same test would have caught the Q block in 2.1 going
unmeasured if it had been forgotten rather than added.
"""

from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"


def document_ids(protocol: str) -> set[str]:
    """The case ids the published document holds, which is the set the matrix loops are for.

    The registry is not that set. A case pack adds its own cases and faults to it at run time,
    and the pack tests do exactly that before this module's tests run - a pack fault with an
    invented block letter would then read as a block the nightly matrix never runs, which is
    true of the pack and not of the document.
    """
    from ocppconform import coverage, coverage16, coverage21

    if protocol == "2.1":
        return {row["id"] for row in coverage21.inventory()}
    if protocol == "1.6":
        return {row["id"] for row in coverage16.inventory()}
    return coverage.edition_ids(3) | coverage.edition_ids(4)


def faulted_blocks(protocol: str) -> set[str]:
    """The block letters of the document's cases that carry a fault."""
    from ocppconform import cases16, runner21  # noqa: F401 - imported for their registration
    from ocppconform.faults import CATALOGUE, PROTOCOLS

    import ocppconform.cases  # noqa: F401 - the 2.0.1 registry

    runner21.register_all()
    in_document = document_ids(protocol)
    blocks: set[str] = set()
    for name, spec in CATALOGUE.items():
        if protocol not in PROTOCOLS.get(name, set()):
            continue
        if spec.expected_case not in in_document:
            continue
        parts = spec.expected_case.split("_")
        if len(parts) > 1:
            blocks.add(parts[1])
    return blocks


def block_loops() -> dict[str, set[str]]:
    """protocol -> the block letters its CI step loops over."""
    text = CI.read_text(encoding="utf-8")
    steps = re.split(r"\n      - name:", text)
    loops: dict[str, set[str]] = {}
    for step in steps:
        protocol = re.search(r"fault-matrix --protocol (\S+)", step)
        letters = re.search(r"for block in ([A-Z ]+); do", step)
        if protocol and letters:
            loops[protocol.group(1)] = set(letters.group(1).split())
    return loops


class CiBlockCoverageTest(unittest.TestCase):
    def test_the_ci_file_has_a_matrix_step_per_protocol(self) -> None:
        loops = block_loops()
        for protocol in ("2.1", "2.0.1"):
            with self.subTest(protocol=protocol):
                self.assertIn(protocol, loops, f"no fault-matrix block loop for {protocol} in ci.yml")

    def test_every_faulted_block_is_in_its_protocols_loop(self) -> None:
        loops = block_loops()
        for protocol, letters in sorted(loops.items()):
            with self.subTest(protocol=protocol):
                missing = sorted(faulted_blocks(protocol) - letters)
                self.assertEqual(
                    missing,
                    [],
                    f"{protocol} cases with a fault sit in blocks the CI matrix never runs: {missing}",
                )

    def test_a_case_packs_fault_is_not_a_block_of_the_document(self) -> None:
        """Proved with the shape that broke this test in CI: a registered fault outside the list.

        The pack tests register a fault for an invented case before this module runs, so the
        registry holds a block the document does not have. The test must read the document.
        """
        from ocppconform.faults import CATALOGUE, PROTOCOLS, FaultSpec, register

        before = faulted_blocks("2.1")
        spec = FaultSpec(
            name="pack_demo_fault_for_this_test",
            description="a pack case outside the 2.1 document",
            expected_case="TC_Z_99_CS",
            expected_check="nothing",
            protocol="2.1",
        )
        register(spec)
        try:
            self.assertEqual(faulted_blocks("2.1"), before)
        finally:
            CATALOGUE.pop(spec.name, None)
            PROTOCOLS.pop(spec.name, None)

    def test_the_loops_do_not_name_blocks_with_no_case(self) -> None:
        """A stale letter is a step that runs nothing and reports success for it."""
        loops = block_loops()
        for protocol, letters in sorted(loops.items()):
            with self.subTest(protocol=protocol):
                stray = sorted(letters - faulted_blocks(protocol))
                self.assertEqual(stray, [], f"{protocol} matrix loops over blocks with no faulted case: {stray}")


if __name__ == "__main__":
    unittest.main()
