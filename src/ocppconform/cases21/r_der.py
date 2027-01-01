"""OCPP 2.1 block R - DER control.

A DER control is a setting the CSMS installs on the station: a control type, a
priority, an optional start time and duration, and whether it is a default
control or one the CSMS applies now. The station keeps them by controlId, reports
them back, and a control of the same type and default-ness with a higher priority
number supersedes the one it replaces. Block R has no 2.0.1 counterpart: the
whole message family is new in 2.1.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..case import CaseAborted, CaseContext
from ..cases import _common as common
from ..faults import FaultSpec, register
from . import case21
from ._schema_checks import check_csms_payloads, check_station_payloads

BLOCK = "R"


def _ocpp_time(offset_s: float) -> str:
    moment = datetime.now(timezone.utc) + timedelta(seconds=offset_s)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def _control(
    control_id: str,
    *,
    is_default: bool,
    control_type: str = "FixedVar",
    priority: int = 6,
    start_in: float | None = None,
    duration: int | None = None,
    limit: float = 50.0,
) -> dict:
    payload: dict = {
        "controlId": control_id,
        "isDefault": is_default,
        "controlType": control_type,
    }
    # 2.1 carries the priority inside the setting object, and has no top-level priority,
    # duration or startTime: a control takes effect when it is set, and the next one of the
    # same type supersedes it. The schema also makes setpoint and unit required inside the
    # setting, and DERUnitEnum has no watts, so a setpoint is a percentage of a rated value.
    setting: dict = {"priority": priority}
    if start_in is not None:
        # The table writes this as *.startTime: a field of the setting object, next to the
        # priority, not a field of the request.
        setting["startTime"] = _ocpp_time(start_in)
    if duration is not None:
        setting["duration"] = duration
    if control_type == "LimitMaxDischarge":
        setting["pctMaxDischargePower"] = 50.0
        payload["limitMaxDischarge"] = setting
    else:
        setting.update({"setpoint": limit, "unit": "PctMaxW"})
        payload["fixedVar"] = setting
    return payload


async def _clear_all(ctx: CaseContext) -> None:
    """Memory State: no DER controls installed. Clearing what is not held is NotFound."""
    for is_default in (True, False):
        response = await ctx.send("ClearDERControl", {"isDefault": is_default})
        ctx.check(
            f"setup: clearing the {is_default} controls leaves none",
            response.get("status") == "Accepted",
            f"status={response.get('status')}",
            fr="Part 6 TC_R_100_CS, steps 2 and 4 tool validations (ClearDERControlResponse status must "
            "be Accepted), which every block R table repeats as its own first two steps",
        )


@case21(
    id="TC_R_100_CS",
    block=BLOCK,
    title="Configure DER control - Persistent DERControls",
    purpose="A DER control the CSMS installed is still there after the station reboots.",
    requirements="R01.FR.02",
    assertions=(
        "the default control is accepted",
        "the scheduled control is accepted",
        "the reset is accepted",
        "each set is reported again after the reboot, in its own field",
    ),
    fault=FaultSpec(
        name="der_controls_lost_on_reboot_21",
        description="Keeps DER controls in volatile memory and loses them on a reboot.",
        expected_case="TC_R_100_CS",
        expected_check="R100: the True set reports control1 in its own field and omits the other",
        station_switch="der_controls_lost_on_reboot",
    ),
)
async def tc_r_100_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await _clear_all(ctx)
    types = list(ctx.cp.cfg.der_control_types)[:2]
    default = await ctx.send("SetDERControl", _control("control1", is_default=True, control_type=types[0]))
    ctx.check_equal("R100: the default control is accepted", default.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_100_CS, the default control is accepted"
    )
    scheduled = await ctx.send(
        "SetDERControl",
        _control("control2", is_default=False, control_type=types[1], start_in=24 * 3600),
    )
    ctx.check_equal("R100: the scheduled control is accepted", scheduled.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_100_CS, the scheduled control is accepted"
    )
    # Step 9: the table reboots the station with a Reset and requires the answer, then reads
    # the two sets back separately - the default control in the field for its own type, and
    # the other type's field omitted.
    connections_before = ctx.csms.connection_count
    boots_before = len(ctx.cp_calls("BootNotification"))
    reset = await ctx.send("Reset", {"type": "Immediate"})
    ctx.check_equal("R100: the reset is accepted", reset.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_100_CS, the reset is accepted"
    )
    # The table reboots the station here. Wait for it to dial in again before reading the
    # controls back: reading them on the old connection passes against a station that never
    # rebooted, which is exactly what this case is supposed to catch.
    if not await common.rebooted(ctx, boots_before, connections_before=connections_before):
        ctx.fail(
            "R100: the station rebooted after the Reset",
            "no new connection and BootNotification after the reset",
        )
        raise CaseAborted("charge point did not reboot")
    for request_id, is_default, expected in ((10001, True, "control1"), (10002, False, "control2")):
        response = await ctx.send("GetDERControl", {"requestId": request_id, "isDefault": is_default})
        ctx.check_equal(
            f"R100: GetDERControlResponse for the {is_default} set is Accepted", response.get("status"), "Accepted",
            fr="Part 6 (2.1) TC_R_100_CS, GetDERControlResponse for the requested set is Accepted"
        )
        await common.wait_until(
            lambda rid=request_id: any(
                (frame.payload or {}).get("requestId") == rid for frame in ctx.cp_calls("ReportDERControl")
            ),
            timeout=10.0,
        )
        frame = next(
            (
                frame.payload or {}
                for frame in ctx.cp_calls("ReportDERControl")
                if (frame.payload or {}).get("requestId") == request_id
            ),
            {},
        )
        own_field = "fixedVar" if types[0] == "FixedVar" else "limitMaxDischarge"
        other_field = "limitMaxDischarge" if own_field == "fixedVar" else "fixedVar"
        if expected == "control2":
            own_field, other_field = other_field, own_field
        ids = [entry.get("id") for entry in frame.get(own_field) or []]
        ctx.check(
            f"R100: the {is_default} set reports {expected} in its own field and omits the other",
            ids == [expected] and frame.get(other_field) in (None, []),
            f"report={frame}",
            fr="Part 6 TC_R_100_CS, steps 13 and 17 tool validations (the id in the field for its "
            "control type, the other type's field omitted)",
        )
    check_station_payloads(ctx, "R100")


@case21(
    id="TC_R_103_CS",
    block=BLOCK,
    title="Configure DER control - Validations",
    purpose="A control type the station does not support is answered NotSupported, and an unknown control NotFound.",
    requirements="R04.FR.01, R04.FR.30, R04.FR.36, R04.FR.41, R04.FR.42, R04.FR.43",
    assertions=(
        "an unsupported control type is NotSupported on set, get and clear",
        "a control the station does not hold is NotFound",
        "clearing a whole default-ness is Accepted even when it holds nothing",
    ),
    fault=FaultSpec(
        name="der_unsupported_control_accepted_21",
        description="Accepts a DER control type the station does not support.",
        expected_case="TC_R_103_CS",
        expected_check="R103: SetDERControlResponse status is NotSupported",
        station_switch="der_unsupported_control_accepted",
    ),
)
async def tc_r_103_cs_21(ctx: CaseContext) -> None:
    # Table 893 runs every step against the scheduled (isDefault false) set, and steps 9 to 12
    # name a supported control type and an id the station never held. The case follows the
    # table's own isDefault values: a case that cleared the default set instead would pass
    # against a station whose scheduled branch is broken, which is the branch the table tests.
    await common.booted(ctx)
    supported = [
        name
        for name in ("FixedVar", "LimitMaxDischarge")
        if name in ctx.cp.cfg.der_control_types
    ]
    unsupported = next(
        (name for name in ("VoltVar", "WattVar", "FreqDroop") if name not in ctx.cp.cfg.der_control_types),
        "VoltVar",
    )
    set_response = await ctx.send("SetDERControl", _control("control1", is_default=False, control_type=unsupported))
    ctx.check_equal("R103: SetDERControlResponse status is NotSupported", set_response.get("status"), "NotSupported",
        fr="Part 6 (2.1) TC_R_103_CS, SetDERControlResponse status is NotSupported"
    )
    get_response = await ctx.send(
        "GetDERControl", {"requestId": 10301, "isDefault": False, "controlType": unsupported}
    )
    ctx.check_equal("R103: GetDERControlResponse status is NotSupported", get_response.get("status"), "NotSupported",
        fr="Part 6 (2.1) TC_R_103_CS, GetDERControlResponse status is NotSupported"
    )
    clear_response = await ctx.send("ClearDERControl", {"isDefault": False})
    ctx.check_equal("R103: ClearDERControlResponse status is Accepted", clear_response.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_103_CS, ClearDERControlResponse status is Accepted"
    )
    after = await ctx.send(
        "GetDERControl",
        {"requestId": 10302, "isDefault": False, "controlType": supported[0] if supported else "FixedVar"},
    )
    ctx.check_equal("R103: GetDERControlResponse status is NotFound", after.get("status"), "NotFound",
        fr="Part 6 (2.1) TC_R_103_CS, GetDERControlResponse status is NotFound"
    )
    # Step 10: a control type the station does support, cleared while it holds none of them.
    by_type = await ctx.send(
        "ClearDERControl",
        {"isDefault": False, "controlType": supported[1] if len(supported) > 1 else "FixedVar"},
    )
    ctx.check(
        "R103: clearing a supported type it holds nothing of is NotFound",
        by_type.get("status") == "NotFound",
        f"status={by_type.get('status')}",
        fr="Part 6 TC_R_103_CS, step 10 tool validation (ClearDERControlResponse status must be NotFound)",
    )
    # Step 12: an id the station never held.
    missing = await ctx.send("ClearDERControl", {"isDefault": False, "controlId": "12345"})
    ctx.check_equal("R103: clearing a control it does not hold is NotFound", missing.get("status"), "NotFound",
        fr="Part 6 (2.1) TC_R_103_CS, clearing a control it does not hold is NotFound"
    )
    unsupported_clear = await ctx.send("ClearDERControl", {"isDefault": False, "controlType": unsupported})
    ctx.check_equal(
        "R103: clearing an unsupported control type is NotSupported", unsupported_clear.get("status"), "NotSupported",
        fr="Part 6 (2.1) TC_R_103_CS, clearing an unsupported control type is NotSupported"
    )
    check_station_payloads(ctx, "R103")


@case21(
    id="TC_R_104_CS",
    block=BLOCK,
    title="Configure DER control - Superseding future DER control",
    purpose="A new default control supersedes a lower-priority default control of the same type, and says which.",
    requirements="R04.FR.02, R04.FR.03, R04.FR.05, R04.FR.06",
    assertions=(
        "the new control is accepted",
        "the response names the control it superseded",
        "the report shows the old control as superseded and the new one as not",
    ),
    fault=FaultSpec(
        name="der_supersede_not_reported_21",
        description="Installs a superseding control without naming what it superseded.",
        expected_case="TC_R_104_CS",
        expected_check="R104: the response names the control it superseded",
        station_switch="der_supersede_not_reported",
    ),
)
async def tc_r_104_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await _clear_all(ctx)
    first = await ctx.send("SetDERControl", _control("control1", is_default=True, priority=5))
    ctx.check_equal("R104: the first default control is accepted", first.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_104_CS, the first default control is accepted"
    )
    second = await ctx.send("SetDERControl", _control("control2", is_default=True, priority=4))
    ctx.check_equal("R104: the new control is accepted", second.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_104_CS, the new control is accepted"
    )
    ctx.check_equal(
        "R104: the response names the control it superseded", second.get("supersededIds"), ["control1"],
        fr="Part 6 (2.1) TC_R_104_CS, the response names the control it superseded"
    )
    response = await ctx.send("GetDERControl", {"requestId": 10401, "isDefault": True})
    ctx.check_equal("R104: GetDERControlResponse status is Accepted", response.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_104_CS, GetDERControlResponse status is Accepted"
    )
    # The report follows the accepted request; wait for the one that carries this requestId,
    # the way R100 above does, instead of sleeping on it.
    await ctx.wait_until(
        lambda: any(
            (frame.payload or {}).get("requestId") == 10401
            for frame in ctx.cp_calls("ReportDERControl")
        ),
        timeout=10.0,
    )
    entries = [
        entry
        for frame in ctx.cp_calls("ReportDERControl")
        for entry in (frame.payload or {}).get("fixedVar") or []
    ]
    by_id = {entry.get("id"): entry for entry in entries}
    ctx.check(
        "R104: the report shows the old control as superseded and the new one as not",
        by_id.get("control1", {}).get("isSuperseded") is True
        and by_id.get("control2", {}).get("isSuperseded") is False,
        f"entries={entries}",
        fr="Part 6 (2.1) TC_R_104_CS, the report shows the old control as superseded and the new one as not"
    )
    # Steps 13 to 19: the same supersede on the scheduled set. The table sets control3 at
    # priority 5 and control4 at priority 4, both isDefault false, with start times two and
    # four hours out, so neither applies yet - the point is the bookkeeping, not a start.
    third = await ctx.send(
        "SetDERControl", _control("control3", is_default=False, priority=5, start_in=2 * 3600)
    )
    ctx.check_equal(
        "R104: the first scheduled control is accepted",
        third.get("status"),
        "Accepted",
        fr="Part 6 TC_R_104_CS, step 14 tool validation (SetDERControlResponse status must be Accepted)",
    )
    fourth = await ctx.send(
        "SetDERControl", _control("control4", is_default=False, priority=4, start_in=4 * 3600)
    )
    ctx.check_equal(
        "R104: the second scheduled control is accepted",
        fourth.get("status"),
        "Accepted",
        fr="Part 6 TC_R_104_CS, step 16 tool validation (SetDERControlResponse status must be Accepted)",
    )
    ctx.check_equal(
        "R104: the response names the scheduled control it superseded",
        fourth.get("supersededIds"),
        ["control3"],
        fr="Part 6 TC_R_104_CS, step 16 tool validation (supersededIds[0] must be control3)",
    )
    scheduled = await ctx.send("GetDERControl", {"requestId": 10402, "isDefault": False})
    ctx.check_equal(
        "R104: the scheduled controls are reported",
        scheduled.get("status"),
        "Accepted",
        fr="Part 6 TC_R_104_CS, step 18 tool validation (GetDERControlResponse status must be Accepted)",
    )
    await ctx.wait_until(
        lambda: any(
            (frame.payload or {}).get("requestId") == 10402
            for frame in ctx.cp_calls("ReportDERControl")
        ),
        timeout=10.0,
    )
    scheduled_entries = {
        entry.get("id"): entry
        for frame in ctx.cp_calls("ReportDERControl")
        if (frame.payload or {}).get("requestId") == 10402
        for entry in (frame.payload or {}).get("fixedVar") or []
    }
    ctx.check(
        "R104: the report shows the scheduled pair with the right supersede flags",
        scheduled_entries.get("control3", {}).get("isSuperseded") is True
        and scheduled_entries.get("control4", {}).get("isSuperseded") is False
        and scheduled_entries.get("control3", {}).get("isDefault") is False
        and scheduled_entries.get("control4", {}).get("isDefault") is False,
        f"entries={scheduled_entries}",
        fr="Part 6 TC_R_104_CS, step 19 tool validation (control3 isDefault false isSuperseded true, "
        "control4 isDefault false isSuperseded false)",
    )
    check_station_payloads(ctx, "R104")


DER_VARIABLES = (
    "MaxW",
    "OverExcitedW",
    "OverExcitedPF",
    "UnderExcitedW",
    "UnderExcitedPF",
    "MaxVA",
    "MaxVar",
    "MaxVarNeg",
    "MaxChargeRateW",
    "MaxChargeRateVA",
    "ModesSupported",
    "InverterManufacturer",
    "InverterModel",
    "InverterSwVersion",
    "InverterHwVersion",
    "ReactiveSusceptance",
)


def _start_stop(ctx: CaseContext) -> list[dict]:
    return [frame.payload or {} for frame in ctx.cp_calls("NotifyDERStartStop")]


@case21(
    id="TC_R_105_CS",
    block=BLOCK,
    title="Configure DER control - Superseding active DER control",
    purpose="A running control is superseded by a higher-priority one, and the station reports both start and stop.",
    requirements="R04.FR.06, R04.FR.21, R04.FR.22",
    assertions=(
        "the first control starts and is reported as started",
        "the second control starts and names the control it superseded",
        "the second control is reported stopped when its duration ends",
    ),
    fault=FaultSpec(
        name="der_start_not_notified_21",
        description="Applies a DER control without telling the CSMS it started.",
        expected_case="TC_R_105_CS",
        expected_check="R105: the first control starts and is reported as started",
        station_switch="der_start_not_notified",
    ),
    timeout=300.0,
)
async def tc_r_105_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await _clear_all(ctx)
    # Table 895 times this case: control1 runs for 300s, control2 starts 60s in and runs for
    # 60s, so step 13 - control2 ends and names control1 as superseded - lands about 120s
    # after the start. The case waits for those moments. The earlier version asserted that
    # the superseded control was reported stopped, which is not what step 13 says, and it
    # passed while the station never ended a control on time at all.
    first = await ctx.send(
        "SetDERControl", _control("control1", is_default=False, priority=6, start_in=0, duration=300)
    )
    ctx.check_equal("R105: the first control is accepted", first.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_105_CS, the first control is accepted"
    )
    await common.wait_until(
        lambda: any(p.get("controlId") == "control1" and p.get("started") is True for p in _start_stop(ctx)),
        timeout=30.0,
    )
    ctx.check(
        "R105: the first control starts and is reported as started",
        any(p.get("controlId") == "control1" and p.get("started") is True for p in _start_stop(ctx)),
        f"notifications={_start_stop(ctx)}",
        fr="Part 6 (2.1) TC_R_105_CS, the first control starts and is reported as started"
    )
    second = await ctx.send(
        "SetDERControl", _control("control2", is_default=False, priority=5, start_in=60, duration=60)
    )
    ctx.check_equal("R105: the second control is accepted", second.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_105_CS, the second control is accepted"
    )
    await common.wait_until(
        lambda: any(p.get("controlId") == "control2" and p.get("started") is True for p in _start_stop(ctx)),
        timeout=90.0,
    )
    notifications = _start_stop(ctx)
    ctx.check(
        "R105: the second control starts and names the control it superseded",
        any(
            p.get("controlId") == "control2" and p.get("started") is True and p.get("supersededIds") == ["control1"]
            for p in notifications
        ),
        f"notifications={notifications}",
        fr="Part 6 (2.1) TC_R_105_CS, the second control starts and names the control it superseded"
    )
    await common.wait_until(
        lambda: any(p.get("controlId") == "control2" and p.get("started") is False for p in _start_stop(ctx)),
        timeout=120.0,
    )
    ended = _start_stop(ctx)
    ctx.check(
        "R105: the second control is reported stopped when its duration ends",
        any(
            p.get("controlId") == "control2"
            and p.get("started") is False
            and p.get("supersededIds") == ["control1"]
            for p in ended
        ),
        f"notifications={ended}",
        fr="Part 6 TC_R_105_CS, step 13 tool validations (controlId control2, started false, "
        "supersededIds control1)",
    )
    check_station_payloads(ctx, "R105")


@case21(
    id="TC_R_106_CS",
    block=BLOCK,
    title="Configure DER control - Active DER control supersedes new DER control",
    purpose="A running control with a higher priority number supersedes a new one instead of being replaced by it.",
    requirements="R04.FR.06, R04.FR.20, R04.FR.22",
    assertions=(
        "the running control starts",
        "the new control is the one reported as superseded",
        "the report shows the running control active and the new one superseded",
        "the running control is reported stopped when its duration ends",
    ),
    fault=FaultSpec(
        name="der_active_superseded_by_new_21",
        description="Lets a lower-priority control replace the one that is running.",
        expected_case="TC_R_106_CS",
        expected_check="R106: the new control is the one reported as superseded",
        station_switch="der_active_superseded_by_new",
    ),
    timeout=180.0,
)
async def tc_r_106_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await _clear_all(ctx)
    # Table 896: control1 runs 60s from now, control2 is offered 20s in with a 7200s duration
    # and the weaker priority value, so control2 is the one superseded and control1 ends on
    # its own duration at step 15 - the notification the case never asserted.
    first = await ctx.send(
        "SetDERControl", _control("control1", is_default=False, priority=5, start_in=0, duration=60)
    )
    ctx.check_equal("R106: the first control is accepted", first.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_106_CS, the first control is accepted"
    )
    await common.wait_until(
        lambda: any(p.get("controlId") == "control1" and p.get("started") is True for p in _start_stop(ctx)),
        timeout=30.0,
    )
    ctx.check(
        "R106: the running control starts",
        any(p.get("controlId") == "control1" and p.get("started") is True for p in _start_stop(ctx)),
        f"notifications={_start_stop(ctx)}",
        fr="Part 6 (2.1) TC_R_106_CS, the running control starts"
    )
    second = await ctx.send(
        "SetDERControl", _control("control2", is_default=False, priority=6, start_in=20, duration=7200)
    )
    ctx.check_equal("R106: the new control is accepted", second.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_106_CS, the new control is accepted"
    )
    ctx.check_equal(
        "R106: the new control is the one reported as superseded", second.get("supersededIds"), ["control2"],
        fr="Part 6 (2.1) TC_R_106_CS, the new control is the one reported as superseded"
    )
    await ctx.settle(0.3)
    response = await ctx.send("GetDERControl", {"requestId": 10601, "isDefault": False})
    ctx.check_equal("R106: GetDERControlResponse status is Accepted", response.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_106_CS, GetDERControlResponse status is Accepted"
    )
    await ctx.settle(0.4)
    entries = {
        entry.get("id"): entry
        for frame in ctx.cp_calls("ReportDERControl")
        for entry in (frame.payload or {}).get("fixedVar") or []
    }
    ctx.check(
        "R106: the report shows the running control active and the new one superseded",
        entries.get("control1", {}).get("isSuperseded") is False
        and entries.get("control2", {}).get("isSuperseded") is True,
        f"entries={entries}",
        fr="Part 6 (2.1) TC_R_106_CS, the report shows the running control active and the new one superseded"
    )
    # Step 15: control1 ends when its own duration runs out, and the station says so.
    await common.wait_until(
        lambda: any(p.get("controlId") == "control1" and p.get("started") is False for p in _start_stop(ctx)),
        timeout=120.0,
    )
    ctx.check(
        "R106: the running control is reported stopped when its duration ends",
        any(p.get("controlId") == "control1" and p.get("started") is False for p in _start_stop(ctx)),
        f"notifications={_start_stop(ctx)}",
        fr="Part 6 TC_R_106_CS, step 15 tool validation (controlId control1, started false)",
    )
    check_station_payloads(ctx, "R106")


def _report_fields(ctx: CaseContext, request_id: int) -> dict:
    """The ReportDERControl for one requestId, as {field: [ids]}."""
    for frame in ctx.cp_calls("ReportDERControl"):
        payload = frame.payload or {}
        if payload.get("requestId") != request_id:
            continue
        return {
            field: [entry.get("id") for entry in payload.get(field) or []]
            for field in ("fixedVar", "limitMaxDischarge")
            if payload.get(field) is not None
        }
    return {}


@case21(
    id="TC_R_102_CS",
    block=BLOCK,
    title="Configure DER control - Clearing controlTypes",
    purpose="Clearing one control type removes only that type, and the report omits its field.",
    requirements="R04.FR.02, R04.FR.05, R04.FR.30, R04.FR.37, R04.FR.41, R04.FR.42, R04.FR.44",
    assertions=(
        "an empty station answers NotFound",
        "both default controls are accepted",
        "clearing one control type is Accepted",
        "the report omits the cleared type and keeps the other",
        "the scheduled controls of both types are still reported",
    ),
    fault=FaultSpec(
        name="der_clear_keeps_controls_21",
        description="Answers ClearDERControl with Accepted and keeps the controls.",
        expected_case="TC_R_102_CS",
        expected_check="R102: the report omits the cleared type and keeps the other",
        station_switch="der_clear_keeps_controls",
    ),
)
async def tc_r_102_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await _clear_all(ctx)
    empty = await ctx.send("GetDERControl", {"requestId": 10200})
    ctx.check_equal("R102: an empty station answers NotFound", empty.get("status"), "NotFound",
        fr="Part 6 (2.1) TC_R_102_CS, an empty station answers NotFound"
    )
    for control_id, control_type in (("control1", "FixedVar"), ("control2", "LimitMaxDischarge")):
        response = await ctx.send(
            "SetDERControl", _control(control_id, is_default=True, control_type=control_type)
        )
        ctx.check_equal(f"R102: {control_id} is accepted", response.get("status"), "Accepted",
            fr="Part 6 (2.1) TC_R_102_CS, is accepted"
        )
    for control_id, control_type in (("control3", "FixedVar"), ("control4", "LimitMaxDischarge")):
        response = await ctx.send(
            "SetDERControl", _control(control_id, is_default=False, control_type=control_type, start_in=24 * 3600)
        )
        ctx.check_equal(f"R102: {control_id} is accepted", response.get("status"), "Accepted",
            fr="Part 6 (2.1) TC_R_102_CS, is accepted"
        )
    cleared = await ctx.send("ClearDERControl", {"isDefault": True, "controlType": "FixedVar"})
    ctx.check_equal("R102: clearing one control type is Accepted", cleared.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_102_CS, clearing one control type is Accepted"
    )
    defaults = await ctx.send("GetDERControl", {"requestId": 10201, "isDefault": True})
    ctx.check_equal("R102: the default controls are reported", defaults.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_102_CS, the default controls are reported"
    )
    await ctx.settle(0.4)
    fields = _report_fields(ctx, 10201)
    ctx.check(
        "R102: the report omits the cleared type and keeps the other",
        "fixedVar" not in fields and fields.get("limitMaxDischarge") == ["control2"],
        f"fields={fields}",
        fr="Part 6 (2.1) TC_R_102_CS, the report omits the cleared type and keeps the other"
    )
    scheduled = await ctx.send("GetDERControl", {"requestId": 10202, "isDefault": False})
    ctx.check_equal("R102: the scheduled controls are reported", scheduled.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_102_CS, the scheduled controls are reported"
    )
    await ctx.settle(0.4)
    scheduled_fields = _report_fields(ctx, 10202)
    ctx.check(
        "R102: the scheduled controls of both types are still reported",
        scheduled_fields.get("fixedVar") == ["control3"]
        and scheduled_fields.get("limitMaxDischarge") == ["control4"],
        f"fields={scheduled_fields}",
        fr="Part 6 (2.1) TC_R_102_CS, the scheduled controls of both types are still reported"
    )
    check_station_payloads(ctx, "R102")


@case21(
    id="TC_R_108_CS",
    block=BLOCK,
    title="Charging station reporting a DER event",
    purpose="While a DER control applies the station reports a grid event, and reports the alarm ended when the control is cleared.",
    requirements="R05.FR.01, R05.FR.02, R05.FR.03, R05.FR.04",
    assertions=(
        "each control is accepted",
        "the station reports a grid event for each control type it holds",
        "the alarm is reported ended for the type that was cleared",
    ),
    fault=FaultSpec(
        name="der_alarm_missing_21",
        description="Applies a DER control without reporting the grid event it sees.",
        expected_case="TC_R_108_CS",
        expected_check="R108: the station reports a grid event for control type FixedVar",
        station_switch="der_alarm_missing",
    ),
)
async def tc_r_108_cs_21(ctx: CaseContext) -> None:
    # Table 897: one alarm per control type while the control applies, each with the type it
    # belongs to, a gridEventFault, alarmEnded false or absent and the current timestamp; then
    # alarmEnded true for the type when its control is cleared. The case set one control and
    # looked only for "an alarm" and "an ended alarm", so a station that reported one type and
    # never named the other passed it.
    def _recent(payload: dict) -> bool:
        stamp = payload.get("timestamp")
        if not isinstance(stamp, str):
            return False
        try:
            moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            return False
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return abs((datetime.now(timezone.utc) - moment).total_seconds()) <= 120

    def _alarms(control_type: str, *, ended: bool) -> list[dict]:
        return [
            alarm
            for alarm in [frame.payload or {} for frame in ctx.cp_calls("NotifyDERAlarm")]
            if alarm.get("controlType") == control_type
            and bool(alarm.get("alarmEnded")) is ended
            and alarm.get("gridEventFault")
        ]

    await common.booted(ctx)
    await _clear_all(ctx)
    types = list(ctx.cp.cfg.der_control_types)[:2]
    for index, control_type in enumerate(types, start=1):
        response = await ctx.send(
            "SetDERControl", _control(f"control{index}", is_default=False, priority=6, control_type=control_type)
        )
        ctx.check_equal(f"R108: control{index} of type {control_type} is accepted", response.get("status"), "Accepted",
            fr="Part 6 (2.1) TC_R_108_CS, control of the requested type is accepted"
        )
        await common.wait_until(lambda t=control_type: bool(_alarms(t, ended=False)), timeout=10.0)
        started = _alarms(control_type, ended=False)
        ctx.check(
            f"R108: the station reports a grid event for control type {control_type}",
            bool(started) and _recent(started[-1]),
            f"alarms={started}",
            fr="Part 6 TC_R_108_CS, steps 3 and 7 tool validations (controlType, gridEventFault, "
            "alarmEnded false or absent, timestamp is the current time)",
        )
    cleared = await ctx.send("ClearDERControl", {"isDefault": False})
    ctx.check_equal("R108: the clear is accepted", cleared.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_R_108_CS, the clear is accepted"
    )
    await common.wait_until(lambda: bool(_alarms(types[-1], ended=True)), timeout=10.0)
    ended = _alarms(types[-1], ended=True)
    ctx.check(
        "R108: the alarm is reported ended for the type that was cleared",
        bool(ended) and _recent(ended[-1]),
        f"alarms={[frame.payload for frame in ctx.cp_calls('NotifyDERAlarm')]}",
        fr="Part 6 TC_R_108_CS, step 11 tool validation (controlType, gridEventFault, alarmEnded true, "
        "timestamp is the current time)",
    )
    check_station_payloads(ctx, "R108")


#: The configuration variables Part 6 TC_R_101_CS requires the station to report for the
#: DCDERCtrlr component, in the document's order.
_R101_VARIABLES = (
    "MaxW",
    "OverExcitedW",
    "OverExcitedPF",
    "UnderExcitedW",
    "UnderExcitedPF",
    "MaxVA",
    "MaxVar",
    "MaxVarNeg",
    "MaxChargeRateW",
    "MaxChargeRateVA",
    "ModesSupported",
    "InverterManufacturer",
    "InverterModel",
    "InverterSwVersion",
    "InverterHwVersion",
    "ReactiveSusceptance",
)


@case21(
    id="TC_R_101_CS",
    block=BLOCK,
    title="Configure DER control - Device model",
    purpose=(
        "The station reports every mandatory configuration variable of the DCDERCtrlr component, each "
        "with a value and as an actual (not a default) reading."
    ),
    requirements="R01.FR.01",
    preconditions="the station supports DER control and is a DC charging station",
    assertions=(
        "each DCDERCtrlr variable is answered Accepted",
        "each answer names the DCDERCtrlr component and the variable that was asked for",
        "each answer is of attributeType Actual",
        "each answer carries a value",
    ),
    fault=FaultSpec(
        name="der_variable_value_missing_21",
        description="Answers GetVariables for DCDERCtrlr without the value it was asked for.",
        expected_case="TC_R_101_CS",
        expected_check="TC_R_101: DCDERCtrlr.MaxW is reported as Actual with a value",
        station_switch="der_variable_value_missing",
    ),
    notes=(
        "The document repeats steps 1 and 2 once per variable in its list; the case asks for one "
        "variable per request, in the document's order, so a station that answers the first one and "
        "then stops is caught by the variable it stopped at rather than by a count."
    ),
)
async def tc_r_101_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    for name in _R101_VARIABLES:
        response = await ctx.send(
            "GetVariables",
            {"getVariableData": [{"component": {"name": "DCDERCtrlr"}, "variable": {"name": name}}]},
        )
        results = (response or {}).get("getVariableResult") or []
        first = results[0] if results else {}
        ctx.check(
            f"TC_R_101: DCDERCtrlr.{name} is reported as Actual with a value",
            (first.get("attributeStatus") == "Accepted")
            and ((first.get("component") or {}).get("name") == "DCDERCtrlr")
            and ((first.get("variable") or {}).get("name") == name)
            and first.get("attributeType") == "Actual"
            and first.get("attributeValue") is not None,
            f"result={first}",
            fr="Part 6 TC_R_101_CS, step 2 tool validation (attributeStatus Accepted, "
            f"component.name DCDERCtrlr, variable.name {name}, attributeType Actual, "
            "attributeValue not omitted)",
        )


register(
    FaultSpec(
        name="queued_frame_dropped_21",
        description=(
            "Queues every frame the station sends and loses it on the flush, so the frame the case "
            "waits for never reaches the CSMS."
        ),
        expected_case="TC_R_100_CS",
        expected_check="Booted: BootNotificationRequest was sent",
        station_switch="queued_frame_dropped",
        protocol="2.1",
    )
)


register(
    FaultSpec(
        name="reset_no_reboot_21",
        description=(
            "Accepts the Reset and never reboots. The persistence cases read the controls back after "
            "the reboot, so a station that skips it has to fail them rather than answer from the "
            "connection it never left."
        ),
        expected_case="TC_R_100_CS",
        expected_check="R100: the station rebooted after the Reset",
        station_switch="reset_no_reboot",
        protocol="2.1",
    )
)


register(
    FaultSpec(
        name="reconnect_target_gone_21",
        description=(
            "Reboots the station onto an address nothing listens on, so the reconnect after a Reset "
            "cannot succeed. The reboot cases must fail on the wait, not read state from the "
            "connection they never left."
        ),
        expected_case="TC_R_100_CS",
        expected_check="Rebooted: the charge point dialled in again after the reset",
        station_switch="reconnect_target_gone",
        protocol="2.1",
    )
)
