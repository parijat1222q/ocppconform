"""The requirement a case cites is the one its own Part 6 table names.

The field had drifted: 206 of the 230 Part 6 (2023-06-30) cases cited a requirement from a
use case their table does not name, and sixteen cited ids Part 2 does not define at all. A
conformance report that tells a station engineer the wrong requirement is worse than one that
cites none, so the field is derived from the document here and held to it.
"""

import json
import re
import unittest
from pathlib import Path

from ocppconform.cases import all_cases
from ocppconform import precert
from ocppconform.requirement_provenance import PART6_ONLY, source_for

DATA = Path(__file__).resolve().parents[1] / "src" / "ocppconform"

#: Part 6 (2023-06-30) names these in a case's Requirement(s) line and Part 2 of 2.0.1 does
#: not define them. They stay exactly as the table gives them: the table is the authority for
#: what a case verifies, so the missing requirement is the document's gap, not the case's.
#: The 2023-06-30 printing's own gaps: requirement ids its Requirement(s) lines name and the
#: Part 2 Specification of 2.0.1 does not define. The Edition 4 registry cites three more that
#: this inventory has no row for; those live in requirement_provenance.PART6_ONLY, which is the
#: set the Edition 4 cases are held to.
PART2_GAPS = {"E06.FR.17", "E07.FR.03", "E07.FR.13"}

#: Cases whose scenario Part 6 documents only as a CSMS table, identified by matching the table
#: name: the pointer follows the scenario to that table, and the requirements field stays the
#: station's own. Copying the table's Requirement(s) would be wrong, because what those lines
#: name are CSMS obligations - G05.FR.03 is "the CSMS SHALL respond with a NotifyEventResponse",
#: N09.FR.01 and N09.FR.04 are the CSMS setting the report flag and naming the customer, and
#: Table 385 names no requirement at all. This is a deliberate category, not a skip: a station
#: case cannot cite a CSMS obligation as the thing it verifies.
CSMS_SCENARIO = {
    "TC_G_20_CS": 347,
    "TC_N_29_CS": 380,
    "TC_N_34_CS": 385,
}

#: Cases that are a second implementation of a table another case already owns, so their field
#: is derived from that case's table. TC_C_100_CS's Test case name is word for word Table 101's,
#: which is TC_E_05_CS. Whether the suite should carry both is a question about the suite, not
#: about the citation, so the duplication is recorded here and not acted on.
DERIVED_FROM_TABLE_OF = {"TC_C_100_CS": "TC_E_05_CS"}

#: Cases in the 2.0.1 registry that name a Part 6 (2023-06-30) table whose number belongs to a
#: different case, so there is no Requirement(s) line that is theirs to copy. Their `part6`
#: field needs a look before their requirements can be derived, so they are listed here rather
#: than skipped: the list cannot grow without someone reading this comment.
TABLE_BELONGS_TO_ANOTHER_CASE = {
    "TC_B_19_CS",
    "TC_C_100_CS",
    "TC_C_14_CS",
    "TC_G_20_CS",
    "TC_K_15_CS",
    "TC_K_52_CS",
    "TC_N_29_CS",
    "TC_N_33_CS",
    "TC_N_34_CS",
}

#: The Edition 4 (2025-12-03) document is not vendored as text, so its Requirement(s) lines
#: cannot be read here. A case whose `part6` names it is recognised by that string and nothing
#: else; the 2.1 cases live in ocppconform.cases21 and are out of this file's scope for the
#: same reason - Part 2 of 2.1 is not vendored either.
EDITION4 = "Edition 4 (2025-12-03)"


def ids(text: str) -> list[str]:
    """The requirement ids in a Requirement(s) line, in the order the line gives them."""
    return [x.replace("_", ".") for x in re.findall(r"[A-Z]\d{2}[._]FR[._]\d+", text or "")]


def wrong_citations(cases: dict, inventory: dict) -> list[tuple]:
    """The cases whose requirement field is not what their own table names.

    One place, so the planted tests below exercise the rule the gate runs rather than a copy of
    it. `inventory` holds the Part 6 (2023-06-30) rows; a case that names Edition 4 instead is
    not in it, and is held by test_anchors against the Edition 4 row it does name.
    """
    wrong: list[tuple] = []
    for case_id, entry in inventory.items():
        case = cases[case_id]
        table = ids(entry["requirements"])
        if table:
            if set(ids(case.requirements)) != set(table):
                wrong.append((case_id, case.requirements, entry["requirements"]))
        elif (case.requirements or "").strip() != entry["requirements"].strip():
            # A table that names no id at all ("N/a", or prose): the field carries what the
            # table says, because that is the only statement the document makes about it.
            wrong.append((case_id, case.requirements, entry["requirements"]))
    return wrong


class RequirementCitationsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.inventory = {
            entry["id"]: entry
            for entry in json.loads((DATA / "part6_inventory.json").read_text(encoding="utf-8"))
        }
        cls.part2 = set(json.loads((DATA / "part2_requirements.json").read_text(encoding="utf-8")))
        cls.cases = {case.id: case for case in all_cases()}

    def test_every_case_cites_exactly_the_requirements_its_table_names(self) -> None:
        # Compared as id sets: a document row that names no requirement id (N/a, or a pointer to
        # a section) and a record that names none agree, and the field holds no prose either way.
        wrong = [
            entry for entry in wrong_citations(self.cases, self.inventory)
            if set(ids(entry[2])) != set(ids(entry[1]))
        ]
        self.assertEqual([], wrong, "these cases do not cite their own table's requirements")

    def test_every_cited_requirement_is_defined_in_part2(self) -> None:
        unknown = sorted(
            {
                requirement
                for entry in self.inventory.values()
                for requirement in ids(entry["requirements"])
                if requirement not in self.part2
            }
        )
        self.assertEqual(
            sorted(PART2_GAPS),
            unknown,
            "a table now names a requirement Part 2 does not define: record it in PART2_GAPS "
            "with the table that names it, do not drop it from the case",
        )

    def test_a_case_derived_from_another_cases_table_cites_it(self) -> None:
        wrong = []
        for case_id, owner in DERIVED_FROM_TABLE_OF.items():
            mine = set(ids(self.cases[case_id].requirements))
            theirs = set(ids(self.inventory[owner]["requirements"]))
            if mine != theirs:
                wrong.append((case_id, sorted(mine), sorted(theirs)))
        self.assertEqual([], wrong, "these cases must cite the table they are a second run of")

    def test_a_csms_scenario_keeps_its_own_requirement_and_points_at_the_csms_table(self) -> None:
        wrong = []
        for case_id, table in CSMS_SCENARIO.items():
            case = self.cases[case_id]
            pointer = f"Table {table}"
            if pointer not in (case.part6 or ""):
                wrong.append((case_id, case.part6, f"expected {pointer}"))
            if not ids(case.requirements):
                wrong.append((case_id, case.requirements, "expected the station's own requirement"))
        self.assertEqual([], wrong, "these cases point at their scenario's CSMS table")

    def test_every_case_either_has_a_table_or_names_its_own_document(self) -> None:
        unexplained = sorted(
            case_id
            for case_id, case in self.cases.items()
            if case_id not in self.inventory
            and case_id not in TABLE_BELONGS_TO_ANOTHER_CASE
            and case_id not in CSMS_SCENARIO
            and case_id not in DERIVED_FROM_TABLE_OF
            and EDITION4 not in (case.part6 or "")
        )
        self.assertEqual(
            [],
            unexplained,
            "a 2.0.1 case must have a Part 6 (2023-06-30) table in part6_inventory.json, name "
            f"{EDITION4}, or be listed in TABLE_BELONGS_TO_ANOTHER_CASE",
        )


if __name__ == "__main__":
    unittest.main()


class _Case:
    def __init__(self, requirements: str) -> None:
        self.requirements = requirements


class TheCitationGateBitesTest(unittest.TestCase):
    """Both directions, planted. A gate that cannot fail proves nothing about the tree it passes.

    TC_K_38_CS is the case that found this: Part 6 (2023-06-30) Table 189 names F01.FR.12 alone,
    Edition 4 names F01.FR.12 and F01.FR.13, and the case is anchored to the 2023-06-30 row. It
    was briefly changed to cite both, on the Edition 4 text, and CI refused it - which is the gate
    doing its job, not a disagreement between gates. The third test holds the anchor that makes
    the first two mean what they say.
    """

    def test_a_case_citing_an_id_its_table_does_not_name_is_refused(self) -> None:
        cases = {"TC_X_01_CS": _Case("F01.FR.12, F01.FR.13")}
        inventory = {"TC_X_01_CS": {"requirements": "F01.FR.12"}}
        self.assertEqual(
            [("TC_X_01_CS", "F01.FR.12, F01.FR.13", "F01.FR.12")],
            wrong_citations(cases, inventory),
            "a case citing a requirement its anchored table does not name was not refused",
        )

    def test_a_case_omitting_an_id_its_table_names_is_refused(self) -> None:
        cases = {"TC_X_01_CS": _Case("F01.FR.12")}
        inventory = {"TC_X_01_CS": {"requirements": "F01.FR.12,F01.FR.13"}}
        self.assertEqual(
            [("TC_X_01_CS", "F01.FR.12", "F01.FR.12,F01.FR.13")],
            wrong_citations(cases, inventory),
            "a case omitting a requirement its anchored table names was not refused",
        )

    def test_the_gate_reads_the_edition_the_case_is_anchored_to(self) -> None:
        inventory = {
            entry["id"]: entry
            for entry in json.loads((DATA / "part6_inventory.json").read_text(encoding="utf-8"))
        }
        case = {c.id: c for c in all_cases()}["TC_K_38_CS"]
        self.assertIn("2023-06-30", case.part6 or "")
        self.assertEqual(["F01.FR.12"], ids(inventory["TC_K_38_CS"]["requirements"]))
        # Edition 4 (2025-12-03) names F01.FR.13 as well. That difference belongs with the Edition
        # 4 migration, which is where a case citing it will have to say so.


class StationPrerequisiteTest(unittest.TestCase):
    """A case whose table presumes a station without a feature has to establish that itself.

    TC_K_38_CS is written for a station that does not support smart charging. Our reference
    station does, so without the configuration hook the case passed while its own premise was
    false - a pass about a scenario the station was never in. This holds the hook in place.
    """

    def test_k38_runs_against_a_station_without_smart_charging(self):
        from ocppconform.cp import ChargePointConfig
        from ocppconform.cases import find

        case = find(["TC_K_38_CS"])[0]
        self.assertIsNotNone(case.configure, "TC_K_38_CS must configure its own station")
        configured = case.configure(ChargePointConfig())
        self.assertEqual(configured.variables.get(("SmartChargingCtrlr", "Enabled")), "false")

    def test_the_reference_station_supports_smart_charging_by_default(self):
        # The reason the hook is needed: if this ever becomes false the hook is still correct,
        # but the skip path below would stop being exercised anywhere.
        from ocppconform.device_model import DeviceModel

        self.assertTrue(DeviceModel().get_bool("SmartChargingCtrlr", "Enabled"))


class InstalledMonitorIdTest(unittest.TestCase):
    """A monitor the station never installed has no id, and no id is not an id to send.

    Five N-block cases carried None forward into ClearVariableMonitoring/SetVariableMonitoring,
    which the schema refuses ("expected integer, got null"). The suite was sending a message the
    document forbids, and the run reported an error instead of a verdict.
    """

    def test_a_refused_install_stops_the_case(self):
        from ocppconform.case import CaseAborted
        from ocppconform.cases.n_monitoring import _installed_monitor_id

        for installed in ([], [{}], [{"status": "NotSupported"}], [{"id": None}]):
            with self.assertRaises(CaseAborted) as caught:
                _installed_monitor_id(installed)
            self.assertIn("installed no monitor", str(caught.exception))

    def test_an_accepted_install_gives_its_id(self):
        from ocppconform.cases.n_monitoring import _installed_monitor_id

        self.assertEqual(_installed_monitor_id([{"status": "Accepted", "id": 7}]), 7)


class ContractCertificatePrerequisiteTest(unittest.TestCase):
    """TC_N_63_CS read [0] of a list the station had left empty, and the run called it our bug.

    The case's own premise is that the station holds a contract certificate. A station that
    refuses the install has nothing to report or clear, which is a fact about the device and has
    to reach the report as one verdict, not as an IndexError from inside the case.
    """

    def test_a_station_holding_no_contract_certificate_stops_the_case(self):
        from ocppconform.case import CaseAborted
        from ocppconform.cases.n_diagnostics import _contract_certificate_hash

        for installed in ("Failed", "Rejected", None):
            with self.assertRaises(CaseAborted) as caught:
                _contract_certificate_hash([], installed)
            self.assertIn("holds no contract certificate", str(caught.exception))
            self.assertIn(repr(installed), str(caught.exception))

    def test_a_held_contract_certificate_gives_its_hash(self):
        from ocppconform.cases.n_diagnostics import _contract_certificate_hash

        held = {"hashAlgorithm": "SHA256", "issuerNameHash": "aa", "issuerKeyHash": "bb",
                "serialNumber": "cc"}
        self.assertEqual(_contract_certificate_hash([held], "Accepted"), held)


class MonitoringPrerequisiteTest(unittest.TestCase):
    """Every N-block case that declares the monitoring prerequisite has to check it.

    A station that does not implement device model monitoring failed seven checks in TC_N_01_CS
    instead of skipping: the table says the requirement does not reach it, so the report must not
    judge it on that requirement. The read is one call per case, and this keeps it in every case
    that declares the premise, including the ones written later.
    """

    def test_every_case_that_declares_the_premise_reads_it(self):
        import ast
        import inspect
        import pathlib

        from ocppconform.cases import n_monitoring

        source = pathlib.Path(inspect.getfile(n_monitoring)).read_text(encoding="utf-8")
        tree = ast.parse(source)
        lines = source.splitlines()
        declared = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            start = min([d.lineno for d in node.decorator_list] or [node.lineno])
            decorators = "\n".join(lines[start - 1:node.lineno - 1])
            if "implements device model monitoring" not in decorators:
                continue
            declared += 1
            body = ast.get_source_segment(source, node) or ""
            self.assertIn(
                "_require_monitoring(ctx)",
                body,
                f"{node.name} declares the monitoring prerequisite but never reads it",
            )
        self.assertGreater(declared, 20, "the sweep found more than twenty such cases")


class DereferenceRuleTest(unittest.TestCase):
    """A case may only dereference what it has verified exists.

    Reaching into the station's transaction and reading a field off it raised AttributeError
    whenever the station had not started one - a device that never answered became an exception in
    our code instead of a verdict, and in a report that reads as our defect. Every read goes
    through common.running_transaction, which stops the case with a named reason instead.
    """

    def test_no_case_reaches_into_the_transaction_directly(self):
        import pathlib

        root = pathlib.Path(__file__).resolve().parent.parent / "src" / "ocppconform"
        offenders = []
        for directory in ("cases", "cases16", "cases21"):
            for path in (root / directory).glob("*.py"):
                text = path.read_text(encoding="utf-8")
                if "ctx.cp.transaction." in text:
                    offenders.append(str(path.relative_to(root)))
        self.assertEqual(offenders, [], f"use common.running_transaction(ctx) instead: {offenders}")


class CallErrorNeverEscapesTest(unittest.TestCase):
    """A station that refuses with a CALLERROR is answering, and the answer belongs in the checks.

    The 2.x context converted a CALLERROR into a payload from the start; the 1.6 context let it
    escape, so a refusing station turned most of that tree into errors - our code failing where the
    case should have recorded what the device said.
    """

    def test_the_16_context_returns_the_refusal_instead_of_raising(self):
        import asyncio

        from ocppconform import rpc
        from ocppconform.case16 import Case16Context

        class Csms:
            async def request(self, action, payload):
                raise rpc.CallErrorResponse("NotSupported", action)

        class Refusing:
            def __init__(self):
                self.cp = type("CP", (), {"errors": []})()
                self.csms = Csms()

        ctx = Refusing()
        answer = asyncio.run(Case16Context.send(ctx, "GetConfiguration", {}))
        self.assertEqual(answer["__error__"], "NotSupported")
        self.assertTrue(ctx.cp.errors)

    def test_no_16_case_calls_the_csms_directly(self):
        import pathlib

        root = pathlib.Path(__file__).resolve().parent.parent / "src" / "ocppconform" / "cases16"
        offenders = [
            path.name
            for path in root.glob("*.py")
            if "ctx.csms.request(" in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(offenders, [], f"go through ctx.send, which converts a CALLERROR: {offenders}")


class SixteenSelectionTest(unittest.TestCase):
    """`run --fault` on the 1.6 tree has to see the 1.6 cases.

    The selector for protocol 1.6 read the 2.0.1 registry, so no 1.6 case id matched, the declared
    fault set came back empty, and every 1.6 `--fault` name was refused as if no case owned it -
    while the fault matrix, which selects through runner16.register_all, ran the same faults
    correctly.
    """

    def test_a_16_case_is_selected_by_its_id(self):
        from ocppconform.cli import _cases_for

        chosen = _cases_for("1.6", ["TC_023_4_CS"])
        self.assertEqual([c.id for c in chosen], ["TC_023_4_CS"])
        self.assertIsNotNone(getattr(chosen[0], "fault", None))


class CommandHandlersAreCoroutinesTest(unittest.TestCase):
    """Every command handler main feeds to asyncio.run must be a coroutine function.

    `pics import` was a plain function returning an int, so a workbook it did not recognise printed
    its message and then crashed the whole command with "a coroutine was expected, got 1".
    """

    def test_every_handler_is_a_coroutine_function(self):
        import inspect

        from ocppconform.cli import COMMAND_HANDLERS

        offenders = [
            name
            for name, handler in COMMAND_HANDLERS.items()
            if not inspect.iscoroutinefunction(handler)
        ]
        self.assertEqual(offenders, [], f"these handlers would crash asyncio.run: {offenders}")


class ThePart6OnlyCitationInAReport(unittest.TestCase):
    """A defect's requirement line says which document carries the id, on that line."""

    def test_the_line_names_part_6_for_an_id_part_2_does_not_contain(self) -> None:
        case = {"requirements": "H01.FR.13",
                "requirements_source": "H01.FR.13: Part 6, Edition 4 (2025-12-03), requirement "
                                       "column; the Edition 4 Part 2 Specification does not "
                                       "contain these ids"}
        line = precert._requirement_id(case, "Part 6 (2.0.1) TC_H_04_CS, the alert is reported")
        self.assertIn("H01.FR.13", line)
        self.assertIn("Part 6, Edition 4", line)
        self.assertNotIn("unknown", line)

    def test_a_case_with_no_requirement_says_none_and_why(self) -> None:
        case = {"requirements": "", "requirements_note": "the case document names no requirement"}
        self.assertTrue(precert._requirement_id(case, "Part 6 (2.0.1) TC_N_21_CS, step 1").startswith("none: "))


class TheRequirementsFieldHoldsIds(unittest.TestCase):
    """Prose in an id field is how a citation quietly stops meaning anything.

    The field holds requirement ids or nothing. A case that names none says why in
    `requirements_note`, and a case citing an id the Edition 4 Part 2 Specification does not
    contain says so in `requirements_source` and names the document it came from, so no reader
    is ever told Part 2 says something it does not.
    """

    ID = re.compile(r"[A-Z]\d{2}\.FR\.\d{1,3}")

    def test_every_token_in_the_requirements_field_is_a_requirement_id(self) -> None:
        offenders = []
        for case in all_cases():
            for token in case.requirements.replace(";", ",").split(","):
                token = token.strip()
                if token and not self.ID.fullmatch(token):
                    offenders.append((case.id, token))
        self.assertEqual([], offenders)

    def test_a_case_naming_no_requirement_says_why(self) -> None:
        silent = [case.id for case in all_cases()
                  if not case.requirements and not case.requirements_note]
        self.assertEqual([], silent)

    def test_a_part_6_only_id_is_declared_as_such_and_never_as_part_2s(self) -> None:
        for case in all_cases():
            cited = [one for one in PART6_ONLY if one in case.requirements]
            if not cited:
                continue
            self.assertIn("Part 6", case.requirements_source, case.id)
            self.assertIn(cited[0], case.requirements_source, case.id)
            self.assertEqual(source_for(case.requirements), case.requirements_source, case.id)

    def test_the_six_ids_the_edition_4_part_2_specification_does_not_contain(self) -> None:
        # Pinned so the set cannot grow or shrink without a reader looking at the document again.
        self.assertEqual(
            {"A02.FR.09", "E06.FR.17", "E07.FR.03", "E07.FR.13", "H01.FR.13", "M01.FR.02"},
            set(PART6_ONLY),
        )
