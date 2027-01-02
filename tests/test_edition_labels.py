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

    def test_every_artefact_declares_a_printing_we_hold(self) -> None:
        """No recorded list: each artefact says which printing it came from, or it fails.

        An artefact that carries case ids and declares nothing cannot say which document it is
        about. One that declares a printing document_sources.json does not record is claiming a
        source we cannot show. Both fail here, so a new artefact cannot slip in by being added to
        a list in this file.
        """
        from ocppconform import artefacts

        sources = Path(edition_labels.__file__).parent / "document_sources.json"
        problems = {}
        for path in ARTEFACTS:
            if path.name == "document_sources.json" or path.name.endswith(".document.json"):
                # The registry itself, and the declarations a list-shaped artefact keeps beside it.
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            if not artefacts.rows(data) and not artefacts.declarations(data):
                continue
            declaration = data
            if not artefacts.declarations(data):
                # A bare list cannot carry a field, so its declaration sits beside it, named after it.
                beside = path.with_name(path.stem + ".document.json")
                declaration = json.loads(beside.read_text(encoding="utf-8")) if beside.exists() else data
            found = artefacts.unresolved(declaration, sources)
            if found:
                problems[path.name] = found
        self.assertEqual({}, problems, f"artefacts with no resolvable printing: {problems}")

    def test_an_artefact_with_no_declaration_fails(self) -> None:
        from ocppconform import artefacts

        sources = Path(edition_labels.__file__).parent / "document_sources.json"
        planted = [{"id": "TC_A_01_CS"}]
        self.assertEqual([{"reason": "no printing declared"}], artefacts.unresolved(planted, sources))

    def test_an_artefact_declaring_an_unknown_printing_fails(self) -> None:
        from ocppconform import artefacts

        sources = Path(edition_labels.__file__).parent / "document_sources.json"
        planted = {
            "document": {
                "document": "OCPP 2.1 Part 6 - Test Cases",
                "protocol": "2.1",
                "part": "Part 6",
                "printing": "2027-01-01",
                "pages": 1,
                "held": True,
            },
            "cases": [{"id": "TC_A_01_CS"}],
        }
        found = artefacts.unresolved(planted, sources)
        self.assertEqual(1, len(found))
        self.assertIn("not in document_sources.json", found[0]["reason"])

    def test_a_declaration_missing_a_field_fails(self) -> None:
        from ocppconform import artefacts

        sources = Path(edition_labels.__file__).parent / "document_sources.json"
        planted = {
            "document": {"document": "x", "protocol": "2.1", "part": "Part 6", "printing": "2025-12-03"},
            "cases": [{"id": "TC_A_01_CS"}],
        }
        found = artefacts.unresolved(planted, sources)
        self.assertEqual(1, len(found))
        self.assertIn("missing", found[0]["reason"])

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
