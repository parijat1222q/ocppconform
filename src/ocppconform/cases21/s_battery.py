"""OCPP 2.1 block S - Battery swapping (charge-point side).

The station is asked for a swap and answers with the batteries it actually has; a swap
it cannot make is refused with the reason the document names.
"""

from __future__ import annotations

from dataclasses import replace

from ..case import CaseContext, CaseSkipped
from ..cases import _common as common
from ..faults import FaultSpec, register
from . import case21
from ._schema_checks import check_station_payloads

BLOCK = "S"


# The deviation that proves S_102's window: the swap was refused and the station reports one
# anyway, 0.6s later.
register(
    FaultSpec(
        name="battery_swap_reported_late",
        description="Reports a battery swap 0.6s after refusing the request.",
        expected_case="TC_S_102_CS",
        expected_check="TC_S_102: the station reports no swap",
        protocol="2.1",
    )
)


@case21(
    id="TC_S_102_CS",
    block=BLOCK,
    title="Battery swap - no battery available",
    purpose=(
        "A station that has no charged battery refuses the swap the CSMS asked for and says why."
    ),
    requirements="S02.FR.04",
    preconditions="BatterySwapCtrlr.Available is true, no battery is available for swapping",
    assertions=(
        "the swap is rejected",
        "the refusal names the missing battery",
        "the station reports no swap",
    ),
    fault=FaultSpec(
        name="battery_swap_accepted_without_battery_21",
        description="Accepts a swap it has no battery for.",
        expected_case="TC_S_102_CS",
        expected_check="TC_S_102: the swap is rejected",
        station_switch="battery_swap_accepted_without_battery",
    ),
    configure=lambda config: replace(config, battery_swapping=True, batteries_available=0),
    notes=(
        "The station's stock of charged batteries is configuration: the document's precondition is that not "
        "enough batteries are available, so the case gives the station none rather than asserting a constant."
    ),
)
async def tc_s_102_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    answer = await ctx.send(
        "RequestBatterySwap",
        {"requestId": 10201, "idToken": {"idToken": ctx.cp.cfg.valid_id_token, "type": "ISO14443"}},
    )
    ctx.check_equal("TC_S_102: the swap is rejected", (answer or {}).get("status"), "Rejected",
        fr="Part 6 (2.1) TC_S_102_CS, TC_S_102: the swap is rejected"
    )
    ctx.check_equal(
        "TC_S_102: the refusal names the missing battery",
        ((answer or {}).get("statusInfo") or {}).get("reasonCode"),
        "NoBatteryAvailable",
        fr="Part 6 (2.1) TC_S_102_CS, TC_S_102: the refusal names the missing battery"
    )
    no_swap = await common.absent(ctx, "BatterySwap")
    ctx.check(
        "TC_S_102: the station reports no swap",
        no_swap,
        f"swaps={len(ctx.cp_calls('BatterySwap'))}",
        fr="Part 6 (2.1) TC_S_102_CS, TC_S_102: the station reports no swap"
    )
    check_station_payloads(ctx, "S102")


@case21(
    id="TC_S_104_CS",
    block="S",
    title="Battery Swap - Charging - Variables validation",
    purpose=(
        "The station reports the battery swap settings in its inventory and refuses a target state of charge above "
        "the maximum, or a maximum below the target."
    ),
    requirements="S04.FR.08, S04.FR.09, S04.FR.10",
    preconditions="BatterySwapCtrlr.Available is true, TargetSoc 80, MaxSoc 90",
    assertions=(
        "the full inventory report is accepted",
        "the report carries the transaction settings",
        "a target above the maximum is refused",
        "a maximum below the target is refused",
        "a target below the maximum is accepted",
        "a maximum equal to the target is accepted",
    ),
    fault=FaultSpec(
        name="battery_soc_limits_ignored_21",
        description="Takes a battery state-of-charge setting that contradicts the other one.",
        expected_case="TC_S_104_CS",
        expected_check="TC_S_104: a target above the maximum is refused",
        station_switch="battery_soc_limits_ignored",
    ),
)
async def tc_s_104_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    model = ctx.cp.device_model
    model.set_value("BatterySwapCtrlr", "TargetSoc", "80")
    model.set_value("BatterySwapCtrlr", "MaxSoc", "90")
    answer = await ctx.send("GetBaseReport", {"requestId": 5, "reportBase": "FullInventory"})
    ctx.check_equal("TC_S_104: the full inventory report is accepted", answer.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_S_104_CS, TC_S_104: the full inventory report is accepted"
    )
    ctx.check(
        "TC_S_104: the acceptance carries no error",
        (answer.get("statusInfo") or {}).get("reasonCode") in (None, "NoError"),
        f"statusInfo={answer.get('statusInfo')}",
        fr="Part 6 TC_S_104_CS, step 2 tool validation (statusInfo is absent or reasonCode NoError)",
    )
    # Steps 3 and 5: the report names the requestId it answers, carries the station's
    # timestamp, and numbers its pages from 0 upwards. The last page is the one with tbc
    # false - a deadline on that, not a sleep, is what says the report has finished arriving.
    await ctx.wait_until(
        lambda: bool(ctx.payloads("NotifyReport")) and ctx.payloads("NotifyReport")[-1].get("tbc") is False,
        timeout=common.ABSENCE_WINDOW,
    )
    reports = ctx.payloads("NotifyReport")
    ctx.check(
        "TC_S_104: the report answers the requestId the CSMS generated",
        bool(reports) and all(payload.get("requestId") == 5 for payload in reports),
        f"requestIds={[payload.get('requestId') for payload in reports]}",
        fr="Part 6 TC_S_104_CS, step 3 tool validation (requestId must be the generated requestId)",
    )
    ctx.check(
        "TC_S_104: the report carries the station's timestamp",
        bool(reports) and all(bool(payload.get("generatedAt")) for payload in reports),
        f"generatedAt={[payload.get('generatedAt') for payload in reports]}",
        fr="Part 6 TC_S_104_CS, step 3 tool validation (generatedAt is the station's timestamp)",
    )
    ctx.check(
        "TC_S_104: the report pages are numbered from 0",
        bool(reports)
        and reports[0].get("seqNo") == 0
        and [payload.get("seqNo") for payload in reports] == list(range(len(reports))),
        f"seqNos={[payload.get('seqNo') for payload in reports]}",
        fr="Part 6 TC_S_104_CS, step 3 and step 5 tool validations (seqNo is 0 and then incremented)",
    )
    components = {
        (entry.get("component") or {}).get("name")
        for payload in reports
        for entry in payload.get("reportData") or []
    }
    ctx.check(
        "TC_S_104: the report carries the transaction settings",
        "TxCtrlr" in components and "BatterySwapCtrlr" in components,
        f"components={sorted(components)}",
        fr="Part 6 (2.1) TC_S_104_CS, TC_S_104: the report carries the transaction settings"
    )

    async def set_variable(name: str, value: str) -> str:
        reply = await ctx.send(
            "SetVariables",
            {
                "setVariableData": [
                    {
                        "component": {"name": "BatterySwapCtrlr"},
                        "variable": {"name": name},
                        "attributeValue": value,
                    }
                ]
            },
        )
        return str(((reply.get("setVariableResult") or [{}])[0]).get("attributeStatus"))

    ctx.check_equal(
        "TC_S_104: a target above the maximum is refused", await set_variable("TargetSoc", "91"), "Rejected",
        fr="Part 6 (2.1) TC_S_104_CS, TC_S_104: a target above the maximum is refused"
    )
    ctx.check_equal(
        "TC_S_104: a maximum below the target is refused", await set_variable("MaxSoc", "79"), "Rejected",
        fr="Part 6 (2.1) TC_S_104_CS, TC_S_104: a maximum below the target is refused"
    )
    ctx.check_equal(
        "TC_S_104: a target below the maximum is accepted", await set_variable("TargetSoc", "79"), "Accepted",
        fr="Part 6 (2.1) TC_S_104_CS, TC_S_104: a target below the maximum is accepted"
    )
    ctx.check_equal(
        "TC_S_104: a maximum equal to the target is accepted", await set_variable("MaxSoc", "79"), "Accepted",
        fr="Part 6 (2.1) TC_S_104_CS, TC_S_104: a maximum equal to the target is accepted"
    )
    check_station_payloads(ctx, "S104")


# The deviation that proves N_108's window: one more sample on a stream the station has just
# closed, 0.6s later.
register(
    FaultSpec(
        name="stream_message_after_close",
        description="Sends one more stream message 0.6s after closing the stream.",
        expected_case="TC_N_108_CS",
        expected_check="TC_N_108: no stream message follows the close",
        protocol="2.1",
    )
)


@case21(
    id="TC_N_108_CS",
    block="N",
    title="Set Variable Monitoring - Close Periodic Event Streams",
    purpose=(
        "A periodic monitor that carries its values in a stream opens that stream, and clearing the monitor closes "
        "the stream again."
    ),
    requirements="N11.FR.01, N11.FR.02, N13.FR.01, N13.FR.03, N13.FR.05",
    preconditions="MonitoringBase is All",
    assertions=(
        "the periodic monitor with a stream is accepted",
        "the stream is opened for the monitor",
        "the station accepts the request that clears the monitor",
        "the stream is closed when the monitor is cleared",
        "no stream message follows the close",
    ),
    fault=FaultSpec(
        name="periodic_event_stream_not_closed_21",
        description="Clears the monitor but leaves its periodic event stream open.",
        expected_case="TC_N_108_CS",
        expected_check="TC_N_108: the stream is closed when the monitor is cleared",
        station_switch="periodic_event_stream_not_closed",
    ),
)
async def tc_n_108_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await ctx.send("SetMonitoringBase", {"monitoringBase": "All"})
    answer = await ctx.send(
        "SetVariableMonitoring",
        {
            "setMonitoringData": [
                {
                    "value": 1,
                    "type": "Periodic",
                    "severity": 4,
                    "component": {"name": "EVSE", "evse": {"id": ctx.cp.cfg.evse_id}},
                    "variable": {"name": "Power"},
                    # The interval is short so the case can see a stream message arrive, and then
                    # see none arrive after the close, inside one command's run time.
                    "periodicEventStream": {"interval": 2, "values": 30},
                }
            ]
        },
    )
    result = (answer.get("setMonitoringResult") or [{}])[0]
    ctx.check(
        "TC_N_108: the periodic monitor with a stream is accepted",
        result.get("status") == "Accepted" and result.get("id") is not None and result.get("type") == "Periodic",
        f"result={result}",
        fr="Part 6 (2.1) TC_N_108_CS, TC_N_108: the periodic monitor with a stream is accepted"
    )
    monitor_id = result.get("id")
    # The station opens the stream after it accepts the monitor; wait for the request that names
    # this monitor instead of sleeping 0.4 s and reading an empty list on a loaded run.
    await ctx.wait_until(
        lambda: any(
            ((payload.get("constantStreamData") or {}).get("variableMonitoringId")) == monitor_id
            for payload in ctx.payloads("OpenPeriodicEventStream")
        ),
        timeout=10.0,
    )
    opened = ctx.payloads("OpenPeriodicEventStream")
    ctx.check(
        "TC_N_108: the stream is opened for the monitor",
        bool(opened)
        and ((opened[-1].get("constantStreamData") or {}).get("variableMonitoringId")) == monitor_id,
        f"open requests={opened}",
        fr="Part 6 (2.1) TC_N_108_CS, TC_N_108: the stream is opened for the monitor"
    )
    cleared = await ctx.send("ClearVariableMonitoring", {"id": [monitor_id]})
    cleared_result = (cleared.get("clearMonitoringResult") or [{}])[0]
    ctx.check(
        "TC_N_108: the station accepts the request that clears the monitor",
        cleared_result.get("status") == "Accepted" and cleared_result.get("id") == monitor_id,
        f"result={cleared_result}",
        fr="Part 6 (2.1) TC_N_108_CS, TC_N_108: the station accepts the request that clears the monitor"
    )
    await ctx.wait_until(
        lambda: any(payload.get("id") == monitor_id for payload in ctx.payloads("ClosePeriodicEventStream")),
        timeout=10.0,
    )
    closed = ctx.payloads("ClosePeriodicEventStream")
    ctx.check(
        "TC_N_108: the stream is closed when the monitor is cleared",
        bool(closed) and closed[-1].get("id") == monitor_id,
        f"close requests={closed}",
        fr="Part 6 (2.1) TC_N_108_CS, TC_N_108: the stream is closed when the monitor is cleared"
    )
    # The document's post-scenario validation: once the stream is closed, nothing more may
    # arrive on it (Errata 2026-11 6.2.56, pages 755/756).
    before = len(ctx.cp_calls("NotifyPeriodicEventStream"))
    none_after = await common.absent(ctx, "NotifyPeriodicEventStream", since=before)
    after = ctx.cp_calls("NotifyPeriodicEventStream")[before:]
    ctx.check(
        "TC_N_108: no stream message follows the close",
        none_after,
        f"stream messages after the close={len(after)}",
        fr="Part 6 (2.1) TC_N_108_CS, TC_N_108: no stream message follows the close"
    )
    check_station_payloads(ctx, "tc_n_108_cs_21")


#: Variables this case will monitor, in the order it tries them.
#:
#: Part 6 Edition 2 TC_N_01_CS leaves the variable open - its precondition is literally
#: "Component Variable <Configured threshold monitor component variable>" - and requires only
#: that the station has implemented device model monitoring. So the case may choose, and it
#: tries more than one: EVerest answered Rejected to every monitor on EVSE.Power in run
#: 52019171034, and a suite that gave up after one variable would report a station as unable to
#: report monitors when it may well report them on another one.
MONITOR_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("EVSE", "Power"),
    ("EVSE", "Energy"),
    ("ChargingStation", "AvailabilityState"),
)


async def _install_monitor(ctx: CaseContext, type_: str, value: float) -> None:
    """Install one monitor, and record what the station answered.

    The answer was ignored until run 52012263438, where GetMonitoringReport returned
    EmptyResultSet and the case failed with no way to tell a station that refuses monitors from
    one that stores them and filters the report wrongly - the two mean different things to the
    manufacturer reading the report.

    The first call also chooses the variable: it tries each candidate in turn until one accepts
    the monitor, and keeps that one for the rest of the case. Every answer is recorded, so a
    station that refuses all of them says so with its own status for each variable.
    """
    target = getattr(ctx, "_monitor_target", None)
    if target is None:
        answers: list[str] = []
        for component, variable in MONITOR_CANDIDATES:
            status, reason = await _set_monitor(ctx, component, variable, type_, value)
            answers.append(f"{component}.{variable}={status}" + (f" ({reason})" if reason else ""))
            if status == "Accepted":
                ctx._monitor_target = (component, variable)
                ctx.check(
                    f"setup: the station installs a {type_} monitor on {component}.{variable}",
                    True,
                    f"tried {', '.join(answers)}",
                )
                return
        raise CaseSkipped(
            "the station accepted no variable monitor on any variable this case knows: "
            + ", ".join(answers)
        )
    component, variable = target
    status, reason = await _set_monitor(ctx, component, variable, type_, value)
    ctx.check(
        f"setup: the station installs a {type_} monitor on {component}.{variable}",
        status == "Accepted",
        f"status={status}" + (f", reasonCode={reason}" if reason else ""),
    )


async def _set_monitor(
    ctx: CaseContext, component: str, variable: str, type_: str, value: float
) -> tuple[str | None, str | None]:
    """One SetVariableMonitoring call; returns the status and reasonCode the station gave."""
    response = await ctx.send(
        "SetVariableMonitoring",
        {
            "setMonitoringData": [
                {
                    "value": value,
                    "type": type_,
                    "severity": 4,
                    "component": {"name": component, "evse": {"id": ctx.cp.cfg.evse_id}}
                    if component == "EVSE"
                    else {"name": component},
                    "variable": {"name": variable},
                }
            ]
        },
    )
    results = response.get("setMonitoringResult") or []
    first = results[0] if results else {}
    return first.get("status"), (first.get("statusInfo") or {}).get("reasonCode")



async def _monitoring_report(ctx: CaseContext, criteria: list[str], request_id: int) -> list[str]:
    await ctx.send("GetMonitoringReport", {"requestId": request_id, "monitoringCriteria": criteria})
    await ctx.settle(0.6)
    types: list[str] = []
    for payload in ctx.payloads("NotifyMonitoringReport"):
        if payload.get("requestId") != request_id:
            continue
        for entry in payload.get("monitor") or []:
            for monitoring in entry.get("variableMonitoring") or []:
                if monitoring.get("type"):
                    types.append(str(monitoring["type"]))
    return types


@case21(
    id="TC_N_01_CS",
    block="N",
    title="Get Monitoring Report - with monitoringCriteria",
    purpose=(
        "The station reports the monitors it holds, filtered by the criteria the CSMS asks for: thresholds first, "
        "then thresholds and deltas, then deltas and periodic monitors."
    ),
    requirements="N02.FR.01, N02.FR.03, N02.FR.04, N02.FR.05, N02.FR.06, N02.FR.09, N02.FR.12, N02.FR.13, N02.FR.14, N02.FR.22",
    preconditions="MonitoringCtrlr.Enabled is true and monitors are installed",
    assertions=(
        "the report is accepted",
        "a threshold report carries only thresholds",
        "a report for thresholds and deltas carries both",
        "a report for deltas and periodic monitors carries both",
    ),
    fault=FaultSpec(
        name="monitoring_report_ignores_criteria_21",
        description="Reports every monitor whatever criteria the CSMS asked for.",
        expected_case="TC_N_01_CS",
        expected_check="TC_N_01: a threshold report carries only thresholds",
        station_switch="monitoring_report_ignores_criteria",
    ),
)
async def tc_n_01_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await _install_monitor(ctx, "LowerThreshold", 1000)
    await _install_monitor(ctx, "UpperThreshold", 20000)
    await _install_monitor(ctx, "Delta", 500)
    await _install_monitor(ctx, "Periodic", 60)
    await ctx.settle(0.4)
    answer = await ctx.send(
        "GetMonitoringReport", {"requestId": 21, "monitoringCriteria": ["ThresholdMonitoring"]}
    )
    ctx.check_equal("TC_N_01: the report is accepted", answer.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_N_01_CS, TC_N_01: the report is accepted"
    )
    thresholds = await _monitoring_report(ctx, ["ThresholdMonitoring"], 21)
    ctx.check(
        "TC_N_01: a threshold report carries only thresholds",
        bool(thresholds) and all(item in ("UpperThreshold", "LowerThreshold") for item in thresholds),
        f"types={thresholds}",
        fr="Part 6 (2.1) TC_N_01_CS, TC_N_01: a threshold report carries only thresholds"
    )
    mixed = await _monitoring_report(ctx, ["ThresholdMonitoring", "DeltaMonitoring"], 22)
    ctx.check(
        "TC_N_01: a report for thresholds and deltas carries both",
        any(item in ("UpperThreshold", "LowerThreshold") for item in mixed)
        and "Delta" in mixed
        and "Periodic" not in mixed,
        f"types={mixed}",
        fr="Part 6 (2.1) TC_N_01_CS, TC_N_01: a report for thresholds and deltas carries both"
    )
    periodic = await _monitoring_report(ctx, ["DeltaMonitoring", "PeriodicMonitoring"], 23)
    ctx.check(
        "TC_N_01: a report for deltas and periodic monitors carries both",
        "Delta" in periodic and "Periodic" in periodic,
        f"types={periodic}",
        fr="Part 6 (2.1) TC_N_01_CS, TC_N_01: a report for deltas and periodic monitors carries both"
    )
    check_station_payloads(ctx, "tc_n_01_cs_21")


@case21(
    id="TC_N_104_CS",
    block="N",
    title="Get Monitoring report - TargetDeltaMonitoring",
    purpose=(
        "A target-delta monitor is reported under the delta criteria and never under the threshold criteria."
    ),
    requirements="N02.FR.01, N02.FR.03, N02.FR.04, N02.FR.06, N02.FR.09, N02.FR.10, N02.FR.22, N02.FR.23",
    preconditions="MonitoringCtrlr.Enabled is true and a TargetDeltaRelative monitor is installed",
    assertions=(
        "the threshold report is accepted or empty",
        "the threshold report carries no delta monitors",
        "the delta report carries the target-delta monitor",
    ),
    fault=FaultSpec(
        name="target_delta_monitor_not_reported_21",
        description="Leaves a target-delta monitor out of the delta report.",
        expected_case="TC_N_104_CS",
        expected_check="TC_N_104: the delta report carries the target-delta monitor",
        station_switch="target_delta_monitor_not_reported",
    ),
)
async def tc_n_104_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await _install_monitor(ctx, "TargetDeltaRelative", 5)
    await ctx.settle(0.4)
    answer = await ctx.send(
        "GetMonitoringReport", {"requestId": 104, "monitoringCriteria": ["ThresholdMonitoring"]}
    )
    ctx.check(
        "TC_N_104: the threshold report is accepted or empty",
        answer.get("status") in ("Accepted", "EmptyResultSet"),
        f"status={answer.get('status')}",
        fr="Part 6 (2.1) TC_N_104_CS, TC_N_104: the threshold report is accepted or empty"
    )
    thresholds = await _monitoring_report(ctx, ["ThresholdMonitoring"], 104)
    ctx.check(
        "TC_N_104: the threshold report carries no delta monitors",
        all(item in ("UpperThreshold", "LowerThreshold") for item in thresholds),
        f"types={thresholds}",
        fr="Part 6 (2.1) TC_N_104_CS, TC_N_104: the threshold report carries no delta monitors"
    )
    deltas = await _monitoring_report(ctx, ["DeltaMonitoring"], 105)
    ctx.check(
        "TC_N_104: the delta report carries the target-delta monitor",
        any(item.startswith("TargetDelta") for item in deltas),
        f"types={deltas}",
        fr="Part 6 (2.1) TC_N_104_CS, TC_N_104: the delta report carries the target-delta monitor"
    )
    check_station_payloads(ctx, "tc_n_104_cs_21")


@case21(
    id="TC_S_105_CS",
    block="S",
    title="Battery Swap - Charging - Battery Swap Charging",
    purpose=(
        "A swapped battery is charged in its slot: the station reports how full it is, frees the slot when it "
        "reaches the target, and stops the charge when it reaches the maximum."
    ),
    requirements="S01.FR.01, S03.FR.01, S03.FR.02, S03.FR.03, S04.FR.01, S04.FR.02, S04.FR.06, S04.FR.07",
    preconditions="BatterySwapCtrlr.Available is true, one battery below 96 percent",
    assertions=(
        "the station reports the state of charge of each slot",
        "the target and the maximum are accepted",
        "the slot is freed when the battery reaches the target",
        "the charge stops when the battery reaches the maximum",
    ),
    fault=FaultSpec(
        name="battery_target_not_reported_21",
        description="Charges past the target state of charge without freeing the slot.",
        expected_case="TC_S_105_CS",
        expected_check="TC_S_105: the slot is freed when the battery reaches the target",
        station_switch="battery_target_not_reported",
    ),
    timeout=180.0,
)
async def tc_s_105_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    evse_id = ctx.cp.cfg.evse_id
    answer = await ctx.send(
        "GetVariables",
        {
            "getVariableData": [
                {
                    "component": {"name": "BatteryCartridge", "evse": {"id": evse_id}},
                    "variable": {"name": "SoC"},
                }
            ]
        },
    )
    result = (answer.get("getVariableResult") or [{}])[0]
    soc = int(result.get("attributeValue") or 0)
    ctx.check(
        "TC_S_105: the station reports the state of charge of each slot",
        result.get("attributeStatus") in ("Accepted", "Success") and 0 <= soc < 96,
        f"result={result}",
        fr="Part 6 (2.1) TC_S_105_CS, TC_S_105: the station reports the state of charge of each slot"
    )
    for name, value in (("TargetSoc", str(soc + 2)), ("MaxSoc", str(soc + 4))):
        reply = await ctx.send(
            "SetVariables",
            {
                "setVariableData": [
                    {
                        "component": {"name": "BatterySwapCtrlr"},
                        "variable": {"name": name},
                        "attributeValue": value,
                    }
                ]
            },
        )
        status = ((reply.get("setVariableResult") or [{}])[0]).get("attributeStatus")
        ctx.check_equal(f"TC_S_105: the {name} is accepted", status, "Accepted",
            fr="Part 6 (2.1) TC_S_105_CS, the request is accepted"
        )
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    await ctx.cp.charge_battery(evse_id, percent_per_second=10.0)
    await ctx.settle(0.4)
    statuses = [payload.get("connectorStatus") for payload in ctx.payloads("StatusNotification")]
    events = [
        payload
        for payload in ctx.payloads("NotifyEvent")
        for event in payload.get("eventData") or []
        if (event.get("variable") or {}).get("name") == "AvailabilityState"
        and str(event.get("actualValue")) == "Available"
        and event.get("trigger") == "Delta"
    ]
    ctx.check(
        "TC_S_105: the slot is freed when the battery reaches the target",
        bool(events) and statuses[-1:] == ["Available"],
        f"statuses={statuses} events={events[:1]}",
        fr="Part 6 (2.1) TC_S_105_CS, TC_S_105: the slot is freed when the battery reaches the target"
    )
    stopped = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "EnergyLimitReached"
    ]
    # Step 9's three validations: eventType Updated, triggerReason EnergyLimitReached,
    # transactionInfo.chargingState SuspendedEVSE.
    ctx.check(
        "TC_S_105: the charge stops when the battery reaches the maximum",
        bool(stopped)
        and stopped[-1].get("eventType") == "Updated"
        and (stopped[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE",
        f"stopped={stopped[-1] if stopped else None}",
        fr="Part 6 TC_S_105_CS, step 9 tool validations (eventType Updated, triggerReason "
        "EnergyLimitReached, transactionInfo.chargingState SuspendedEVSE)",
    )
    check_station_payloads(ctx, "S105")
