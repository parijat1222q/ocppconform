"""The ratchet on 2.1's direct CSMS calls, before any of them are converted.

A case that calls ``ctx.csms.call`` directly gets a raised ``CallErrorResponse`` when the station
refuses, which escapes into the runner's generic handler and is filed as our code failing. The
context's ``ctx.send`` turns the same refusal into ``{"__error__": code, "__description__": ...}``
and records it, so the case can assert on what the device said. Converting them one file at a time
needs the count to be visible and the number to only go down, which is what this file is: the
allowlist is the current 90 sites, keyed by file, enclosing function and action so a line moving
does not break it, and every conversion removes its own entries in the same commit.

A new direct call fails this test until it is either converted or added here with a reason. A site
that is converted and left in the allowlist fails it too, so the ratchet cannot go slack.
"""

from __future__ import annotations

import ast
import collections
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CASES21 = ROOT / "src" / "ocppconform" / "cases21"

#: Every direct ``ctx.csms.call(`` in cases21 at the time the ratchet was set: 90 sites.
#: i_tariff 39, c_settlement 19, s_battery 12, q_external_control 7, q_bpt 7, n_diagnostics 6.
ALLOWED: dict[tuple[str, str, str], int] = {
    ("c_settlement.py", "_fixed_fee_tariff", "SetDefaultTariff"): 1,
    ("c_settlement.py", "_paid_session", "RequestStopTransaction"): 1,
    ("c_settlement.py", "tc_c_111_cs_21", "SetDefaultTariff"): 1,
    ("c_settlement.py", "tc_c_114_cs_21", "RequestStopTransaction"): 1,
    ("c_settlement.py", "tc_c_121_cs_21", "SetDefaultTariff"): 1,
    ("c_settlement.py", "tc_c_122_cs_21", "SetDefaultTariff"): 1,
    ("c_settlement.py", "tc_c_123_cs_21", "RequestStartTransaction"): 1,
    ("c_settlement.py", "tc_c_123_cs_21", "SetDefaultTariff"): 1,
    ("c_settlement.py", "tc_c_124_cs_21", "RequestStartTransaction"): 1,
    ("c_settlement.py", "tc_c_124_cs_21", "RequestStopTransaction"): 1,
    ("c_settlement.py", "tc_c_124_cs_21", "SetDefaultTariff"): 1,
    ("c_settlement.py", "tc_e_101_cs_21", "CostUpdated"): 2,
    ("c_settlement.py", "tc_e_103_cs_21", "SetDefaultTariff"): 1,
    ("c_settlement.py", "tc_e_108_cs_21", "SetDefaultTariff"): 1,
    ("c_settlement.py", "tc_f_100_cs_21", "GetVariables"): 1,
    ("c_settlement.py", "tc_f_100_cs_21", "TriggerMessage"): 2,
    ("c_settlement.py", "tc_o_101_cs_21", "SetDisplayMessage"): 1,
    ("i_tariff.py", "tc_i_100_cs_21", "ClearTariffs"): 3,
    ("i_tariff.py", "tc_i_100_cs_21", "GetTariffs"): 1,
    ("i_tariff.py", "tc_i_100_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_101_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_102_cs_21", "GetVariables"): 1,
    ("i_tariff.py", "tc_i_102_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_103_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_104_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_105_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_106_cs_21", "GetTariffs"): 1,
    ("i_tariff.py", "tc_i_106_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_107_cs_21", "RequestStartTransaction"): 1,
    ("i_tariff.py", "tc_i_107_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_109_cs_21", "GetTariffs"): 3,
    ("i_tariff.py", "tc_i_110_cs_21", "ClearTariffs"): 2,
    ("i_tariff.py", "tc_i_110_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_111_cs_21", "ClearTariffs"): 1,
    ("i_tariff.py", "tc_i_111_cs_21", "GetTariffs"): 1,
    ("i_tariff.py", "tc_i_111_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_112_cs_21", "ClearTariffs"): 1,
    ("i_tariff.py", "tc_i_113_cs_21", "ChangeTransactionTariff"): 1,
    ("i_tariff.py", "tc_i_113_cs_21", "GetVariables"): 1,
    ("i_tariff.py", "tc_i_114_cs_21", "ChangeTransactionTariff"): 1,
    ("i_tariff.py", "tc_i_115_cs_21", "ChangeTransactionTariff"): 1,
    ("i_tariff.py", "tc_i_116_cs_21", "ChangeTransactionTariff"): 1,
    ("i_tariff.py", "tc_i_116_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_117_cs_21", "ChangeTransactionTariff"): 3,
    ("i_tariff.py", "tc_i_118_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_119_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_120_cs_21", "ReserveNow"): 1,
    ("i_tariff.py", "tc_i_120_cs_21", "SetDefaultTariff"): 1,
    ("i_tariff.py", "tc_i_121_cs_21", "SetDefaultTariff"): 1,
    ("n_diagnostics.py", "tc_n_105_cs_21", "SetMonitoringBase"): 1,
    ("n_diagnostics.py", "tc_n_105_cs_21", "SetVariableMonitoring"): 2,
    ("n_diagnostics.py", "tc_n_106_cs_21", "SetMonitoringBase"): 1,
    ("n_diagnostics.py", "tc_n_106_cs_21", "SetVariableMonitoring"): 1,
    ("n_diagnostics.py", "tc_n_109_cs_21", "AdjustPeriodicEventStream"): 1,
    ("q_bpt.py", "_profiles_of_purpose", "GetChargingProfiles"): 1,
    ("q_bpt.py", "tc_q_107_cs_21", "NotifyAllowedEnergyTransfer"): 1,
    ("q_bpt.py", "tc_q_117_cs_21", "SetChargingProfile"): 1,
    ("q_bpt.py", "tc_q_117_cs_21", "UpdateDynamicSchedule"): 1,
    ("q_bpt.py", "tc_q_118_cs_21", "GetCompositeSchedule"): 2,
    ("q_bpt.py", "tc_q_118_cs_21", "SetChargingProfile"): 1,
    ("q_external_control.py", "_profiles_of_purpose", "GetChargingProfiles"): 1,
    ("q_external_control.py", "_reported_profiles", "GetChargingProfiles"): 1,
    ("q_external_control.py", "tc_q_111_cs_21", "SetChargingProfile"): 1,
    ("q_external_control.py", "tc_q_112_cs_21", "SetChargingProfile"): 1,
    ("q_external_control.py", "tc_q_113_cs_21", "GetCompositeSchedule"): 2,
    ("q_external_control.py", "tc_q_113_cs_21", "SetChargingProfile"): 1,
    ("s_battery.py", "_monitoring_report", "GetMonitoringReport"): 1,
    ("s_battery.py", "_set_monitor", "SetVariableMonitoring"): 1,
    ("s_battery.py", "tc_n_01_cs_21", "GetMonitoringReport"): 1,
    ("s_battery.py", "tc_n_104_cs_21", "GetMonitoringReport"): 1,
    ("s_battery.py", "tc_n_108_cs_21", "ClearVariableMonitoring"): 1,
    ("s_battery.py", "tc_n_108_cs_21", "SetMonitoringBase"): 1,
    ("s_battery.py", "tc_n_108_cs_21", "SetVariableMonitoring"): 1,
    ("s_battery.py", "tc_s_102_cs_21", "RequestBatterySwap"): 1,
    ("s_battery.py", "tc_s_104_cs_21", "GetBaseReport"): 1,
    ("s_battery.py", "tc_s_104_cs_21", "SetVariables"): 1,
    ("s_battery.py", "tc_s_105_cs_21", "GetVariables"): 1,
    ("s_battery.py", "tc_s_105_cs_21", "SetVariables"): 1,
}


def direct_csms_calls() -> collections.Counter:
    """Every ``ctx.csms.call(`` in cases21, keyed by file, enclosing function and action."""
    counts: collections.Counter = collections.Counter()
    for path in sorted(CASES21.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owner: dict[int, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for child in ast.walk(node):
                    owner.setdefault(id(child), node.name)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            if not (isinstance(function, ast.Attribute) and function.attr == "call"):
                continue
            base = function.value
            if not (isinstance(base, ast.Attribute) and base.attr == "csms"):
                continue
            if not (isinstance(base.value, ast.Name) and base.value.id == "ctx"):
                continue
            action = ""
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                action = node.args[0].value
            counts[(path.name, owner.get(id(node), "?"), action)] += 1
    return counts


class DirectCsmsCallRatchetTest(unittest.TestCase):
    def test_no_direct_call_appears_that_is_not_in_the_allowlist(self) -> None:
        found = direct_csms_calls()
        added = {key: found[key] for key in found if found[key] > ALLOWED.get(key, 0)}
        self.assertEqual({}, added, f"new ctx.csms.call( sites: {sorted(added)}")

    def test_no_allowlisted_site_is_left_behind_once_converted(self) -> None:
        found = direct_csms_calls()
        stale = {key: count for key, count in ALLOWED.items() if found.get(key, 0) < count}
        self.assertEqual({}, stale, f"converted but still allowlisted: {sorted(stale)}")

    def test_the_allowlist_is_the_whole_number(self) -> None:
        # The count is the point of the ratchet: it can only go down, and it goes down in the same
        # commit as the conversions that lower it.
        self.assertEqual(90, sum(ALLOWED.values()))
