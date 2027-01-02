"""OCPP 2.1 block Q - bidirectional power transfer, ISO 15118-20 V2X (Q01)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

from ..case import CaseContext
from ..cases import _common as common
from ..faults import FaultSpec
from . import _v2x, case21
from ._schema_checks import check_station_payloads

BLOCK = "Q"


async def _profiles_of_purpose(
    ctx: CaseContext, request_id: int, evse_id: int, purpose: str
) -> tuple[dict, list[dict]]:
    """The answer to a profile request and the profiles the station reported for it."""
    answer = await ctx.send(
        "GetChargingProfiles",
        {"requestId": request_id, "evseId": evse_id, "chargingProfile": {"chargingProfilePurpose": purpose}},
    )
    await ctx.wait_until(
        lambda: any(
            payload.get("requestId") == request_id
            for payload in ctx.payloads("ReportChargingProfiles")
        ),
        timeout=6.0,
    )
    profiles: list[dict] = []
    for payload in ctx.payloads("ReportChargingProfiles"):
        if payload.get("requestId") != request_id:
            continue
        profiles.extend(payload.get("chargingProfile") or [])
    return answer, profiles


def _moment(stamp) -> datetime | None:
    """A reported time as an instant, or None when it is absent or unreadable."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None


def _near(stamp, moment: datetime, tolerance: float = 5.0) -> bool:
    instant = _moment(stamp)
    return instant is not None and abs((instant - moment).total_seconds()) <= tolerance


def _v2x_station():
    """A station that offers a V2X session and takes its control mode from the EV."""

    def configure(config):
        return replace(
            config,
            v2x_session=True,
            v2x_control_mode="ScheduledControl",
            variables={
                ("ISO15118Ctrlr", "PnCEnabled"): "true",
                ("ISO15118Ctrlr", "CentralContractValidationAllowed"): "false",
                ("TxCtrlr", "TxStartPoint"): "Authorized",
                ("SmartChargingCtrlr", "RateUnit"): "A",
            },
        )

    return configure


@case21(
    id="TC_Q_101_CS",
    block=BLOCK,
    title="V2X Authorisation - ISO15118-20 - processing charging needs",
    purpose=(
        "In a V2X session the station forwards the EV's bidirectional charging needs with the power it can take "
        "and give, takes the transaction profile the CSMS answers with, and hands it to the EV."
    ),
    requirements="Q01.FR.03, Q01.FR.06, K17.FR.10",
    preconditions="an EV that supports the V2X power transfer loop is connected",
    assertions=(
        "the needs the station forwards ask for a bidirectional transfer",
        "the needs carry the V2X charging parameters",
        "the transaction profile the CSMS answers with is accepted and handed to the EV",
    ),
    fault=FaultSpec(
        name="v2x_needs_parameters_missing_21",
        description="Forwards the EV's needs without the V2X charging parameters.",
        expected_case="TC_Q_101_CS",
        expected_check="TC_Q_101: the needs carry the V2X charging parameters",
        station_switch="v2x_needs_parameters_missing",
    ),
    configure=_v2x_station(),
)
async def tc_q_101_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    await ctx.cp.notify_ev_charging_needs()
    await ctx.settle(0.5)
    frames = [frame.payload or {} for frame in ctx.cp_calls("NotifyEVChargingNeeds")]
    needs = (frames[-1].get("chargingNeeds") or {}) if frames else {}
    # Table 421 step 1: evseId is the configured one, the requested transfer is bidirectional,
    # the available transfer contains EITHER the AC pair or the DC pair, and the control mode is
    # ScheduledControl. The case used to require the DC pair, which would have failed a station
    # whose EV offered AC_BPT, and never looked at evseId at all.
    available = set(needs.get("availableEnergyTransfer") or [])
    ctx.check(
        "TC_Q_101: the needs the station forwards ask for a bidirectional transfer",
        needs.get("requestedEnergyTransfer") in ("AC_BPT", "DC_BPT")
        and (
            {"AC_single_phase", "AC_BPT"}.issubset(available)
            or {"DC", "DC_BPT"}.issubset(available)
        )
        and needs.get("controlMode") == "ScheduledControl",
        f"needs={needs}",
        fr="Part 6 TC_Q_101_CS, step 1 tool validation (requestedEnergyTransfer AC_BPT or DC_BPT, "
        "availableEnergyTransfer the AC pair or the DC pair, controlMode ScheduledControl)",
    )
    ctx.check_equal(
        "TC_Q_101: the needs name the configured EVSE",
        (frames[-1] if frames else {}).get("evseId"),
        ctx.cp.cfg.evse_id,
        fr="Part 6 TC_Q_101_CS, step 1 tool validation (evseId must be <Configured evseId>)",
    )
    parameters = needs.get("v2xChargingParameters") or {}
    ctx.check(
        "TC_Q_101: the needs carry the V2X charging parameters",
        _v2x.powers_match(ctx, parameters),
        f"v2xChargingParameters={parameters}",
        fr="Part 6 (2.1) TC_Q_101_CS, TC_Q_101: the needs carry the V2X charging parameters"
    )
    profile = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": {
                "id": 1011,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxProfile",
                "chargingProfileKind": "Relative",
                "transactionId": common.running_transaction(ctx).transaction_id,
                "chargingSchedule": [
                    {
                        "id": 1,
                        "chargingRateUnit": "A",
                        "chargingSchedulePeriod": [{"startPeriod": 0, "limit": 10.0, "numberPhases": 3}],
                    }
                ],
            },
        },
    )
    ctx.check_equal("TC_Q_101: the transaction profile is accepted", profile.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_101_CS, TC_Q_101: the transaction profile is accepted"
    )
    await ctx.settle(0.5)
    schedules = [frame.payload or {} for frame in ctx.cp_calls("NotifyEVChargingSchedule")]
    ctx.check(
        "TC_Q_101: the transaction profile the CSMS answers with is accepted and handed to the EV",
        bool(schedules) and (schedules[-1].get("evseId") == ctx.cp.cfg.evse_id),
        f"schedules={schedules}",
        fr="Part 6 (2.1) TC_Q_101_CS, TC_Q_101: the transaction profile the CSMS answers with is accepted and handed to the EV"
    )
    check_station_payloads(ctx, "tc_q_101_cs_21")


@case21(
    id="TC_Q_103_CS",
    block=BLOCK,
    title="V2X Authorisation - ISO15118-20 - charging needs rejected",
    purpose=(
        "A station that cannot renegotiate the ISO 15118 service ends the transaction when the CSMS rejects the "
        "EV's charging needs, and says why."
    ),
    requirements="Q01.FR.03, Q01.FR.06",
    preconditions="the station does not support ISO 15118 service renegotiation",
    assertions=(
        "the needs the station forwards ask for a bidirectional transfer",
        "the transaction ends as an abnormal condition",
        "the transaction names a rejected energy transfer as the reason it stopped",
    ),
    fault=FaultSpec(
        name="rejected_needs_transaction_kept_21",
        description="Keeps the transaction running when the CSMS rejects the EV's charging needs.",
        expected_case="TC_Q_103_CS",
        expected_check="TC_Q_103: the transaction ends as an abnormal condition",
        station_switch="rejected_needs_transaction_kept",
    ),
    configure=lambda config: replace(
        config,
        v2x_session=True,
        v2x_control_mode="ScheduledControl",
        iso15118_renegotiation_supported=False,
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A",
        },
    ),
)
async def tc_q_103_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    transaction = ctx.cp.transaction
    if transaction is None:
        from ..case import CaseAborted

        raise CaseAborted("no running transaction to end")
    ctx.csms.override_next("NotifyEVChargingNeeds", {"status": "Rejected"})
    if ctx.cp.faults.on("rejected_needs_transaction_kept"):
        ctx.cp.cfg.iso15118_renegotiation_supported = True
    await ctx.cp.notify_ev_charging_needs()
    await ctx.settle(0.6)
    frames = [frame.payload or {} for frame in ctx.cp_calls("NotifyEVChargingNeeds")]
    needs = (frames[-1].get("chargingNeeds") or {}) if frames else {}
    # Table 423 step 1: evseId, the requested transfer, an availableEnergyTransfer that carries
    # one or more of the family, the control mode and both powers. The case read three of the
    # six and never looked at evseId or the available-transfer list.
    available = set(needs.get("availableEnergyTransfer") or [])
    ctx.check(
        "TC_Q_103: the needs the station forwards ask for a bidirectional transfer",
        needs.get("requestedEnergyTransfer") in ("AC_BPT", "DC_BPT")
        and bool(available)
        and needs.get("controlMode") is not None
        and bool(needs.get("v2xChargingParameters")),
        f"needs={needs}",
        fr="Part 6 TC_Q_103_CS, step 1 tool validation (requestedEnergyTransfer AC_BPT or DC_BPT, "
        "availableEnergyTransfer one or more of the family, controlMode and both powers present)",
    )
    ctx.check_equal(
        "TC_Q_103: the needs name the configured EVSE",
        (frames[-1] if frames else {}).get("evseId"),
        ctx.cp.cfg.evse_id,
        fr="Part 6 TC_Q_103_CS, step 1 tool validation (evseId must be <Configured evseId>)",
    )
    events = [event for event in common.tx_events(ctx) if event.get("eventType") == "Ended"]
    ended = events[-1] if events else {}
    info = ended.get("transactionInfo") or {}
    ctx.check(
        "TC_Q_103: the transaction ends as an abnormal condition",
        ended.get("triggerReason") == "AbnormalCondition" and info.get("transactionId") == transaction.transaction_id,
        f"ended={ended}",
        fr="Part 6 (2.1) TC_Q_103_CS, TC_Q_103: the transaction ends as an abnormal condition"
    )
    ctx.check_equal(
        "TC_Q_103: the transaction names a rejected energy transfer as the reason it stopped",
        info.get("stoppedReason"),
        "ReqEnergyTransferRejected",
        fr="Part 6 (2.1) TC_Q_103_CS, TC_Q_103: the transaction names a rejected energy transfer as the reason it stopped"
    )
    check_station_payloads(ctx, "tc_q_103_cs_21")


@case21(
    id="TC_Q_102_CS",
    block=BLOCK,
    title="V2X Authorisation - ISO15118-20 - charging only before starting V2X",
    purpose=(
        "When the CSMS names no allowed energy transfer modes, the station falls back to plain charging and asks "
        "for it, keeping the power the EV can take and give."
    ),
    requirements="Q02.FR.04",
    preconditions="an EV that supports the V2X power transfer loop is connected",
    assertions=(
        "the station asks for plain charging rather than a bidirectional transfer",
        "the needs offer a plain mode together with its bidirectional twin",
        "the needs keep the V2X charging parameters and the control mode",
        "the station hands the schedule it follows to the CSMS",
    ),
    fault=FaultSpec(
        name="v2x_fallback_ignored_21",
        description="Asks for a bidirectional transfer even though the CSMS named no allowed modes.",
        expected_case="TC_Q_102_CS",
        expected_check="TC_Q_102: the station asks for plain charging rather than a bidirectional transfer",
        station_switch="v2x_fallback_ignored",
    ),
    configure=lambda config: replace(
        config,
        v2x_session=True,
        v2x_control_mode="ScheduledControl",
        v2x_requires_allowed_modes=True,
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A",
        },
    ),
    notes=(
        "Whether a station insists on the CSMS naming the allowed modes before it starts a bidirectional "
        "transfer, or starts one on the EV's own request, differs between conformant products; the station "
        "makes that configuration and this case configures the stricter one the document describes."
    ),
)
async def tc_q_102_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.set_default("NotifyEVChargingSchedule", {"status": "Accepted"})
    await common.energy_transfer_started(ctx)
    await ctx.cp.notify_ev_charging_needs()
    await ctx.settle(0.5)
    frames = [frame.payload or {} for frame in ctx.cp_calls("NotifyEVChargingNeeds")]
    needs = (frames[-1].get("chargingNeeds") or {}) if frames else {}
    requested = needs.get("requestedEnergyTransfer")
    plain_modes = ("AC_single_phase", "AC_two_phase", "AC_three_phase", "DC", "DC_ACDP", "WPT")
    ctx.check(
        "TC_Q_102: the station asks for plain charging rather than a bidirectional transfer",
        requested in plain_modes and requested == ctx.cp.cfg.v2x_charging_only_request,
        f"requestedEnergyTransfer={requested}",
        fr="Part 6 (2.1) TC_Q_102_CS, TC_Q_102: the station asks for plain charging rather than a bidirectional transfer"
    )
    available = list(needs.get("availableEnergyTransfer") or [])
    ac_family = str(requested).startswith("AC")
    ctx.check(
        "TC_Q_102: the needs offer a plain mode together with its bidirectional twin",
        (
            any(mode in available for mode in ("AC_single_phase", "AC_two_phase", "AC_three_phase"))
            and "AC_BPT" in available
        )
        if ac_family
        else ("DC" in available and "DC_BPT" in available),
        f"availableEnergyTransfer={available}",
        fr="Part 6 (2.1) TC_Q_102_CS, TC_Q_102: the needs offer a plain mode together with its bidirectional twin"
    )
    parameters = needs.get("v2xChargingParameters") or {}
    ctx.check(
        "TC_Q_102: the needs keep the V2X charging parameters and the control mode",
        needs.get("controlMode") == "ScheduledControl"
        and _v2x.powers_match(ctx, parameters),
        f"needs={needs}",
        fr="Part 6 (2.1) TC_Q_102_CS, TC_Q_102: the needs keep the V2X charging parameters and the control mode"
    )
    await ctx.settle(0.4)
    schedules = ctx.cp_calls("NotifyEVChargingSchedule")
    if str(ctx.cp.cfg.ev_protocol).strip().upper() != "CHADEMO":
        # The document requires the schedule notification for ISO 15118 and leaves it optional
        # for CHAdeMO, which is why it is asserted only where it is required (6.2.62, p809-878).
        ctx.check(
            "TC_Q_102: the station hands the schedule it follows to the CSMS",
            bool(schedules),
            f"NotifyEVChargingSchedule count={len(schedules)}",
            fr="Part 6 (2.1) TC_Q_102_CS, TC_Q_102: the station hands the schedule it follows to the CSMS"
        )
    check_station_payloads(ctx, "tc_q_102_cs_21")


@case21(
    id="TC_Q_104_CS",
    block=BLOCK,
    title="V2X Authorisation - ISO15118-20 - scheduled control",
    purpose=(
        "In a V2X session the station asks for a bidirectional transfer and hands the EV the two-step schedule the "
        "CSMS answers with, inside the limits the CSMS set."
    ),
    requirements="Q01.FR.03, Q02.FR.05, Q02.FR.07",
    preconditions="an EV that supports the V2X power transfer loop is connected",
    assertions=(
        "the needs the station forwards ask for a bidirectional transfer",
        "the transaction profile with two steps is accepted",
        "the schedule handed to the EV carries both steps inside the CSMS limits",
    ),
    fault=FaultSpec(
        name="ev_schedule_periods_dropped_21",
        description="Hands the EV only the first step of the schedule the CSMS sent.",
        expected_case="TC_Q_104_CS",
        expected_check="TC_Q_104: the schedule handed to the EV carries both steps inside the CSMS limits",
        station_switch="ev_schedule_periods_dropped",
    ),
    configure=lambda config: replace(
        _v2x_station()(config),
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A,W",
        },
    ),
)
async def tc_q_104_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    await ctx.cp.notify_ev_charging_needs()
    await ctx.settle(0.4)
    frames = [frame.payload or {} for frame in ctx.cp_calls("NotifyEVChargingNeeds")]
    needs = (frames[-1].get("chargingNeeds") or {}) if frames else {}
    # Table 424 step 1 names evseId, the requested transfer, the available transfer (the AC pair
    # or the DC pair), the control mode and both V2X powers. The case read three of the six and
    # required neither evseId nor an available-transfer family.
    available = set(needs.get("availableEnergyTransfer") or [])
    ctx.check(
        "TC_Q_104: the needs the station forwards ask for a bidirectional transfer",
        needs.get("requestedEnergyTransfer") in ("AC_BPT", "DC_BPT")
        and (
            {"AC_single_phase", "AC_BPT"}.issubset(available)
            or {"DC", "DC_BPT"}.issubset(available)
        )
        and needs.get("controlMode") == "ScheduledControl"
        and _v2x.powers_match(ctx, needs.get("v2xChargingParameters")),
        f"needs={needs}",
        fr="Part 6 TC_Q_104_CS, step 1 tool validation (requestedEnergyTransfer AC_BPT or DC_BPT, "
        "availableEnergyTransfer the AC pair or the DC pair, controlMode ScheduledControl, both "
        "V2X powers)",
    )
    ctx.check_equal(
        "TC_Q_104: the needs name the configured EVSE",
        (frames[-1] if frames else {}).get("evseId"),
        ctx.cp.cfg.evse_id,
        fr="Part 6 TC_Q_104_CS, step 1 tool validation (evseId must be <Configured evseId>)",
    )
    profile = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": {
                "id": 1041,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxProfile",
                "chargingProfileKind": "Relative",
                "transactionId": common.running_transaction(ctx).transaction_id,
                "chargingSchedule": [
                    {
                        "id": 1,
                        "chargingRateUnit": "W",
                        "chargingSchedulePeriod": [
                            {"startPeriod": 0, "limit": 1000, "numberPhases": 3},
                            {"startPeriod": 300, "limit": 2000, "numberPhases": 3},
                        ],
                    }
                ],
            },
        },
    )
    ctx.check_equal("TC_Q_104: the transaction profile with two steps is accepted", profile.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_104_CS, TC_Q_104: the transaction profile with two steps is accepted"
    )
    await ctx.settle(0.5)
    schedules = [frame.payload or {} for frame in ctx.cp_calls("NotifyEVChargingSchedule")]
    payload = schedules[-1] if schedules else {}
    schedule = payload.get("chargingSchedule") or {}
    periods = schedule.get("chargingSchedulePeriod") or []
    first = periods[0] if periods else {}
    second = periods[1] if len(periods) > 1 else {}
    ctx.check(
        "TC_Q_104: the schedule handed to the EV carries both steps inside the CSMS limits",
        payload.get("evseId") == ctx.cp.cfg.evse_id
        and first.get("startPeriod") == 0
        and (first.get("limit") or 0) <= 1000
        and second.get("startPeriod") == 300
        and (second.get("limit") or 0) <= 2000,
        f"schedule={schedule}",
        fr="Part 6 (2.1) TC_Q_104_CS, TC_Q_104: the schedule handed to the EV carries both steps inside the CSMS limits"
    )
    check_station_payloads(ctx, "tc_q_104_cs_21")


@case21(
    id="TC_Q_107_CS",
    block=BLOCK,
    title="V2X Authorisation - ISO15118-20 - charging only before starting V2X",
    purpose=(
        "A station configured to start in charging only asks for plain charging first, and only asks for a "
        "bidirectional transfer once the CSMS has named the modes it allows."
    ),
    requirements="Q01.FR.02, Q01.FR.03, Q02.FR.04, Q02.FR.06, Q02.FR.07",
    preconditions="the station always starts in charging only, even when the EV asks for a bidirectional transfer",
    assertions=(
        "the first needs the station sends ask for plain charging",
        "the station hands the charging only schedule to the EV",
        "the station accepts the allowed modes the CSMS names",
        "the station then asks again for a bidirectional transfer",
        "the station accepts the renegotiated profile under the same id",
        "the station hands the renegotiated schedule to the EV",
    ),
    fault=FaultSpec(
        name="allowed_energy_transfer_ignored_21",
        description="Accepts the allowed modes the CSMS names and never asks for the transfer again.",
        expected_case="TC_Q_107_CS",
        expected_check="TC_Q_107: the station then asks again for a bidirectional transfer",
        station_switch="allowed_energy_transfer_ignored",
    ),
    configure=lambda config: replace(
        config,
        v2x_session=True,
        v2x_control_mode="ScheduledControl",
        v2x_starts_charging_only=True,
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A,W",
        },
    ),
)
async def tc_q_107_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.set_default("NotifyEVChargingSchedule", {"status": "Accepted"})
    await common.energy_transfer_started(ctx)
    await ctx.cp.notify_ev_charging_needs()
    await ctx.settle(0.5)
    frames = [frame.payload or {} for frame in ctx.cp_calls("NotifyEVChargingNeeds")]
    first = (frames[-1].get("chargingNeeds") or {}) if frames else {}
    ctx.check(
        "TC_Q_107: the first needs the station sends ask for plain charging",
        first.get("requestedEnergyTransfer")
        in ("AC_single_phase", "AC_two_phase", "AC_three_phase", "DC", "DC_ACDP", "WPT")
        and bool(first.get("availableEnergyTransfer"))
        and (frames[-1] if frames else {}).get("evseId") == ctx.cp.cfg.evse_id,
        f"needs={first} evseId={(frames[-1] if frames else {}).get('evseId')}",
        fr="Part 6 TC_Q_107_CS, step 1 tool validation (evseId must be <Configured evseId>, "
        "requestedEnergyTransfer one of the plain modes, availableEnergyTransfer not omitted)",
    )
    profile = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": {
                "id": 1071,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxProfile",
                "chargingProfileKind": "Dynamic",
                "transactionId": common.running_transaction(ctx).transaction_id,
                "chargingSchedule": [
                    {
                        "id": 1,
                        "chargingRateUnit": "A",
                        "chargingSchedulePeriod": [
                            # The errata of 2026-02, 6.2.60, has this period carry
                            # operationMode ChargingOnly. The check below was already named "the
                            # charging only profile", and the profile never said so: a station
                            # could accept it for any reason.
                            {"startPeriod": 0, "limit": 16.0, "numberPhases": 3,
                             "operationMode": "ChargingOnly"}
                        ],
                    }
                ],
            },
        },
    )
    ctx.check_equal("TC_Q_107: the charging only profile is accepted", profile.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_107_CS, TC_Q_107: the charging only profile is accepted"
    )
    await ctx.settle(0.4)
    schedules = ctx.cp_calls("NotifyEVChargingSchedule")
    iso = str(ctx.cp.cfg.ev_protocol).strip().upper() != "CHADEMO"
    if iso:
        ctx.check(
            "TC_Q_107: the station hands the charging only schedule to the EV",
            bool(schedules),
            f"NotifyEVChargingSchedule count={len(schedules)}",
            fr="Part 6 (2.1) TC_Q_107_CS, TC_Q_107: the station hands the charging only schedule to the EV"
        )
    answer = await ctx.send(
        "NotifyAllowedEnergyTransfer", {"transactionId": common.running_transaction(ctx).transaction_id, "allowedEnergyTransfer": ["DC", "DC_BPT"]}
    )
    ctx.check_equal(
        "TC_Q_107: the station accepts the allowed modes the CSMS names", answer.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_107_CS, TC_Q_107: the station accepts the allowed modes the CSMS names"
    )
    await ctx.settle(0.8)
    frames = [frame.payload or {} for frame in ctx.cp_calls("NotifyEVChargingNeeds")]
    last = (frames[-1].get("chargingNeeds") or {}) if frames else {}
    ctx.check(
        "TC_Q_107: the station then asks again for a bidirectional transfer",
        len(frames) >= 2
        and last.get("requestedEnergyTransfer") in ("AC_BPT", "DC_BPT")
        and bool(last.get("availableEnergyTransfer"))
        and (frames[-1] if frames else {}).get("evseId") == ctx.cp.cfg.evse_id,
        f"needs={last} count={len(frames)}",
        fr="Part 6 TC_Q_107_CS, step 7 tool validation (evseId must be <Configured evseId>, "
        "requestedEnergyTransfer AC_BPT or DC_BPT, availableEnergyTransfer not omitted)",
    )
    renegotiated = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": {
                "id": 1071,
                "stackLevel": 0,
                "chargingProfilePurpose": "TxProfile",
                "chargingProfileKind": "Dynamic",
                "transactionId": common.running_transaction(ctx).transaction_id,
                "chargingSchedule": [
                    {
                        "id": 1,
                        "chargingRateUnit": "A",
                        "chargingSchedulePeriod": [
                            {"startPeriod": 0, "setpoint": -7.0, "operationMode": "CentralSetpoint"}
                        ],
                    }
                ],
            },
        },
    )
    ctx.check_equal(
        "TC_Q_107: the station accepts the renegotiated profile under the same id",
        renegotiated.get("status"),
        "Accepted",
        fr="Part 6 (2.1) TC_Q_107_CS, TC_Q_107: the station accepts the renegotiated profile under the same id"
    )
    await ctx.settle(0.5)
    after = ctx.cp_calls("NotifyEVChargingSchedule")
    if iso:
        ctx.check(
            "TC_Q_107: the station hands the renegotiated schedule to the EV",
            len(after) >= 2,
            f"NotifyEVChargingSchedule count={len(after)}",
            fr="Part 6 (2.1) TC_Q_107_CS, TC_Q_107: the station hands the renegotiated schedule to the EV"
        )
    check_station_payloads(ctx, "tc_q_107_cs_21")


@case21(
    id="TC_Q_117_CS",
    block=BLOCK,
    title="Frequency support - central V2X control - push",
    purpose=(
        "The CSMS installs a dynamic station-wide profile that drives the setpoint, and then pushes a new setpoint "
        "into it; the station reports the profile with the new setpoint and the time it changed."
    ),
    requirements="K28.FR.05, K28.FR.06, K28.FR.09",
    preconditions="the station supports dynamic profiles and offers a V2X session",
    assertions=(
        "the dynamic station-wide profile with a setpoint is accepted",
        "the station reports that profile with the setpoint it carries",
        "the pushed setpoint replaces it and the report shows the new one",
    ),
    fault=FaultSpec(
        name="dynamic_schedule_update_ignored_21",
        description="Accepts a pushed setpoint and leaves the schedule as it was.",
        expected_case="TC_Q_117_CS",
        expected_check="TC_Q_117: the pushed setpoint replaces it and the report shows the new one",
        station_switch="dynamic_schedule_update_ignored",
    ),
    configure=lambda config: replace(
        config,
        v2x_session=True,
        v2x_control_mode="DynamicControl",
        variables={
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A,W",
        },
    ),
)
async def tc_q_117_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    evse_id = ctx.cp.cfg.evse_id
    multiplier = float(ctx.cp.cfg.external_setpoint_multiplier)
    first_setpoint = round(8.0 * multiplier, 3)
    first_moment = datetime.now(timezone.utc)
    answer = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": 0,
            "chargingProfile": {
                "id": 123,
                "stackLevel": 0,
                "chargingProfilePurpose": "ChargingStationMaxProfile",
                "chargingProfileKind": "Dynamic",
                "chargingSchedule": [
                    {
                        "id": 1,
                        "chargingRateUnit": "W",
                        "chargingSchedulePeriod": [
                            {
                                "startPeriod": 0,
                                "setpoint": first_setpoint,
                                "operationMode": "CentralFrequency",
                            }
                        ],
                    }
                ],
            },
        },
    )
    ctx.check_equal(
        "TC_Q_117: the dynamic station-wide profile with a setpoint is accepted", answer.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_117_CS, TC_Q_117: the dynamic station-wide profile with a setpoint is accepted"
    )
    reported_answer, reported = await _profiles_of_purpose(ctx, 71, evse_id, "ChargingStationMaxProfile")
    profile = next((item for item in reported if item.get("id") == 123), {})
    schedule = profile.get("chargingSchedule") or {}
    if isinstance(schedule, list):
        schedule = schedule[0] if schedule else {}
    periods = schedule.get("chargingSchedulePeriod") or []
    ctx.check_equal(
        "TC_Q_117: the profile request is answered",
        reported_answer.get("status"),
        "Accepted",
        fr="Part 6 TC_Q_117_CS, step 4 tool validation (status must be Accepted)",
    )
    ctx.check(
        "TC_Q_117: the station reports that profile with the setpoint it carries",
        _near(profile.get("dynUpdateTime"), first_moment, 3.0)
        and len(periods) == 1
        and periods[0].get("startPeriod") == 0
        and periods[0].get("setpoint") == first_setpoint,
        f"profile={profile}",
        fr="Part 6 (2.1) TC_Q_117_CS, TC_Q_117: the station reports that profile with the setpoint it carries"
    )
    await ctx.settle(3.5)
    update_moment = datetime.now(timezone.utc)
    second_setpoint = round(6.0 * multiplier, 3)
    update = await ctx.send(
        "UpdateDynamicSchedule", {"chargingProfileId": 123, "scheduleUpdate": {"setpoint": second_setpoint}}
    )
    ctx.check_equal("TC_Q_117: the pushed setpoint is accepted", update.get("status"), "Accepted",
        fr="Part 6 (2.1) TC_Q_117_CS, TC_Q_117: the pushed setpoint is accepted"
    )
    reported_answer, reported = await _profiles_of_purpose(ctx, 72, evse_id, "ChargingStationMaxProfile")
    profile = next((item for item in reported if item.get("id") == 123), {})
    schedule = profile.get("chargingSchedule") or {}
    if isinstance(schedule, list):
        schedule = schedule[0] if schedule else {}
    periods = schedule.get("chargingSchedulePeriod") or []
    ctx.check_equal(
        "TC_Q_117: the second profile request is answered",
        reported_answer.get("status"),
        "Accepted",
        fr="Part 6 TC_Q_117_CS, step 10 tool validation (status must be Accepted)",
    )
    ctx.check(
        "TC_Q_117: the pushed setpoint replaces it and the report shows the new one",
        bool(periods)
        and periods[0].get("setpoint") == second_setpoint
        and _near(profile.get("dynUpdateTime"), update_moment, 1.5),
        f"profile={profile}",
        fr="Part 6 (2.1) TC_Q_117_CS, TC_Q_117: the pushed setpoint replaces it and the report shows the new one"
    )
    check_station_payloads(ctx, "tc_q_117_cs_21")


@case21(
    id="TC_Q_118_CS",
    block=BLOCK,
    title="Frequency support - central V2X control - duration expired",
    purpose=(
        "A dynamic schedule that drives the setpoint governs the charge while it lasts, and the profile underneath "
        "takes over again once its duration has run out."
    ),
    requirements="Q05.FR.07",
    preconditions="the station supports dynamic profiles and offers a V2X session",
    assertions=(
        "both profiles are accepted",
        "the composite schedule follows the setpoint while the dynamic schedule lasts",
        "the composite schedule falls back to the profile underneath once it has expired",
    ),
    fault=FaultSpec(
        name="schedule_duration_ignored_v2x_21",
        description="Keeps applying a V2X schedule after its own duration has run out.",
        expected_case="TC_Q_118_CS",
        expected_check="TC_Q_118: the composite schedule falls back to the profile underneath once it has expired",
        station_switch="schedule_duration_ignored",
    ),
    timeout=120.0,
    configure=lambda config: replace(
        config,
        v2x_session=True,
        v2x_control_mode="DynamicControl",
        variables={
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A,W",
        },
    ),
)
async def tc_q_118_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    evse_id = ctx.cp.cfg.evse_id
    multiplier = float(ctx.cp.cfg.external_setpoint_multiplier)
    base = {
        "id": 1181,
        "stackLevel": 0,
        "chargingProfilePurpose": "TxDefaultProfile",
        "chargingProfileKind": "Relative",
        "chargingSchedule": [
            {
                "id": 1,
                "chargingRateUnit": "W",
                "chargingSchedulePeriod": [
                    {"startPeriod": 0, "limit": round(6.0 * multiplier, 3), "operationMode": "ChargingOnly"}
                ],
            }
        ],
    }
    frequency = {
        "id": 1182,
        "stackLevel": 1,
        "chargingProfilePurpose": "TxDefaultProfile",
        # Table 842 step 3: kind Relative, with the duration on the schedule.
        "chargingProfileKind": "Relative",
        "chargingSchedule": [
            {
                "id": 1,
                "duration": 30,
                "chargingRateUnit": "W",
                "chargingSchedulePeriod": [
                    {"startPeriod": 0, "setpoint": round(8.0 * multiplier, 3), "operationMode": "CentralFrequency"}
                ],
            }
        ],
    }
    for profile, label in ((base, "the profile underneath"), (frequency, "the frequency-support profile")):
        answer = await ctx.send("SetChargingProfile", {"evseId": evse_id, "chargingProfile": profile})
        ctx.check_equal(f"TC_Q_118: {label} is accepted", answer.get("status"), "Accepted",
            fr="Part 6 (2.1) TC_Q_118_CS, the profile is accepted"
        )
    first = await ctx.send(
        "GetCompositeSchedule", {"evseId": evse_id, "duration": 20, "chargingRateUnit": "W"}
    )
    first_period = ((first.get("schedule") or {}).get("chargingSchedulePeriod") or [{}])[0]
    ctx.check(
        "TC_Q_118: the composite schedule follows the setpoint while the dynamic schedule lasts",
        first.get("status") == "Accepted"
        and first_period.get("operationMode") == "CentralFrequency"
        and first_period.get("setpoint") == round(8.0 * multiplier, 3),
        f"period={first_period}",
        fr="Part 6 (2.1) TC_Q_118_CS, TC_Q_118: the composite schedule follows the setpoint while the dynamic schedule lasts"
    )
    await ctx.settle(35.0)
    second = await ctx.send(
        "GetCompositeSchedule", {"evseId": evse_id, "duration": 20, "chargingRateUnit": "W"}
    )
    second_period = ((second.get("schedule") or {}).get("chargingSchedulePeriod") or [{}])[0]
    ctx.check(
        "TC_Q_118: the composite schedule falls back to the profile underneath once it has expired",
        second.get("status") == "Accepted"
        and second_period.get("operationMode") == "ChargingOnly"
        and second_period.get("limit") == round(6.0 * multiplier, 3),
        f"period={second_period}",
        fr="Part 6 (2.1) TC_Q_118_CS, TC_Q_118: the composite schedule falls back to the profile underneath once it has expired"
    )
    check_station_payloads(ctx, "tc_q_118_cs_21")
