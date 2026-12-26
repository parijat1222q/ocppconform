"""The lab-style profile report: grouping, the index, and the not-applicable verdict."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ocppconform.case import Case, Check
from ocppconform.profile import ProfileError, load_answers, load_profile, render_profile_markdown
from ocppconform.runner import CaseResult, SuiteResult


def _case(case_id: str) -> Case:
    async def run(_ctx) -> None:
        return None

    return Case(id=case_id, title=case_id, part6="", purpose="", run=run)


def _result(statuses: dict[str, str]) -> SuiteResult:
    cases = [CaseResult(case=_case(cid), status=status, duration_s=0.1) for cid, status in statuses.items()]
    return SuiteResult(cases=cases, started_at="", finished_at="", duration_s=1.0, target="simulated",
                       faults=[], case_timeout_s=30.0)


class ProfileFileTest(unittest.TestCase):
    def test_a_feature_list_and_a_grouped_option_list_both_load(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            features = Path(tmp) / "f.json"
            features.write_text(json.dumps({"profile": "Core", "features": [
                {"name": "Booting a Charging Station", "cases": ["TC_B_01_CS"]}]}), encoding="utf-8")
            grouped = Path(tmp) / "g.json"
            grouped.write_text(json.dumps({"profile": "Core options", "groups": [
                {"group": "Transactions", "options": [{"id": "C-09.1", "feature": "EVConnected",
                                                       "level": "Optional", "cases": ["TC_E_09_CS"]}]}]}),
                encoding="utf-8")
            self.assertEqual(load_profile(features).entries[0].cases, ["TC_B_01_CS"])
            entry = load_profile(grouped).entries[0]
            self.assertEqual((entry.option_id, entry.level), ("C-09.1", "Optional"))

    def test_a_file_with_no_entries_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.json"
            path.write_text(json.dumps({"profile": "Core"}), encoding="utf-8")
            with self.assertRaises(ProfileError):
                load_profile(path)

    def test_a_missing_file_is_an_error_not_a_crash(self) -> None:
        with self.assertRaises(ProfileError):
            load_profile(Path("/nonexistent/profile.json"))


class RenderTest(unittest.TestCase):
    def _profile(self, tmp: str):
        path = Path(tmp) / "p.json"
        path.write_text(json.dumps({"profile": "Core", "features": [
            {"name": "Booting a Charging Station", "cases": ["TC_B_01_CS", "TC_B_02_CS"]},
            {"name": "Security Event Notification", "cases": ["TC_A_05_CS"]},
            {"name": "Something with no case", "cases": []},
        ]}), encoding="utf-8")
        return load_profile(path)

    def test_verdicts_group_by_feature_and_a_case_outside_the_run_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self._profile(tmp)
            text = render_profile_markdown(_result({"TC_B_01_CS": "pass", "TC_A_05_CS": "fail"}), profile)
        self.assertIn("### Booting a Charging Station", text)
        self.assertIn("| TC_B_01_CS | PASS |", text)
        self.assertIn("| TC_B_02_CS | not run |", text)
        self.assertIn("| TC_A_05_CS | FAIL |", text)
        self.assertIn("_No case in this suite covers this feature._", text)
        self.assertIn("## Case order index", text)

    def test_not_applicable_carries_the_question_and_is_never_a_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self._profile(tmp)
            text = render_profile_markdown(
                _result({"TC_B_01_CS": "pass", "TC_B_02_CS": "skip"}),
                profile,
                answers={"AQ-4": "yes"},
                applicable={"TC_B_02_CS": {"question": "AQ-4", "when": ["yes"]}},
            )
        self.assertIn("| TC_B_02_CS | N/A | not applicable: AQ-4 answered yes |", text)
        self.assertIn("N/A: 1", text)
        self.assertIn("PASS: 1", text)
        self.assertNotIn("| TC_B_02_CS | PASS |", text)

    def test_an_unanswered_question_leaves_the_case_as_it_ran(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self._profile(tmp)
            text = render_profile_markdown(
                _result({"TC_B_02_CS": "skip"}),
                profile,
                answers={},
                applicable={"TC_B_02_CS": {"question": "AQ-4", "when": ["yes"]}},
            )
        self.assertIn("| TC_B_02_CS | SKIP |", text)
        self.assertNotIn("N/A | not applicable", text)

    def test_an_answer_that_does_not_match_the_rule_does_not_make_it_inapplicable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self._profile(tmp)
            text = render_profile_markdown(
                _result({"TC_B_02_CS": "fail"}),
                profile,
                answers={"AQ-4": "no"},
                applicable={"TC_B_02_CS": {"question": "AQ-4", "when": ["yes"]}},
            )
        self.assertIn("| TC_B_02_CS | FAIL |", text)


class EmptyFeatureTest(unittest.TestCase):
    def test_a_feature_whose_cases_all_missed_the_run_is_one_line_not_a_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            path.write_text(json.dumps({"profile": "Core", "features": [
                {"name": "Booting", "cases": ["TC_B_01_CS", "TC_B_02_CS", "TC_B_03_CS"]},
                {"name": "TLS", "cases": ["TC_A_04_CS"]}]}), encoding="utf-8")
            text = render_profile_markdown(_result({"TC_A_04_CS": "pass"}), load_profile(path))
        self.assertIn("_3 case(s) in this profile, none of them part of this run._", text)
        # It stays in the case-order index, which is the whole point of that index; it is the
        # feature table above that collapses.
        self.assertEqual(text.count("| TC_B_01_CS | not run |"), 1)
        self.assertIn("not run: 3", text)


class CountingTest(unittest.TestCase):
    def test_a_case_under_two_features_is_counted_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            path.write_text(json.dumps({"profile": "Core", "features": [
                {"name": "Reservation", "cases": ["TC_H_01_CS"]},
                {"name": "Reserve a specific EVSE", "cases": ["TC_H_01_CS"]}]}), encoding="utf-8")
            text = render_profile_markdown(_result({"TC_H_01_CS": "pass"}), load_profile(path))
        self.assertIn("PASS: 1", text)
        self.assertIn("Counted once per case: 1 cases", text)


class ProfileCarriedApplicabilityTest(unittest.TestCase):
    def test_a_rule_in_the_profile_file_is_used_when_no_argument_gives_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            path.write_text(json.dumps({"profile": "Core", "features": [
                {"name": "SoC limiting", "cases": ["TC_K_102_CS"],
                 "applicability": {"question": "AQ-4", "when": ["yes"]}}]}), encoding="utf-8")
            text = render_profile_markdown(_result({"TC_K_102_CS": "skip"}), load_profile(path),
                                           answers={"AQ-4": "yes"})
        self.assertIn("| TC_K_102_CS | N/A | not applicable: AQ-4 answered yes |", text)


class PresentationTest(unittest.TestCase):
    def test_a_pass_row_says_what_held_rather_than_showing_an_empty_cell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            path.write_text(json.dumps({"profile": "Core", "features": [
                {"name": "Booting", "cases": ["TC_B_01_CS"]}]}), encoding="utf-8")
            case = _case("TC_B_01_CS")
            result = SuiteResult(cases=[CaseResult(case=case, status="pass", duration_s=0.1,
                                                   checks=[Check(name="boot accepted", ok=True),
                                                           Check(name="connector reported", ok=True)])],
                                 started_at="2026-12-26T19:00:00", finished_at="2026-12-26T19:00:02",
                                 duration_s=2.0, target="CP001", faults=[], case_timeout_s=30.0)
            text = render_profile_markdown(result, load_profile(path))
        self.assertIn("| TC_B_01_CS | PASS | 2 assertions held |", text)

    def test_the_header_names_the_station_the_times_and_the_suite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            path.write_text(json.dumps({"profile": "Core", "features": [
                {"name": "Booting", "cases": ["TC_B_01_CS"]}]}), encoding="utf-8")
            result = _result({"TC_B_01_CS": "pass"})
            result.started_at = "2026-12-26T19:00:00"
            result.finished_at = "2026-12-26T19:00:02"
            text = render_profile_markdown(result, load_profile(path))
        self.assertIn("| Station under test | simulated |", text)
        self.assertIn("| Run started | 2026-12-26T19:00:00 |", text)
        self.assertIn("| Suite | ocppconform", text)

    def test_a_21_run_is_not_labelled_with_the_package_default_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            path.write_text(json.dumps({"profile": "Core", "features": [
                {"name": "Booting", "cases": ["TC_B_01_CS"]}]}), encoding="utf-8")
            result = _result({"TC_B_01_CS": "pass"})
            result.coverage = {"document": "OCPP 2.1 Part 6 - Test Cases, Edition 2 (2025-12-03)"}
            text = render_profile_markdown(result, load_profile(path))
        self.assertIn("| Document | OCPP 2.1 Part 6", text)
        self.assertNotIn("OCPP 2.0.1", text)


class InvertedRuleTest(unittest.TestCase):
    """A rule read the wrong way round must not be able to hide a case."""

    def _render(self, answer: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            path.write_text(json.dumps({"profile": "Core", "features": [
                {"name": "C-61", "cases": ["TC_A_01_CS", "TC_A_20_CS"],
                 "applicability": {"TC_A_20_CS": {"question": "AQ-1", "when": ["no"]}}}]}),
                encoding="utf-8")
            return render_profile_markdown(_result({"TC_A_01_CS": "pass", "TC_A_20_CS": "pass"}),
                                           load_profile(path), answers={"AQ-1": answer})

    def test_the_answer_that_makes_it_not_applicable_is_the_one_in_the_rule(self) -> None:
        self.assertIn("| TC_A_20_CS | N/A | not applicable: AQ-1 answered no |", self._render("no"))

    def test_the_other_answer_leaves_the_case_running(self) -> None:
        text = self._render("yes")
        self.assertIn("| TC_A_20_CS | PASS |", text)
        self.assertNotIn("not applicable: AQ-1", text)

    def test_a_rule_keyed_by_case_gates_only_that_case(self) -> None:
        text = self._render("no")
        self.assertIn("| TC_A_01_CS | PASS |", text)


class AnswersTest(unittest.TestCase):
    def test_answers_load_and_a_file_without_them_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "a.json"
            good.write_text(json.dumps({"answers": {"AQ-4": "yes"}}), encoding="utf-8")
            self.assertEqual(load_answers(good), {"AQ-4": "yes"})
            bad = Path(tmp) / "b.json"
            bad.write_text(json.dumps({"nope": 1}), encoding="utf-8")
            with self.assertRaises(ProfileError):
                load_answers(bad)


if __name__ == "__main__":
    unittest.main()
