"""One edition label, one case list: the gate, and the collision it cannot see.

The artefacts in src/ocppconform each claim an edition in their own words. A label that resolves to
two case lists is a collision, and the gate refuses a new one. It also pins the artefacts that carry
case ids and name no edition, because that is the shape of the disagreement this package actually
has: an unlabelled list cannot collide with anything.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ocppconform import edition_labels

ARTEFACTS = sorted(Path(edition_labels.__file__).parent.glob("*.json"))


class TheLabelGate(unittest.TestCase):

    def test_no_label_in_this_package_resolves_to_two_case_lists(self) -> None:
        found = edition_labels.collisions(ARTEFACTS)
        self.assertEqual({}, found, f"labels resolving to more than one list: {found}")

    def test_the_artefacts_that_name_no_edition_are_the_ones_recorded(self) -> None:
        recorded = set(edition_labels.known().get("unlabelled") or [])
        self.assertEqual(recorded, set(edition_labels.unlabelled(ARTEFACTS)),
                         "an artefact carrying case ids and naming no edition has appeared or gone")

    def test_a_planted_collision_fails_the_gate(self) -> None:
        directory = Path(tempfile.mkdtemp())
        one = directory / "first.json"
        one.write_text(json.dumps({"source": "OCPP 2.0.1 Part 6, Edition 4, 2025-12-03",
                                   "cases": ["TC_A_01_CS", "TC_A_02_CS"]}), encoding="utf-8")
        two = directory / "second.json"
        two.write_text(json.dumps({"source": "OCPP 2.0.1 Part 6, Edition 4, 2025-12-03",
                                   "cases": ["TC_A_01_CS", "TC_A_09_CS"]}), encoding="utf-8")
        found = edition_labels.collisions([one, two])
        self.assertEqual(1, len(found))
        key = next(iter(found))
        self.assertIn("2025-12-03", key)
        self.assertEqual(["first.json", "second.json"], [entry["file"] for entry in found[key]])

    def test_the_same_list_under_one_label_is_not_a_collision(self) -> None:
        directory = Path(tempfile.mkdtemp())
        one = directory / "first.json"
        one.write_text(json.dumps({"source": "OCPP 2.0.1 Part 6, Edition 4, 2025-12-03",
                                   "cases": ["TC_A_01_CS"]}), encoding="utf-8")
        two = directory / "second.json"
        two.write_text(json.dumps({"source": "OCPP 2.0.1 Part 6, Edition 4, 2025-12-03",
                                   "cases": ["TC_A_01_CS"]}), encoding="utf-8")
        self.assertEqual({}, edition_labels.collisions([one, two]))

    def test_two_documents_sharing_a_date_are_not_a_collision(self) -> None:
        directory = Path(tempfile.mkdtemp())
        part5 = directory / "part5.json"
        part5.write_text(json.dumps({"source": "OCPP 2.0.1 Part 5, Edition 4, 2025-12-03",
                                     "cases": ["TC_A_01_CS"]}), encoding="utf-8")
        part6 = directory / "part6.json"
        part6.write_text(json.dumps({"source": "OCPP 2.0.1 Part 6, Edition 4, 2025-12-03",
                                     "cases": ["TC_B_01_CS"]}), encoding="utf-8")
        self.assertEqual({}, edition_labels.collisions([part5, part6]))
