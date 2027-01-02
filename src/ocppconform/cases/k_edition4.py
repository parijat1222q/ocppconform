"""OCPP 2.0.1 Edition 4 block K - Smart charging, the charging-profile cases.

These cases are about the profile store: what the station accepts, what it
rejects, and what it still holds afterwards. The schedule arithmetic that a
composite schedule needs is a separate capability and gets its own cases.

Edition 4 added these cases to 2.0.1, so this module is their home: the 2.1 list
reuses the run functions below where the 2.1 text asks for the same thing, and
keeps its own case where it does not.
"""

from __future__ import annotations

from ..case import CaseAborted, CaseContext, case
from ..faults import FaultSpec, register
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from . import _common as common

CERT_DIR = Path(__file__).resolve().parent.parent / "certs"

BLOCK = "K"
DOC = "OCPP 2.0.1 Part 6, Edition 4 (2025-12-03)"

def _start_schedule() -> str:
    """Now, to the minute, as an OCPP timestamp: when the profile takes effect.

    Truncated to the minute on purpose. A case that installs several profiles builds them seconds
    apart, and a start time that differs by a second makes their schedules start at different
    instants, which changes the composite schedule those cases assert. A minute is short enough to
    be "now" for a station and long enough that every profile in one case shares it.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:00Z")


def _profile(*, profile_id: int = 1, purpose: str = "TxDefaultProfile", unit: str = "A",
             limit: float = 16.0, stack_level: int = 0, transaction_id: str | None = None) -> dict:
    profile = {
        "id": profile_id,
        "stackLevel": stack_level,
        "chargingProfilePurpose": purpose,
        "chargingProfileKind": "Absolute",
        # The schema types chargingSchedule as an array of one to three schedules. An Absolute
        # profile's schedule has to carry startSchedule: a station that checks the document
        # rejects the request with ChargingProfileMissingRequiredStartSchedule, which is how a real
        # implementation (EVerest's libocpp) answered this case the first time it ran against one.
        "chargingSchedule": [
            {
                "id": 1,
                "startSchedule": _start_schedule(),
                "chargingRateUnit": unit,
                "chargingSchedulePeriod": [{"startPeriod": 0, "limit": limit, "numberPhases": 3}],
            }
        ],
    }
    if transaction_id is not None:
        profile["transactionId"] = transaction_id
    return profile


async def run_k_04_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    first = await ctx.send("SetChargingProfile", {"evseId": 0, "chargingProfile": _profile(limit=10.0)})
    ctx.check_equal(
        "the first profile is accepted",
        first.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_04_CS, step 2 tool validation: the SetChargingProfileResponse for the profile of step 1 "
        "has status Accepted",
    )
    second = await ctx.send("SetChargingProfile", {"evseId": 0, "chargingProfile": _profile(limit=20.0)})
    ctx.check_equal(
        "the replacement is accepted",
        second.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_04_CS, step 2: a second SetChargingProfileRequest carrying the same "
        "chargingProfile.id is answered Accepted as well",
    )
    stored = ctx.cp.charging_profiles
    limit = None
    if 1 in stored:
        schedule = stored[1].get("chargingSchedule") or {}
        if isinstance(schedule, list):
            schedule = schedule[0] if schedule else {}
        periods = schedule.get("chargingSchedulePeriod") or []
        limit = periods[0].get("limit") if periods else None
    ctx.check(
        "the station holds one profile for that id, with the new limit",
        len(stored) == 1 and limit == 20.0,
        f"profiles={list(stored)} limit={limit}",
        fr="Part 6 (2025-12-03) TC_K_04_CS, steps 1 and 2: a profile set for the same chargingProfile.id replaces the one "
        "already stored, so one profile is held and it carries the later limit",
    )
    asked = await ctx.send(
        "GetChargingProfiles", {"requestId": 104, "chargingProfile": {"chargingProfileId": [1]}}
    )
    ctx.check_equal(
        "the get is accepted",
        asked.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_04_CS, step 4 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.5)
    reported = _reports(ctx)
    ctx.check(
        "the station reports the profile it holds after the replacement",
        bool(reported),
        "no ReportChargingProfiles was sent",
        fr="Part 6 (2025-12-03) TC_K_04_CS, step 5: the station sends a ReportChargingProfilesRequest once the request of "
        "step 3 is accepted",
    )
    if reported:
        ids = [profile.get("id") for report in reported for profile in report.get("chargingProfile") or []]
        ctx.check(
            "the report names the replaced profile once",
            sorted(ids) == sorted([1]),
            f"ids={ids}",
            fr="Part 6 (2025-12-03) TC_K_04_CS, step 5 tool validation: the report carries chargingProfile, and the profile "
            "it names is the one the station holds after the step before",
        )

async def run_k_05_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await ctx.send("SetChargingProfile", {"evseId": 0, "chargingProfile": _profile()})
    cleared = await ctx.send("ClearChargingProfile", {"chargingProfileId": 1})
    ctx.check_equal(
        "the clear is accepted",
        cleared.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_05_CS, step 2 tool validation: ClearChargingProfileResponse status Accepted",
    )
    found = await ctx.send(
        "GetChargingProfiles", {"requestId": 5, "chargingProfile": {"chargingProfileId": [1]}}
    )
    ctx.check(
        "the station no longer holds the profile",
        found.get("status") == "NoProfiles",
        f"status={found.get('status')} profiles={found.get('chargingProfile')}",
        fr="Part 6 (2025-12-03) TC_K_05_CS, step 4 tool validation: GetChargingProfilesResponse status NoProfiles",
    )

async def run_k_11_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.energy_transfer_started(ctx)
    response = await ctx.send(
        "SetChargingProfile",
        {"evseId": 0, "chargingProfile": _profile(purpose="TxProfile", limit=16.0)},
    )
    ctx.check_equal(
        "the profile is rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 (2025-12-03) TC_K_11_CS, step 2 tool validation: SetChargingProfileResponse status Rejected",
    )
    ctx.check(
        "the station stores nothing",
        not ctx.cp.charging_profiles,
        f"profiles={list(ctx.cp.charging_profiles)}",
        fr="Part 6 (2025-12-03) TC_K_11_CS, step 2 tool validation: SetChargingProfileResponse status Rejected, so "
        "the profile of step 1 is not stored",
    )

async def run_k_12_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    response = await ctx.send(
        "SetChargingProfile", {"evseId": 0, "chargingProfile": _profile(unit="W", limit=6000.0)}
    )
    ctx.check_equal(
        "the profile is rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 (2025-12-03) TC_K_12_CS, step 2 tool validation: SetChargingProfileResponse status Rejected",
    )

async def run_k_14_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    response = await ctx.send(
        "SetChargingProfile",
        {"evseId": max((key[0] for key in ctx.cp.evs), default=1) + 1, "chargingProfile": _profile()},
    )
    ctx.check_equal(
        "the profile is rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 (2025-12-03) TC_K_14_CS, step 2 tool validation: SetChargingProfileResponse status Rejected",
    )

async def run_k_16_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.energy_transfer_started(ctx)
    response = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": _profile(purpose="TxProfile", transaction_id="UNKNOWN-TRANSACTION-ID"),
        },
    )
    ctx.check_equal(
        "the profile is rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 (2025-12-03) TC_K_16_CS, step 2 tool validation: SetChargingProfileResponse status Rejected",
    )

async def run_k_02_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    response = await ctx.send(
        "SetChargingProfile",
        {
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": _profile(purpose="TxProfile", transaction_id="UNKNOWN-TRANSACTION-ID"),
        },
    )
    ctx.check_equal(
        "the profile is rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 (2025-12-03) TC_K_02_CS, step 2 tool validation: SetChargingProfileResponse status Rejected",
    )
    ctx.check(
        "the station stores nothing",
        not ctx.cp.charging_profiles,
        f"profiles={list(ctx.cp.charging_profiles)}",
        fr="Part 6 (2025-12-03) TC_K_02_CS, step 2 tool validation: SetChargingProfileResponse status Rejected, so "
        "the profile of step 1 is not stored",
    )

async def run_k_07_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    response = await ctx.send(
        "ClearChargingProfile",
        {"chargingProfileCriteria": {"chargingProfilePurpose": "ChargingStationMaxProfile", "stackLevel": 0}},
    )
    ctx.check_equal(
        "the clear answers Unknown",
        response.get("status"),
        "Unknown",
        fr="Part 6 (2025-12-03) TC_K_07_CS, step 2 tool validation: ClearChargingProfileResponse status Unknown, "
        "because no ChargingStationMaxProfile at stackLevel 0 is held",
    )

async def run_k_08_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    response = await ctx.send("ClearChargingProfile", {"chargingProfileId": 424242})
    ctx.check_equal(
        "the clear answers Unknown",
        response.get("status"),
        "Unknown",
        fr="Part 6 (2025-12-03) TC_K_08_CS, step 2 tool validation: ClearChargingProfileResponse status Unknown, "
        "because the chargingProfileId of step 1 is not held",
    )

@case(
    id="TC_K_04_CS",
    block=BLOCK,
    title="Replace charging profile - With chargingProfileId",
    part6=f"{DOC}, TC_K_04_CS",
    purpose="A second profile with the same id replaces the first, and the station reports Accepted.",
    requirements="K01.FR.05",
    preconditions="a TxDefaultProfile with that id is installed",
    assertions=(
        "the first profile is accepted",
        "the replacement is accepted",
        "the station holds one profile for that id, with the new limit",
        "the station reports the profile it holds after the replacement",
        "the report names the replaced profile once",
    ),
    fault=FaultSpec(
        name="profile_replace_appends_21",
        description="Keeps the old profile and adds the new one instead of replacing it.",
        expected_case="TC_K_04_CS",
        expected_check="the station holds one profile for that id, with the new limit",
        station_switch="charging_profile_replace_appends",
    ),
)
async def tc_k_04_cs(ctx: CaseContext) -> None:
    await run_k_04_cs(ctx)

@case(
    id="TC_K_05_CS",
    block=BLOCK,
    title="Clear Charging Profile - With chargingProfileId",
    part6=f"{DOC}, TC_K_05_CS",
    purpose="Clearing by profile id is accepted, and a later request for that id finds no profile.",
    requirements="K10.FR.03",
    preconditions="a TxDefaultProfile with that id is installed",
    assertions=(
        "the clear is accepted",
        "the station no longer holds the profile",
    ),
    fault=FaultSpec(
        name="clear_profile_ignored_21",
        description="Answers Accepted to a clear and keeps the profile.",
        expected_case="TC_K_05_CS",
        expected_check="the station no longer holds the profile",
        station_switch="charging_profile_clear_ignored",
    ),
)
async def tc_k_05_cs(ctx: CaseContext) -> None:
    await run_k_05_cs(ctx)

@case(
    id="TC_K_11_CS",
    block=BLOCK,
    title="Set Charging Profile - Unable to set TxProfile on all EVSE at once",
    part6=f"{DOC}, TC_K_11_CS",
    purpose="A TxProfile for evseId 0 is rejected: a transaction profile belongs to one EVSE.",
    requirements="K01.FR.04, K01.FR.16",
    preconditions="a transaction is running on one EVSE",
    assertions=("the profile is rejected", "the station stores nothing"),
    fault=FaultSpec(
        name="tx_profile_all_evse_accepted_21",
        description="Accepts a TxProfile addressed to all EVSE at once.",
        expected_case="TC_K_11_CS",
        expected_check="the profile is rejected",
        station_switch="tx_profile_all_evse_accepted",
    ),
)
async def tc_k_11_cs(ctx: CaseContext) -> None:
    await run_k_11_cs(ctx)

@case(
    id="TC_K_12_CS",
    block=BLOCK,
    title="Set Charging Profile - ChargerRateUnit Rejected",
    part6=f"{DOC}, TC_K_12_CS",
    purpose="A charging rate unit the station does not declare is rejected.",
    requirements="K01.FR.26",
    preconditions="the station declares the amp rate unit and not the watt one",
    assertions=("the profile is rejected",),
    fault=FaultSpec(
        name="unsupported_rate_unit_accepted_21",
        description="Accepts a profile whose charging rate unit it does not support.",
        expected_case="TC_K_12_CS",
        expected_check="the profile is rejected",
        station_switch="unsupported_rate_unit_accepted",
    ),
)
async def tc_k_12_cs(ctx: CaseContext) -> None:
    await run_k_12_cs(ctx)

@case(
    id="TC_K_14_CS",
    block=BLOCK,
    title="Set Charging Profile - Unexisting EVSEid",
    part6=f"{DOC}, TC_K_14_CS",
    purpose="A profile addressed to an EVSE the station does not have is rejected.",
    requirements="K01.FR.28",
    preconditions="the station has fewer EVSE than the one addressed",
    assertions=("the profile is rejected",),
    fault=FaultSpec(
        name="unknown_evse_profile_accepted_21",
        description="Accepts a profile for an EVSE that does not exist.",
        expected_case="TC_K_14_CS",
        expected_check="the profile is rejected",
        station_switch="unknown_evse_profile_accepted",
    ),
)
async def tc_k_14_cs(ctx: CaseContext) -> None:
    await run_k_14_cs(ctx)

@case(
    id="TC_K_16_CS",
    block=BLOCK,
    title="Set Charging Profile - Unknown transactionId",
    part6=f"{DOC}, TC_K_16_CS",
    purpose="A TxProfile that names a transaction the station does not know is rejected.",
    requirements="K01.FR.33",
    preconditions="a transaction is running on one EVSE",
    assertions=("the profile is rejected",),
    fault=FaultSpec(
        name="unknown_transaction_profile_accepted_21",
        description="Accepts a TxProfile that names a transaction it does not know.",
        expected_case="TC_K_16_CS",
        expected_check="the profile is rejected",
        station_switch="unknown_transaction_profile_accepted",
    ),
)
async def tc_k_16_cs(ctx: CaseContext) -> None:
    await run_k_16_cs(ctx)

@case(
    id="TC_K_02_CS",
    block=BLOCK,
    title="Set Charging Profile - TxProfile without ongoing transaction on the EVSE",
    part6=f"{DOC}, TC_K_02_CS",
    purpose="A TxProfile that names a transaction the station does not have is rejected when no "
            "transaction runs on that EVSE.",
    requirements="K01.FR.04, K01.FR.07, K01.FR.09",
    preconditions="no transaction runs on the addressed EVSE",
    assertions=("the profile is rejected", "the station stores nothing"),
    fault=FaultSpec(
        name="tx_profile_without_transaction_accepted_21",
        description="Accepts a TxProfile although no transaction runs on the EVSE.",
        expected_case="TC_K_02_CS",
        expected_check="the profile is rejected",
        station_switch="unknown_transaction_profile_accepted",
    ),
)
async def tc_k_02_cs(ctx: CaseContext) -> None:
    await run_k_02_cs(ctx)

@case(
    id="TC_K_07_CS",
    block=BLOCK,
    title="Clear Charging Profile - With unknown stackLevel/purpose",
    part6=f"{DOC}, TC_K_07_CS",
    purpose="A clear whose criteria match no installed profile answers Unknown.",
    requirements="K10.FR.01",
    preconditions="no ChargingStationMaxProfile is installed",
    assertions=("the clear answers Unknown",),
    fault=FaultSpec(
        name="clear_unknown_profile_accepted_stack_21",
        description="Answers Accepted when no profile matched the criteria.",
        expected_case="TC_K_07_CS",
        expected_check="the clear answers Unknown",
        station_switch="clear_profile_unknown_accepted",
    ),
)
async def tc_k_07_cs(ctx: CaseContext) -> None:
    await run_k_07_cs(ctx)

@case(
    id="TC_K_08_CS",
    block=BLOCK,
    title="Clear Charging Profile - Without previous charging profile",
    part6=f"{DOC}, TC_K_08_CS",
    purpose="A clear for a profile id the station never stored answers Unknown.",
    requirements="K10.FR.01",
    preconditions="no profile with that id was installed",
    assertions=("the clear answers Unknown",),
    fault=FaultSpec(
        name="clear_unknown_profile_accepted_id_21",
        description="Answers Accepted for a profile id it never stored.",
        expected_case="TC_K_08_CS",
        expected_check="the clear answers Unknown",
        station_switch="clear_profile_unknown_accepted",
    ),
)
async def tc_k_08_cs(ctx: CaseContext) -> None:
    await run_k_08_cs(ctx)


async def run_k_39_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    response = await ctx.send("GetCompositeSchedule", {"evseId": 0, "duration": 300})
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_39_CS, step 2 tool validation: GetCompositeScheduleResponse status Accepted",
    )
    schedule = response.get("schedule") or {}
    ctx.check_equal(
        "the schedule is for evseId 0",
        schedule.get("evseId"),
        0,
        fr="Part 6 (2025-12-03) TC_K_39_CS, step 2 tool validation: evseId 0, the evseId the request of step 1 named",
    )
    ctx.check_equal(
        "the schedule lasts the requested 300 seconds",
        schedule.get("duration"),
        300,
        fr="Part 6 (2025-12-03) TC_K_39_CS, step 2 tool validation: duration is 300",
    )
    ctx.check(
        "the schedule starts at period 0",
        [period.get("startPeriod") for period in schedule.get("chargingSchedulePeriod") or []] == [0],
        f"periods={schedule.get('chargingSchedulePeriod')}",
        fr="Part 6 (2025-12-03) TC_K_39_CS, step 2 tool validation: startPeriod 0",
    )


@case(
    id="TC_K_39_CS",
    block=BLOCK,
    title="Get Composite Schedule - No ChargingProfile installed",
    part6=f"{DOC}, TC_K_39_CS",
    purpose="With no profile installed the station still answers with a schedule: its own limit from "
            "period 0 for the requested duration.",
    requirements="K08.FR.02, K08.FR.03, K08.FR.06",
    preconditions="no charging profile is installed",
    assertions=(
        "the request is accepted",
        "the schedule lasts the requested 300 seconds",
        "the schedule starts at period 0",
    ),
    fault=FaultSpec(
        name="composite_schedule_without_profiles_rejected",
        description="Rejects a composite schedule request because no profile is installed.",
        expected_case="TC_K_39_CS",
        expected_check="the request is accepted",
        station_switch="composite_schedule_without_profiles_rejected",
    ),
)
async def tc_k_39_cs(ctx: CaseContext) -> None:
    await run_k_39_cs(ctx)


#: The step index and the limit must match exactly; only a boundary is allowed the precision
#: the timestamps themselves lose. See :func:`composite_periods_match`.
COMPOSITE_BOUNDARY_TOLERANCE_S = 1


def composite_periods_match(
    periods,
    *,
    profile_start_schedule,
    composite_start,
    tolerance: int = COMPOSITE_BOUNDARY_TOLERANCE_S,
):
    """Whether a composite schedule matches what stacking two profiles must produce.

    The composite schedule starts when the station is asked; the profiles start at their own
    startSchedule, which is earlier. A boundary therefore appears in the composite at
    (profile startPeriod - how long ago the profile started), so the expected boundaries depend
    on that shift, not on the profile's own offsets.

    The shift is not knowable to the second from the two timestamps: the profile's startSchedule
    is cut to the minute and scheduleStart carries whole seconds, so the two sides of the
    subtraction lose different fractions of a second and a correct station can land a boundary a
    second either side of the arithmetic. CI run 52012239240 is the evidence - periods 59 and 109
    against an expectation of 60 and 110, shift=40s - and run 52008625399 passed the same case
    because that run's fractional second happened to be exact. Timing luck is not a test result,
    so the boundary carries the tolerance and everything else stays exact: the step index, the
    limit, and the number of steps. A station that is a whole step out, or two seconds out, still
    fails.

    Returns (ok, expected, shift) so the caller can report what it compared.
    """
    parsed_composite = common.parse_timestamp(composite_start)
    parsed_profile = common.parse_timestamp(profile_start_schedule)
    shift = 0
    if parsed_composite is not None and parsed_profile is not None:
        shift = round((parsed_composite - parsed_profile).total_seconds())
    expected = [(0, 7.0), (100 - shift, 9.0), (150 - shift, 8.0)]
    if len(periods) != len(expected):
        return False, expected, shift
    ok = all(
        period[0] is not None
        and abs(period[0] - wanted[0]) <= tolerance
        and period[1] is not None
        and abs(period[1] - wanted[1]) < 1e-9
        for period, wanted in zip(periods, expected)
    )
    return ok, expected, shift


async def run_k_40_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    # The preparations' two profiles, field for field: stackLevel 0 runs 400 s with 6, 8, 10, and
    # stackLevel 1 runs 150 s with 7, 9. The higher stack level is the one in force until it expires.
    base = _profile(profile_id=1, limit=6.0, stack_level=0)
    base["chargingSchedule"][0]["duration"] = 400
    base["chargingSchedule"][0]["startSchedule"] = _past(45)
    base["chargingSchedule"][0]["chargingSchedulePeriod"] = [
        {"startPeriod": 0, "limit": 6.0, "numberPhases": 3},
        {"startPeriod": 100, "limit": 8.0, "numberPhases": 3},
        {"startPeriod": 200, "limit": 10.0, "numberPhases": 3},
    ]
    higher = _profile(profile_id=2, limit=7.0, stack_level=1)
    higher["chargingSchedule"][0]["duration"] = 150
    higher["chargingSchedule"][0]["startSchedule"] = _past(45)
    higher["chargingSchedule"][0]["chargingSchedulePeriod"] = [
        {"startPeriod": 0, "limit": 7.0, "numberPhases": 3},
        {"startPeriod": 100, "limit": 9.0, "numberPhases": 3},
    ]
    for profile in (base, higher):
        response = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": profile})
        ctx.check_equal(
            "each profile is accepted",
            response.get("status"),
            "Accepted",
            fr="Part 6 (2025-12-03) TC_K_40_CS, step 2 tool validation: the composite is built from a profile at "
            "stackLevel 1 and one at stackLevel 0, which the case sets before step 1",
        )
    response = await ctx.send("GetCompositeSchedule", {"evseId": 1, "duration": 350})
    ctx.check_equal(
        "the composite request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_40_CS, step 2 tool validation: GetCompositeScheduleResponse status Accepted",
    )
    schedule = response.get("schedule") or {}
    periods = schedule.get("chargingSchedulePeriod") or []
    got = [(period.get("startPeriod"), period.get("limit")) for period in periods]
    # The composite schedule starts when the station is asked, and the profiles start at their own
    # startSchedule, which is earlier. A period boundary therefore appears in the composite at
    # (profile startPeriod - how long ago the profile started), and a case that compares against
    # the profile's own offsets fails against any station that computes this correctly - which is
    # what happened the first time these profiles carried a startSchedule at all.
    # The response field is scheduleStart; startSchedule is what the request side calls it.
    # x is how long ago the profiles started, so a boundary the profile puts at 100 appears in the
    # composite at 100 - x. The table fixes the limit at each of those offsets; a station that
    # splits a period in two without changing the limit is not wrong.
    composite_start = schedule.get("scheduleStart") or schedule.get("startSchedule")
    try:
        started = datetime.fromisoformat(str(base["chargingSchedule"][0]["startSchedule"]).replace("Z", "+00:00"))
        began = datetime.fromisoformat(str(composite_start).replace("Z", "+00:00"))
        shift = (began - started).total_seconds()
    except (KeyError, TypeError, ValueError):
        shift = 0.0
    expected_offsets = [0.0, 100.0 - shift, 150.0 - shift, 200.0 - shift]
    expected_limits = [7.0, 9.0, 8.0, 10.0]
    got_at = []
    for offset in expected_offsets:
        value = None
        for start, limit in got:
            if start <= offset:
                value = limit
        got_at.append(value)
    ok = got_at == expected_limits
    expected = list(zip(expected_offsets, expected_limits))
    ctx.check(
        "the composite follows the highest stack level at each step",
        ok,
        f"periods={got} expected={expected} shift={shift}s",
        fr="Part 6 (2025-12-03) TC_K_40_CS, step 2 tool validation: startPeriod 0 limit 7, (100 - x) limit 9 and "
        "(150 - x) limit 8 * <limit multiplier>, the lowest limit that applies at each step of the two profiles",
    )


@case(
    id="TC_K_40_CS",
    block=BLOCK,
    title="Get Composite Schedule - Stacking ChargingProfiles",
    part6=f"{DOC}, TC_K_40_CS",
    purpose="Two profiles with different stack levels stack: at every step the lower limit wins, "
            "whichever profile it comes from.",
    requirements="K08.FR.02, K08.FR.06",
    preconditions="a stackLevel 0 and a stackLevel 1 TxDefaultProfile are installed on the EVSE",
    assertions=(
        "each profile is accepted",
        "the composite request is accepted",
        "the composite follows the highest stack level at each step",
    ),
    fault=FaultSpec(
        name="stack_precedence_ignored",
        description="Lets every stack level contribute and keeps the lowest, so a lower stack level caps a higher one.",
        expected_case="TC_K_40_CS",
        expected_check="the composite follows the highest stack level at each step",
        station_switch="composite_ignores_stack_precedence",
    ),
)
async def tc_k_40_cs(ctx: CaseContext) -> None:
    await run_k_40_cs(ctx)


async def run_k_47_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    evse = max((key[0] for key in ctx.cp.evs), default=1) + 1
    response = await ctx.send("GetCompositeSchedule", {"evseId": evse, "duration": 300})
    ctx.check_equal(
        "the request is rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 (2025-12-03) TC_K_47_CS, step 2 tool validation: GetCompositeScheduleResponse status Rejected "
        "for the evseId <Configured number of evse> + 1 the request of step 1 named",
    )
    ctx.check(
        "no schedule is returned",
        not response.get("schedule"),
        f"schedule={response.get('schedule')}",
        fr="Part 6 (2025-12-03) TC_K_47_CS, step 2 tool validation: schedule is omitted",
    )


@case(
    id="TC_K_47_CS",
    block=BLOCK,
    title="Get Composite Schedule - Unknown EVSEId",
    part6=f"{DOC}, TC_K_47_CS",
    purpose="A composite schedule for an EVSE the station does not have is rejected, with no schedule.",
    requirements="K08.FR.05",
    preconditions="the station has fewer EVSE than the one addressed",
    assertions=("the request is rejected", "no schedule is returned"),
    fault=FaultSpec(
        name="composite_schedule_unknown_evse_accepted",
        description="Answers with a schedule for an EVSE that does not exist.",
        expected_case="TC_K_47_CS",
        expected_check="the request is rejected",
        station_switch="composite_schedule_unknown_evse_accepted",
    ),
)
async def tc_k_47_cs(ctx: CaseContext) -> None:
    await run_k_47_cs(ctx)


def _reports(ctx: CaseContext) -> list[dict]:
    return [frame.payload or {} for frame in ctx.cp_calls("ReportChargingProfiles")]


async def _install(ctx: CaseContext, *, profile_id: int, evse_id: int, purpose: str = "TxDefaultProfile",
                   stack_level: int = 0, limit: float = 16.0) -> dict:
    profile = _profile(profile_id=profile_id, purpose=purpose, limit=limit, stack_level=stack_level)
    response = await ctx.send("SetChargingProfile", {"evseId": evse_id, "chargingProfile": profile})
    if response.get("status") != "Accepted":
        # A station that will not take the profile has nothing for these cases to report or clear.
        # Raising a bare RuntimeError filed that as our own code failing; the case stops with the
        # station's own answer in the verdict instead. It is a fail, not a skip: a station that
        # cannot install a charging profile is the finding.
        raise CaseAborted(
            "the station refused the profile this case installs (SetChargingProfile answered "
            f"{response.get('status')!r}), so the case has nothing to report"
        )
    return response


async def run_k_01_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    installed = await _install(ctx, profile_id=1, evse_id=1)
    ctx.check_equal(
        "the profile is accepted",
        installed.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_01_CS, step 2 tool validation: SetChargingProfileResponse status Accepted for the "
        "profile the case installs at step 1",
    )
    response = await ctx.send("GetChargingProfiles", {"requestId": 101, "chargingProfile": {}})
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_01_CS, step 4: the GetChargingProfilesResponse answers the request of step 3",
    )
    await ctx.settle(0.5)
    reports = _reports(ctx)
    ctx.check(
        "the station reports the profiles it holds",
        bool(reports),
        "no ReportChargingProfiles was sent",
        fr="Part 6 (2025-12-03) TC_K_01_CS, step 5: the station sends a ReportChargingProfilesRequest for the profiles "
        "it holds",
    )
    if reports:
        reported = reports[0]
        ctx.check_equal(
            "the report carries the request id",
            reported.get("requestId"),
            101,
            fr="Part 6 (2025-12-03) TC_K_01_CS, step 5: the report carries the requestId of the GetChargingProfilesRequest",
        )
        ctx.check_equal(
            "the report names the EVSE",
            reported.get("evseId"),
            1,
            fr="Part 6 (2025-12-03) TC_K_01_CS, step 5: the report names the evseId the profile was installed for",
        )
        ids = [profile.get("id") for profile in reported.get("chargingProfile") or []]
        ctx.check(
            "the report carries the installed profile",
            ids == [1],
            f"ids={ids}",
            fr="Part 6 (2025-12-03) TC_K_01_CS, steps 1 and 5: the TxDefaultProfile installed for the EVSE at step 1 is "
            "the one the report names",
        )


@case(
    id="TC_K_01_CS",
    block=BLOCK,
    title="Set Charging Profile - TxDefaultProfile - Specific EVSE",
    part6=f"{DOC}, TC_K_01_CS",
    purpose="A TxDefaultProfile for one EVSE is accepted, and the station reports it back when the "
            "CSMS asks for the profiles of that EVSE.",
    requirements="K01.FR.07, K01.FR.15",
    preconditions="no profile is installed on the EVSE",
    assertions=(
        "the request is accepted",
        "the station reports the profiles it holds",
        "the report carries the installed profile",
    ),
    fault=FaultSpec(
        name="charging_profiles_not_reported",
        description="Answers GetChargingProfiles and never sends the profiles back.",
        expected_case="TC_K_01_CS",
        expected_check="the station reports the profiles it holds",
        station_switch="charging_profiles_not_reported",
    ),
)
async def tc_k_01_cs(ctx: CaseContext) -> None:
    await run_k_01_cs(ctx)


async def run_k_10_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    installed = await _install(ctx, profile_id=2, evse_id=0)
    ctx.check_equal(
        "the profile for evseId 0 is accepted",
        installed.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_10_CS, step 2 tool validation: SetChargingProfileResponse status Accepted for the "
        "profile the case installs at step 1",
    )
    response = await ctx.send("GetChargingProfiles", {"requestId": 110, "chargingProfile": {}})
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_10_CS, step 4: the GetChargingProfilesResponse answers the request of step 3",
    )
    await ctx.settle(0.5)
    reports = _reports(ctx)
    ctx.check(
        "the station reports the profiles it holds",
        bool(reports),
        "no ReportChargingProfiles was sent",
        fr="Part 6 (2025-12-03) TC_K_10_CS, step 5: the station sends a ReportChargingProfilesRequest",
    )
    if reports:
        ctx.check_equal(
            "the report names evseId 0",
            reports[0].get("evseId"),
            0,
            fr="Part 6 (2025-12-03) TC_K_10_CS, step 5 tool validation: EVSEId is the configured EVSEId, and this case "
            "installs the profile for evseId 0, the whole station",
        )


@case(
    id="TC_K_10_CS",
    block=BLOCK,
    title="Set Charging Profile - TxDefaultProfile - All EVSE",
    part6=f"{DOC}, TC_K_10_CS",
    purpose="A TxDefaultProfile for all EVSE at once is accepted and reported with evseId 0.",
    requirements="K01.FR.07, K01.FR.14",
    preconditions="no profile is installed",
    assertions=(
        "the request is accepted",
        "the station reports the profiles it holds",
        "the report names evseId 0",
    ),
    fault=FaultSpec(
        name="charging_profiles_not_reported_all_evse",
        description="Answers GetChargingProfiles for all EVSE and never sends the profiles back.",
        expected_case="TC_K_10_CS",
        expected_check="the station reports the profiles it holds",
        station_switch="charging_profiles_not_reported",
    ),
)
async def tc_k_10_cs(ctx: CaseContext) -> None:
    await run_k_10_cs(ctx)


async def run_k_29_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await _install(ctx, profile_id=3, evse_id=0)
    response = await ctx.send("GetChargingProfiles", {"requestId": 129, "chargingProfile": {}})
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_29_CS, step 2 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.5)
    reports = _reports(ctx)
    ctx.check(
        "a report is sent for evseId 0",
        any(r.get("evseId") == 0 for r in reports),
        f"reports={reports}",
        fr="Part 6 (2025-12-03) TC_K_29_CS, step 3 tool validation: the ReportChargingProfilesRequest carries "
        "requestId <Generated requestId> and chargingProfile <Generated ChargingProfile1> with "
        "chargingProfilePurpose ChargingStationMaxProfile",
    )


@case(
    id="TC_K_29_CS",
    block=BLOCK,
    title="Get Charging Profile - EvseId 0",
    part6=f"{DOC}, TC_K_29_CS",
    purpose="Asking for the profiles of evseId 0 is accepted, and the station answers with a report for "
            "that EVSE.",
    requirements="K09.FR.02, K09.FR.05",
    preconditions="a TxDefaultProfile for all EVSE is installed",
    assertions=("the request is accepted", "a report is sent for evseId 0"),
    fault=FaultSpec(
        name="charging_profiles_not_reported_evse0",
        description="Answers the request for evseId 0 and sends no report.",
        expected_case="TC_K_29_CS",
        expected_check="a report is sent for evseId 0",
        station_switch="charging_profiles_not_reported",
    ),
)
async def tc_k_29_cs(ctx: CaseContext) -> None:
    await run_k_29_cs(ctx)


async def run_k_30_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await _install(ctx, profile_id=4, evse_id=1)
    response = await ctx.send("GetChargingProfiles", {"requestId": 130, "chargingProfile": {}})
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_30_CS, step 2 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.5)
    reports = _reports(ctx)
    ctx.check(
        "a report is sent for that EVSE",
        any(r.get("evseId") == 1 for r in reports),
        f"reports={reports}",
        fr="Part 6 (2025-12-03) TC_K_30_CS, step 3 tool validation: the ReportChargingProfilesRequest carries "
        "requestId <Generated requestId> and chargingProfile <Generated ChargingProfile>",
    )


@case(
    id="TC_K_30_CS",
    block=BLOCK,
    title="Get Charging Profile - EvseId > 0",
    part6=f"{DOC}, TC_K_30_CS",
    purpose="Asking for the profiles of one EVSE is accepted, and the station answers with a report for "
            "that EVSE.",
    requirements="K09.FR.02, K09.FR.04",
    preconditions="a TxDefaultProfile is installed on that EVSE",
    assertions=("the request is accepted", "a report is sent for that EVSE"),
    fault=FaultSpec(
        name="charging_profiles_not_reported_evse1",
        description="Answers the request for one EVSE and sends no report.",
        expected_case="TC_K_30_CS",
        expected_check="a report is sent for that EVSE",
        station_switch="charging_profiles_not_reported",
    ),
)
async def tc_k_30_cs(ctx: CaseContext) -> None:
    await run_k_30_cs(ctx)


async def run_k_32_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await _install(ctx, profile_id=5, evse_id=1)
    await _install(ctx, profile_id=6, evse_id=1, limit=20.0)
    response = await ctx.send("GetChargingProfiles", {"requestId": 132, "chargingProfile": {"chargingProfileId": [6]}})
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_32_CS, step 2 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.5)
    reports = _reports(ctx)
    ids = [profile.get("id") for report in reports for profile in report.get("chargingProfile") or []]
    ctx.check(
        "only the profile asked for is reported",
        ids == [6],
        f"ids={ids}",
        fr="Part 6 (2025-12-03) TC_K_32_CS, step 3 tool validation: the ReportChargingProfilesRequest carries "
        "chargingProfile <Configured chargingProfile>, the profile the request of step 1 named by its id",
    )


@case(
    id="TC_K_32_CS",
    block=BLOCK,
    title="Get Charging Profile - chargingProfileId",
    part6=f"{DOC}, TC_K_32_CS",
    purpose="A request for one profile id reports that profile and no other.",
    requirements="K09.FR.01, K09.FR.02",
    preconditions="two profiles are installed on the EVSE",
    assertions=("the request is accepted", "only the profile asked for is reported"),
    fault=FaultSpec(
        name="charging_profile_id_filter_ignored",
        description="Reports every installed profile instead of the one asked for.",
        expected_case="TC_K_32_CS",
        expected_check="only the profile asked for is reported",
        station_switch="charging_profile_id_filter_ignored",
    ),
)
async def tc_k_32_cs(ctx: CaseContext) -> None:
    await run_k_32_cs(ctx)


async def run_k_31_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await _install(ctx, profile_id=11, evse_id=0)
    await _install(ctx, profile_id=12, evse_id=1)
    response = await ctx.send("GetChargingProfiles", {"requestId": 131, "chargingProfile": {}})
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_31_CS, step 2 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.6)
    evses = sorted({report.get("evseId") for report in _reports(ctx)})
    # Containment, not equality: a station may hold its operator's profiles on other EVSEs,
    # and reporting those too is what the document asks of it. What the case needs is that the
    # two it installed are reported.
    ctx.check(
        "the station reports for every EVSE it holds a profile for",
        {0, 1}.issubset(set(evses)),
        f"evseIds={evses}",
        fr="Part 6 (2025-12-03) TC_K_31_CS, step 3 tool validation: the ReportChargingProfilesRequest carries "
        "chargingProfiles <Configured ChargingProfiles>, one report for each EVSE the station holds a profile for",
    )


@case(
    id="TC_K_31_CS",
    block=BLOCK,
    title="Get Charging Profile - No EvseId",
    part6=f"{DOC}, TC_K_31_CS",
    purpose="A request that names no EVSE reports the profiles of every EVSE, not just one.",
    requirements="K09.FR.02, K09.FR.06",
    preconditions="profiles are installed for evseId 0 and for one EVSE",
    assertions=("the request is accepted", "the station reports for every EVSE it holds a profile for"),
    fault=FaultSpec(
        name="charging_profiles_reported_for_one_evse_only",
        description="Reports only the first EVSE although the request named none.",
        expected_case="TC_K_31_CS",
        expected_check="the station reports for every EVSE it holds a profile for",
        station_switch="charging_profiles_reported_for_one_evse_only",
    ),
)
async def tc_k_31_cs(ctx: CaseContext) -> None:
    await run_k_31_cs(ctx)


async def run_k_33_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await _install(ctx, profile_id=21, evse_id=1, stack_level=0, limit=16.0)
    await _install(ctx, profile_id=22, evse_id=1, stack_level=1, limit=8.0)
    response = await ctx.send(
        "GetChargingProfiles", {"requestId": 133, "chargingProfile": {"stackLevel": 1}}
    )
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_33_CS, step 2 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.6)
    ids = [profile.get("id") for report in _reports(ctx) for profile in report.get("chargingProfile") or []]
    ctx.check(
        "only the profile at that stack level is reported",
        ids == [22],
        f"ids={ids}",
        fr="Part 6 (2025-12-03) TC_K_33_CS, step 3 tool validation: the ReportChargingProfilesRequest carries "
        "chargingProfile <Configured ChargingProfile>, the profile at the stackLevel the request of step 1 named",
    )


@case(
    id="TC_K_33_CS",
    block=BLOCK,
    title="Get Charging Profile - EvseId > 0 + stackLevel",
    part6=f"{DOC}, TC_K_33_CS",
    purpose="A stack level in the request narrows the report to the profile at that level.",
    requirements="K09.FR.02, K09.FR.04",
    preconditions="two profiles with different stack levels are installed on the EVSE",
    assertions=("the request is accepted", "only the profile at that stack level is reported"),
    fault=FaultSpec(
        name="charging_profile_stack_filter_ignored",
        description="Reports every profile although the request named a stack level.",
        expected_case="TC_K_33_CS",
        expected_check="only the profile at that stack level is reported",
        station_switch="charging_profile_stack_filter_ignored",
    ),
)
async def tc_k_33_cs(ctx: CaseContext) -> None:
    await run_k_33_cs(ctx)


async def run_k_35_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await _install(ctx, profile_id=31, evse_id=0, purpose="ChargingStationMaxProfile", limit=32.0)
    await _install(ctx, profile_id=32, evse_id=0, purpose="TxDefaultProfile", limit=16.0)
    response = await ctx.send(
        "GetChargingProfiles",
        {"requestId": 135, "chargingProfile": {"chargingProfilePurpose": "ChargingStationMaxProfile"}},
    )
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_35_CS, step 2 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.6)
    ids = [profile.get("id") for report in _reports(ctx) for profile in report.get("chargingProfile") or []]
    ctx.check(
        "only the profile with that purpose is reported",
        ids == [31],
        f"ids={ids}",
        fr="Part 6 (2025-12-03) TC_K_35_CS, step 3 tool validation: the ReportChargingProfilesRequest carries "
        "ChargingProfile <Configured ChargingProfile>, the one at the purpose the request of step 1 named",
    )


@case(
    id="TC_K_35_CS",
    block=BLOCK,
    title="Get Charging Profile - EvseId > 0 + chargingProfilePurpose",
    part6=f"{DOC}, TC_K_35_CS",
    purpose="A purpose in the request narrows the report to the profiles of that purpose.",
    requirements="K09.FR.02, K09.FR.04",
    preconditions="a max profile and a TxDefaultProfile are installed",
    assertions=("the request is accepted", "only the profile with that purpose is reported"),
    fault=FaultSpec(
        name="charging_profile_purpose_filter_ignored",
        description="Reports every profile although the request named a purpose.",
        expected_case="TC_K_35_CS",
        expected_check="only the profile with that purpose is reported",
        station_switch="charging_profile_purpose_filter_ignored",
    ),
)
async def tc_k_35_cs(ctx: CaseContext) -> None:
    await run_k_35_cs(ctx)


async def run_k_36_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await _install(ctx, profile_id=41, evse_id=0, purpose="TxDefaultProfile", stack_level=0, limit=16.0)
    await _install(ctx, profile_id=42, evse_id=0, purpose="TxDefaultProfile", stack_level=1, limit=8.0)
    await _install(ctx, profile_id=43, evse_id=0, purpose="ChargingStationMaxProfile", limit=32.0)
    response = await ctx.send(
        "GetChargingProfiles",
        {
            "requestId": 136,
            "chargingProfile": {"chargingProfilePurpose": "TxDefaultProfile", "stackLevel": 1},
        },
    )
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_36_CS, step 2 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.6)
    ids = [profile.get("id") for report in _reports(ctx) for profile in report.get("chargingProfile") or []]
    ctx.check(
        "purpose and stack level together narrow the report",
        ids == [42],
        f"ids={ids}",
        fr="Part 6 (2025-12-03) TC_K_36_CS, step 3 tool validation: the ReportChargingProfilesRequest carries the "
        "ChargingProfile that matches both the purpose and the stackLevel of the request of step 1",
    )


@case(
    id="TC_K_36_CS",
    block=BLOCK,
    title="Get Charging Profile - EvseId > 0 + chargingProfilePurpose + stackLevel",
    part6=f"{DOC}, TC_K_36_CS",
    purpose="Purpose and stack level together narrow the report to one profile.",
    requirements="K09.FR.02, K09.FR.04",
    preconditions="three profiles are installed with different purposes and stack levels",
    assertions=("the request is accepted", "purpose and stack level together narrow the report"),
    fault=FaultSpec(
        name="charging_profile_combined_filter_ignored",
        description="Ignores the stack level when a purpose is also given.",
        expected_case="TC_K_36_CS",
        expected_check="purpose and stack level together narrow the report",
        station_switch="charging_profile_combined_filter_ignored",
    ),
)
async def tc_k_36_cs(ctx: CaseContext) -> None:
    await run_k_36_cs(ctx)


async def run_k_19_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    profile = _profile(profile_id=51, purpose="TxDefaultProfile", limit=16.0)
    profile["chargingProfileKind"] = "Recurring"
    profile["recurrencyKind"] = "Daily"
    response = await ctx.send("SetChargingProfile", {"evseId": 0, "chargingProfile": profile})
    ctx.check_equal(
        "the recurring profile is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_19_CS, step 2 tool validation: SetChargingProfileResponse status Accepted "
        "for a TxDefaultProfile with chargingProfileKind Recurring and recurrencyKind Daily",
    )
    ctx.check(
        "the station keeps the profile and its kind",
        (ctx.cp.charging_profiles.get(51) or {}).get("chargingProfileKind") == "Recurring",
        f"stored={ctx.cp.charging_profiles.get(51)}",
        fr="Part 6 (2025-12-03) TC_K_19_CS, step 2 tool validation: SetChargingProfileResponse status Accepted, "
        "so the Recurring profile of step 1 is stored with its kind",
    )


@case(
    id="TC_K_19_CS",
    block=BLOCK,
    title="Set Charging Profile - ChargingProfileKind is Recurring",
    part6=f"{DOC}, TC_K_19_CS",
    purpose="A recurring profile is accepted and kept with its kind and recurrency.",
    requirements="K01.FR.40",
    preconditions="no profile is installed",
    assertions=("the recurring profile is accepted", "the station keeps the profile and its kind"),
    fault=FaultSpec(
        name="recurring_profile_rejected",
        description="Rejects a profile whose kind is Recurring.",
        expected_case="TC_K_19_CS",
        expected_check="the recurring profile is accepted",
        station_switch="recurring_profile_rejected",
    ),
)
async def tc_k_19_cs(ctx: CaseContext) -> None:
    await run_k_19_cs(ctx)


def _future(seconds: int) -> str:
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _past(seconds: int) -> str:
    return _future(-seconds)


async def _composite(ctx: CaseContext, duration: int) -> list[tuple[int, float]]:
    response = await ctx.send("GetCompositeSchedule", {"evseId": 1, "duration": duration})
    ctx.check_equal("the composite request is accepted", response.get("status"), "Accepted")
    periods = (response.get("schedule") or {}).get("chargingSchedulePeriod") or []
    return [(period.get("startPeriod"), period.get("limit")) for period in periods]


async def run_k_21_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    profile = _profile(profile_id=61, purpose="TxDefaultProfile", limit=6.0)
    profile["chargingProfileKind"] = "Relative"
    profile["validFrom"] = _future(300)
    response = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": profile})
    ctx.check_equal(
        "the profile is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_21_CS, step 2 tool validation: SetChargingProfileResponse status is Accepted",
    )
    periods = await _composite(ctx, 400)
    ctx.check(
        "the profile applies only from validFrom",
        len(periods) == 2
        and periods[0] == (0, ctx.cp.cfg.local_limit_amps)
        and periods[1][1] == 6.0
        and 295 <= periods[1][0] <= 305,
        f"periods={periods}",
        fr="Part 6 (2025-12-03) TC_K_21_CS, step 4 tool validation: period 0 at startPeriod 0 with the local limit "
        "of the station and period 1 at (300 - x) with limit 6, x being the time between the profile's validFrom "
        "and the scheduleStart of the response",
    )


@case(
    id="TC_K_21_CS",
    block=BLOCK,
    title="Set Charging Profile - ValidFrom",
    part6=f"{DOC}, TC_K_21_CS",
    purpose="A profile with a validFrom in the future does not apply yet: the station's own limit holds "
            "until that moment, then the profile's limit.",
    requirements="K01.FR.36",
    preconditions="no profile is installed",
    assertions=("the profile is accepted", "the profile applies only from validFrom"),
    fault=FaultSpec(
        name="validity_window_ignored",
        description="Applies a profile before its validFrom.",
        expected_case="TC_K_21_CS",
        expected_check="the profile applies only from validFrom",
        station_switch="validity_window_ignored",
    ),
)
async def tc_k_21_cs(ctx: CaseContext) -> None:
    await run_k_21_cs(ctx)


async def run_k_22_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    profile = _profile(profile_id=62, purpose="TxDefaultProfile", limit=6.0)
    profile["chargingProfileKind"] = "Absolute"
    profile["validFrom"] = _past(60)
    profile["validTo"] = _future(300)
    response = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": profile})
    ctx.check_equal(
        "the profile is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_22_CS, step 2 tool validation: SetChargingProfileResponse status is Accepted",
    )
    periods = await _composite(ctx, 400)
    ctx.check(
        "the profile stops applying at validTo",
        len(periods) == 2
        and periods[0] == (0, 6.0)
        and periods[1][1] == ctx.cp.cfg.local_limit_amps
        and 295 <= periods[1][0] <= 305,
        f"periods={periods}",
        fr="Part 6 (2025-12-03) TC_K_22_CS, step 4 tool validation: startPeriod 0 limit 6 * <limit multiplier>, "
        "then startPeriod (300 - x) at the local limit of the station once validTo has passed",
    )


@case(
    id="TC_K_22_CS",
    block=BLOCK,
    title="Set Charging Profile - ValidTo",
    part6=f"{DOC}, TC_K_22_CS",
    purpose="A profile whose validTo falls inside the requested window stops applying there, and the "
            "station's own limit takes over.",
    requirements="K01.FR.37",
    preconditions="no profile is installed",
    assertions=("the profile is accepted", "the profile stops applying at validTo"),
    fault=FaultSpec(
        name="validity_end_ignored",
        description="Keeps applying a profile after its validTo.",
        expected_case="TC_K_22_CS",
        expected_check="the profile stops applying at validTo",
        station_switch="validity_window_ignored",
    ),
)
async def tc_k_22_cs(ctx: CaseContext) -> None:
    await run_k_22_cs(ctx)


async def run_k_23_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    profile = _profile(profile_id=63, purpose="TxDefaultProfile", limit=6.0)
    profile["chargingProfileKind"] = "Absolute"
    profile["chargingSchedule"][0]["startSchedule"] = _future(60)
    response = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": profile})
    ctx.check_equal(
        "the profile is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_23_CS, step 2 tool validation: SetChargingProfileResponse status is Accepted",
    )
    periods = await _composite(ctx, 300)
    ctx.check(
        "the profile applies from its startSchedule",
        len(periods) == 2 and periods[0][1] == ctx.cp.cfg.local_limit_amps and periods[1][1] == 6.0
        and 55 <= periods[1][0] <= 65,
        f"periods={periods}",
        fr="Part 6 (2025-12-03) TC_K_23_CS, step 4 tool validation: startPeriod 0 at the local limit of the "
        "station, then startPeriod (60 - x) at limit 6 * <limit multiplier> once startSchedule arrives",
    )


@case(
    id="TC_K_23_CS",
    block=BLOCK,
    title="Set Charging Profile - StartSchedule",
    part6=f"{DOC}, TC_K_23_CS",
    purpose="An absolute profile with a startSchedule in the future applies from that moment, not before.",
    requirements="K01.FR.30",
    preconditions="no profile is installed",
    assertions=("the profile is accepted", "the profile applies from its startSchedule"),
    fault=FaultSpec(
        name="start_schedule_ignored",
        description="Applies an absolute profile from now instead of from its startSchedule.",
        expected_case="TC_K_23_CS",
        expected_check="the profile applies from its startSchedule",
        station_switch="start_schedule_ignored",
    ),
)
async def tc_k_23_cs(ctx: CaseContext) -> None:
    await run_k_23_cs(ctx)


async def run_k_34_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list.

    A profile the CSMS sets is one the charging station operator set; a limit the station
    takes from a locally connected system is one the EMS set. The request names the source,
    which the schema types as an array, and only that source's profiles come back.
    """
    await common.booted(ctx)
    installed = _profile(profile_id=71, purpose="TxDefaultProfile", limit=16.0)
    response = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": installed})
    ctx.check_equal(
        "the CSMS profile is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_34_CS, step 1: the GetChargingProfilesRequest names "
        "chargingProfile.chargingLimitSource <Configured chargingLimitSource>; the case installs a CSMS-owned "
        "profile first, so the filter of step 1 has a profile of another source to leave out",
    )
    local_id = await ctx.cp.apply_local_generation(10.0)
    response = await ctx.send(
        "GetChargingProfiles",
        {"requestId": 134, "chargingProfile": {"chargingLimitSource": ["EMS"]}},
    )
    ctx.check_equal(
        "the request is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_34_CS, step 2 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.6)
    ids = [profile.get("id") for report in _reports(ctx) for profile in report.get("chargingProfile") or []]
    ctx.check(
        "only the profile from that source is reported",
        ids == [local_id],
        f"ids={ids} expected {local_id}",
        fr="Part 6 (2025-12-03) TC_K_34_CS, step 3 tool validation: the ReportChargingProfilesRequest carries "
        "chargingProfile <ChargingProfile>",
    )
    # Steps 5 and 6: the same request for a source the station holds no profile from. The filter is
    # only proven by both directions - the right profile comes back, and the wrong one does not.
    other = await ctx.send(
        "GetChargingProfiles", {"requestId": 135, "chargingProfile": {"chargingLimitSource": ["Other"]}}
    )
    ctx.check_equal(
        "a source with no profiles answers NoProfiles",
        other.get("status"),
        "NoProfiles",
        fr="Part 6 (2025-12-03) TC_K_34_CS, step 5: the GetChargingProfilesRequest names "
        "chargingLimitSource <Configured chargingLimitSource2>, and step 6 tool validation: "
        "GetChargingProfilesResponse status NoProfiles",
    )


@case(
    id="TC_K_34_CS",
    block=BLOCK,
    title="Get Charging Profile - EvseId > 0 + chargingLimitSource",
    part6=f"{DOC}, TC_K_34_CS",
    purpose="A chargingLimitSource in the request narrows the report to the profiles that came from it.",
    requirements="K09.FR.02, K09.FR.04",
    preconditions="two profiles from different sources are installed on the EVSE",
    assertions=(
        "each profile is accepted",
        "only the profile from that source is reported",
        "a source with no profiles answers NoProfiles",
    ),
    fault=FaultSpec(
        name="charging_limit_source_filter_ignored",
        description="Reports profiles from every source although the request named one.",
        expected_case="TC_K_34_CS",
        expected_check="only the profile from that source is reported",
        station_switch="charging_limit_source_filter_ignored",
    ),
)
async def tc_k_34_cs(ctx: CaseContext) -> None:
    await run_k_34_cs(ctx)


async def run_k_42_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    response = await ctx.send("GetCompositeSchedule", {"evseId": 0, "duration": 300, "chargingRateUnit": "W"})
    ctx.check_equal(
        "a rate unit the station does not declare is rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 (2025-12-03) TC_K_42_CS, step 2 tool validation: GetCompositeScheduleResponse status Rejected "
        "for a request naming <Configured unsupported chargingRateUnit>",
    )
    ctx.check(
        "no schedule is returned",
        not response.get("schedule"),
        f"schedule={response.get('schedule')}",
        fr="Part 6 (2025-12-03) TC_K_42_CS, step 2 tool validation: schedule is omitted",
    )


@case(
    id="TC_K_42_CS",
    block=BLOCK,
    title="Get Composite Schedule - chargingRateUnit not supported",
    part6=f"{DOC}, TC_K_42_CS",
    purpose="A composite schedule in a rate unit the station does not declare is rejected.",
    requirements="K08.FR.07",
    preconditions="the station declares the amp rate unit and not the watt one",
    assertions=("a rate unit the station does not declare is rejected", "no schedule is returned"),
    fault=FaultSpec(
        name="composite_schedule_unsupported_unit_accepted",
        description="Answers with a schedule in a rate unit it does not support.",
        expected_case="TC_K_42_CS",
        expected_check="a rate unit the station does not declare is rejected",
        station_switch="composite_schedule_unsupported_unit_accepted",
    ),
)
async def tc_k_42_cs(ctx: CaseContext) -> None:
    await run_k_42_cs(ctx)


async def run_k_60_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.energy_transfer_started(ctx)
    transaction_id = getattr(ctx.cp.transaction, "transaction_id", None)
    profile = _profile(profile_id=81, purpose="TxProfile", limit=8.0, transaction_id=transaction_id)
    response = await ctx.send("SetChargingProfile", {"evseId": ctx.cp.cfg.evse_id, "chargingProfile": profile})
    ctx.check_equal(
        "the TxProfile for the running transaction is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_60_CS, step 2 tool validation: SetChargingProfileResponse status Accepted "
        "for the TxProfile that names the running transaction",
    )
    periods = await _composite(ctx, 300)
    ctx.check(
        "the composite follows the transaction profile",
        any(limit == 8.0 for _offset, limit in periods),
        f"periods={periods}",
        fr="Part 6 (2025-12-03) TC_K_60_CS, step 2: the TxProfile of step 1 is accepted, and its limit is what the "
        "station applies",
    )
    asked = await ctx.send(
        "GetChargingProfiles", {"requestId": 1360, "chargingProfile": {"chargingProfileId": [81]}}
    )
    ctx.check_equal(
        "the get is accepted",
        asked.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_60_CS, step 4 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.5)
    reported = _reports(ctx)
    ctx.check(
        "the station reports the transaction profile it holds",
        bool(reported),
        "no ReportChargingProfiles was sent",
        fr="Part 6 (2025-12-03) TC_K_60_CS, step 5: the station sends a ReportChargingProfilesRequest once the request of "
        "step 3 is accepted",
    )
    if reported:
        ids = [profile.get("id") for report in reported for profile in report.get("chargingProfile") or []]
        ctx.check(
            "the report carries the transaction profile",
            sorted(ids) == sorted([81]),
            f"ids={ids}",
            fr="Part 6 (2025-12-03) TC_K_60_CS, step 5 tool validation: the report carries chargingProfile, and the profile "
            "it names is the one the station holds after the step before",
        )


@case(
    id="TC_K_60_CS",
    block=BLOCK,
    title="Set Charging Profile - TxProfile with ongoing transaction on the EVSE",
    part6=f"{DOC}, TC_K_60_CS",
    purpose="A TxProfile for the running transaction is accepted and the composite schedule follows it.",
    requirements="K01.FR.04, K01.FR.07, K01.FR.15",
    preconditions="a transaction is running on the EVSE",
    assertions=(
        "the TxProfile for the running transaction is accepted",
        "the composite follows the transaction profile",
        "the station reports the transaction profile it holds",
        "the report carries the transaction profile",
    ),
    fault=FaultSpec(
        name="tx_profile_not_applied",
        description="Accepts a TxProfile for the running transaction and ignores it in the composite.",
        expected_case="TC_K_60_CS",
        expected_check="the composite follows the transaction profile",
        station_switch="tx_profile_not_applied",
    ),
)
async def tc_k_60_cs(ctx: CaseContext) -> None:
    await run_k_60_cs(ctx)


async def run_k_03_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    profile = _profile(profile_id=91, purpose="ChargingStationMaxProfile", limit=10.0)
    profile["chargingProfileKind"] = "Absolute"
    response = await ctx.send("SetChargingProfile", {"evseId": 0, "chargingProfile": profile})
    ctx.check_equal(
        "the max profile is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_03_CS, step 2 tool validation: SetChargingProfileResponse status Accepted "
        "for the ChargingStationMaxProfile of step 1",
    )
    periods = await _composite(ctx, 300)
    ctx.check(
        "the station's schedule follows the max profile",
        any(limit == 10.0 for _offset, limit in periods),
        f"periods={periods}",
        fr="Part 6 (2025-12-03) TC_K_03_CS, step 2: the ChargingStationMaxProfile of step 1 is accepted, and the "
        "limit it carries is what the station applies",
    )
    asked = await ctx.send(
        "GetChargingProfiles", {"requestId": 1303, "chargingProfile": {"chargingProfileId": [91]}}
    )
    ctx.check_equal(
        "the get is accepted",
        asked.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_03_CS, step 4 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.5)
    reported = _reports(ctx)
    ctx.check(
        "the station reports the max profile it holds",
        bool(reported),
        "no ReportChargingProfiles was sent",
        fr="Part 6 (2025-12-03) TC_K_03_CS, step 5: the station sends a ReportChargingProfilesRequest once the request of "
        "step 3 is accepted",
    )
    if reported:
        ids = [profile.get("id") for report in reported for profile in report.get("chargingProfile") or []]
        ctx.check(
            "the report carries the max profile",
            sorted(ids) == sorted([91]),
            f"ids={ids}",
            fr="Part 6 (2025-12-03) TC_K_03_CS, step 5 tool validation: the report carries chargingProfile, and the profile "
            "it names is the one the station holds after the step before",
        )


@case(
    id="TC_K_03_CS",
    block=BLOCK,
    title="Set Charging Profile - ChargingStationMaxProfile",
    part6=f"{DOC}, TC_K_03_CS",
    purpose="A ChargingStationMaxProfile for the whole station is accepted and caps the schedule of an EVSE.",
    requirements="",
    requirements_note="the case document names no requirement for this case: its Requirement(s) line reads N/a (Part 6, Edition 4, page 329), so this record claims none",
    preconditions="no profile is installed",
    assertions=(
        "the max profile is accepted",
        "the station's schedule follows the max profile",
        "the station reports the max profile it holds",
        "the report carries the max profile",
    ),
    fault=FaultSpec(
        name="max_profile_not_applied",
        description="Accepts a station max profile and ignores it in the composite schedule.",
        expected_case="TC_K_03_CS",
        expected_check="the station's schedule follows the max profile",
        station_switch="max_profile_not_applied",
    ),
)
async def tc_k_03_cs(ctx: CaseContext) -> None:
    await run_k_03_cs(ctx)


async def run_k_06_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await _install(ctx, profile_id=101, evse_id=1, stack_level=0, limit=16.0)
    await _install(ctx, profile_id=102, evse_id=1, stack_level=1, limit=8.0)
    cleared = await ctx.send(
        "ClearChargingProfile",
        {"chargingProfileCriteria": {"chargingProfilePurpose": "TxDefaultProfile", "stackLevel": 1}},
    )
    ctx.check_equal(
        "the clear is accepted",
        cleared.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_06_CS, step 2 tool validation: the ClearChargingProfileResponse for a criteria naming both "
        "purpose and stackLevel has status Accepted",
    )
    response = await ctx.send(
        "GetChargingProfiles",
        {"requestId": 106, "chargingProfile": {"chargingProfilePurpose": "TxDefaultProfile", "stackLevel": 1}},
    )
    ctx.check_equal(
        "the later request finds nothing",
        response.get("status"),
        "NoProfiles",
        fr="Part 6 (2025-12-03) TC_K_06_CS, step 4 tool validation: the GetChargingProfilesResponse for the same purpose and "
        "stack level has status NoProfiles",
    )
    ctx.check(
        "the profile at the other stack level is untouched",
        101 in ctx.cp.charging_profiles and 102 not in ctx.cp.charging_profiles,
        f"profiles={sorted(ctx.cp.charging_profiles)}",
        fr="Part 6 (2025-12-03) TC_K_06_CS, step 1: the ClearChargingProfileRequest names a stackLevel as well as a purpose, so "
        "only the profile that matches both is cleared",
    )


@case(
    id="TC_K_06_CS",
    block=BLOCK,
    title="Clear Charging Profile - With stackLevel/purpose combination",
    part6=f"{DOC}, TC_K_06_CS",
    purpose="A clear by purpose and stack level removes exactly the profile that matches both.",
    requirements="K10.FR.04",
    preconditions="two TxDefaultProfiles at different stack levels are installed",
    assertions=(
        "the clear is accepted",
        "the later request finds nothing",
        "the profile at the other stack level is untouched",
    ),
    fault=FaultSpec(
        name="clear_criteria_match_too_much",
        description="Clears every profile with that purpose, not just the one at that stack level.",
        expected_case="TC_K_06_CS",
        expected_check="the profile at the other stack level is untouched",
        station_switch="clear_criteria_match_too_much",
    ),
)
async def tc_k_06_cs(ctx: CaseContext) -> None:
    await run_k_06_cs(ctx)


async def run_k_09_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.energy_transfer_started(ctx)
    evse = ctx.cp.cfg.evse_id
    await _install(ctx, profile_id=111, evse_id=evse, limit=8.0)
    before = await _composite(ctx, 300)
    ctx.check(
        "the schedule follows the TxDefaultProfile",
        any(limit == 8.0 for _o, limit in before),
        f"periods={before}",
        fr="Part 6 (2025-12-03) TC_K_09_CS, step 2 tool validation: the composite schedule of step 2 reflects the TxDefaultProfile "
        "installed before it",
    )
    cleared = await ctx.send(
        "ClearChargingProfile", {"chargingProfileCriteria": {"chargingProfilePurpose": "TxDefaultProfile"}}
    )
    ctx.check_equal(
        "the clear is accepted",
        cleared.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_09_CS, step 4: the ClearChargingProfileResponse for the TxDefaultProfile purpose is Accepted",
    )
    after = await _composite(ctx, 300)
    ctx.check(
        "the schedule falls back to the station's own limit",
        all(limit == ctx.cp.cfg.local_limit_amps for _o, limit in after),
        f"periods={after}",
        fr="Part 6 (2025-12-03) TC_K_09_CS, steps 5 and 6: with the profile cleared, the GetCompositeScheduleResponse the "
        "station sends falls back to its own limit",
    )
    ctx.check(
        "the transaction is still running",
        ctx.cp.transaction is not None,
        "the transaction ended",
        fr="Part 6 (2025-12-03) TC_K_09_CS: clearing a charging profile is not a stop point, so the transaction the case "
        "started before step 1 is still running at the end",
    )


@case(
    id="TC_K_09_CS",
    block=BLOCK,
    title="Clear Charging Profile - Clearing a TxDefaultProfile - With ongoing transaction",
    part6=f"{DOC}, TC_K_09_CS",
    purpose="Clearing the TxDefaultProfile while a transaction runs is accepted, the schedule falls back "
            "to the station's own limit, and the transaction keeps running.",
    requirements="K10.FR.07",
    preconditions="a transaction runs and a TxDefaultProfile is installed",
    assertions=(
        "the clear is accepted",
        "the schedule falls back to the station's own limit",
        "the transaction is still running",
    ),
    fault=FaultSpec(
        name="clear_ends_transaction",
        description="Ends the transaction when its TxDefaultProfile is cleared.",
        expected_case="TC_K_09_CS",
        expected_check="the transaction is still running",
        station_switch="clear_ends_transaction",
    ),
)
async def tc_k_09_cs(ctx: CaseContext) -> None:
    await run_k_09_cs(ctx)


async def run_k_41_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.energy_transfer_started(ctx)
    evse = ctx.cp.cfg.evse_id
    # The preparations' three profiles, field for field: a MaxProfile of 10 for the day, a
    # TxDefaultProfile of 300 s with 6, 10, 8, 15, 8, and a TxProfile of 260 s with 8, 11, 16, 6, 12.
    # The composite takes the highest stack-level purpose in force and caps it at the max profile, so
    # its boundaries are where that result changes: 8, 10, 6, 10, 8, 10.
    # One start instant for all three schedules, and it is the case's own clock that says how much
    # of it has already passed. The table writes its offsets as "(50 - x)", "(200 - x)" and so on,
    # where x is the time between the schedule start and the GetCompositeSchedule request; the
    # station reports the periods in the composite's own time base, so x has to be measured, not
    # assumed. _start_schedule() truncates to the minute, which made x anything from 0 to 59 s
    # depending on when the run happened to reach this case - the flapping gate: TC_K_41_CS red on
    # a dispatch run and green on the push run of the same commit. This case takes its own start
    # instant, to the second, and subtracts the measured x below.
    start_dt = datetime.now(timezone.utc).replace(microsecond=0)
    start = start_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    max_profile = _profile(profile_id=121, purpose="ChargingStationMaxProfile", limit=10.0)
    max_profile["chargingSchedule"][0]["startSchedule"] = start
    max_profile["chargingSchedule"][0]["duration"] = 86400
    await ctx.send("SetChargingProfile", {"evseId": 0, "chargingProfile": max_profile})
    default = _profile(profile_id=122, limit=6.0)
    default["chargingSchedule"][0]["startSchedule"] = start
    default["chargingSchedule"][0]["duration"] = 300
    default["chargingSchedule"][0]["chargingSchedulePeriod"] = [
        {"startPeriod": 0, "limit": 6.0, "numberPhases": 3},
        {"startPeriod": 60, "limit": 10.0, "numberPhases": 3},
        {"startPeriod": 120, "limit": 8.0, "numberPhases": 3},
        {"startPeriod": 180, "limit": 15.0, "numberPhases": 3},
        {"startPeriod": 260, "limit": 8.0, "numberPhases": 3},
    ]
    await ctx.send("SetChargingProfile", {"evseId": evse, "chargingProfile": default})
    transaction_id = getattr(ctx.cp.transaction, "transaction_id", None)
    tx_profile = _profile(profile_id=123, purpose="TxProfile", limit=8.0, transaction_id=transaction_id)
    tx_profile["chargingSchedule"][0]["startSchedule"] = start
    tx_profile["chargingSchedule"][0]["duration"] = 260
    tx_profile["chargingSchedule"][0]["chargingSchedulePeriod"] = [
        {"startPeriod": 0, "limit": 8.0, "numberPhases": 3},
        {"startPeriod": 50, "limit": 11.0, "numberPhases": 3},
        {"startPeriod": 140, "limit": 16.0, "numberPhases": 3},
        {"startPeriod": 200, "limit": 6.0, "numberPhases": 3},
        {"startPeriod": 240, "limit": 12.0, "numberPhases": 3},
    ]
    await ctx.send("SetChargingProfile", {"evseId": evse, "chargingProfile": tx_profile})
    # x: how much of the schedule has already run when the composite is asked for.
    x = max(0.0, (datetime.now(timezone.utc) - start_dt).total_seconds())
    composite = await _composite(ctx, 400)
    starts = [offset for offset, _limit in composite]
    limits = [limit for _offset, limit in composite]
    # The table fixes the limit over each span, not the number of periods: a station may split a
    # period in two without changing the limit, and that is not a defect. Each span is sampled at
    # its midpoint, moved back by the measured x, so the sample never sits on a boundary that a
    # second of round-trip time could move either way. The narrowest span is 20 s (240 to 260), so
    # every sample is at least 10 s from either boundary; the only error in x is the difference
    # between the case's own clock and the station's, which is the round trip and nothing else. x
    # comes from the case's clock and the startSchedule the case itself wrote to all three
    # schedules - never from the station's response and never from the composite being asserted,
    # which would make the expectation out of the thing under test.
    spans = [
        (0, 50, 8.0),      # TxProfile 8, before its first change
        (50, 140, 10.0),   # TxProfile 11, capped at the max profile's 10
        (140, 200, 10.0),  # TxProfile 16, capped at 10
        (200, 240, 6.0),   # TxProfile 6
        (240, 260, 10.0),  # TxProfile 12, capped at 10
        (260, 300, 8.0),   # TxDefaultProfile 8 once the TxProfile's 260 s have run out
        (300, 400, 10.0),  # only the max profile is left
    ]
    expected_offsets = []
    expected_limits = []
    for span_start, span_end, limit in spans:
        middle = (span_start + span_end) / 2.0 - x
        if middle < 0:
            continue
        expected_offsets.append(round(middle))
        expected_limits.append(limit)
    base_offset = 0
    got_at = []
    for offset in expected_offsets:
        value = None
        for start, limit in zip(starts, limits):
            if start - base_offset <= offset:
                value = limit
        got_at.append(value)
    ctx.check(
        "the composite follows the stack of profiles and the max profile cap",
        got_at == expected_limits,
        f"x={x:.1f}s periods={composite} limits at {expected_offsets} = {got_at} expected {expected_limits}",
        fr="Part 6 (2025-12-03) TC_K_41_CS, step 2 tool validation: startPeriod 0 limit 8 (TxProfile), "
        "(50 - x) limit 10 (ChargingStationMaxProfile), (200 - x) limit 6 (TxProfile), (240 - x) limit 10 "
        "(ChargingStationMaxProfile), (260 - x) limit 8 (TxDefaultProfile), (300 - x) limit 10 "
        "(ChargingStationMaxProfile)",
    )


@case(
    id="TC_K_41_CS",
    block=BLOCK,
    title="Get Composite Schedule - Combining chargingProfilePurposes",
    part6=f"{DOC}, TC_K_41_CS",
    purpose="A composite schedule combines the purposes: the max profile, the TxDefaultProfile and the "
            "TxProfile all apply, and the lowest limit wins.",
    requirements="K08.FR.02, K08.FR.04",
    preconditions="a transaction runs, a max profile and a TxDefaultProfile are installed",
    assertions=(
        "the composite follows the stack of profiles and the max profile cap",
        "the transaction profile caps them both",
    ),
    fault=FaultSpec(
        name="composite_uses_highest_limit",
        description="Combines the purposes but keeps the highest limit instead of the lowest.",
        expected_case="TC_K_41_CS",
        expected_check="the composite follows the stack of profiles and the max profile cap",
        station_switch="composite_uses_highest_limit",
    ),
)
async def tc_k_41_cs(ctx: CaseContext) -> None:
    await run_k_41_cs(ctx)


async def run_k_37_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    await common.ev_connected_pre_session(ctx)
    profile = _profile(profile_id=131, purpose="TxProfile", limit=8.0)
    profile["chargingProfileKind"] = "Relative"
    profile.pop("transactionId", None)
    response = await ctx.send(
        "RequestStartTransaction",
        {
            "idToken": {"idToken": ctx.cp.cfg.valid_id_token, "type": ctx.cp.cfg.id_token_type},
            "remoteStartId": 37,
            "evseId": ctx.cp.cfg.evse_id,
            "chargingProfile": profile,
        },
    )
    ctx.check_equal(
        "the remote start is accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_37_CS, step 2 tool validation: RequestStartTransactionResponse status Accepted",
    )
    await ctx.settle(0.5)
    ctx.check(
        "a transaction starts",
        ctx.cp.transaction is not None,
        "no transaction",
        fr="Part 6 (2025-12-03) TC_K_37_CS, step 3: the station sends an AuthorizeRequest for the idToken of "
        "step 1, and step 5: the station sends a TransactionEventRequest that starts the transaction",
    )
    events = ctx.payloads("TransactionEvent")
    ctx.check(
        "the started event says RemoteStart",
        any(event.get("eventType") == "Started" and event.get("triggerReason") == "RemoteStart" for event in events),
        f"triggerReasons={[e.get('triggerReason') for e in events]}",
        fr="Part 6 (2025-12-03) TC_K_37_CS, step 5 tool validation: TransactionEventRequest triggerReason must be "
        "RemoteStart and transactionInfo.remoteStartId must be present",
    )
    # Steps 8 to 10: the profile the remote start carried is one the station holds, and the table
    # asks it to prove that by reporting it when the CSMS asks for it by id.
    asked = await ctx.send(
        "GetChargingProfiles", {"requestId": 137, "chargingProfile": {"chargingProfileId": [131]}}
    )
    ctx.check_equal(
        "the get for the remote start profile is accepted",
        asked.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_37_CS, step 9 tool validation: GetChargingProfilesResponse status Accepted",
    )
    await ctx.settle(0.5)
    reported = _reports(ctx)
    ctx.check(
        "the station reports the profile the remote start carried",
        bool(reported),
        "no ReportChargingProfiles was sent",
        fr="Part 6 (2025-12-03) TC_K_37_CS, step 10: the station sends a ReportChargingProfilesRequest for the "
        "profile it was given at step 1",
    )
    if reported:
        ids = [profile.get("id") for report in reported for profile in report.get("chargingProfile") or []]
        ctx.check(
            "the report carries the remote start profile",
            ids == [131],
            f"ids={ids}",
            fr="Part 6 (2025-12-03) TC_K_37_CS, step 10 tool validation: the ReportChargingProfilesRequest carries "
            "the ChargingProfile set at step 1",
        )


@case(
    id="TC_K_37_CS",
    block=BLOCK,
    title="Remote start transaction with charging profile - Success",
    part6=f"{DOC}, TC_K_37_CS",
    purpose="A remote start carrying a TxProfile is accepted, the transaction starts, and it is reported "
            "as a remote start.",
    requirements="E01.FR.02, F01.FR.10, F01.FR.13, K05.FR.03",
    preconditions="the EV is connected and no transaction runs",
    assertions=(
        "the remote start is accepted",
        "a transaction starts",
        "the started event says RemoteStart",
        "the station reports the profile the remote start carried",
        "the report carries the remote start profile",
    ),
    fault=FaultSpec(
        name="remote_start_with_profile_ignored",
        description="Accepts the remote start and never starts the transaction.",
        expected_case="TC_K_37_CS",
        expected_check="a transaction starts",
        station_switch="remote_start_with_profile_ignored",
    ),
)
async def tc_k_37_cs(ctx: CaseContext) -> None:
    await run_k_37_cs(ctx)


async def run_k_13_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.booted(ctx)
    installed = await _install(ctx, profile_id=141, evse_id=ctx.cp.cfg.evse_id, limit=8.0)
    ctx.check_equal(
        "the profile is accepted before the reboot",
        installed.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_13_CS, step 2 tool validation: SetChargingProfileResponse status Accepted for the "
        "profile the case installs at step 1",
    )
    await ctx.cp.boot(reason="PowerUp")
    await ctx.settle(0.6)
    response = await ctx.send(
        "GetChargingProfiles", {"requestId": 113, "chargingProfile": {"chargingProfileId": [141]}}
    )
    ctx.check_equal(
        "the profile is still there after the reboot",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_13_CS, step 5 tool validation: GetChargingProfilesResponse status Accepted "
        "after the reboot of step 3",
    )
    await ctx.settle(0.5)
    ids = [profile.get("id") for report in _reports(ctx) for profile in report.get("chargingProfile") or []]
    ctx.check(
        "the station reports the profile it kept",
        ids == [141],
        f"ids={ids}",
        fr="Part 6 (2025-12-03) TC_K_13_CS, step 6 tool validation: the ReportChargingProfilesRequest carries the "
        "requestId of step 4, the configured EVSEId and chargingProfile <Configured chargingProfile>",
    )


@case(
    id="TC_K_13_CS",
    block=BLOCK,
    title="Set Charging Profile - Persistent over reboot",
    part6=f"{DOC}, TC_K_13_CS",
    purpose="An installed profile survives a reboot of the station and is still reported afterwards.",
    requirements="K01.FR.27",
    preconditions="a TxDefaultProfile is installed",
    assertions=("the profile is still there after the reboot", "the station reports the profile it kept"),
    fault=FaultSpec(
        name="profiles_lost_on_reboot",
        description="Forgets every installed profile when it reboots.",
        expected_case="TC_K_13_CS",
        expected_check="the profile is still there after the reboot",
        station_switch="profiles_lost_on_reboot",
    ),
)
async def tc_k_13_cs(ctx: CaseContext) -> None:
    await run_k_13_cs(ctx)


async def run_k_28_cs(ctx: CaseContext) -> None:
    """The case body, shared with the 2.1 list."""
    await common.energy_transfer_started(ctx)
    evse = ctx.cp.cfg.evse_id
    profile = _profile(profile_id=151, limit=6.0)
    profile["chargingProfileKind"] = "Absolute"
    profile["chargingSchedule"][0]["duration"] = 400
    profile["chargingSchedule"][0]["startSchedule"] = _past(5)
    response = await ctx.send("SetChargingProfile", {"evseId": evse, "chargingProfile": profile})
    ctx.check_equal(
        "the profile is accepted while the transaction runs",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_28_CS, step 2 tool validation: SetChargingProfileResponse status Accepted "
        "for a TxDefaultProfile with chargingProfileKind Absolute, duration 400 and a startSchedule in the past",
    )
    composite = await ctx.send("GetCompositeSchedule", {"evseId": evse, "duration": 300})
    ctx.check_equal(
        "the composite request is accepted",
        composite.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_28_CS, step 4 tool validation: GetCompositeScheduleResponse status Accepted",
    )
    schedule = composite.get("schedule") or {}
    periods = [(period.get("startPeriod"), period.get("limit")) for period in schedule.get("chargingSchedulePeriod") or []]
    ctx.check_equal(
        "the schedule lasts the requested 300 seconds",
        schedule.get("duration"),
        300,
        fr="Part 6 (2025-12-03) TC_K_28_CS, step 4 tool validation: ChargingSchedule duration 300, the duration "
        "the request of step 3 asked for",
    )
    ctx.check(
        "the running transaction follows the new profile",
        periods == [(0, 6.0)],
        f"periods={periods}",
        fr="Part 6 (2025-12-03) TC_K_28_CS, step 4 tool validation: the returned ChargingSchedule has "
        "startPeriod 0 and limit 6 * <limit multiplier>, the profile the station accepted at step 1",
    )


@case(
    id="TC_K_28_CS",
    block=BLOCK,
    title="Set Charging Profile - TxDefaultProfile with transaction ongoing",
    part6=f"{DOC}, TC_K_28_CS",
    purpose="A TxDefaultProfile installed while a transaction runs is accepted and the running charge "
            "follows it.",
    requirements="K01.FR.32",
    preconditions="a transaction is running on the EVSE",
    assertions=(
        "the profile is accepted while the transaction runs",
        "the schedule lasts the requested 300 seconds",
        "the running transaction follows the new profile",
    ),
    fault=FaultSpec(
        name="profile_ignored_for_running_transaction",
        description="Accepts a TxDefaultProfile during a transaction and leaves the running charge on its old limit.",
        expected_case="TC_K_28_CS",
        expected_check="the running transaction follows the new profile",
        station_switch="profile_ignored_for_running_transaction",
    ),
)
async def tc_k_28_cs(ctx: CaseContext) -> None:
    await run_k_28_cs(ctx)


# ---------------------------------------------------------------------------
# Load leveling over high level communication (K_53 onwards)
# ---------------------------------------------------------------------------
EMAID = "DE-8AC-1234567"


async def _authorized_15118(ctx: CaseContext) -> None:
    """Reusable state Authorized15118."""
    response = await ctx.send(
        "InstallCertificate",
        {
            "certificateType": "MORootCertificate",
            "certificate": (CERT_DIR / "mo-root.pem").read_text(encoding="utf-8"),
        },
    )
    ctx.check_equal("setup: the MORootCertificate is installed", response.get("status"), "Accepted")
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}, "certificateStatus": "Accepted"})
    status = await ctx.cp.present_contract_certificate(
        (CERT_DIR / "contract-cert-valid.pem").read_text(encoding="utf-8")
    )
    ctx.check_equal("Authorized15118: the station accepts the contract certificate", status, "Accepted")


def _tx_profile(*, transaction_id: str, limit: float, profile_id: int = 7) -> dict:
    return {
        "id": profile_id,
        "stackLevel": 0,
        "chargingProfilePurpose": "TxProfile",
        "chargingProfileKind": "Absolute",
        "transactionId": transaction_id,
        "chargingSchedule": [
            {
                "id": 3,
                "chargingRateUnit": "A",
                "chargingSchedulePeriod": [{"startPeriod": 0, "limit": limit, "numberPhases": 3}],
            }
        ],
    }


async def run_k_53_cs(ctx: CaseContext) -> None:
    """The EV's charging needs reach the CSMS, and the profile it sets reaches the EV."""
    await common.booted(ctx)
    await common.ev_connected_pre_session(ctx)
    await _authorized_15118(ctx)
    response = await ctx.cp.notify_ev_charging_needs()
    ctx.check_equal(
        "K53: the CSMS accepts the charging needs",
        response.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_53_CS, step 3: the NotifyEVChargingNeedsResponse answers with status Accepted",
    )
    needs_calls = ctx.cp_calls("NotifyEVChargingNeeds")
    needs = (needs_calls[-1].payload or {}) if needs_calls else {}
    ctx.check_schema("NotifyEVChargingNeedsRequest", needs, label="K53: the NotifyEVChargingNeedsRequest matches the 2.0.1 schema")
    charging_needs = needs.get("chargingNeeds") or {}
    ctx.check(
        "K53: the charging needs name AC or DC parameters",
        bool(charging_needs.get("acChargingParameters") or charging_needs.get("dcChargingParameters")),
        f"chargingNeeds={charging_needs}",
        fr="Part 6 (2025-12-03) TC_K_53_CS, step 2 tool validation: one of acChargingParameters or dcChargingParameters "
        "is present and the other may be omitted",
    )
    transaction = ctx.cp.transaction
    ctx.check(
        "K53: the transaction is running",
        transaction is not None,
        "no transaction",
        fr="Part 6 (2025-12-03) TC_K_53_CS, step 1 tool validation: the Authorized15118 TransactionEventRequest carries "
        "triggerReason Authorized, so a transaction exists for the profile to apply to",
    )
    if transaction is None:
        return
    profile = _tx_profile(transaction_id=transaction.transaction_id, limit=96.0)
    reply = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": profile})
    ctx.check_equal(
        "K53: SetChargingProfileResponse status is Accepted",
        reply.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_53_CS, step 5 tool validation: status must be Accepted",
    )
    await ctx.settle(0.8)
    schedules = ctx.cp_calls("NotifyEVChargingSchedule")
    ctx.check(
        "K53: a NotifyEVChargingScheduleRequest follows the charging profile",
        bool(schedules),
        f"NotifyEVChargingScheduleRequests={[f.payload for f in schedules]}",
        fr="Part 6 (2025-12-03) TC_K_53_CS, step 6: the station sends the schedule it derived to the CSMS in a "
        "NotifyEVChargingScheduleRequest",
    )
    if schedules:
        schedule = schedules[-1].payload or {}
        ctx.check_schema(
            "NotifyEVChargingScheduleRequest",
            schedule,
            label="K53: the NotifyEVChargingScheduleRequest matches the 2.0.1 schema",
        )
        periods = ((schedule.get("chargingSchedule") or {}).get("chargingSchedulePeriod")) or []
        limits = [period.get("limit") for period in periods]
        ctx.check(
            "K53: the schedule the EV is given stays within the limit the CSMS set",
            bool(limits) and all(limit is not None and limit <= 96.0 for limit in limits),
            f"limits={limits}",
            fr="Part 6 (2025-12-03) TC_K_53_CS, step 6 tool validation: the chargingSchedule is within the bounds of the "
            "schedule the CSMS sent at step 4",
        )
    event = common.last_tx_event(ctx)
    ctx.check_equal(
        "K53: the transaction reports ChargingStateChanged",
        event.get("triggerReason"),
        "ChargingStateChanged",
        fr="Part 6 (2025-12-03) TC_K_53_CS, step 8 tool validation: triggerReason must be ChargingStateChanged",
    )
    ctx.check_equal(
        "K53: the transaction reports chargingState Charging",
        (event.get("transactionInfo") or {}).get("chargingState"),
        "Charging",
        fr="Part 6 (2025-12-03) TC_K_53_CS, step 8 tool validation: transactionInfo.chargingState must be Charging",
    )


async def run_k_54_cs(ctx: CaseContext) -> None:
    """A rejected charging-needs request does not stop the station charging within its own limit."""
    await common.booted(ctx)
    await common.ev_connected_pre_session(ctx)
    await _authorized_15118(ctx)
    ctx.csms.set_default("NotifyEVChargingNeeds", {"status": "Rejected"})
    response = await ctx.cp.notify_ev_charging_needs()
    ctx.check_equal(
        "K54: the station reports the Rejected answer",
        response.get("status"),
        "Rejected",
        fr="Part 6 (2025-12-03) TC_K_54_CS, step 3: the Test System answers the NotifyEVChargingNeedsRequest "
        "of step 2 with status Rejected",
    )
    needs_calls = ctx.cp_calls("NotifyEVChargingNeeds")
    ctx.check_equal(
        "K54: the NotifyEVChargingNeedsRequest names the EVSE",
        ((needs_calls[-1].payload or {}) if needs_calls else {}).get("evseId"),
        ctx.cp.cfg.evse_id,
        fr="Part 6 (2025-12-03) TC_K_54_CS, step 2 tool validation: NotifyEVChargingNeedsRequest evseId "
        "<Configured evseId>",
    )
    await ctx.settle(0.6)
    schedules = ctx.cp_calls("NotifyEVChargingSchedule")
    ctx.check(
        "K54: the NotifyEVChargingScheduleRequest names the EVSE",
        bool(schedules) and (schedules[-1].payload or {}).get("evseId") == ctx.cp.cfg.evse_id,
        f"NotifyEVChargingScheduleRequests={[f.payload for f in schedules]}",
        fr="Part 6 (2025-12-03) TC_K_54_CS, step 4 tool validation: NotifyEVChargingScheduleRequest evseId "
        "<Configured evseId>",
    )
    event = common.last_tx_event(ctx)
    ctx.check_equal(
        "K54: the transaction reports ChargingStateChanged",
        event.get("triggerReason"),
        "ChargingStateChanged",
        fr="Part 6 (2025-12-03) TC_K_54_CS, step 6 tool validation: TransactionEventRequest triggerReason must be "
        "ChargingStateChanged",
    )
    ctx.check_equal(
        "K54: the transaction reports chargingState Charging",
        (event.get("transactionInfo") or {}).get("chargingState"),
        "Charging",
        fr="Part 6 (2025-12-03) TC_K_54_CS, step 6 tool validation: transactionInfo.chargingState must be Charging",
    )


@case(
    id="TC_K_53_CS",
    block=BLOCK,
    title="Charging with load leveling based on High Level Communication - Success",
    part6=f"{DOC}, TC_K_53_CS",
    purpose="The EV's charging needs reach the CSMS, and the profile the CSMS sets reaches the EV as a schedule.",
    requirements="K15.FR.01, K15.FR.06, K15.FR.09, K15.FR.10",
    preconditions="EVConnectedPreSession, Authorized15118",
    assertions=(
        "the CSMS accepts the charging needs",
        "the charging needs name AC or DC parameters",
        "SetChargingProfileResponse status is Accepted",
        "a NotifyEVChargingScheduleRequest follows the charging profile",
        "the schedule the EV is given stays within the limit the CSMS set",
        "the transaction reports chargingState Charging",
    ),
    fault=FaultSpec(
        name="no_schedule_after_tx_profile",
        description="Accepts a transaction profile and never hands the schedule to the EV.",
        expected_case="TC_K_53_CS",
        expected_check="K53: a NotifyEVChargingScheduleRequest follows the charging profile",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("ISO15118Ctrlr", "CentralContractValidationAllowed"): "false",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A",
        },
    ),
)
async def tc_k_53_cs(ctx: CaseContext) -> None:
    await run_k_53_cs(ctx)


@case(
    id="TC_K_54_CS",
    block=BLOCK,
    title="Charging with load leveling based on High Level Communication - No SASchedule (rejected)",
    part6=f"{DOC}, TC_K_54_CS",
    purpose="A rejected charging-needs request still ends in the station charging within its own limit.",
    requirements="K15.FR.01, K17.FR.04",
    preconditions="EVConnectedPreSession, Authorized15118",
    assertions=(
        "the station reports the Rejected answer",
        "the NotifyEVChargingNeedsRequest names the EVSE",
        "the NotifyEVChargingScheduleRequest names the EVSE",
        "the transaction reports chargingState Charging",
    ),
    fault=FaultSpec(
        name="no_charging_after_rejected_needs",
        description="Never starts charging after the CSMS rejects the EV's charging needs.",
        expected_case="TC_K_54_CS",
        expected_check="K54: the transaction reports chargingState Charging",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("ISO15118Ctrlr", "CentralContractValidationAllowed"): "false",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A",
        },
    ),
)
async def tc_k_54_cs(ctx: CaseContext) -> None:
    await run_k_54_cs(ctx)


async def run_k_57_cs(ctx: CaseContext) -> None:
    """The EV renegotiates: new needs reach the CSMS, and the new profile reaches the EV."""
    await common.booted(ctx)
    await common.ev_connected_pre_session(ctx)
    await _authorized_15118(ctx)
    await common.energy_transfer_started(ctx)
    before = len(ctx.cp_calls("NotifyEVChargingNeeds"))
    await ctx.cp.notify_ev_charging_needs(renegotiation=True)
    calls = ctx.cp_calls("NotifyEVChargingNeeds")
    ctx.check(
        "K57: a NotifyEVChargingNeedsRequest carries the new needs",
        len(calls) > before,
        f"{len(calls) - before} new NotifyEVChargingNeedsRequest(s)",
        fr="Part 6 (2025-12-03) TC_K_57_CS, step 1: execute Reusable State RenegotiateChargingLimits, whose step 1 "
        "is the NotifyEVChargingNeedsRequest",
    )
    transaction = ctx.cp.transaction
    if transaction is None:
        ctx.fail("K57: the transaction is still running", "no transaction")
        return
    # The reusable state's own step 3: a TxProfile for the transaction with duration 300 and limit
    # 10 A (10000 W when the rate unit is W). The case used to send its own limit of 64, which is
    # not the state the table names.
    profile = _tx_profile(transaction_id=transaction.transaction_id, limit=10.0, profile_id=9)
    profile["chargingSchedule"][0]["duration"] = 300
    reply = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": profile})
    ctx.check_equal(
        "K57: SetChargingProfileResponse status is Accepted",
        reply.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_57_CS, step 1: execute Reusable State RenegotiateChargingLimits, whose step 3 "
        "sets the TxProfile of duration 300 and limit 10 A and whose step 4 tool validation is "
        "SetChargingProfileResponse status Accepted",
    )
    await ctx.settle(0.8)
    schedules = ctx.cp_calls("NotifyEVChargingSchedule")
    ctx.check(
        "K57: a NotifyEVChargingScheduleRequest carries the renegotiated schedule",
        bool(schedules),
        f"NotifyEVChargingScheduleRequests={[f.payload for f in schedules]}",
        fr="Part 6 (2025-12-03) TC_K_57_CS, step 1: execute Reusable State RenegotiateChargingLimits, whose step 5 "
        "is the NotifyEVChargingScheduleRequest",
    )
    if schedules:
        last = schedules[-1].payload or {}
        ctx.check_equal(
            "K57: the schedule names the EVSE",
            last.get("evseId"),
            ctx.cp.cfg.evse_id,
            fr="Part 6 (2025-12-03) TC_K_57_CS, step 1: execute Reusable State RenegotiateChargingLimits, whose step 5 "
            "tool validation is NotifyEVChargingScheduleRequest evseId <Configured evseId>",
        )
        periods = (last.get("chargingSchedule") or {}).get("chargingSchedulePeriod") or []
        limits = [period.get("limit") for period in periods]
        ctx.check(
            "K57: the renegotiated schedule stays within the limit the CSMS set",
            bool(limits) and all(limit is not None and limit <= 10.0 for limit in limits),
            f"limits={limits}",
            fr="Part 6 (2025-12-03) TC_K_57_CS, step 1: execute Reusable State RenegotiateChargingLimits, whose step 3 "
            "sets the TxProfile this schedule must fit inside",
        )


async def run_k_58_cs(ctx: CaseContext) -> None:
    """The CSMS starts the renegotiation, and the EV is given a schedule inside the new profile."""
    await common.booted(ctx)
    await common.ev_connected_pre_session(ctx)
    await _authorized_15118(ctx)
    await common.energy_transfer_started(ctx)
    transaction = ctx.cp.transaction
    if transaction is None:
        ctx.fail("K58: the transaction is running", "no transaction")
        return
    profile = _tx_profile(transaction_id=transaction.transaction_id, limit=64.0, profile_id=11)
    reply = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": profile})
    ctx.check_equal(
        "K58: SetChargingProfileResponse status is Accepted",
        reply.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_58_CS, step 2 tool validation: SetChargingProfileResponse status Accepted "
        "for the TxProfile of step 1, which carries the transactionId of the running transaction",
    )
    await ctx.settle(0.8)
    schedules = ctx.cp_calls("NotifyEVChargingSchedule")
    ctx.check(
        "K58: a NotifyEVChargingScheduleRequest follows the charging profile",
        bool(schedules),
        f"NotifyEVChargingScheduleRequests={[f.payload for f in schedules]}",
        fr="Part 6 (2025-12-03) TC_K_58_CS, step 3: the station sends a NotifyEVChargingScheduleRequest once the "
        "profile of step 1 is accepted",
    )
    if not schedules:
        return
    schedule = schedules[-1].payload or {}
    ctx.check_schema(
        "NotifyEVChargingScheduleRequest",
        schedule,
        label="K58: the NotifyEVChargingScheduleRequest matches the 2.0.1 schema",
        fr="Part 6 (2025-12-03) TC_K_58_CS, step 3: the message is a NotifyEVChargingScheduleRequest",
    )
    ctx.check_equal(
        "K58: the schedule names the EVSE",
        schedule.get("evseId"),
        ctx.cp.cfg.evse_id,
        fr="Part 6 (2025-12-03) TC_K_58_CS, step 3 tool validation: NotifyEVChargingScheduleRequest evseId "
        "<Configured evseId>",
    )
    unit = (schedule.get("chargingSchedule") or {}).get("chargingRateUnit")
    ctx.check_equal(
        "K58: the schedule keeps the profile's charging rate unit",
        unit,
        "A",
        fr="Part 6 (2025-12-03) TC_K_58_CS, step 3 tool validation: "
        "chargingSchedule.chargingSchedule[0].chargingRateUnit <Configured chargingRateUnit>",
    )
    periods = (schedule.get("chargingSchedule") or {}).get("chargingSchedulePeriod") or []
    ctx.check(
        "K58: the schedule starts at period 0 and stays within the profile limit",
        bool(periods)
        and periods[0].get("startPeriod") == 0
        and all((period.get("limit") or 0) <= 64.0 for period in periods),
        f"periods={periods}",
        fr="Part 6 (2025-12-03) TC_K_58_CS, step 3 tool validation: "
        "chargingSchedule.chargingSchedulePeriod[0].startPeriod 0 and the period limit is at most 8 * "
        "<limit multiplier>, the limit of the profile of step 1",
    )


@case(
    id="TC_K_57_CS",
    block=BLOCK,
    title="Renegotiating a Charging Schedule - Initiated by EV",
    part6=f"{DOC}, TC_K_57_CS",
    purpose="The EV's new charging needs reach the CSMS and the renegotiated profile reaches the EV.",
    requirements="K17.FR.01, K17.FR.06, K17.FR.09, K17.FR.10",
    preconditions="EVConnectedPreSession, Authorized15118, EnergyTransferStarted",
    assertions=(
        "a NotifyEVChargingNeedsRequest carries the new needs",
        "SetChargingProfileResponse status is Accepted",
        "a NotifyEVChargingScheduleRequest carries the renegotiated schedule",
        "the renegotiated schedule stays within the limit the CSMS set",
    ),
    fault=FaultSpec(
        name="renegotiation_not_forwarded",
        description="Keeps the EV's renegotiation to itself instead of asking the CSMS for a new schedule.",
        expected_case="TC_K_57_CS",
        expected_check="K57: a NotifyEVChargingNeedsRequest carries the new needs",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("ISO15118Ctrlr", "CentralContractValidationAllowed"): "false",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A",
        },
    ),
)
async def tc_k_57_cs(ctx: CaseContext) -> None:
    await run_k_57_cs(ctx)


@case(
    id="TC_K_58_CS",
    block=BLOCK,
    title="Renegotiating a Charging Schedule - Initiated by CSMS",
    part6=f"{DOC}, TC_K_58_CS",
    purpose="A transaction profile the CSMS sets mid-session reaches the EV as a schedule inside its limit.",
    requirements="K17.FR.01, K17.FR.06, K17.FR.09, K17.FR.10",
    preconditions="EVConnectedPreSession, Authorized15118, EnergyTransferStarted",
    assertions=(
        "SetChargingProfileResponse status is Accepted",
        "a NotifyEVChargingScheduleRequest follows the charging profile",
        "the schedule keeps the profile's charging rate unit",
        "the schedule starts at period 0 and stays within the profile limit",
    ),
    fault=FaultSpec(
        name="no_schedule_after_csms_renegotiation",
        description="Accepts a transaction profile mid-session and never hands the new schedule to the EV.",
        expected_case="TC_K_58_CS",
        expected_check="K58: a NotifyEVChargingScheduleRequest follows the charging profile",
        station_switch="no_schedule_after_tx_profile",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("ISO15118Ctrlr", "CentralContractValidationAllowed"): "false",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A",
        },
    ),
)
async def tc_k_58_cs(ctx: CaseContext) -> None:
    await run_k_58_cs(ctx)


async def run_k_56_cs(ctx: CaseContext) -> None:
    """Offline, the station charges within its own limit and reports it once it is back."""
    await common.booted(ctx)
    await common.ev_connected_pre_session(ctx)
    await _authorized_15118(ctx)
    default_profile = {
        "id": 5,
        "stackLevel": 0,
        "chargingProfilePurpose": "TxDefaultProfile",
        "chargingProfileKind": "Absolute",
        "chargingSchedule": [
            {
                "id": 5,
                "duration": 400,
                "chargingRateUnit": "A",
                "chargingSchedulePeriod": [{"startPeriod": 0, "limit": 96.0, "numberPhases": 3}],
            }
        ],
    }
    stored = await ctx.send("SetChargingProfile", {"evseId": 1, "chargingProfile": default_profile})
    ctx.check_equal(
        "setup: the default profile is accepted",
        stored.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_56_CS, Before (Preparations), Configuration State: the CSMS sets a "
        "TxDefaultProfile with stackLevel 0, duration 400 and limit 6 * <limit multiplier> before the scenario",
    )
    listener = ctx.csms.listeners[0]
    before = ctx.csms.connection_count
    await ctx.csms.go_away(listener)
    await ctx.settle(0.2)
    await ctx.cp.notify_ev_charging_needs()
    await ctx.settle(0.3)
    ctx.check(
        "K56: the station is offline",
        not ctx.cp.online,
        f"online={ctx.cp.online}",
        fr="Part 6 (2025-12-03) TC_K_56_CS, step 1: the Test System closes the WebSocket connection and does not "
        "accept a reconnect",
    )
    await ctx.csms.come_back(listener)
    reconnected = False
    try:
        await ctx.csms.wait_for_cp(timeout=10.0, after=before)
        reconnected = True
    except Exception:  # noqa: BLE001 - the assertion below is what reports it
        reconnected = False
    ctx.check(
        "K56: the station reconnects",
        reconnected,
        "the station did not dial in again after the connection was closed",
        fr="Part 6 (2025-12-03) TC_K_56_CS, step 2: the Test System accepts the reconnection attempt from the "
        "Charging Station",
    )
    await ctx.settle(1.5)
    schedules = ctx.cp_calls("NotifyEVChargingSchedule")
    ctx.check(
        "K56: the NotifyEVChargingScheduleRequest names the EVSE",
        bool(schedules) and (schedules[-1].payload or {}).get("evseId") == ctx.cp.cfg.evse_id,
        f"NotifyEVChargingScheduleRequests={[f.payload for f in schedules]}",
        fr="Part 6 (2025-12-03) TC_K_56_CS, step 3 tool validation: NotifyEVChargingScheduleRequest evseId "
        "<Configured evseId>",
    )
    events = common.tx_events(ctx)
    charging = [
        event
        for event in events
        if event.get("triggerReason") == "ChargingStateChanged"
        and (event.get("transactionInfo") or {}).get("chargingState") == "Charging"
    ]
    ctx.check(
        "K56: the transaction reports chargingState Charging, offline",
        bool(charging) and charging[-1].get("offline") is True,
        f"events={[(e.get('triggerReason'), (e.get('transactionInfo') or {}).get('chargingState'), e.get('offline')) for e in events]}",
        fr="Part 6 (2025-12-03) TC_K_56_CS, step 5 tool validation: TransactionEventRequest triggerReason must be "
        "ChargingStateChanged, transactionInfo.chargingState must be Charging, and offline true",
    )


@case(
    id="TC_K_56_CS",
    block=BLOCK,
    title="Charging with load leveling based on High Level Communication - Offline",
    part6=f"{DOC}, TC_K_56_CS",
    purpose="Offline the station charges within its own stored profile and reports the state when it reconnects.",
    requirements="K15.FR.15, K17.FR.15",
    preconditions="EVConnectedPreSession, Authorized15118, a TxDefaultProfile in memory",
    assertions=(
        "the station is offline",
        "the NotifyEVChargingScheduleRequest names the EVSE",
        "the transaction reports chargingState Charging, offline",
    ),
    fault=FaultSpec(
        name="no_offline_schedule_after_needs",
        description="Never starts charging when the EV's charging needs cannot reach the CSMS.",
        expected_case="TC_K_56_CS",
        expected_check="K56: the transaction reports chargingState Charging, offline",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("ISO15118Ctrlr", "PnCEnabled"): "true",
            ("ISO15118Ctrlr", "CentralContractValidationAllowed"): "false",
            ("TxCtrlr", "TxStartPoint"): "Authorized",
            ("SmartChargingCtrlr", "RateUnit"): "A",
            ("OCPPCommCtrlr", "RetryBackOffWaitMinimum"): "1",
            ("OCPPCommCtrlr", "OfflineThreshold"): "60",
        },
    ),
)
async def tc_k_56_cs(ctx: CaseContext) -> None:
    await run_k_56_cs(ctx)


@case(
    id="TC_K_24_CS",
    block=BLOCK,
    table="Table 194",
    title="Clear Charging Profile - With stackLevel/purpose combination for multiple profiles",
    part6=f"{DOC} Table 194, TC_K_24_CS",
    purpose=(
        "A clear request that names only a purpose and a stack level removes every profile that "
        "matches them, on every EVSE, and the report that follows shows nothing left."
    ),
    requirements="K10.FR.04",
    preconditions="the station has two EVSEs, each with a profile of the same purpose and stack level",
    assertions=(
        "both profiles are accepted",
        "ClearChargingProfile is Accepted",
        "GetChargingProfiles reports NoProfiles",
    ),
    fault=FaultSpec(
        name="clear_criteria_partial",
        description="Clears only the first profile that matches the criteria.",
        expected_case="TC_K_24_CS",
        expected_check="K24: GetChargingProfiles reports NoProfiles",
    ),
    configure=lambda config: replace(config, connectors=[[1, 1], [2, 1]]),
)
async def run_k_24_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    if 2 not in {evse_id for evse_id, _ in ctx.cp.cfg.connectors}:
        ctx.skip(
            "the case needs a second EVSE to hold the other profile; this station has one, "
            "and a CSMS cannot add an EVSE to it"
        )
    for evse_id in (1, 2):
        response = await ctx.send(
            "SetChargingProfile",
            {
                "evseId": evse_id,
                "chargingProfile": _profile(
                    profile_id=evse_id, purpose="TxDefaultProfile", stack_level=3, limit=16.0
                ),
            },
        )
        ctx.check_equal(
            f"K24: the profile for EVSE {evse_id} is accepted",
            response.get("status"),
            "Accepted",
            fr="Part 6 (2025-12-03) TC_K_24_CS, step 1: the SetChargingProfileRequest names "
            "chargingProfilePurpose <Configured chargingProfilePurpose> and stackLevel <Configured stackLevel>, "
            "and step 2 answers Accepted; the case sets that profile on each EVSE so the clear has two to remove",
        )
    cleared = await ctx.send(
        "ClearChargingProfile",
        {"chargingProfileCriteria": {"chargingProfilePurpose": "TxDefaultProfile", "stackLevel": 3}},
    )
    ctx.check_equal(
        "K24: ClearChargingProfile is Accepted",
        cleared.get("status"),
        "Accepted",
        fr="Part 6 (2025-12-03) TC_K_24_CS, step 2 tool validation: ClearChargingProfileResponse status Accepted",
    )
    report = await ctx.send(
        "GetChargingProfiles",
        {
            "requestId": 2401,
            "chargingProfile": {"chargingProfilePurpose": "TxDefaultProfile", "stackLevel": 3},
        },
    )
    ctx.check_equal(
        "K24: GetChargingProfiles reports NoProfiles",
        report.get("status"),
        "NoProfiles",
        fr="Part 6 (2025-12-03) TC_K_24_CS, step 4 tool validation: GetChargingProfilesResponse status "
        "NoProfiles, because the clear at step 1 removed the profile from every EVSE it was set on",
    )

# The three cases below gained the table's report path, so each needs a fault that breaks that
# path and nothing else: the station answers the get and sends no report. One switch, three
# cases, each naming the check that must catch it.
for _renegotiate_fault in (
    FaultSpec(
        name="renegotiated_profile_not_applied",
        description="Accepts the renegotiated TxProfile and leaves the EV on the schedule it had.",
        expected_case="TC_K_57_CS",
        expected_check="K57: the renegotiated schedule stays within the limit the CSMS set",
        station_switch="ev_schedule_exceeds_profile",
        protocol="2.0.1",
    ),
):
    register(_renegotiate_fault)

for _remote_start_fault in (
    FaultSpec(
        name="remote_start_profile_not_stored",
        description="Starts the transaction from the remote start and never holds the profile it carried.",
        expected_case="TC_K_37_CS",
        expected_check="the station reports the profile the remote start carried",
        station_switch="remote_start_profile_not_stored",
        protocol="2.0.1",
    ),
):
    register(_remote_start_fault)

for _reconnect_fault in (
    FaultSpec(
        name="reconnect_never_happens",
        description="Loses the link and never dials in again.",
        expected_case="TC_K_56_CS",
        expected_check="K56: the station reconnects",
        station_switch="never_reconnects",
        protocol="2.0.1",
    ),
):
    register(_reconnect_fault)

for _report_fault in (
    FaultSpec(
        name="max_profile_not_reported",
        description="Holds the ChargingStationMaxProfile, answers the get and sends no report.",
        expected_case="TC_K_03_CS",
        expected_check="the station reports the max profile it holds",
        station_switch="charging_profiles_not_reported",
        protocol="2.0.1",
    ),
    FaultSpec(
        name="replaced_profile_not_reported",
        description="Replaces the profile, answers the get and sends no report.",
        expected_case="TC_K_04_CS",
        expected_check="the station reports the profile it holds after the replacement",
        station_switch="charging_profiles_not_reported",
        protocol="2.0.1",
    ),
    FaultSpec(
        name="transaction_profile_not_reported",
        description="Holds the TxProfile, answers the get and sends no report.",
        expected_case="TC_K_60_CS",
        expected_check="the station reports the transaction profile it holds",
        station_switch="charging_profiles_not_reported",
        protocol="2.0.1",
    ),
):
    register(_report_fault)
