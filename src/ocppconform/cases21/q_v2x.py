"""OCPP 2.1 block Q - bidirectional power transfer (V2X).

V2X is the part of 2.1 that 2.0.1 does not have at all: the station can discharge
as well as charge, the EV asks for an energy transfer type that says so, and the
charging schedule carries an operation mode (CentralSetpoint and the other
dynamic modes) instead of a plain limit. The cases here are the mandatory block
Q and the V2X side of block K.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

from ..case import CaseContext
from ..cp import utc_now
from ..cases import _common as common
from ..faults import FaultSpec
from . import _v2x, case21
from ._schema_checks import check_station_payloads

BLOCK = "Q"


@case21(
    id="TC_K_101_CS",
    block="K",
    title="Set Charging Profile - Change operation mode",
    purpose="A profile that changes the operation mode reaches the CSMS on the running transaction.",
    requirements="K01.FR.110",
    preconditions="V2XChargingCtrlr.SupportedOperationModes holds more than one mode",
    assertions=(
        "SetChargingProfileResponse status is Accepted",
        "a TransactionEvent Updated follows with triggerReason OperationModeChanged",
        "transactionInfo.operationMode carries the new mode",
    ),
    fault=FaultSpec(
        name="operation_mode_change_not_reported_21",
        description="Changes the operation mode without telling the CSMS.",
        expected_case="TC_K_101_CS",
        expected_check="K101: a TransactionEvent Updated follows with triggerReason OperationModeChanged",
        station_switch="operation_mode_change_not_reported",
    ),
)
async def tc_k_101_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    seen = len(ctx.payloads("TransactionEvent"))
    response = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": {
                "id": 101,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxProfile",
                "chargingProfileKind": "Relative",
                "transactionId": common.running_transaction(ctx).transaction_id,
                "chargingSchedule": [{
                    "id": 1,
                    "chargingRateUnit": "A",
                    "chargingSchedulePeriod": [
                        {"startPeriod": 0, "limit": 6.0, "numberPhases": 3, "operationMode": "CentralSetpoint"}
                    ],
                }],
            },
        },
    )
    ctx.check_equal("K101: SetChargingProfileResponse status is Accepted", response.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_K_101_CS, SetChargingProfileResponse status is Accepted"
    )
    await ctx.settle(0.4)
    updates = [
        payload
        for payload in ctx.payloads("TransactionEvent")[seen:]
        if payload.get("triggerReason") == "OperationModeChanged"
    ]
    ctx.check(
        "K101: a TransactionEvent Updated follows with triggerReason OperationModeChanged",
        bool(updates) and all(payload.get("eventType") == "Updated" for payload in updates),
        f"events={[(p.get('eventType'), p.get('triggerReason')) for p in ctx.payloads('TransactionEvent')[seen:]]}",
        fr="Part 6 (2.1) TC_K_101_CS, a TransactionEvent Updated follows with triggerReason OperationModeChanged"
    )
    ctx.check_equal(
        "K101: transactionInfo.operationMode carries the new mode",
        (updates[0].get("transactionInfo") or {}).get("operationMode") if updates else None,
        "CentralSetpoint",
        fr="Part 6 (2.1) TC_K_101_CS, transactionInfo.operationMode carries the new mode"
    )
    check_station_payloads(ctx, "tc_k_101_cs_21")


@case21(
    id="TC_Q_100_CS",
    block=BLOCK,
    title="V2X Authorisation - ISO15118-20 - V2X Tx Measurands defined",
    purpose="A V2X session announces the EV's charging needs and reports the V2X measurands on every transaction event.",
    requirements="Q01.FR.33, Q01.FR.34, Q01.FR.35",
    preconditions="V2XChargingCtrlr.SupportedOperationModes contains CentralSetpoint",
    assertions=(
        "the station announces the V2X charging needs before the transaction starts",
        "the Started event carries the configured V2X measurands and the imported energy",
        "the Updated event carries the configured V2X measurands and the imported energy",
        "the Ended event carries the configured V2X measurands and the imported energy",
    ),
    fault=FaultSpec(
        name="v2x_measurands_missing_21",
        description="Reports a V2X transaction without the V2X measurands.",
        expected_case="TC_Q_100_CS",
        expected_check="Q100: the Started event carries the configured V2X measurands and the imported energy",
        station_switch="v2x_measurands_missing",
    ),
    configure=lambda config: replace(config, v2x_session=True),
)
async def tc_q_100_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    needs = ctx.payloads("NotifyEVChargingNeeds")
    charging_needs = (needs[0].get("chargingNeeds") if needs else {}) or {}
    # Table 420 step 1: evseId, a bidirectional requestedEnergyTransfer (AC_BPT or DC_BPT),
    # an availableEnergyTransfer carrying the AC pair or the DC pair, DynamicControl and both
    # powers. The case required DC_BPT specifically and read neither evseId nor the available
    # list, so a station offering AC_BPT would have failed a check the table does not make.
    available = set(charging_needs.get("availableEnergyTransfer") or [])
    ctx.check(
        "Q100: the station announces the V2X charging needs before the transaction starts",
        bool(needs)
        and charging_needs.get("requestedEnergyTransfer") in ("AC_BPT", "DC_BPT")
        and (
            {"AC_single_phase", "AC_BPT"}.issubset(available)
            or {"DC", "DC_BPT"}.issubset(available)
        )
        and charging_needs.get("controlMode") == "DynamicControl"
        and _v2x.powers_match(ctx, charging_needs.get("v2xChargingParameters")),
        f"needs={needs}",
        fr="Part 6 TC_Q_100_CS, step 1 tool validation (evseId, requestedEnergyTransfer AC_BPT or "
        "DC_BPT, availableEnergyTransfer the AC pair or the DC pair, controlMode DynamicControl, "
        "both V2X powers)",
    )
    ctx.check_equal(
        "Q100: the needs name the configured EVSE",
        (needs[0] if needs else {}).get("evseId"),
        ctx.cp.cfg.evse_id,
        fr="Part 6 TC_Q_100_CS, step 1 tool validation (evseId must be <Configured evseId>)",
    )

    def measurands(event_type: str) -> set[str]:
        found = set()
        for payload in ctx.payloads("TransactionEvent"):
            if payload.get("eventType") != event_type:
                continue
            for meter in payload.get("meterValue") or []:
                for sampled in meter.get("sampledValue") or []:
                    if sampled.get("measurand"):
                        found.add(sampled["measurand"])
        return found

    for event_type, configured in (
        ("Started", ctx.cp.cfg.v2x_measurands_started),
        ("Updated", ctx.cp.cfg.v2x_measurands_updated),
        ("Ended", ctx.cp.cfg.v2x_measurands_ended),
    ):
        if event_type == "Updated":
            # The transaction already reported an update when it started charging.
            await ctx.settle(0.3)
        elif event_type == "Ended":
            await common.stop_authorized(ctx)
            await ctx.settle(0.4)
        seen = measurands(event_type)
        ctx.check(
            f"Q100: the {event_type} event carries the configured V2X measurands and the imported energy",
            set(configured) <= seen and "Energy.Active.Import.Register" in seen,
            f"measurands={sorted(seen)} configured={configured}",
            fr="Part 6 (2.1) TC_Q_100_CS, the charging event carries the configured V2X measurands and the imported energy"
        )
    check_station_payloads(ctx, "tc_q_100_cs_21")


def _schedule(profile: dict) -> dict:
    """The first charging schedule of a reported profile.

    OCPP 2.1 made ChargingProfileType.chargingSchedule an array, so a report carries a list
    where 2.0.1 carried one object. The assertions below are about the schedule's contents,
    so they read the first one either way.
    """
    schedule = profile.get("chargingSchedule")
    if isinstance(schedule, list):
        return schedule[0] if schedule else {}
    return schedule or {}


def _moment(stamp) -> datetime | None:
    """A reported dynUpdateTime as an instant, or None when it is absent or unreadable."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None


def _near(stamp, moment: datetime, tolerance: float = 5.0) -> bool:
    """Whether a reported time is the moment it should be, within Max Time Deviation."""
    instant = _moment(stamp)
    return instant is not None and abs((instant - moment).total_seconds()) <= tolerance


def _reported_profile(ctx: CaseContext, request_id: int) -> dict:
    for frame in ctx.cp_calls("ReportChargingProfiles"):
        payload = frame.payload or {}
        if payload.get("requestId") != request_id:
            continue
        for profile in payload.get("chargingProfile") or []:
            return profile
    return {}


@case21(
    id="TC_Q_109_CS",
    block=BLOCK,
    title="Central dynamic schedule control with setpoint - push",
    purpose="A dynamic schedule records when its limits were last updated, and an update moves that time.",
    requirements="K28.FR.05, K28.FR.06, K28.FR.09",
    preconditions="the station runs a transaction with a dynamic schedule",
    assertions=(
        "the dynamic profile is accepted",
        "the report carries the time the profile was set",
        "the update is accepted",
        "the report carries the later update time",
    ),
    fault=FaultSpec(
        name="dyn_update_time_not_reported_21",
        description="Never records when a dynamic schedule's limits were updated.",
        expected_case="TC_Q_109_CS",
        expected_check="Q109: the report carries the later update time",
        station_switch="dyn_update_time_not_reported",
    ),
    configure=lambda config: replace(config, v2x_session=True),
)
async def tc_q_109_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    # Table 420 step 1: profile id 123, ChargingStationMaxProfile, kind Dynamic, the configured
    # rate unit and one period at startPeriod 0 with 8 * <limit multiplier>. The multiplier is 1
    # in this configuration, as in Q_110's 6 * <limit multiplier>.
    set_sent = datetime.now(timezone.utc)
    set_response = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": 0,
            "chargingProfile": {
                "id": 123,
                "stackLevel": 0,
                "chargingProfilePurpose": "ChargingStationMaxProfile",
                "chargingProfileKind": "Dynamic",
                "chargingSchedule": [{
                    "id": 123,
                    "chargingRateUnit": "A",
                    "chargingSchedulePeriod": [
                        {"startPeriod": 0, "limit": 8.0, "numberPhases": 3}
                    ],
                }],
            },
        },
    )
    ctx.check_equal("Q109: the dynamic profile is accepted", set_response.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_109_CS, the dynamic profile is accepted"
    )
    first = await ctx.send("GetChargingProfiles", {"requestId": 10901, "chargingProfile": {"chargingProfileId": [123]}})
    ctx.check_equal("Q109: the profile is reported", first.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_109_CS, the profile is reported"
    )
    await ctx.settle(0.4)
    first_profile = _reported_profile(ctx, 10901)
    first_time = first_profile.get("dynUpdateTime")
    ctx.check(
        "Q109: the report carries the time the profile was set",
        _near(first_time, set_sent, 2.0),
        f"profile={first_profile} sent={set_sent.isoformat()}",
        fr="Part 6 TC_Q_109_CS, step 5 tool validation (dynUpdateTime must be the date/time the "
        "SetChargingProfileRequest of step 1 was sent)",
    )
    # Long enough that the update time and the set time are far apart compared with the
    # tolerance the checks below allow, so a station that keeps reporting the set time is caught.
    await ctx.settle(2.6)
    update_sent = datetime.now(timezone.utc)
    update = await ctx.send(
        "UpdateDynamicSchedule", {"chargingProfileId": 123, "scheduleUpdate": {"limit": 6.0}}
    )
    ctx.check_equal("Q109: the update is accepted", update.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_109_CS, the update is accepted"
    )
    second = await ctx.send("GetChargingProfiles", {"requestId": 10902, "chargingProfile": {"chargingProfileId": [123]}})
    ctx.check_equal("Q109: the profile is reported again", second.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_109_CS, the profile is reported again"
    )
    await ctx.settle(0.4)
    second_profile = _reported_profile(ctx, 10902)
    second_time = second_profile.get("dynUpdateTime")
    ctx.check(
        "Q109: the report carries the later update time",
        _near(second_time, update_sent, 2.0) and _near(first_time, set_sent, 2.0),
        f"first={first_time} second={second_time} update_sent={update_sent.isoformat()}",
        fr="Part 6 TC_Q_109_CS, step 11 tool validation (dynUpdateTime must be the date/time the "
        "UpdateDynamicScheduleRequest of step 7 was sent)",
    )
    check_station_payloads(ctx, "tc_q_109_cs_21")


def _v2x_profile(
    profile_id: int,
    stack_level: int,
    setpoint: float,
    *,
    max_offline: int | None = None,
    invalid_after: bool = True,
) -> dict:
    profile: dict = {
        "id": profile_id,
        "stackLevel": stack_level,
        "chargingProfilePurpose": "TxDefaultProfile",
        "chargingProfileKind": "Absolute",
        "chargingSchedule": [{
            "id": 1,
            "chargingRateUnit": "A",
            "chargingSchedulePeriod": [
                {"startPeriod": 0, "setpoint": setpoint, "numberPhases": 3, "operationMode": "CentralSetpoint"}
            ],
        }],
    }
    if max_offline is not None:
        profile["maxOfflineDuration"] = max_offline
        profile["invalidAfterOfflineDuration"] = invalid_after
    return profile


@case21(
    id="TC_Q_128_CS",
    block=BLOCK,
    title="Going offline during V2X operation - invalidAfterOfflineDuration = true",
    purpose=(
        "A V2X schedule reports its setpoint, and a profile that may not outlive an offline period "
        "stops applying once the station was offline longer than its maxOfflineDuration."
    ),
    requirements="K01.FR.101, K01.FR.102, K01.FR.103",
    preconditions="the station offers V2X and runs a transaction",
    notes=(
        "Limitation, recorded here so it travels with the case: Table 873 fixes stackLevel 0 at "
        "setpoint -6 * <limit multiplier> and stackLevel 1 at -7 * <limit multiplier>, and the "
        "multiplier is one value for the run, so the two setpoints can never disagree about which "
        "rule is in force. 'The higher stack level wins' and 'the lowest setpoint of all profiles "
        "wins' both produce -7, so this case proves neither. The stack-precedence rule is proven "
        "by TC_K_40_CS and TC_K_41_CS, whose tables put the higher stack level at the less "
        "restrictive value. Do not read this case's green as evidence that precedence is verified."
    ),
    assertions=(
        "the station announces the V2X charging needs",
        "both V2X profiles are accepted",
        "the composite schedule reports the stackLevel 1 profile's setpoint while it is valid",
        "the composite schedule falls back once the offline period passed maxOfflineDuration",
    ),
    fault=FaultSpec(
        name="v2x_setpoint_not_reported_21",
        description="Reports a limit where a V2X schedule asks for a setpoint.",
        expected_case="TC_Q_128_CS",
        expected_check="Q128: the composite schedule reports the stackLevel 1 profile's setpoint while it is valid",
        station_switch="v2x_setpoint_not_reported",
    ),
    configure=lambda config: replace(config, v2x_session=True),
)
async def tc_q_128_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    evse_id = ctx.cp.cfg.evse_id
    needs = ctx.payloads("NotifyEVChargingNeeds")
    first_message = (needs[0] if needs else {}) or {}
    # 2.1 carries the needs under chargingNeeds; the flat form is what older documents show.
    first_needs = first_message.get("chargingNeeds") or first_message
    # Table 873 step 1: the configured EVSE, a bidirectional energy transfer and DynamicControl.
    # The document also names the maximum charge and discharge power the rig asks for; those are
    # this rig's configuration rather than something the station chooses, so they are not asserted.
    ctx.check(
        "Q128: the station announces the V2X charging needs",
        bool(needs)
        and first_message.get("evseId") == evse_id
        and first_needs.get("requestedEnergyTransfer") in ("AC_BPT", "DC_BPT")
        and first_needs.get("controlMode") == "DynamicControl",
        f"needs={needs}",
        fr="Part 6 TC_Q_128_CS, step 1 tool validation (evseId, requestedEnergyTransfer AC_BPT or "
        "DC_BPT, controlMode DynamicControl)",
    )

    async def install(profile: dict) -> None:
        response = await ctx.send("SetChargingProfile", {"evseId": 0, "chargingProfile": profile})
        ctx.check_equal(
            f"Q128: profile {profile['id']} at stack level {profile['stackLevel']} is accepted",
            response.get("status"),
            "Accepted",
            fr="Part 6 TC_Q_128_CS, step 4 or 6 tool validation (status must be Accepted)",
        )

    await install(_v2x_profile(1, 0, -6.0))
    await install(_v2x_profile(2, 1, -7.0, max_offline=2))

    async def composite() -> tuple[dict, dict]:
        response = await ctx.send(
            "GetCompositeSchedule", {"evseId": evse_id, "duration": 900, "chargingRateUnit": "A"}
        )
        periods = (response.get("schedule") or {}).get("chargingSchedulePeriod") or []
        return response, (periods[0] if periods else {})

    listener = ctx.csms.listeners[0]

    async def offline_for(seconds: float) -> None:
        before = ctx.csms.connection_count
        await ctx.csms.go_away(listener)
        await ctx.settle(0.2)
        waited = 0.0
        while waited < seconds:
            await ctx.settle(0.2)
            waited += 0.2
        await ctx.csms.come_back(listener)
        try:
            await ctx.csms.wait_for_cp(timeout=10.0, after=before)
        except Exception:  # noqa: BLE001
            pass
        await ctx.settle(0.5)

    async def check_after_offline(label: str, wanted: float, fr: str) -> None:
        response, period = await composite()
        ctx.check(
            label,
            response.get("status") == "Accepted"
            and (response.get("schedule") or {}).get("chargingRateUnit") == "A"
            and period.get("startPeriod") == 0
            and period.get("setpoint") == wanted,
            f"response={response}",
            fr=fr,
        )

    # Round 1: offline for less than maxOfflineDuration, so the higher stack level still applies.
    await offline_for(0.4)
    await check_after_offline(
        "Q128: the composite schedule reports the stackLevel 1 profile's setpoint while it is valid",
        -7.0,
        "Part 6 TC_Q_128_CS, step 14 tool validation (status Accepted, chargingRateUnit, "
        "startPeriod 0, setpoint -7 * <limit multiplier>)",
    )
    # Round 2: offline for longer than maxOfflineDuration, so the profile underneath takes over.
    await offline_for(2.4)
    await check_after_offline(
        "Q128: the composite schedule falls back once the offline period passed maxOfflineDuration",
        -6.0,
        "Part 6 TC_Q_128_CS, step 19 tool validation (status Accepted, chargingRateUnit, "
        "startPeriod 0, setpoint -6 * <limit multiplier>)",
    )
    # Round 3: the same profile, this time allowed to outlive an offline period.
    await install(_v2x_profile(2, 1, -8.0, max_offline=2, invalid_after=False))
    await offline_for(2.4)
    await check_after_offline(
        "Q128: a profile that may outlive the offline period keeps applying after it",
        -8.0,
        "Part 6 TC_Q_128_CS, step 26 tool validation (invalidAfterOfflineDuration false: the "
        "setpoint stays -8 * <limit multiplier>)",
    )
    # Round 4: the same profile with neither offline field, which may outlive any offline period.
    await install(_v2x_profile(2, 1, -9.0))
    await offline_for(2.4)
    await check_after_offline(
        "Q128: a profile that names no offline duration keeps applying after an offline period",
        -9.0,
        "Part 6 TC_Q_128_CS, step 33 tool validation (maxOfflineDuration and "
        "invalidAfterOfflineDuration absent: the setpoint stays -9 * <limit multiplier>)",
    )
    check_station_payloads(ctx, "tc_q_128_cs_21")


@case21(
    id="TC_Q_110_CS",
    block=BLOCK,
    title="Central V2X control with dynamic CSMS setpoint - pull",
    purpose="The station pulls a dynamic schedule's current setpoint and reports the time it was updated.",
    requirements="K28.FR.08, K28.FR.09, K28.FR.10",
    preconditions="the station runs a transaction with a dynamic schedule",
    assertions=(
        "the station pulls the schedule update for the profile it holds",
        "the report carries the setpoint the CSMS sent",
        "the report carries the time of the pull",
    ),
    fault=FaultSpec(
        name="dynamic_schedule_pull_ignored_21",
        description="Pulls the schedule update and does not apply it.",
        expected_case="TC_Q_110_CS",
        expected_check="Q110: the report carries the setpoint the CSMS sent",
        station_switch="dynamic_schedule_pull_ignored",
    ),
    configure=lambda config: replace(config, v2x_session=True),
)
async def tc_q_110_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    # Table 421 step 1: TxDefaultProfile, kind Dynamic, dynUpdateTime <Current dateTime>,
    # dynUpdateInterval 30 and one period at startPeriod 0 with 8 * <limit multiplier>. The pull
    # in step 3 is the station's own, after about 30 seconds: the case waits for it instead of
    # making it, because a pull the case makes proves nothing about the station.
    response = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": {
                "id": 123,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxDefaultProfile",
                "chargingProfileKind": "Dynamic",
                "dynUpdateTime": utc_now(),
                "dynUpdateInterval": 30,
                "chargingSchedule": [{
                    "id": 123,
                    "chargingRateUnit": "A",
                    "chargingSchedulePeriod": [
                        {"startPeriod": 0, "limit": 8.0, "numberPhases": 3}
                    ],
                }],
            },
        },
    )
    ctx.check_equal("Q110: the dynamic profile is accepted", response.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_110_CS, the dynamic profile is accepted"
    )
    waited = 0.0
    while not ctx.cp_calls("PullDynamicScheduleUpdate") and waited < 45.0:
        await ctx.settle(0.5)
        waited += 0.5
    request = ctx.cp_calls("PullDynamicScheduleUpdate")
    pull_seen = datetime.now(timezone.utc)
    ctx.check(
        "Q110: the station pulls the schedule update for the profile it holds",
        bool(request),
        f"waited={waited}s",
        fr="Part 6 TC_Q_110_CS, step 3 (the Charging Station sends a PullDynamicScheduleUpdateRequest "
        "after about 30 seconds)",
    )
    ctx.check_equal(
        "Q110: the pull names the profile",
        ((request[-1].payload or {}).get("chargingProfileId") if request else None),
        123,
        fr="Part 6 TC_Q_110_CS, step 3 tool validation (chargingProfileId must be 123)",
    )
    # The station applies the scheduleUpdate when the PullDynamicScheduleUpdateResponse reaches it,
    # and the request is what the case can see. Reading the report once, right after the request,
    # read the profile as it was before the update under load: in a full suite at concurrency 8 it
    # reported the limit the CSMS set (8.0) and the time of the set, not the pulled setpoint (6.0)
    # and the time of the pull. So the case reads until the report carries the update, with a
    # fresh requestId each time, and only then judges it.
    report: dict = {}
    profile: dict = {}
    periods: list = [{}]
    waited_for_report = 0.0
    request_id = 11001
    while waited_for_report < 15.0:
        report = await ctx.send(
            "GetChargingProfiles",
            {"requestId": request_id, "chargingProfile": {"chargingProfileId": [123]}},
        )
        await ctx.settle(0.3)
        profile = _reported_profile(ctx, request_id)
        periods = _schedule(profile).get("chargingSchedulePeriod") or [{}]
        if periods[0].get("limit") == 6.0:
            break
        waited_for_report += 0.4
        request_id += 1
    ctx.check_equal("Q110: the profile is reported", report.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_110_CS, the profile is reported"
    )
    ctx.check_equal("Q110: the report carries the setpoint the CSMS sent", periods[0].get("limit"), 6.0,
        fr="Part 6 (2.1) TC_Q_110_CS, the report carries the setpoint the CSMS sent"
    )
    ctx.check_equal(
        "Q110: the report carries the schedule id the profile was set with",
        _schedule(profile).get("id"),
        123,
        fr="Part 6 TC_Q_110_CS, step 7 tool validation (chargingSchedule.id must be 123)",
    )
    ctx.check(
        "Q110: the report carries the time of the pull",
        _near(profile.get("dynUpdateTime"), pull_seen),
        f"profile={profile} pull={pull_seen.isoformat()}",
        fr="Part 6 TC_Q_110_CS, step 7 tool validation (dynUpdateTime must be the date/time the "
        "PullDynamicScheduleUpdateResponse of step 4 was sent)",
    )
    check_station_payloads(ctx, "tc_q_110_cs_21")


@case21(
    id="TC_Q_127_CS",
    block="Q",
    title="Set Charging Profile - Idle period values",
    purpose=(
        "An Idle period says the EVSE does nothing, so a period that asks for a limit, a discharge "
        "limit or a setpoint is refused, and an Idle period that asks for nothing is accepted."
    ),
    requirements="Q10.FR.02",
    preconditions="V2XChargingCtrlr.SupportedOperationModes contains Idle, a transaction is running",
    assertions=(
        "a period with limits is rejected",
        "a period with discharge limits is rejected",
        "a period with setpoints is rejected",
        "a period with reactive setpoints is rejected",
        "an Idle period that asks for nothing is accepted",
    ),
    fault=FaultSpec(
        name="idle_period_values_accepted_21",
        description="Takes a limit in a period that tells the EVSE to idle.",
        expected_case="TC_Q_127_CS",
        expected_check="Q127: a period with limits is rejected",
        station_switch="idle_period_values_accepted",
    ),
    configure=lambda config: replace(
        config, v2x_session=True, variables={("SmartChargingCtrlr", "RateUnit"): "W"}
    ),
)
async def tc_q_127_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    await common.v2x_control_bpt(ctx)
    transaction_id = common.running_transaction(ctx).transaction_id

    def payload(profile_id: int, **period_values) -> dict:
        period = {"startPeriod": 0, "operationMode": "Idle"}
        period.update(period_values)
        return {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": {
                "id": profile_id,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxProfile",
                "chargingProfileKind": "Relative",
                "transactionId": transaction_id,
                "chargingSchedule": [{
                    "id": profile_id,
                    "chargingRateUnit": "W",
                    "chargingSchedulePeriod": [period],
                }],
            },
        }

    families = (
        ("limits", {"limit": 1000.0, "limit_L2": 1000.0, "limit_L3": 1000.0}),
        (
            "discharge limits",
            {
                "dischargeLimit": -1000.0,
                "dischargeLimit_L2": -1000.0,
                "dischargeLimit_L3": -1000.0,
            },
        ),
        ("setpoints", {"setpoint": 1000.0, "setpoint_L2": 1000.0, "setpoint_L3": 1000.0}),
        (
            "reactive setpoints",
            {
                "setpointReactive": 1000.0,
                "setpointReactive_L2": 1000.0,
                "setpointReactive_L3": 1000.0,
            },
        ),
    )
    for index, (label, values) in enumerate(families, start=1):
        answer = await ctx.send("SetChargingProfile", payload(1270 + index, **values))
        ctx.check_equal(f"Q127: a period with {label} is rejected", answer.get("status"), "Rejected",
            fr="Part 6 (2.1) TC_Q_127_CS, a period with an invalid value is rejected"
        )
        ctx.check_equal(
            f"Q127: the {label} rejection names an invalid schedule",
            (answer.get("statusInfo") or {}).get("reasonCode"),
            "InvalidSchedule",
            fr="Part 6 (2.1) TC_Q_127_CS, the period rejection names an invalid schedule"
        )
    empty = await ctx.send("SetChargingProfile", payload(1279))
    ctx.check_equal("Q127: an Idle period that asks for nothing is accepted", empty.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_127_CS, an Idle period that asks for nothing is accepted"
    )
    check_station_payloads(ctx, "tc_q_127_cs_21")


def _idle_sleep_profile(ctx: CaseContext, profile_id: int, *, evse_sleep: bool = True) -> dict:
    return {
        "evseId": ctx.cp.cfg.evse_id,
        "chargingProfile": {
            "id": profile_id,
            "stackLevel": 0,
            "chargingProfilePurpose": "TxProfile",
            "chargingProfileKind": "Relative",
            "transactionId": common.running_transaction(ctx).transaction_id,
            "chargingSchedule": [{
                "id": profile_id,
                "chargingRateUnit": "W",
                "chargingSchedulePeriod": [
                    {"startPeriod": 0, "operationMode": "Idle", "evseSleep": evse_sleep}
                ],
            }],
        },
    }


@case21(
    id="TC_Q_126_CS",
    block="Q",
    title="EVSE sleep - not supported",
    purpose=(
        "A station that cannot sleep its power electronics takes the request, ignores it, and reports "
        "evseSleep as false rather than claiming to sleep."
    ),
    requirements="Q10.FR.05",
    preconditions="V2XChargingCtrlr.SupportedOperationModes contains Idle, SupportsFeature[EvseSleep] absent",
    assertions=(
        "the sleep request is accepted",
        "the station does not go to sleep",
        "the transaction event reports evseSleep as false or leaves it out",
    ),
    fault=FaultSpec(
        name="evse_sleep_claimed_unsupported_21",
        description="Reports the EVSE as sleeping although it cannot put it to sleep.",
        expected_case="TC_Q_126_CS",
        expected_check="Q126: the transaction event reports evseSleep as false or leaves it out",
        station_switch="evse_sleep_claimed_when_unsupported",
    ),
    configure=lambda config: replace(
        config, v2x_session=True, variables={("SmartChargingCtrlr", "RateUnit"): "W"}
    ),
)
async def tc_q_126_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    if not hasattr(ctx.cp, "evse_sleep"):
        ctx.skip(
            "whether the station has put its power electronics to sleep is state it keeps to "
            "itself: a real station would have to expose it - a GetVariables read or a status "
            "the CSMS can see - before this case can check it"
        )
    await common.energy_transfer_started(ctx)
    await common.v2x_control_bpt(ctx)
    answer = await ctx.send("SetChargingProfile", _idle_sleep_profile(ctx, 1261))
    ctx.check_equal("Q126: the sleep request is accepted", answer.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_126_CS, the sleep request is accepted"
    )
    await ctx.settle(0.2)
    ctx.check("Q126: the station does not go to sleep", ctx.cp.evse_sleep is False, f"evse_sleep={ctx.cp.evse_sleep}",
        fr="Part 6 (2.1) TC_Q_126_CS, the station does not go to sleep"
    )
    await ctx.cp._tx_update((ctx.cp.cfg.evse_id, 1), "ChargingStateChanged")
    await ctx.settle(0.2)
    values = [
        _evse_sleep(frame.payload or {})
        for frame in ctx.cp_calls("TransactionEvent")
        if (frame.payload or {}).get("eventType") == "Updated"
    ]
    ctx.check(
        "Q126: the transaction event reports evseSleep as false or leaves it out",
        bool(values) and all(value in (None, False) for value in values),
        f"evseSleep values={values}",
        fr="Part 6 (2.1) TC_Q_126_CS, the transaction event reports evseSleep as false or leaves it out"
    )
    check_station_payloads(ctx, "tc_q_126_cs_21")


@case21(
    id="TC_Q_125_CS",
    block="Q",
    title="EVSE sleep - supported",
    purpose=(
        "A station that can sleep its power electronics does so on an Idle period that asks for it, and "
        "reports evseSleep as true while it sleeps."
    ),
    requirements="Q10.FR.01, Q10.FR.03, Q10.FR.04",
    preconditions="V2XChargingCtrlr.SupportedOperationModes contains Idle, SupportsFeature[EvseSleep] present",
    assertions=(
        "the profile that leaves the EVSE awake is accepted",
        "the station reports itself awake, with the measured energy, before it sleeps",
        "the sleep request is accepted",
        "the station goes to sleep",
        "the transaction event reports evseSleep as true",
        "the two events while it sleeps carry the same measured energy",
    ),
    fault=FaultSpec(
        name="evse_sleep_not_entered_21",
        description="Accepts a sleep request and keeps the power electronics awake.",
        expected_case="TC_Q_125_CS",
        expected_check="Q125: the transaction event reports evseSleep as true",
        station_switch="evse_sleep_not_entered",
    ),
    configure=lambda config: replace(
        config,
        v2x_session=True,
        evse_sleep_supported=True,
        variables={
            ("SmartChargingCtrlr", "RateUnit"): "W",
            # The document's preparation for this case: the station reports the imported energy
            # register on every updated event (Errata 2026-11 6.2.61, pages 863/864).
            ("SampledDataCtrlr", "TxUpdatedInterval"): "10",
            ("SampledDataCtrlr", "TxUpdatedMeasurands"): "Energy.Active.Import.Register",
        },
    ),
)
async def tc_q_125_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    if not hasattr(ctx.cp, "evse_sleep"):
        ctx.skip(
            "whether the station has put its power electronics to sleep is state it keeps to "
            "itself: a real station would have to expose it - a GetVariables read or a status "
            "the CSMS can see - before this case can check it"
        )
    ctx.csms.set_default("NotifyEVChargingSchedule", {"status": "Accepted"})
    await common.v2x_control_bpt(ctx)
    await common.energy_transfer_started(ctx)
    # The errata of 2026-02, 6.2.61, aligned this case with the other V2X ones and says the needs
    # request the preparations capture is validated on test case level. The case never read it.
    needs_frames = ctx.payloads("NotifyEVChargingNeeds")
    needs = ((needs_frames[-1] or {}).get("chargingNeeds") if needs_frames else {}) or {}
    ctx.check(
        "Q125: the needs the station sent name the transfer it will use and the modes it can offer",
        bool(needs_frames)
        and needs.get("requestedEnergyTransfer") in (needs.get("availableEnergyTransfer") or [])
        and (needs_frames[-1] or {}).get("evseId") == ctx.cp.cfg.evse_id,
        f"needs={needs} evseId={(needs_frames[-1] if needs_frames else {}).get('evseId')}",
        fr="Part 6 (2.1) TC_Q_125_CS, step 1 tool validation (evseId, a requestedEnergyTransfer the "
        "station offers in availableEnergyTransfer) - validated on test case level",
    )
    # Without EVSE sleeping: the profile asks the EVSE to stay awake.
    awake = await ctx.send("SetChargingProfile", _idle_sleep_profile(ctx, 1251, evse_sleep=False))
    ctx.check_equal("Q125: the profile that leaves the EVSE awake is accepted", awake.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_125_CS, the profile that leaves the EVSE awake is accepted"
    )
    await ctx.settle(0.2)
    await ctx.cp._tx_update((ctx.cp.cfg.evse_id, 1), "ChargingStateChanged")
    await ctx.settle(0.2)
    awake_events = [
        frame.payload or {}
        for frame in ctx.cp_calls("TransactionEvent")
        if (frame.payload or {}).get("eventType") == "Updated"
    ]
    ctx.check(
        "Q125: the station reports itself awake, with the measured energy, before it sleeps",
        bool(awake_events)
        and _evse_sleep(awake_events[-1]) is not True
        and _first_measurand(awake_events[-1]) == "Energy.Active.Import.Register",
        f"event={awake_events[-1] if awake_events else None}",
        fr="Part 6 (2.1) TC_Q_125_CS, the station reports itself awake, with the measured energy, before it sleeps"
    )
    # With EVSE sleeping: the same Idle period, this time asking the EVSE to sleep.
    sleep = await ctx.send("SetChargingProfile", _idle_sleep_profile(ctx, 1252, evse_sleep=True))
    ctx.check_equal("Q125: the sleep request is accepted", sleep.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_125_CS, the sleep request is accepted"
    )
    await ctx.settle(0.2)
    ctx.check("Q125: the station goes to sleep", ctx.cp.evse_sleep is True, f"evse_sleep={ctx.cp.evse_sleep}",
        fr="Part 6 (2.1) TC_Q_125_CS, the station goes to sleep"
    )
    seen = len(ctx.cp_calls("TransactionEvent"))
    await ctx.cp._tx_update((ctx.cp.cfg.evse_id, 1), "ChargingStateChanged")
    await ctx.cp._tx_update((ctx.cp.cfg.evse_id, 1), "ChargingStateChanged")
    await ctx.settle(0.2)
    sleeping = [frame.payload or {} for frame in ctx.cp_calls("TransactionEvent")[seen:]]
    values = [_evse_sleep(event) for event in sleeping]
    ctx.check(
        "Q125: the transaction event reports evseSleep as true",
        any(value is True for value in values),
        f"evseSleep values={values}",
        fr="Part 6 (2.1) TC_Q_125_CS, the transaction event reports evseSleep as true"
    )
    energies = [_first_value(event) for event in sleeping]
    ctx.check(
        "Q125: the two events while it sleeps carry the same measured energy",
        len(energies) >= 2
        and all(energy is not None for energy in energies)
        and len(set(energies)) == 1
        and all(_first_measurand(event) == "Energy.Active.Import.Register" for event in sleeping),
        f"energies={energies}",
        fr="Part 6 (2.1) TC_Q_125_CS, the two events while it sleeps carry the same measured energy"
    )
    check_station_payloads(ctx, "tc_q_125_cs_21")


def _evse_sleep(event: dict) -> bool | None:
    """evseSleep as the event carries it, under transactionInfo or transactionData."""
    for key in ("transactionInfo", "transactionData"):
        block = event.get(key) or {}
        if "evseSleep" in block:
            return block["evseSleep"]
    return event.get("evseSleep")


def _first_measurand(event: dict) -> str | None:
    """The measurand of the first sampled value of the event's first meter value."""
    meter = (event.get("meterValue") or [{}])[0]
    sampled = (meter.get("sampledValue") or [{}])[0]
    return sampled.get("measurand")


def _first_value(event: dict) -> float | None:
    meter = (event.get("meterValue") or [{}])[0]
    sampled = (meter.get("sampledValue") or [{}])[0]
    value = sampled.get("value")
    return None if value is None else float(value)


def _local_frequency_profile(
    *,
    profile_id: int,
    transaction_id: str,
    evse_id: int,
    baseline: bool = True,
    curve_points: int = 2,
    extra: dict | None = None,
) -> dict:
    """A LocalFrequency TxProfile: a frequency curve, optionally with a field that conflicts."""
    # 2.1 carries the baseline and the curve on the period itself; there is no "v2x" block.
    period: dict = {"startPeriod": 0, "operationMode": "LocalFrequency"}
    if baseline:
        period["v2xBaseline"] = 5000.0
    if curve_points:
        period["v2xFreqWattCurve"] = [
            {"frequency": 49.0 + index, "power": 5000.0 - index * 1000.0} for index in range(curve_points)
        ]
    period.update(extra or {})
    return {
        "id": profile_id,
        "stackLevel": 0,
        "chargingProfilePurpose": "TxProfile",
        "chargingProfileKind": "Relative",
        "transactionId": transaction_id,
        "chargingSchedule": [{"id": profile_id, "chargingRateUnit": "W", "chargingSchedulePeriod": [period]}],
    }


@case21(
    id="TC_Q_119_CS",
    block="Q",
    title="Frequency Support - Local V2X control - Charging profile validations",
    purpose=(
        "A LocalFrequency profile is checked before it is installed: the frequency curve has to be there, "
        "and a period that also carries a power limit, a discharge limit or a setpoint is refused."
    ),
    requirements="Q08.FR.01, Q08.FR.03, Q08.FR.04, Q08.FR.05",
    preconditions="the station supports LocalFrequency, a V2X transaction is running",
    assertions=(
        "a profile without a baseline is refused as NoFreqWattCurve",
        "a profile without a curve is refused as NoFreqWattCurve",
        "a profile with one curve point is refused as NoFreqWattCurve",
        "a profile that also carries limit fields is refused as InvalidSchedule",
        "a profile that also carries discharge limit fields is refused as InvalidSchedule",
        "a profile that also carries setpoint fields is refused as InvalidSchedule",
        "a profile that also carries a reactive setpoint is refused as InvalidSchedule",
        "a complete profile is accepted",
    ),
    fault=FaultSpec(
        name="local_frequency_profile_accepted_21",
        description="Installs a LocalFrequency profile without checking its frequency curve.",
        expected_case="TC_Q_119_CS",
        expected_check="TC_Q_119: a profile without a baseline is refused as NoFreqWattCurve",
        station_switch="local_frequency_profile_accepted",
    ),
    notes=(
        "The case sends each profile the document describes and reads the status and reason code back, "
        "which is what its tool validations name."
    ),
    configure=lambda config: replace(config, v2x_session=True, variables={("SmartChargingCtrlr", "RateUnit"): "A,W"}),
)
async def tc_q_119_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # The profiles in this case are in watts, which the station has to declare it takes.
    await common.energy_transfer_started(ctx)
    transaction_id = common.running_transaction(ctx).transaction_id
    evse_id = ctx.cp.cfg.evse_id

    async def answer(**kwargs) -> dict:
        return await ctx.send(
            "SetChargingProfile",
            {
                "evseId": evse_id,
                "chargingProfile": _local_frequency_profile(
                    transaction_id=transaction_id, evse_id=evse_id, **kwargs
                ),
            },
        )

    cases = (
        ("a profile without a baseline", "NoFreqWattCurve", {"baseline": False}),
        ("a profile without a curve", "NoFreqWattCurve", {"curve_points": 0}),
        ("a profile with one curve point", "NoFreqWattCurve", {"curve_points": 1}),
        ("a profile that also carries limit fields", "InvalidSchedule", {"extra": {"limit": 6.0, "limit_L2": 6.0, "limit_L3": 6.0}}),
        (
            "a profile that also carries discharge limit fields",
            "InvalidSchedule",
            {"extra": {"dischargeLimit": -4.0, "dischargeLimit_L2": -4.0, "dischargeLimit_L3": -4.0}},
        ),
        (
            "a profile that also carries setpoint fields",
            "InvalidSchedule",
            {"extra": {"setpoint": 5.0, "setpoint_L2": 5.0, "setpoint_L3": 5.0}},
        ),
        (
            "a profile that also carries a reactive setpoint",
            "InvalidSchedule",
            {"extra": {"setpointReactive": 1.0, "setpointReactive_L2": 1.0, "setpointReactive_L3": 1.0}},
        ),
    )
    for index, (label, reason, kwargs) in enumerate(cases, start=1):
        response = await answer(profile_id=700 + index, **kwargs)
        ctx.check(
            f"TC_Q_119: {label} is refused as {reason}",
            response.get("status") == "Rejected"
            and (response.get("statusInfo") or {}).get("reasonCode") == reason,
            f"response={response}",
            fr="Part 6 (2.1) TC_Q_119_CS, the profile is refused as"
        )
    accepted = await answer(profile_id=799)
    ctx.check_equal("TC_Q_119: a complete profile is accepted", accepted.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_119_CS, TC_Q_119: a complete profile is accepted"
    )
    check_station_payloads(ctx, "tc_q_119_cs_21")


@case21(
    id="TC_Q_120_CS",
    block="Q",
    title="Frequency Support - Local V2X control - AFRR support",
    purpose=(
        "A frequency signal from the CSMS is only accepted when an installed local frequency profile "
        "carries the signal curve the EV has to follow."
    ),
    requirements="Q08.FR.11",
    preconditions="the station supports LocalFrequency, a V2X transaction is running",
    assertions=(
        "a signal is refused while no local frequency profile is installed",
        "a signal is refused while the profile carries no signal curve",
        "a signal is accepted once the profile carries the signal curve",
    ),
    fault=FaultSpec(
        name="afrr_signal_accepted_without_curve_21",
        description="Accepts a frequency signal although no profile carries a signal curve.",
        expected_case="TC_Q_120_CS",
        expected_check="TC_Q_120: a signal is refused while no local frequency profile is installed",
        station_switch="afrr_signal_accepted_without_curve",
    ),
    notes=(
        "The three signal attempts are the three situations the document walks through: no local "
        "frequency profile at all, one without a signal curve, and one with it."
    ),
    configure=lambda config: replace(config, v2x_session=True, variables={("SmartChargingCtrlr", "RateUnit"): "A,W"}),
)
async def tc_q_120_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    transaction_id = common.running_transaction(ctx).transaction_id
    evse_id = ctx.cp.cfg.evse_id

    async def install(profile_id: int, *, mode: str, signal_curve: bool) -> dict:
        if mode == "LocalFrequency":
            profile = _local_frequency_profile(profile_id=profile_id, transaction_id=transaction_id, evse_id=evse_id)
            period = _schedule(profile)["chargingSchedulePeriod"][0]
            if signal_curve:
                # 2.1's V2XSignalWattPointType maps an AFRRSignal value to a power, so the
                # curve is keyed by signal, not by frequency.
                period["v2xSignalWattCurve"] = [
                    {"signal": 0, "power": 3000.0},
                    {"signal": 1, "power": -3000.0},
                ]
        else:
            profile = {
                "id": profile_id,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxProfile",
                "chargingProfileKind": "Relative",
                "transactionId": transaction_id,
                "chargingSchedule": [{
                    "id": profile_id,
                    "chargingRateUnit": "W",
                    "chargingSchedulePeriod": [{"startPeriod": 0, "operationMode": "ChargingOnly"}],
                }],
            }
        return await ctx.send("SetChargingProfile", {"evseId": evse_id, "chargingProfile": profile})

    first = await install(801, mode="ChargingOnly", signal_curve=False)
    ctx.check_equal("TC_Q_120: a charging only profile is accepted", first.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_120_CS, TC_Q_120: a charging only profile is accepted"
    )
    signal = await ctx.send("AFRRSignal", {"timestamp": "2026-01-01T00:00:00Z", "signal": 0})
    ctx.check(
        "TC_Q_120: a signal is refused while no local frequency profile is installed",
        signal.get("status") == "Rejected"
        and (signal.get("statusInfo") or {}).get("reasonCode") == "NoSignalWattCurve",
        f"response={signal}",
        fr="Part 6 (2.1) TC_Q_120_CS, TC_Q_120: a signal is refused while no local frequency profile is installed"
    )
    second = await install(802, mode="LocalFrequency", signal_curve=False)
    ctx.check_equal("TC_Q_120: a local frequency profile without a signal curve is accepted", second.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_120_CS, TC_Q_120: a local frequency profile without a signal curve is accepted"
    )
    signal = await ctx.send("AFRRSignal", {"timestamp": "2026-01-01T00:00:00Z", "signal": 0})
    ctx.check(
        "TC_Q_120: a signal is refused while the profile carries no signal curve",
        signal.get("status") == "Rejected"
        and (signal.get("statusInfo") or {}).get("reasonCode") == "NoSignalWattCurve",
        f"response={signal}",
        fr="Part 6 (2.1) TC_Q_120_CS, TC_Q_120: a signal is refused while the profile carries no signal curve"
    )
    third = await install(803, mode="LocalFrequency", signal_curve=True)
    ctx.check_equal("TC_Q_120: a local frequency profile with a signal curve is accepted", third.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_120_CS, TC_Q_120: a local frequency profile with a signal curve is accepted"
    )
    signal = await ctx.send("AFRRSignal", {"timestamp": "2026-01-01T00:00:00Z", "signal": 0})
    ctx.check_equal("TC_Q_120: a signal is accepted once the profile carries the signal curve", signal.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_120_CS, TC_Q_120: a signal is accepted once the profile carries the signal curve"
    )
    check_station_payloads(ctx, "tc_q_120_cs_21")


@case21(
    id="TC_Q_122_CS",
    block="Q",
    title="Local V2X control for load balancing - threshold validations",
    purpose=(
        "A profile that asks for local load balancing is refused while any of the four thresholds the "
        "station balances against is empty, and accepted once all four are configured."
    ),
    requirements="Q09.FR.02",
    preconditions="the station supports LocalLoadBalancing, a V2X transaction is running",
    assertions=(
        "an empty upper threshold refuses the profile",
        "an empty lower threshold refuses the profile",
        "an empty upper offset refuses the profile",
        "an empty lower offset refuses the profile",
        "a fully configured station accepts the profile",
    ),
    fault=FaultSpec(
        name="local_load_balancing_profile_accepted_21",
        description="Installs a local load balancing profile although a threshold it needs is empty.",
        expected_case="TC_Q_122_CS",
        expected_check="TC_Q_122: an empty upper threshold refuses the profile",
        station_switch="local_load_balancing_profile_accepted",
    ),
    notes=(
        "Each threshold is emptied on its own, the way the document walks through them, and the profile "
        "is sent after every change."
    ),
    configure=lambda config: replace(config, v2x_session=True, variables={("SmartChargingCtrlr", "RateUnit"): "A,W"}),
)
async def tc_q_122_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # This station does support local load balancing; the case is about its thresholds.
    ctx.cp.cfg.v2x_operation_modes = (*ctx.cp.cfg.v2x_operation_modes, "LocalLoadBalancing")
    await common.energy_transfer_started(ctx)
    transaction_id = common.running_transaction(ctx).transaction_id
    evse_id = ctx.cp.cfg.evse_id
    defaults = {"UpperThreshold": "2000", "LowerThreshold": "1000", "UpperOffset": "200", "LowerOffset": "300"}

    async def set_thresholds(values: dict) -> dict:
        return await ctx.send(
            "SetVariables",
            {
                "setVariableData": [
                    {
                        "attributeValue": value,
                        "component": {"name": "V2XChargingCtrlr"},
                        "variable": {"name": "V2XLocalLoadBalancing", "instance": instance},
                    }
                    for instance, value in values.items()
                ]
            },
        )

    async def send_profile(profile_id: int) -> dict:
        return await ctx.send(
            "SetChargingProfile",
            {
                "evseId": evse_id,
                "chargingProfile": {
                    "id": profile_id,
                    "stackLevel": 0,
                    "chargingProfilePurpose": "TxProfile",
                    "chargingProfileKind": "Relative",
                    "transactionId": transaction_id,
                    "chargingSchedule": [{
                        "id": profile_id,
                        "chargingRateUnit": "W",
                        "chargingSchedulePeriod": [{"startPeriod": 0, "operationMode": "LocalLoadBalancing"}],
                    }],
                },
            },
        )

    labels = {
        "UpperThreshold": "upper threshold",
        "LowerThreshold": "lower threshold",
        "UpperOffset": "upper offset",
        "LowerOffset": "lower offset",
    }
    for index, instance in enumerate(("UpperThreshold", "LowerThreshold", "UpperOffset", "LowerOffset"), start=1):
        values = dict(defaults)
        values[instance] = ""
        response = await set_thresholds(values)
        statuses = [item.get("attributeStatus") for item in response.get("setVariableResult") or []]
        ctx.check(
            f"TC_Q_122: the station takes the emptied {labels[instance]}",
            statuses == ["Accepted"] * len(values),
            f"statuses={statuses}",
            fr="Part 6 (2.1) TC_Q_122_CS, TC_Q_122: the station takes the emptied"
        )
        profile_response = await send_profile(900 + index)
        ctx.check(
            f"TC_Q_122: an empty {labels[instance]} refuses the profile",
            profile_response.get("status") == "Rejected"
            and (profile_response.get("statusInfo") or {}).get("reasonCode") == "MissingDevModelInfo",
            f"response={profile_response}",
            fr="Part 6 (2.1) TC_Q_122_CS, an empty schedule refuses the profile"
        )
    restored = await set_thresholds(defaults)
    statuses = [item.get("attributeStatus") for item in restored.get("setVariableResult") or []]
    ctx.check("TC_Q_122: the station takes the four configured thresholds", statuses == ["Accepted"] * 4, f"statuses={statuses}",
        fr="Part 6 (2.1) TC_Q_122_CS, TC_Q_122: the station takes the four configured thresholds"
    )
    accepted = await send_profile(910)
    ctx.check_equal("TC_Q_122: a fully configured station accepts the profile", accepted.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_122_CS, TC_Q_122: a fully configured station accepts the profile"
    )
    check_station_payloads(ctx, "tc_q_122_cs_21")


@case21(
    id="TC_Q_123_CS",
    block="Q",
    title="Local V2X control for load balancing - not supported",
    purpose=(
        "A station that does not offer local load balancing refuses a profile that asks for it, naming the "
        "parameter it cannot support."
    ),
    requirements="Q09.FR.01",
    preconditions="the station's supported operation modes do not contain LocalLoadBalancing",
    assertions=(
        "the station does not list local load balancing as a supported mode",
        "a local load balancing profile is refused as UnsupportedParam",
    ),
    fault=FaultSpec(
        name="unsupported_load_balancing_accepted_21",
        description="Installs a local load balancing profile although the station does not support the mode.",
        expected_case="TC_Q_123_CS",
        expected_check="TC_Q_123: a local load balancing profile is refused as UnsupportedParam",
        station_switch="unsupported_load_balancing_accepted",
    ),
    notes=(
        "The station's supported operation modes are configuration, so the case reads them and asserts the "
        "answer the document asks for from a station that does not list the mode."
    ),
)
async def tc_q_123_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.cp.device_model.set_value("SmartChargingCtrlr", "RateUnit", "A,W")
    await common.energy_transfer_started(ctx)
    modes = tuple(ctx.cp.cfg.v2x_operation_modes)
    ctx.check(
        "TC_Q_123: the station does not list local load balancing as a supported mode",
        "LocalLoadBalancing" not in modes,
        f"modes={modes}",
        fr="Part 6 (2.1) TC_Q_123_CS, TC_Q_123: the station does not list local load balancing as a supported mode"
    )
    response = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": {
                "id": 950,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxProfile",
                "chargingProfileKind": "Relative",
                "transactionId": common.running_transaction(ctx).transaction_id,
                "chargingSchedule": [{
                    "id": 950,
                    "chargingRateUnit": "W",
                    "chargingSchedulePeriod": [{"startPeriod": 0, "operationMode": "LocalLoadBalancing"}],
                }],
            },
        },
    )
    ctx.check(
        "TC_Q_123: a local load balancing profile is refused as UnsupportedParam",
        response.get("status") == "Rejected"
        and (response.get("statusInfo") or {}).get("reasonCode") == "UnsupportedParam",
        f"response={response}",
        fr="Part 6 (2.1) TC_Q_123_CS, TC_Q_123: a local load balancing profile is refused as UnsupportedParam"
    )
    check_station_payloads(ctx, "tc_q_123_cs_21")


@case21(
    id="TC_Q_130_CS",
    block="Q",
    title="V2X authorization - charging needs rejected, service renegotiation supported",
    purpose=(
        "When the CSMS refuses the V2X charging needs and the station can renegotiate the ISO 15118 service, "
        "it asks again for plain charging without a discharge power instead of ending the session."
    ),
    requirements="Q01.FR.03, Q01.FR.05",
    preconditions="the station supports ISO 15118-20 and ServiceRenegotiationSupport, a V2X transfer is running",
    assertions=(
        "the first needs ask for V2X energy transfer with a discharge power",
        "the station asks again after the refusal",
        "the second needs ask for charging only",
        "the second needs carry no discharge power",
    ),
    fault=FaultSpec(
        name="no_service_renegotiation_21",
        description="Ends the session instead of asking again with charging-only needs.",
        expected_case="TC_Q_130_CS",
        expected_check="TC_Q_130: the station asks again after the refusal",
        station_switch="no_service_renegotiation",
    ),
    notes=(
        "The CSMS answer is scripted: it refuses the V2X needs and answers the second request with "
        "NoChargingProfile, which is the answer the document's steps name.",
        "The needs request is required for ISO 15118 and optional for CHAdeMO, which sends them over "
        "its own control protocol instead; the case asserts what both protocols send (Errata 2026-11 "
        "6.2.62, pages 809-878).",
    ),
    configure=lambda config: replace(config, v2x_session=True, v2x_control_mode="ScheduledControl"),
)
async def tc_q_130_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.override_next("NotifyEVChargingNeeds", {"status": "Rejected"})
    ctx.csms.override_next("NotifyEVChargingNeeds", {"status": "NoChargingProfile"})
    await common.energy_transfer_started(ctx)
    await ctx.settle(0.4)
    needs = ctx.payloads("NotifyEVChargingNeeds")
    first = (needs[0].get("chargingNeeds") if needs else {}) or {}
    ctx.check(
        "TC_Q_130: the first needs ask for V2X energy transfer with a discharge power",
        first.get("requestedEnergyTransfer") == ctx.cp.cfg.v2x_requested_mode
        and _v2x.powers_match(ctx, first.get("v2xChargingParameters"))
        and needs[0].get("evseId") == ctx.cp.cfg.evse_id,
        f"needs={first} evseId={(needs[0] if needs else {}).get('evseId')}",
        fr="Part 6 TC_Q_130_CS, step 1 tool validation (evseId, requestedEnergyTransfer of the "
        "V2X family, controlMode ScheduledControl, both V2X powers)",
    )
    ctx.check(
        "TC_Q_130: the first needs name the modes the station can offer in scheduled control",
        first.get("controlMode") == "ScheduledControl"
        and list(first.get("availableEnergyTransfer") or []) == list(ctx.cp.cfg.v2x_available_modes)
        and _v2x.powers_match(ctx, first.get("v2xChargingParameters")),
        f"needs={first}",
        fr="Part 6 (2.1) TC_Q_130_CS, TC_Q_130: the first needs name the modes the station can offer in scheduled control"
    )
    ctx.check(
        "TC_Q_130: the station asks again after the refusal",
        len(needs) >= 2,
        f"NotifyEVChargingNeedsRequests={len(needs)}",
        fr="Part 6 (2.1) TC_Q_130_CS, TC_Q_130: the station asks again after the refusal"
    )
    if len(needs) < 2:
        return
    second = (needs[1].get("chargingNeeds") or {})
    ctx.check_equal(
        "TC_Q_130: the second needs ask for charging only",
        second.get("requestedEnergyTransfer"),
        ctx.cp.cfg.v2x_charging_only_request,
        fr="Part 6 (2.1) TC_Q_130_CS, TC_Q_130: the second needs ask for charging only"
    )
    ctx.check(
        "TC_Q_130: the second needs carry no discharge power",
        "maxDischargePower" not in (second.get("v2xChargingParameters") or {}),
        f"v2xChargingParameters={second.get('v2xChargingParameters')}",
        fr="Part 6 (2.1) TC_Q_130_CS, TC_Q_130: the second needs carry no discharge power"
    )
    ctx.check(
        "TC_Q_130: the second needs keep the offered modes and the scheduled control mode",
        needs[1].get("evseId") == ctx.cp.cfg.evse_id
        and second.get("controlMode") == "ScheduledControl"
        and list(second.get("availableEnergyTransfer") or []) == list(ctx.cp.cfg.v2x_available_modes)
        and _v2x.powers_match(ctx, second.get("v2xChargingParameters"), discharge=False),
        f"needs={second} evseId={needs[1].get('evseId')}",
        fr="Part 6 TC_Q_130_CS, step 3 tool validation (evseId, the charging-only transfer, "
        "ScheduledControl, maxChargePower, no maxDischargePower)",
    )
    check_station_payloads(ctx, "tc_q_130_cs_21")
