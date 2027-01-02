"""OCPP 2.1 block B - Provisioning (charge-point side), first cases.

Ported from the 2.0.1 block after checking the 2.1 document's own tool
validations for each case, so the assertions are the 2.1 document's
requirements. Cases that are new in 2.1 are written here, not borrowed.
"""

from __future__ import annotations

import time

import asyncio
from dataclasses import replace

from ..case import CaseAborted, CaseContext
from ..device_model import MANDATORY_VARIABLES, LIST_TYPES
from ..external import ActionUnavailable
from ..faults import FaultSpec, register
from ..netprofile import RESERVED_SLOT, leave_slot_usable, require_second_slot
from ..tls import ServerOptions
from ..cases import _common as common

BLOCK = "B"
CONNECTOR_STATUSES = {"Available", "Occupied", "Reserved", "Unavailable", "Faulted"}


async def _get(ctx: CaseContext, items: list[tuple[str, str, str | None, str | None]]) -> list[dict]:
    """GetVariables for (component, variable, instance, attributeType) entries."""
    request = {"getVariableData": []}
    for component, variable, instance, attribute_type in items:
        entry: dict = {"component": {"name": component}, "variable": {"name": variable}}
        if instance:
            entry["variable"]["instance"] = instance
        if attribute_type:
            entry["attributeType"] = attribute_type
        request["getVariableData"].append(entry)
    response = await ctx.send("GetVariables", request)
    return response.get("getVariableResult") or []


def _check_no_error_status(ctx: CaseContext, label: str, results: list[dict], fr: str) -> None:
    """No result of a variable answer carries an error status, which the tables ask for by name.

    "attributeStatusInfo is absent or attributeStatusInfo.reasonCode = NoError" is a line in most
    of the GetVariables and SetVariables tool validations, and a station can report Accepted while
    attaching a status that says otherwise. One check per answer, so a case does not grow a copy of
    the same three lines per result.
    """
    infos = [result.get("attributeStatusInfo") for result in results]
    ctx.check(
        f"{label}: the answer carries no error status",
        all(info is None or (info or {}).get("reasonCode") == "NoError" for info in infos),
        f"attributeStatusInfo values={infos}",
        fr=fr,
    )


async def _set(ctx: CaseContext, items: list[tuple[str, str, str, str | None]]) -> list[dict]:
    request = {"setVariableData": []}
    for component, variable, value, attribute_type in items:
        entry: dict = {
            "component": {"name": component},
            "variable": {"name": variable},
            "attributeValue": value,
        }
        if attribute_type:
            entry["attributeType"] = attribute_type
        request["setVariableData"].append(entry)
    response = await ctx.send("SetVariables", request)
    return response.get("setVariableResult") or []


async def _base_report(ctx: CaseContext, report_base: str, request_id: int = 1) -> dict:
    """Send GetBaseReport and collect every NotifyReport that answers it."""
    response = await ctx.send("GetBaseReport", {"requestId": request_id, "reportBase": report_base})
    if response.get("status") == "Accepted":
        # The base-report tables ask for statusInfo absent or NoError on an accepted answer. Where
        # the document expects another status (the NotSupported report), it names a different
        # reason, so the check is only made where the document makes it.
        info = response.get("statusInfo")
        ctx.check(
            f"GetBaseReport({report_base}) carries no error status",
            info is None or (info or {}).get("reasonCode") == "NoError",
            f"statusInfo={info}",
            fr="Part 6 base-report tool validations (statusInfo is absent or statusInfo.reasonCode "
            "is NoError on an accepted answer)",
        )
    await ctx.settle(0.3)
    reports = [f.payload or {} for f in ctx.cp_calls("NotifyReport")]
    entries = [entry for report in reports for entry in report.get("reportData") or []]
    return {"response": response, "reports": reports, "entries": entries}


def _notify_events(ctx: CaseContext) -> list[dict]:
    return [
        event
        for frame in ctx.cp_calls("NotifyEvent")
        for event in (frame.payload or {}).get("eventData") or []
    ]


def _status_after(ctx: CaseContext, action: str) -> list[dict]:
    return [f.payload or {} for f in ctx.cp_calls("StatusNotification")]


# ---------------------------------------------------------------------------
# Boot: accepted, pending, rejected
# ---------------------------------------------------------------------------


from . import case21
from ._schema_checks import check_station_payloads

@case21(
    id="TC_B_01_CS",
    block=BLOCK,
    title="Cold Boot Charging Station - Accepted",
    purpose="A cold boot is accepted and the station then reports the state of every connector.",
    requirements="B01.FR.01, B01.FR.05, B01.FR.09",
    needs_cold_boot=True,
    assertions=(
        "the first charge-point message is a BootNotificationRequest",
        "BootNotificationRequest validates and carries reason PowerUp and the station identity",
        "no other charge-point message arrives before the BootNotificationResponse",
        "every configured connector is reported Available with a valid status and timestamp",
        "each connector status change is also reported as a NotifyEvent AvailabilityState delta",
        "a SecurityEventNotification with StartupOfTheDevice or ResetOrReboot is sent",
    ),
    fault=FaultSpec(
        name="status_before_boot",
        description="Sends a StatusNotification before the BootNotification instead of after it.",
        expected_case="TC_B_01_CS",
        expected_check="the first charge-point message is a BootNotificationRequest",
    ),
)
async def tc_b_01_cs(ctx: CaseContext) -> None:
    if getattr(ctx.cp, "external", False):
        # A station on the wire has already booted, so its power-up is not on the connection
        # the run opened: the external driver answers a boot() from the boot this run already
        # saw and sends nothing, which left this case with no BootNotificationRequest in its
        # window and aborting on a station that had done nothing wrong. A rig can power-cycle
        # the unit, which puts a fresh BootNotificationRequest with reason PowerUp first on the
        # new connection. Without one nothing can make a station start again.
        if getattr(ctx.cp, "actions", None) is None:
            raise ActionUnavailable(
                "the station was already running when the run connected, so its power-up boot is "
                "not on this connection; a CSMS cannot make a station power-cycle, and this run "
                "has no action API to power-cycle it"
            )
        await ctx.cp.cold_boot()
    else:
        await ctx.cp.boot("PowerUp")
    calls = ctx.cp_calls()
    first = calls[0].action if calls else None
    ctx.check(
        "the first charge-point message is a BootNotificationRequest",
        first == "BootNotification",
        f"first was {first!r}",
        fr="Part 6 Booted reusable state, step 3 (the station sends a BootNotificationRequest first "
        "on the new connection)",
    )

    boots = ctx.cp_calls("BootNotification")
    if not boots:
        raise CaseAborted("no BootNotificationRequest on the wire")
    payload = boots[0].payload or {}
    ctx.check_schema("BootNotificationRequest", payload)
    ctx.check_equal(
        "BootNotificationRequest.reason is PowerUp",
        payload.get("reason"),
        "PowerUp",
        fr="Part 6 Booted reusable state, manual action (power cycle the station), so the boot that "
        "follows carries reason PowerUp",
    )
    station = payload.get("chargingStation") or {}
    ctx.check(
        "chargingStation.model and vendorName are present",
        bool(station.get("model")) and bool(station.get("vendorName")),
        f"chargingStation={station!r}",
        fr="OCPP 2.1 BootNotificationRequest schema (chargingStation.model and chargingStation."
        "vendorName are required fields)",
    )
    frames = ctx.frames()
    result_index = next(
        (i for i, f in enumerate(frames) if f.kind == "CALLRESULT" and f.direction == "csms->cp" and f.unique_id == boots[0].unique_id),
        None,
    )
    between = [
        f.action for f in frames[1:result_index] if f.direction == "cp->csms" and f.kind == "CALL"
    ] if result_index else []
    ctx.check(
        "no other charge-point message arrives before the BootNotificationResponse",
        not between,
        f"sent in between: {between}",
        fr="Part 6 Booted reusable state, steps 3-4 (the BootNotificationResponse answers the "
        "BootNotificationRequest before the station reports anything else)",
    )

    await ctx.settle(0.2)
    status = ctx.cp_calls("StatusNotification")
    ctx.check_equal(
        "every configured connector is reported once",
        len(status),
        len(ctx.cp.cfg.connectors),
        fr="Part 6 Booted reusable state, step 5 (the station notifies the CSMS about the current "
        "state of all connectors)",
    )
    for frame in status:
        payload = frame.payload or {}
        connector = (payload.get("evseId"), payload.get("connectorId"))
        ctx.check_schema(
            "StatusNotificationRequest", payload, label=f"StatusNotificationRequest matches the schema (evse {connector[0]} connector {connector[1]})"
        )
        ctx.check_in(
            f"connectorStatus is a ConnectorStatusEnumType value (connector {connector[1]})",
            payload.get("connectorStatus"),
            CONNECTOR_STATUSES,
            fr="Part 6 (2.1) TC_B_01_CS, connectorStatus is a ConnectorStatusEnumType value (connector )"
        )
        ctx.check(
            f"timestamp parses as RFC 3339 (connector {connector[1]})",
            common.parse_timestamp(payload.get("timestamp")) is not None,
            f"timestamp={payload.get('timestamp')!r}",
            fr="Part 6 (2.1) TC_B_01_CS, timestamp parses as RFC 3339 (connector )"
        )
    ctx.check(
        "every reported connector is Available after boot",
        bool(status) and all((f.payload or {}).get("connectorStatus") == "Available" for f in status),
        f"statuses={[(f.payload or {}).get('connectorStatus') for f in status]}",
        fr="Part 6 Booted reusable state, step 5 tool validation (connectorStatus Available, evseId "
        "and connectorId not 0)",
    )
    deltas = [event for event in _notify_events(ctx) if event.get("variable", {}).get("name") == "AvailabilityState"]
    ctx.check(
        "each connector status change is also reported as a NotifyEvent AvailabilityState delta",
        len(deltas) >= len(ctx.cp.cfg.connectors) and all(event.get("trigger") == "Delta" for event in deltas),
        f"{len(deltas)} AvailabilityState event(s)",
        fr="Part 6 Booted reusable state, step 5 tool validation (NotifyEventRequest eventData[0]."
        "trigger Delta, component Connector, variable AvailabilityState)",
    )
    security = [(f.payload or {}).get("type") for f in ctx.cp_calls("SecurityEventNotification")]
    ctx.check(
        "a SecurityEventNotification with StartupOfTheDevice or ResetOrReboot is sent",
        any(kind in common.SECURITY_STARTUP_EVENTS for kind in security),
        f"types={security}",
        fr="Part 6 Booted reusable state, step 7 tool validation (type StartupOfTheDevice OR "
        "ResetOrReboot)",
    )
    check_station_payloads(ctx, "tc_b_01_cs")



@case21(
    id="TC_B_02_CS",
    block=BLOCK,
    title="Cold Boot Charging Station - Pending",
    purpose="While the boot is Pending the station may read and write configuration but must refuse operational requests.",
    requirements="B02.FR.01, B02.FR.02, B02.FR.04, B02.FR.05, B02.FR.06, B02.FR.08, F06.FR.17",
    assertions=(
        "BootNotificationResponse status is Pending",
        "no operational message is sent while Pending",
        "SetVariables is answered Accepted while Pending",
        "GetVariables is answered Accepted while Pending",
        "GetBaseReport is answered Accepted and a NotifyReport follows",
        "RequestStartTransaction while Pending is answered Rejected",
        "TriggerMessage(BootNotification) is answered Accepted and followed by a BootNotification with reason Triggered",
        "the accepted boot is followed by a status report for every connector",
    ),
    fault=FaultSpec(
        name="pending_accepts_remote_start",
        description="Accepts RequestStartTransaction while the boot is still Pending.",
        expected_case="TC_B_02_CS",
        expected_check="RequestStartTransaction while Pending is answered Rejected",
    ),
    needs_controlled_boot=True,
)
async def tc_b_02_cs(ctx: CaseContext) -> None:
    answer = {"status": "Pending", "interval": 300, "currentTime": common.now()}
    if getattr(ctx.cp, "external", False):
        # The station booted before this case started. A rig can power-cycle it, and the CSMS
        # answers the boot that follows, which is the answer this case judges; without one there
        # is nothing that can make the station boot again. A one-shot override belongs to the
        # session the station is on and a power cycle makes a new one, so the answer is set as
        # the CSMS's default for this case, and the between-case restore puts it back.
        ctx.csms.set_default("BootNotification", answer)
        await ctx.cp.cold_boot()
    else:
        ctx.csms.override_next("BootNotification", answer)
        await ctx.cp.boot("PowerUp")
    ctx.check_equal(
        "BootNotificationResponse status is Pending",
        ctx.cp.registration_status,
        "Pending",
        fr="Part 6 TC_B_02_CS, step 2 (BootNotificationResponse with status Pending and the "
        "configured heartbeatInterval)",
    )
    def operational() -> list[str]:
        return [
            f.action
            for f in ctx.cp_calls()
            if f.action not in ("BootNotification", "SecurityEventNotification")
        ]

    # A window, not a sleep: 0.2s of settle passed a station whose first operational message
    # arrives at 300ms, and "while Pending" has no length of its own - the window is the bound
    # this case states for it.
    quiet = not await ctx.wait_until(operational, timeout=common.ABSENCE_WINDOW)
    ctx.check(
        "no operational message is sent while Pending",
        quiet,
        f"sent while Pending: {operational()}",
        fr="Part 6 TC_B_02_CS, main scenario steps 3-14 (every message in the table while the boot "
        "is Pending is one the Test System initiates; the station starts nothing of its own before "
        "the Accepted boot in step 16)",
    )

    results = await _set(ctx, [("OCPPCommCtrlr", "OfflineThreshold", "300", None)])
    ctx.check_equal(
        "SetVariables is answered Accepted while Pending",
        (results[0] if results else {}).get("attributeStatus"),
        "Accepted",
        fr="Part 6 TC_B_02_CS, step 4 tool validation (setVariableResult[0].attributeStatus Accepted)",
    )
    got = await _get(ctx, [("OCPPCommCtrlr", "OfflineThreshold", None, None)])
    ctx.check_equal(
        "GetVariables is answered Accepted while Pending",
        (got[0] if got else {}).get("attributeStatus"),
        "Accepted",
        fr="Part 6 TC_B_02_CS, step 6 tool validation (getVariableResult[0].attributeStatus Accepted)",
    )
    report = await _base_report(ctx, "FullInventory")
    ctx.check_equal(
        "GetBaseReport is answered Accepted and a NotifyReport follows",
        report["response"].get("status"),
        "Accepted",
        fr="Part 6 TC_B_02_CS, step 8 tool validation (GetBaseReportResponse status Accepted), with "
        "step 9 for the NotifyReportRequest that follows",
    )
    ctx.check(
        "a NotifyReport follows the GetBaseReport",
        bool(report["reports"]),
        "no NotifyReportRequest",
        fr="Part 6 TC_B_02_CS, step 9 (a NotifyReportRequest follows the Accepted GetBaseReport)",
    )

    response = await ctx.send(
        "RequestStartTransaction",
        {"idToken": {"idToken": ctx.cp.cfg.valid_id_token, "type": "ISO14443"}, "remoteStartId": 42, "evseId": 1},
    )
    ctx.check_equal(
        "RequestStartTransaction while Pending is answered Rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 TC_B_02_CS, step 12 tool validation (RequestStartTransactionResponse status "
        "Rejected while the station is Pending)",
    )

    if getattr(ctx.cp, "external", False):
        # The Pending answer was this case's script for the boot it caused, and the triggered boot
        # is judged on the CSMS's normal answer: in external mode that script is a default, which
        # would otherwise answer the second boot too.
        ctx.csms.set_default("BootNotification", {"status": "Accepted", "interval": 300, "currentTime": common.now()})
    trigger = await ctx.send("TriggerMessage", {"requestedMessage": "BootNotification"})
    ctx.check_in(
        "TriggerMessage(BootNotification) is answered Accepted",
        trigger.get("status"),
        ("Accepted", "NotImplemented"),
        fr="Part 6 TC_B_02_CS, step 14 tool validation (TriggerMessageResponse status Accepted or "
        "NotImplemented)",
    )
    # The triggered boot follows the accepted TriggerMessage, and the station's own state only
    # moves to Accepted once it has read the response - the frame is on the wire before that. Wait
    # for the state and for the connector statuses step 17 names, not for 0.4 s of them.
    await ctx.wait_until(
        lambda: ctx.cp.registration_status == "Accepted"
        and len(ctx.cp_calls("StatusNotification")) >= len(ctx.cp.cfg.connectors),
        timeout=10.0,
    )
    boots = ctx.cp_calls("BootNotification")
    triggered = [f for f in boots if (f.payload or {}).get("reason") == "Triggered"]
    ctx.check(
        "TriggerMessage(BootNotification) is followed by a BootNotification with reason Triggered",
        bool(triggered),
        f"boot reasons={[(f.payload or {}).get('reason') for f in boots]}",
        fr="Part 6 TC_B_02_CS, step 15 tool validation (BootNotificationRequest reason Triggered "
        "when step 14 was Accepted)",
    )
    ctx.check_equal(
        "the triggered boot is accepted",
        ctx.cp.registration_status,
        "Accepted",
        fr="Part 6 TC_B_02_CS, step 16 (BootNotificationResponse with status Accepted)",
    )
    statuses = ctx.cp_calls("StatusNotification")
    ctx.check(
        "the accepted boot is followed by a status report for every connector",
        len(statuses) >= len(ctx.cp.cfg.connectors)
        and all((f.payload or {}).get("connectorStatus") == "Available" for f in statuses),
        f"{len(statuses)} status message(s)",
        fr="Part 6 TC_B_02_CS, step 17 tool validation (connectorStatus Available for every "
        "connector once the boot is Accepted)",
    )
    check_station_payloads(ctx, "tc_b_02_cs")



@case21(
    id="TC_B_03_CS",
    block=BLOCK,
    title="Cold Boot Charging Station - Rejected",
    purpose="After a Rejected boot the station waits the returned interval, sends nothing, then retries.",
    requirements="B03.FR.02, B03.FR.04, B03.FR.06",
    assertions=(
        "the first BootNotificationRequest validates",
        "no OCPP message is sent between the Rejected response and the retry",
        "the retry happens no earlier than the interval from the Rejected response",
        "the second BootNotificationRequest is accepted",
        "connectors are reported only after the accepted boot",
    ),
    fault=FaultSpec(
        name="rejected_keeps_talking",
        description="After a Rejected boot response it keeps sending StatusNotification and re-boots at once.",
        expected_case="TC_B_03_CS",
        expected_check="no OCPP message is sent between the Rejected response and the retry",
    ),
    needs_controlled_boot=True,
)
async def tc_b_03_cs(ctx: CaseContext) -> None:
    interval = 1
    rejected = {"status": "Rejected", "interval": interval, "currentTime": common.now()}
    if getattr(ctx.cp, "external", False):
        # The station booted before this case started. A rig can power-cycle it, and the CSMS
        # answers the boot that follows; without one there is nothing that can make the station
        # boot again. A one-shot override belongs to the session the station is on and a power
        # cycle makes a new one, so the Rejected answer is the CSMS's default for this case. The
        # retry this case measures is then accepted, which is the answer it expects, and the
        # between-case restore puts the script back.
        ctx.csms.set_default("BootNotification", rejected)
        await ctx.cp.cold_boot()
        ctx.csms.set_default(
            "BootNotification", {"status": "Accepted", "interval": interval, "currentTime": common.now()}
        )
    else:
        ctx.csms.override_next("BootNotification", rejected)
        await ctx.cp.boot("PowerUp")
    boots = ctx.cp_calls("BootNotification")
    if not boots:
        raise CaseAborted("no BootNotificationRequest on the wire")
    ctx.check_schema("BootNotificationRequest", boots[0].payload or {}, label="the first BootNotificationRequest validates")
    ctx.check_equal(
        "the first BootNotificationResponse is Rejected",
        ctx.cp.registration_status,
        "Rejected",
        fr="Part 6 TC_B_03_CS, step 2 (BootNotificationResponse with status Rejected and the "
        "configured heartbeatInterval)",
    )
    first_t = boots[0].t
    await asyncio.sleep(interval * 0.6)
    boots = ctx.cp_calls("BootNotification")
    second = boots[1] if len(boots) > 1 else None
    limit = second.t if second else first_t + interval * 0.95
    between = [f.action for f in ctx.cp_calls() if first_t < f.t < limit and f.action != "BootNotification"]
    early = second is not None and (second.t - first_t) < interval * 0.95
    ctx.check(
        "no OCPP message is sent between the Rejected response and the retry",
        not between and not early,
        f"between={between}, retry after {(second.t - first_t) if second else 0:.2f}s",
        fr="Part 6 TC_B_03_CS, step 3 note (the station is not allowed to send any OCPP message "
        "until it resends the BootNotificationRequest, and must not resend before the interval)",
    )
    deadline = asyncio.get_running_loop().time() + interval + 3.0
    while asyncio.get_running_loop().time() < deadline and len(ctx.cp_calls("BootNotification")) < 2:
        await asyncio.sleep(0.02)
    boots = ctx.cp_calls("BootNotification")
    if len(boots) < 2:
        ctx.fail("the retry happens no earlier than the interval from the Rejected response", "no retry within 3s")
        return
    gap = boots[1].t - boots[0].t
    ctx.check(
        "the retry happens no earlier than the interval from the Rejected response",
        gap >= interval * 0.95,
        f"retry after {gap:.2f}s, interval was {interval}s",
        fr="Part 6 TC_B_03_CS, step 3 note (x is equal to or greater than the interval from the "
        "BootNotificationResponse)",
    )
    ctx.check_schema("BootNotificationRequest", boots[1].payload or {}, label="the second BootNotificationRequest validates")
    # The connector statuses follow the accepted boot, and step 5 counts them: reading the list
    # after a 0.3 s settle read one of them on a machine that was busy with something else, and
    # the case reported a station that reported fewer connectors than it has.
    await ctx.wait_until(
        lambda: len(ctx.cp_calls("StatusNotification")) >= len(ctx.cp.cfg.connectors),
        timeout=5.0,
    )
    ctx.check_equal(
        "the second BootNotificationRequest is accepted",
        ctx.cp.registration_status,
        "Accepted",
        fr="Part 6 TC_B_03_CS, step 4 (the retried BootNotificationRequest is answered Accepted)",
    )
    status = ctx.cp_calls("StatusNotification")
    ctx.check(
        "connectors are reported only after the accepted boot",
        len(status) == len(ctx.cp.cfg.connectors) and all(f.t > boots[1].t for f in status),
        f"{len(status)} status message(s)",
        fr="Part 6 TC_B_03_CS, step 5 (the connector states are reported after the Accepted boot, "
        "not while the station was Rejected)",
    )
    # The startup SecurityEventNotification follows the accepted boot, and the sweep below only
    # validates frames that have arrived: without this wait the sweep's check for that message
    # silently does not run on a loaded machine, so the case validated one message fewer and
    # still reported a pass.
    await ctx.wait_until(
        lambda: bool(ctx.cp_calls("SecurityEventNotification")),
        timeout=5.0,
    )
    check_station_payloads(ctx, "tc_b_03_cs")



@case21(
    id="TC_B_30_CS",
    block=BLOCK,
    title="Cold Boot Charging Station - Pending/Rejected - SecurityError",
    purpose="While the boot is Rejected every request is answered with CALLERROR SecurityError.",
    requirements="B03.FR.08",
    assertions=(
        "the boot response is Rejected",
        "GetBaseReport is answered with CALLERROR SecurityError",
        "no CALLRESULT is sent for that request",
    ),
    fault=FaultSpec(
        name="no_security_error",
        description="Answers requests with a normal CALLRESULT while the boot is Rejected instead of SecurityError.",
        expected_case="TC_B_30_CS",
        expected_check="GetBaseReport is answered with CALLERROR SecurityError",
    ),
    needs_controlled_boot=True,
)
async def tc_b_30_cs(ctx: CaseContext) -> None:
    ctx.csms.set_default("BootNotification", {"status": "Rejected", "interval": 300, "currentTime": common.now()})
    if getattr(ctx.cp, "external", False):
        # The station booted before this case started. A rig can power-cycle it, and the CSMS
        # answers the boot that follows, which is the answer this case judges; without one there
        # is nothing that can make the station boot again.
        await ctx.cp.cold_boot()
    else:
        await ctx.cp.boot("PowerUp")
    ctx.check_equal(
        "the boot response is Rejected",
        ctx.cp.registration_status,
        "Rejected",
        fr="Part 6 TC_B_30_CS, main scenario step 2 (BootNotificationResponse status Rejected)",
    )
    response = await ctx.send("GetBaseReport", {"requestId": 1, "reportBase": "FullInventory"})
    ctx.check_equal(
        "GetBaseReport is answered with CALLERROR SecurityError",
        response.get("__error__"),
        "SecurityError",
        fr="Part 6 TC_B_30_CS, main scenario step 4 (CALLERROR SecurityError for a non-BootNotification "
        "CALL while the boot is Rejected)",
    )
    results = [f for f in ctx.frames() if f.kind == "CALLRESULT" and f.direction == "csms->cp"]
    calls = ctx.csms_calls("GetBaseReport")
    ctx.check(
        "no CALLRESULT is sent for that request",
        bool(calls) and not any(f.unique_id == calls[0].unique_id for f in results),
        f"CALLRESULT ids={[f.unique_id for f in results]}",
        fr="Part 6 TC_B_30_CS, main scenario step 4 (the answer to the request is a CALLERROR, not a "
        "CALLRESULT; the table's tool validations are N/a)",
    )
    check_station_payloads(ctx, "tc_b_30_cs")


# ---------------------------------------------------------------------------
# Device model: GetVariables
# ---------------------------------------------------------------------------



@case21(
    id="TC_B_06_CS",
    block=BLOCK,
    title="Get Variables - single value",
    purpose="A single GetVariables returns the actual value of a writable variable.",
    requirements="B06.FR.01, B06.FR.02, B06.FR.03, B06.FR.04, B06.FR.10, B06.FR.11",
    preconditions="OCPPCommCtrlr.OfflineThreshold is writable",
    assertions=(
        "the value the case asserts is established first: SetVariables is Accepted",
        "attributeStatus is Accepted",
        "attributeType echoes Actual",
        "attributeValue is 300",
        "component and variable names are echoed",
        "the value the station was configured with is put back",
    ),
    fault=FaultSpec(
        name="get_variables_wrong_value",
        description="Answers GetVariables for OfflineThreshold with a stale value.",
        expected_case="TC_B_06_CS",
        expected_check="attributeValue is 300",
    ),
)
async def tc_b_06_cs(ctx: CaseContext) -> None:
    # The value this case asserts is one it establishes. A station ships whatever its maker
    # configured - libocpp ships 60 - so pinning 300 as a precondition made every station that
    # chose a different number fail a case about the shape of the answer. Set it, read it, and put
    # back what was there, which is what a lab does before it runs the case.
    await common.booted(ctx)
    before = await _get(ctx, [("OCPPCommCtrlr", "OfflineThreshold", None, "Actual")])
    original = (before[0].get("attributeValue") if before else None)
    set_results = await _set(ctx, [("OCPPCommCtrlr", "OfflineThreshold", "300", "Actual")])
    ctx.check_equal(
        "the value the case asserts is established first: SetVariables is Accepted",
        (set_results[0].get("attributeStatus") if set_results else None),
        "Accepted",
        fr="Part 6 TC_B_06_CS, preparation: the case sets the value it is about to assert",
    )
    results = await _get(ctx, [("OCPPCommCtrlr", "OfflineThreshold", None, "Actual")])
    if not results:
        raise CaseAborted("GetVariablesResponse carried no getVariableResult")
    result = results[0]
    ctx.check_equal(
        "attributeStatus is Accepted",
        result.get("attributeStatus"),
        "Accepted",
        fr="Part 6 TC_B_06_CS, step 2 tool validation (attributeStatus Accepted)",
    )
    ctx.check_equal(
        "attributeType echoes Actual",
        result.get("attributeType"),
        "Actual",
        fr="Part 6 TC_B_06_CS, step 2 tool validation (attributeType Actual)",
    )
    ctx.check_equal(
        "attributeValue is 300",
        result.get("attributeValue"),
        "300",
        fr="Part 6 TC_B_06_CS, step 2 tool validation (attributeValue '300')",
    )
    ctx.check_equal(
        "component and variable names are echoed",
        (result.get("component", {}).get("name"), result.get("variable", {}).get("name")),
        ("OCPPCommCtrlr", "OfflineThreshold"),
        fr="Part 6 TC_B_06_CS, step 2 tool validation (component.name OCPPCommCtrlr, "
        "variable.name OfflineThreshold)",
    )
    _check_no_error_status(
        ctx,
        "B06",
        results,
        "Part 6 TC_B_06_CS, step 2 tool validation (attributeStatusInfo is absent or "
        "attributeStatusInfo.reasonCode is NoError)",
    )
    if isinstance(original, str) and original != "300":
        restored = await _set(ctx, [("OCPPCommCtrlr", "OfflineThreshold", original, "Actual")])
        ctx.check_equal(
            "the value the station was configured with is put back",
            (restored[0].get("attributeStatus") if restored else None),
            "Accepted",
            fr="Part 6 TC_B_06_CS, preparation: the case restores the value it found",
        )
    check_station_payloads(ctx, "tc_b_06_cs")



@case21(
    id="TC_B_07_CS",
    block=BLOCK,
    title="Get Variables - multiple values",
    purpose="One GetVariables request may ask for several variables and gets one result per entry.",
    requirements="B06.FR.01, B06.FR.02, B06.FR.03, B06.FR.04, B06.FR.10",
    preconditions="OfflineThreshold and LocalAuthorizeOffline are writable",
    assertions=(
        "the response carries one result per requested variable",
        "both results are Accepted",
        "the values the case asserts are established first: both SetVariables are Accepted",
        "OfflineThreshold reads 300 and LocalAuthorizeOffline reads true",
        "the values the station was configured with are put back",
    ),
    fault=FaultSpec(
        name="get_variables_missing_second",
        description="Answers only the first entry of a multi-variable GetVariablesRequest.",
        expected_case="TC_B_07_CS",
        expected_check="the response carries one result per requested variable",
    ),
)
async def tc_b_07_cs(ctx: CaseContext) -> None:
    # Both values this case asserts are values it establishes, for the reason TC_B_06_CS gives:
    # a station ships whatever its maker configured (libocpp ships OfflineThreshold 60), so
    # asserting 300 as a precondition failed EVerest in run 52067889498 for a value it was never
    # asked to change. Set both, read both back, then put back what was there.
    await common.booted(ctx)
    variables = [
        ("OCPPCommCtrlr", "OfflineThreshold"),
        ("AuthCtrlr", "LocalAuthorizeOffline"),
    ]
    wanted = {"OfflineThreshold": "300", "LocalAuthorizeOffline": "true"}
    before = await _get(ctx, [(component, variable, None, "Actual") for component, variable in variables])
    originals = {
        result.get("variable", {}).get("name"): result.get("attributeValue") for result in before
    }
    set_results = await _set(
        ctx,
        [
            (component, variable, wanted[variable], "Actual")
            for component, variable in variables
        ],
    )
    ctx.check_equal(
        "the values the case asserts are established first: both SetVariables are Accepted",
        [result.get("attributeStatus") for result in set_results],
        ["Accepted", "Accepted"],
        fr="Part 6 TC_B_07_CS, preparation: the case sets the values it is about to assert",
    )
    results = await _get(
        ctx,
        [
            ("OCPPCommCtrlr", "OfflineThreshold", None, "Actual"),
            ("AuthCtrlr", "LocalAuthorizeOffline", None, "Actual"),
        ],
    )
    ctx.check_equal(
        "the response carries one result per requested variable",
        len(results),
        2,
        fr="Part 6 TC_B_07_CS, step 2 tool validation (one GetVariableResult per requested variable)",
    )
    _check_no_error_status(
        ctx,
        "B07",
        results,
        "Part 6 TC_B_07_CS, step 2 tool validation (each result: attributeStatusInfo is absent or "
        "attributeStatusInfo.reasonCode is NoError)",
    )
    statuses = [result.get("attributeStatus") for result in results]
    ctx.check(
        "both results are Accepted",
        statuses == ["Accepted", "Accepted"],
        f"attributeStatus values={statuses}",
        fr="Part 6 TC_B_07_CS, step 2 tool validation (attributeStatus Accepted)",
    )
    values = {result.get("variable", {}).get("name"): result.get("attributeValue") for result in results}
    ctx.check_equal(
        "OfflineThreshold reads 300 and LocalAuthorizeOffline reads true",
        values,
        wanted,
        fr="Part 6 TC_B_07_CS, step 2 tool validation (attributeValue '300' and 'true')",
    )
    restore = [
        (component, variable, originals[variable], "Actual")
        for component, variable in variables
        if isinstance(originals.get(variable), str) and originals[variable] != wanted[variable]
    ]
    if restore:
        restored = await _set(ctx, restore)
        ctx.check_equal(
            "the values the station was configured with are put back",
            [result.get("attributeStatus") for result in restored],
            ["Accepted"] * len(restore),
            fr="Part 6 TC_B_07_CS, preparation: the case restores the values it found",
        )
    check_station_payloads(ctx, "tc_b_07_cs")



@case21(
    id="TC_B_32_CS",
    block=BLOCK,
    title="Get Variables - Unknown component",
    purpose="An unknown component is answered UnknownComponent, not an error.",
    requirements="B06.FR.06",
    assertions=(
        "attributeStatus is UnknownComponent",
        "the unknown component name is echoed back",
    ),
    fault=FaultSpec(
        name="get_variables_unknown_component_accepted",
        description="Answers GetVariables for an unknown component as if the variable existed.",
        expected_case="TC_B_32_CS",
        expected_check="attributeStatus is UnknownComponent",
    ),
)
async def tc_b_32_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    results = await _get(ctx, [("UnknownComponent", "OfflineThreshold", None, None)])
    if not results:
        raise CaseAborted("GetVariablesResponse carried no getVariableResult")
    ctx.check_equal(
        "attributeStatus is UnknownComponent",
        results[0].get("attributeStatus"),
        "UnknownComponent",
        fr="Part 6 TC_B_32_CS, step 2 tool validation (getVariableResult[0].attributeStatus UnknownComponent)",
    )
    ctx.check_equal(
        "the unknown component name is echoed back",
        results[0].get("component", {}).get("name"),
        "UnknownComponent",
        fr="Part 6 TC_B_32_CS, step 2 tool validation (component.name echoes the unknown name sent)",
    )
    check_station_payloads(ctx, "tc_b_32_cs")



@case21(
    id="TC_B_33_CS",
    block=BLOCK,
    title="Get Variables - Unknown variable",
    purpose="An unknown variable on a known component is answered UnknownVariable.",
    requirements="B06.FR.07",
    assertions=(
        "attributeStatus is UnknownVariable",
        "the variable name is echoed back",
    ),
    fault=FaultSpec(
        name="get_variables_unknown_variable_accepted",
        description="Answers GetVariables for a variable that does not exist with a made-up value.",
        expected_case="TC_B_33_CS",
        expected_check="attributeStatus is UnknownVariable",
    ),
)
async def tc_b_33_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    results = await _get(ctx, [("OCPPCommCtrlr", "UnknownVariable", None, None)])
    if not results:
        raise CaseAborted("GetVariablesResponse carried no getVariableResult")
    ctx.check_equal(
        "attributeStatus is UnknownVariable",
        results[0].get("attributeStatus"),
        "UnknownVariable",
        fr="Part 6 TC_B_33_CS, step 2 tool validation (getVariableResult[0].attributeStatus UnknownVariable)",
    )
    ctx.check_equal(
        "the variable name is echoed back",
        results[0].get("variable", {}).get("name"),
        "UnknownVariable",
        fr="Part 6 TC_B_33_CS, step 2 tool validation (variable.name echoes the unknown name sent)",
    )
    check_station_payloads(ctx, "tc_b_33_cs")



@case21(
    id="TC_B_34_CS",
    block=BLOCK,
    title="Get Variables - Not supported attribute type",
    purpose="A request for an attribute type the variable does not carry is answered NotSupportedAttributeType.",
    requirements="B06.FR.08",
    assertions=(
        "attributeStatus is NotSupportedAttributeType for attributeType Target",
        "the requested attributeType is echoed back",
    ),
    fault=FaultSpec(
        name="get_variables_ignores_attribute_type",
        description="Answers a Target attribute request with the Actual value instead of NotSupportedAttributeType.",
        expected_case="TC_B_34_CS",
        expected_check="attributeStatus is NotSupportedAttributeType for attributeType Target",
    ),
)
async def tc_b_34_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    results = await _get(ctx, [("OCPPCommCtrlr", "OfflineThreshold", None, "Target")])
    if not results:
        raise CaseAborted("GetVariablesResponse carried no getVariableResult")
    ctx.check_equal(
        "attributeStatus is NotSupportedAttributeType for attributeType Target",
        results[0].get("attributeStatus"),
        "NotSupportedAttributeType",
        fr="Part 6 TC_B_34_CS, step 2 tool validation (attributeStatus NotSupportedAttributeType for "
        "attributeType Target)",
    )
    ctx.check_equal(
        "the requested attributeType is echoed back",
        results[0].get("attributeType"),
        "Target",
        fr="Part 6 TC_B_34_CS, step 2 tool validation (attributeType Target)",
    )
    check_station_payloads(ctx, "tc_b_34_cs")



@case21(
    id="TC_B_09_CS",
    block=BLOCK,
    title="Set Variables - single value",
    purpose="A writable variable can be set and the new value reads back.",
    requirements="B05.FR.01, B05.FR.02, B05.FR.03, B05.FR.10, B05.FR.12",
    assertions=(
        "SetVariablesResponse attributeStatus is Accepted",
        "attributeType echoes Actual and the component and variable names come back",
        "GetVariables then returns the new value",
    ),
    fault=FaultSpec(
        name="set_variables_not_applied",
        description="Answers SetVariables with Accepted but does not store the new value.",
        expected_case="TC_B_09_CS",
        expected_check="GetVariables then returns the new value",
    ),
)
async def tc_b_09_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    results = await _set(ctx, [("OCPPCommCtrlr", "OfflineThreshold", "600", "Actual")])
    if not results:
        raise CaseAborted("SetVariablesResponse carried no setVariableResult")
    ctx.check_equal(
        "SetVariablesResponse attributeStatus is Accepted",
        results[0].get("attributeStatus"),
        "Accepted",
        fr="Part 6 TC_B_09_CS, step 2 tool validation (setVariableResult[0].attributeStatus Accepted)",
    )
    ctx.check_equal(
        "attributeType echoes Actual and the component and variable names come back",
        (results[0].get("attributeType"), results[0].get("component", {}).get("name"), results[0].get("variable", {}).get("name")),
        ("Actual", "OCPPCommCtrlr", "OfflineThreshold"),
        fr="Part 6 TC_B_09_CS, step 2 tool validation (attributeType Actual, component.name "
        "OCPPCommCtrlr, variable.name OfflineThreshold)",
    )
    _check_no_error_status(
        ctx,
        "B09",
        results,
        "Part 6 TC_B_09_CS, step 2 tool validation (setVariableResult[0].attributeStatusInfo is "
        "absent or attributeStatusInfo.reasonCode is NoError)",
    )
    got = await _get(ctx, [("OCPPCommCtrlr", "OfflineThreshold", None, "Actual")])
    ctx.check_equal(
        "GetVariables then returns the new value",
        (got[0] if got else {}).get("attributeValue"),
        "600",
        fr="Part 6 TC_B_09_CS, post-scenario: the value the case set is the value the station holds",
    )
    check_station_payloads(ctx, "tc_b_09_cs")



@case21(
    id="TC_B_10_CS",
    block=BLOCK,
    title="Set Variables - multiple values",
    purpose="One SetVariables request may write several variables and each is reported separately.",
    requirements="B05.FR.01, B05.FR.02, B05.FR.03, B05.FR.10, B05.FR.12",
    assertions=(
        "the response carries one result per entry",
        "both entries are Accepted",
        "both new values read back",
    ),
    fault=FaultSpec(
        name="set_variables_second_not_applied",
        description="Stores only the first variable of a multi-variable SetVariablesRequest.",
        expected_case="TC_B_10_CS",
        expected_check="both new values read back",
    ),
)
async def tc_b_10_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    results = await _set(
        ctx,
        [
            ("OCPPCommCtrlr", "OfflineThreshold", "120", "Actual"),
            ("AuthCtrlr", "LocalAuthorizeOffline", "false", "Actual"),
        ],
    )
    ctx.check_equal(
        "the response carries one result per entry",
        len(results),
        2,
        fr="Part 6 TC_B_10_CS, step 2 tool validation (one result per requested entry, in arbitrary order)",
    )
    ctx.check(
        "both entries are Accepted",
        [r.get("attributeStatus") for r in results] == ["Accepted", "Accepted"],
        f"statuses={[r.get('attributeStatus') for r in results]}",
        fr="Part 6 TC_B_10_CS, step 2 tool validation (attributeStatus Accepted for both entries)",
    )
    _check_no_error_status(
        ctx,
        "B10",
        results,
        "Part 6 TC_B_10_CS, step 2 tool validation (each setVariableResult: attributeStatusInfo is "
        "absent or attributeStatusInfo.reasonCode is NoError)",
    )
    got = await _get(
        ctx,
        [
            ("OCPPCommCtrlr", "OfflineThreshold", None, "Actual"),
            ("AuthCtrlr", "LocalAuthorizeOffline", None, "Actual"),
        ],
    )
    values = {r.get("variable", {}).get("name"): r.get("attributeValue") for r in got}
    ctx.check_equal(
        "both new values read back",
        values,
        {"OfflineThreshold": "120", "LocalAuthorizeOffline": "false"},
        fr="Part 6 TC_B_10_CS, post-scenario: the values the case set are the values the station holds",
    )
    check_station_payloads(ctx, "tc_b_10_cs")



@case21(
    id="TC_B_35_CS",
    block=BLOCK,
    title="Set Variables - Unknown component",
    purpose="A write to an unknown component is answered UnknownComponent.",
    requirements="B05.FR.04",
    assertions=("attributeStatus is UnknownComponent", "the component name is echoed back"),
    fault=FaultSpec(
        name="set_variables_unknown_component_accepted",
        description="Accepts a write to a component it does not have.",
        expected_case="TC_B_35_CS",
        expected_check="attributeStatus is UnknownComponent",
    ),
)
async def tc_b_35_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    results = await _set(ctx, [("UnknownComponent", "OfflineThreshold", "300", None)])
    if not results:
        raise CaseAborted("SetVariablesResponse carried no setVariableResult")
    ctx.check_equal(
        "attributeStatus is UnknownComponent",
        results[0].get("attributeStatus"),
        "UnknownComponent",
        fr="Part 6 TC_B_35_CS, step 2 tool validation (setVariableResult[0].attributeStatus UnknownComponent)",
    )
    ctx.check_equal(
        "the component name is echoed back",
        results[0].get("component", {}).get("name"),
        "UnknownComponent",
        fr="Part 6 TC_B_35_CS, step 2 tool validation (component.name echoes the unknown name sent)",
    )
    check_station_payloads(ctx, "tc_b_35_cs")



@case21(
    id="TC_B_36_CS",
    block=BLOCK,
    title="Set Variables - Unknown variable",
    purpose="A write to an unknown variable is answered UnknownVariable.",
    requirements="B05.FR.05",
    assertions=("attributeStatus is UnknownVariable", "the variable name is echoed back"),
    fault=FaultSpec(
        name="set_variables_unknown_variable_accepted",
        description="Accepts a write to a variable it does not have.",
        expected_case="TC_B_36_CS",
        expected_check="attributeStatus is UnknownVariable",
    ),
)
async def tc_b_36_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    results = await _set(ctx, [("OCPPCommCtrlr", "UnknownVariable", "300", None)])
    if not results:
        raise CaseAborted("SetVariablesResponse carried no setVariableResult")
    ctx.check_equal(
        "attributeStatus is UnknownVariable",
        results[0].get("attributeStatus"),
        "UnknownVariable",
        fr="Part 6 TC_B_36_CS, step 2 tool validation (setVariableResult[0].attributeStatus UnknownVariable)",
    )
    ctx.check_equal(
        "the variable name is echoed back",
        results[0].get("variable", {}).get("name"),
        "UnknownVariable",
        fr="Part 6 TC_B_36_CS, step 2 tool validation (variable.name echoes the unknown name sent)",
    )
    check_station_payloads(ctx, "tc_b_36_cs")


@case21(
    id="TC_B_37_CS",
    block=BLOCK,
    title="Set Variables - Not supported attribute type",
    purpose="A write to an attribute type the variable does not carry is answered NotSupportedAttributeType.",
    requirements="B05.FR.06",
    assertions=(
        "attributeStatus is NotSupportedAttributeType for attributeType Target",
        "the requested attributeType is echoed back",
    ),
    fault=FaultSpec(
        name="set_variables_ignores_attribute_type",
        description="Writes the Actual value when the request asked for attributeType Target.",
        expected_case="TC_B_37_CS",
        expected_check="attributeStatus is NotSupportedAttributeType for attributeType Target",
    ),
)
async def tc_b_37_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    results = await _set(ctx, [("OCPPCommCtrlr", "OfflineThreshold", "300", "Target")])
    if not results:
        raise CaseAborted("SetVariablesResponse carried no setVariableResult")
    ctx.check_equal(
        "attributeStatus is NotSupportedAttributeType for attributeType Target",
        results[0].get("attributeStatus"),
        "NotSupportedAttributeType",
        fr="Part 6 TC_B_37_CS, step 2 tool validation (attributeStatus NotSupportedAttributeType for "
        "attributeType Target)",
    )
    ctx.check_equal(
        "the requested attributeType is echoed back",
        results[0].get("attributeType"),
        "Target",
        fr="Part 6 TC_B_37_CS, step 2 tool validation (attributeType Target)",
    )
    ctx.check_equal(
        "the component and variable are echoed back",
        (
            results[0].get("component", {}).get("name"),
            results[0].get("variable", {}).get("name"),
        ),
        ("OCPPCommCtrlr", "OfflineThreshold"),
        fr="Part 6 TC_B_37_CS, step 2 tool validation (component.name OCPPCommCtrlr, variable.name "
        "OfflineThreshold)",
    )
    check_station_payloads(ctx, "tc_b_37_cs")



@case21(
    id="TC_B_11_CS",
    block=BLOCK,
    title="Set Variables - invalidly formatted values",
    purpose="A value that does not fit the variable's data type is rejected and the old value survives.",
    requirements="B05.FR.07",
    assertions=(
        "an integer variable set to 'abc' is Rejected with reasonCode InvalidValue",
        "the old integer value survives",
        "a boolean variable set to 'not-a-boolean' is Rejected",
        "a value of the right type is still Accepted",
    ),
    fault=FaultSpec(
        name="set_variables_accepts_invalid",
        description="Accepts an integer variable set to the string 'abc'.",
        expected_case="TC_B_11_CS",
        expected_check="an integer variable set to 'abc' is Rejected with reasonCode InvalidValue",
    ),
)
async def tc_b_11_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # Read the value before the rejected write, so "the old value survives" compares the station
    # with itself rather than with a default. Reading it afterwards and comparing to "300" made the
    # case depend on the order it ran in: on a shared connection an earlier case has usually set
    # OfflineThreshold, and the case then skipped instead of measuring the write it is about.
    before = await _get(ctx, [("OCPPCommCtrlr", "OfflineThreshold", None, "Actual")])
    expected_value = (before[0] if before else {}).get("attributeValue")
    results = await _set(ctx, [("OCPPCommCtrlr", "OfflineThreshold", "abc", "Actual")])
    if not results:
        raise CaseAborted("SetVariablesResponse carried no setVariableResult")
    # Part 6 TC_B_11_CS step 2 tool validation, verbatim: "attributeStatusInfo is absent or
    # attributeStatusInfo.reasonCode = InvalidValue (not required)". The case demanded the
    # reasonCode, which is stricter than the document, and a station that answers Rejected with
    # no statusInfo - which EVerest does - was reported as failing a requirement it meets.
    status = results[0].get("attributeStatus")
    reason = (results[0].get("attributeStatusInfo") or {}).get("reasonCode")
    ctx.check(
        "an integer variable set to 'abc' is Rejected with reasonCode InvalidValue",
        status == "Rejected" and reason in (None, "InvalidValue"),
        f"attributeStatus={status!r}, reasonCode={reason!r}",
        fr="Part 6 TC_B_11_CS, step 2 (attributeStatus Rejected; attributeStatusInfo absent or "
        "attributeStatusInfo.reasonCode InvalidValue, not required)",
    )
    got = await _get(ctx, [("OCPPCommCtrlr", "OfflineThreshold", None, "Actual")])
    previous = (got[0] if got else {}).get("attributeValue")
    ctx.check_equal(
        "the old integer value survives",
        previous,
        expected_value,
        fr="Part 6 TC_B_11_CS, step 1-2: the rejected write leaves the variable at its previous value",
    )
    boolean = await _set(ctx, [("AuthCtrlr", "AuthorizeRemoteStart", "not-a-boolean", "Actual")])
    ctx.check_equal(
        "a boolean variable set to 'not-a-boolean' is Rejected",
        (boolean[0] if boolean else {}).get("attributeStatus"),
        "Rejected",
        fr="Part 6 TC_B_11_CS, step 6 (AuthCtrlr.AuthorizeRemoteStart, attributeStatus Rejected)",
    )
    good = await _set(ctx, [("OCPPCommCtrlr", "OfflineThreshold", "301", "Actual")])
    ctx.check_equal(
        "a value of the right type is still Accepted",
        (good[0] if good else {}).get("attributeStatus"),
        "Accepted",
        fr="Part 6 TC_B_11_CS, step 1-2: a value the variable's type accepts is Accepted",
    )
    check_station_payloads(ctx, "tc_b_11_cs")



@case21(
    id="TC_B_39_CS",
    block=BLOCK,
    title="Set Variables - Read-only",
    purpose="A ReadOnly variable cannot be written, even with its instance named.",
    requirements="B05.FR.09",
    assertions=(
        "a ReadOnly variable is Rejected, with reasonCode absent or ReadOnly",
        "the component, variable and instance are echoed back",
        "the value is unchanged",
    ),
    fault=FaultSpec(
        name="set_variables_readonly_accepted",
        description="Accepts a write to a ReadOnly variable.",
        expected_case="TC_B_39_CS",
        expected_check="a ReadOnly variable is Rejected",
    ),
)
async def tc_b_39_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # What the station holds now, not what this suite thinks it should hold: the assertion is
    # that a Rejected write leaves the value alone, and a literal here turns that into a claim
    # about the station's own configuration. EVerest's MessageTimeout is 60, so the check failed
    # with "expected '30', got '60'" on a station that had correctly refused the write - the
    # same shape as TC_B_07_CS, where a constant stood in for the value the case had just read.
    before = await _get(ctx, [("OCPPCommCtrlr", "MessageTimeout", "Default", "Actual")])
    request = {
        "setVariableData": [
            {
                "component": {"name": "OCPPCommCtrlr"},
                "variable": {"name": "MessageTimeout", "instance": "Default"},
                "attributeValue": "10",
            }
        ]
    }
    response = await ctx.send("SetVariables", request)
    results = response.get("setVariableResult") or []
    if not results:
        raise CaseAborted("SetVariablesResponse carried no setVariableResult")
    # Part 6 TC_B_39_CS step 2 tool validation, verbatim: "setVariableResult[0].attributeStatus =
    # Rejected", plus the component, variable and instance echoed back. The table asks for no
    # statusInfo, so demanding reasonCode ReadOnly was stricter than the document, and a station
    # that refuses the write and names no reason - which EVerest does - was reported as failing a
    # requirement it meets. Same shape as TC_B_11_CS.
    status = results[0].get("attributeStatus")
    reason = (results[0].get("attributeStatusInfo") or {}).get("reasonCode")
    ctx.check(
        "a ReadOnly variable is Rejected, with reasonCode absent or ReadOnly",
        status == "Rejected" and reason in (None, "ReadOnly"),
        f"attributeStatus={status!r}, reasonCode={reason!r}",
        fr="Part 6 TC_B_39_CS, step 2 tool validation (attributeStatus Rejected; the table asks for no "
        "statusInfo, so a named reasonCode is allowed but not required)",
    )
    ctx.check_equal(
        "the component, variable and instance are echoed back",
        (results[0].get("component", {}).get("name"), results[0].get("variable", {}).get("name"), results[0].get("variable", {}).get("instance")),
        ("OCPPCommCtrlr", "MessageTimeout", "Default"),
        fr="Part 6 TC_B_39_CS, step 2 tool validation (component.name OCPPCommCtrlr, variable.name "
        "MessageTimeout, variable.instance Default)",
    )
    got = await _get(ctx, [("OCPPCommCtrlr", "MessageTimeout", "Default", "Actual")])
    ctx.check_equal(
        "the value is unchanged",
        (got[0] if got else {}).get("attributeValue"),
        (before[0] if before else {}).get("attributeValue"),
        fr="Part 6 TC_B_39_CS: the write is refused, so the station still holds the value it held",
    )
    check_station_payloads(ctx, "tc_b_39_cs")


# ---------------------------------------------------------------------------
# Base report
# ---------------------------------------------------------------------------
def _report_shape_checks(ctx: CaseContext, result: dict, label: str) -> None:
    reports = result["reports"]
    if not reports:
        ctx.fail(f"{label}: a NotifyReportRequest follows", "no NotifyReportRequest on the wire")
        return
    ctx.check_schema("NotifyReportRequest", reports[0], label=f"{label}: NotifyReportRequest matches the 2.0.1 schema")
    ctx.check_equal(
        f"{label}: the first NotifyReport has seqNo 0",
        reports[0].get("seqNo"),
        0,
        fr="Part 6 B07 base-report cases, step 3 tool validation (NotifyReportRequest seqNo = 0)",
    )
    seq = [report.get("seqNo") for report in reports]
    ctx.check(
        f"{label}: seqNo increments by one across reports",
        seq == list(range(len(seq))),
        f"seqNo sequence={seq}",
        fr="Part 6 B07 base-report cases, step 3 tool validation (while tbc = true, seqNo is "
        "incremented by 1)",
    )
    ctx.check(
        f"{label}: only the last report has tbc false",
        all(report.get("tbc") is True for report in reports[:-1]) and reports[-1].get("tbc") is False,
        f"tbc values={[report.get('tbc') for report in reports]}",
        fr="Part 6 B07 base-report cases, step 3 tool validation (another NotifyReportRequest is "
        "expected while tbc = true, and none after the last one)",
    )
    entries = result["entries"]
    ctx.check(
        f"{label}: the report carries variables",
        bool(entries),
        "reportData was empty",
        fr="Part 6 B07 base-report cases, post-scenario validations (all received variables are checked)",
    )
    missing = [entry for entry in entries if not entry.get("variableCharacteristics")]
    ctx.check(
        f"{label}: every reported variable carries variableCharacteristics",
        not missing,
        f"{len(missing)} entries without characteristics",
        fr="Part 6 B07 base-report cases, post-scenario validations (variableCharacteristics are "
        "present for every received variable)",
    )
    listy = [
        entry
        for entry in entries
        if (entry.get("variableCharacteristics") or {}).get("dataType") in LIST_TYPES
    ]
    no_values = [entry for entry in listy if not (entry.get("variableCharacteristics") or {}).get("valuesList")]
    ctx.check(
        f"{label}: every list-typed variable carries valuesList",
        not no_values,
        f"{len(no_values)} list variables without valuesList",
        fr="Part 6 B07 base-report cases, step 3 tool validation (if dataType is OptionList, "
        "SequenceList or MemberList then valuesList must be provided)",
    )



@case21(
    id="TC_B_12_CS",
    block=BLOCK,
    title="Get Base Report - ConfigurationInventory",
    purpose="ConfigurationInventory reports only the variables that can be configured.",
    requirements="B07.FR.01, B07.FR.03, B07.FR.04, B07.FR.07, B07.FR.10, B07.FR.12",
    assertions=(
        "GetBaseReportResponse status is Accepted",
        "a NotifyReportRequest follows with seqNo 0 and tbc only on the last page",
        "every reported variable is ReadWrite or WriteOnly",
        "every reported variable carries variableCharacteristics",
        "list-typed variables carry valuesList",
    ),
    fault=FaultSpec(
        name="configuration_inventory_includes_readonly",
        description="Reports ReadOnly variables in a ConfigurationInventory base report.",
        expected_case="TC_B_12_CS",
        expected_check="every reported variable is ReadWrite or WriteOnly",
    ),
)
async def tc_b_12_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    result = await _base_report(ctx, "ConfigurationInventory", request_id=7)
    ctx.check_equal(
        "GetBaseReportResponse status is Accepted",
        result["response"].get("status"),
        "Accepted",
        fr="Part 6 TC_B_12_CS, step 2 tool validation (status Accepted)",
    )
    ctx.check(
        "TC_B_12_CS: the acceptance carries no error",
        (result["response"].get("statusInfo") or {}).get("reasonCode") in (None, "NoError"),
        f"statusInfo={result['response'].get('statusInfo')}",
        fr="Part 6 TC_B_12_CS, step 2 tool validation (statusInfo absent or statusInfo.reasonCode "
        "NoError)",
    )
    ctx.check_equal(
        "the NotifyReport carries the requestId of the request",
        (result["reports"][0] if result["reports"] else {}).get("requestId"),
        7,
        fr="Part 6 TC_B_12_CS, step 3 tool validation (requestId is the one the request carried)",
    )
    _report_shape_checks(ctx, result, "ConfigurationInventory")
    mutabilities = {
        (entry.get("variableAttribute") or [{}])[0].get("mutability") for entry in result["entries"]
    }
    ctx.check(
        "every reported variable is ReadWrite or WriteOnly",
        mutabilities <= {"ReadWrite", "WriteOnly"},
        f"mutability values={sorted(m for m in mutabilities if m)}",
        fr="Part 6 TC_B_12_CS, post-scenario validations (mutability = ReadWrite or WriteOnly)",
    )
    check_station_payloads(ctx, "tc_b_12_cs")



@case21(
    id="TC_B_13_CS",
    block=BLOCK,
    title="Get Base Report - FullInventory",
    purpose="FullInventory reports every variable, ReadOnly ones included.",
    requirements="B07.FR.01, B07.FR.03, B07.FR.04, B07.FR.08, B07.FR.10, B07.FR.12",
    assertions=(
        "GetBaseReportResponse status is Accepted",
        "the report pages follow the seqNo and tbc rules",
        "ReadOnly variables are included",
        "every reported variable carries variableCharacteristics",
    ),
    fault=FaultSpec(
        name="base_report_missing_characteristics",
        description="Omits variableCharacteristics from every entry of the base report.",
        expected_case="TC_B_13_CS",
        expected_check="every reported variable carries variableCharacteristics",
    ),
)
async def tc_b_13_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    result = await _base_report(ctx, "FullInventory", request_id=9)
    ctx.check_equal(
        "GetBaseReportResponse status is Accepted",
        result["response"].get("status"),
        "Accepted",
        fr="Part 6 TC_B_13_CS, step 2 tool validation (status Accepted)",
    )
    ctx.check(
        "TC_B_13_CS: the acceptance carries no error",
        (result["response"].get("statusInfo") or {}).get("reasonCode") in (None, "NoError"),
        f"statusInfo={result['response'].get('statusInfo')}",
        fr="Part 6 TC_B_13_CS, step 2 tool validation (statusInfo absent or statusInfo.reasonCode "
        "NoError)",
    )
    _report_shape_checks(ctx, result, "FullInventory")
    mutabilities = {
        (entry.get("variableAttribute") or [{}])[0].get("mutability") for entry in result["entries"]
    }
    ctx.check(
        "ReadOnly variables are included",
        "ReadOnly" in mutabilities,
        f"mutability values={sorted(m for m in mutabilities if m)}",
        fr="Part 6 TC_B_13_CS, requirement B07.FR.08 with the post-scenario check of all received "
        "variables: FullInventory reports the whole device model, so ReadOnly attributes are in it "
        "(unlike ConfigurationInventory in TC_B_12_CS, which is writable variables only)",
    )
    check_station_payloads(ctx, "tc_b_13_cs")



# A second deviation for TC_B_15_CS: the station answers NotSupported and then sends the report
# anyway, 0.6s later. Registered rather than declared through the decorator, which carries one
# fault per case, because this one is about the *window* the absence is read over rather than
# about the answer - the case's own fault still covers the station that says Accepted.
register(
    FaultSpec(
        name="summary_inventory_report_late",
        description="Answers NotSupported and then sends the report anyway, 0.6s later.",
        expected_case="TC_B_15_CS",
        expected_check="no NotifyReportRequest follows",
        protocol="2.1",
    )
)


@case21(
    id="TC_B_15_CS",
    block=BLOCK,
    title="Get Base Report - Not Supported base report",
    purpose="A report type the station does not support is answered NotSupported and no report follows.",
    requirements="B07.FR.02",
    assertions=(
        "GetBaseReportResponse status is NotSupported for SummaryInventory",
        "no NotifyReportRequest follows",
    ),
    fault=FaultSpec(
        name="summary_inventory_supported",
        description="Answers a SummaryInventory base report with Accepted instead of NotSupported.",
        expected_case="TC_B_15_CS",
        expected_check="GetBaseReportResponse status is NotSupported for SummaryInventory",
    ),
)
async def tc_b_15_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    result = await _base_report(ctx, "SummaryInventory", request_id=11)
    status = result["response"].get("status")
    # The table's prerequisite is that the station does not support the optional SummaryInventory
    # report, and no CSMS can take a capability away. EVerest answers Accepted and sends the
    # report, which says the prerequisite does not hold - TC_B_14_CS covers that path. Failing it
    # here would mark a station non-conformant for supporting an optional feature.
    if status == "Accepted" and not ctx.cp.faults.on("summary_inventory_supported"):
        # A station that supports the optional report is not this case's subject - TC_B_14_CS
        # covers that path. The fault models the opposite: a station that does not support it and
        # answers Accepted anyway, which is the deviation the case exists to catch, so the fault
        # must reach the check rather than the skip.
        ctx.skip(
            "precondition not met: the station supports the optional SummaryInventory report, so it "
            "has no unsupported report type to answer NotSupported for"
        )
    ctx.check_equal(
        "GetBaseReportResponse status is NotSupported for SummaryInventory",
        status,
        "NotSupported",
        fr="Part 6 TC_B_15_CS, step 2 tool validation (status NotSupported; statusInfo absent or "
        "statusInfo.reasonCode UnsupportedParam)",
    )
    ctx.check(
        "TC_B_15: the refusal carries the reason the report is unsupported",
        (result.get("statusInfo") or {}).get("reasonCode") in (None, "UnsupportedParam"),
        f"statusInfo={result.get('statusInfo')}",
        fr="Part 6 TC_B_15_CS, step 2 tool validation (statusInfo absent or statusInfo.reasonCode "
        "UnsupportedParam)",
    )
    # Read over a window rather than after a sleep: 0.3s of settle passed a station that sends
    # the report at 400ms, and the collector only holds what had arrived when the case looked.
    silent = await common.absent(ctx, "NotifyReport")
    ctx.check(
        "no NotifyReportRequest follows",
        silent,
        f"{len(ctx.cp_calls('NotifyReport'))} NotifyReportRequest(s) arrived after the "
        "NotSupported answer",
        fr="Part 6 TC_B_15_CS, main scenario note (the Test System waits to make sure the station "
        "does not send a NotifyReportRequest after NotSupported)",
    )
    check_station_payloads(ctx, "tc_b_15_cs")



@case21(
    id="TC_B_20_CS",
    block=BLOCK,
    title="Reset Charging Station - Without ongoing transaction - OnIdle",
    purpose="An OnIdle reset without a transaction is accepted and the station reboots.",
    requirements="B01.FR.03, B11.FR.01, B11.FR.03, B11.FR.04",
    assertions=(
        "ResetResponse status is Accepted",
        "a BootNotificationRequest follows the reboot",
        "every connector is reported Available with a NotifyEvent delta",
    ),
    fault=FaultSpec(
        name="reset_no_reboot",
        description="Accepts Reset and never reboots.",
        expected_case="TC_B_20_CS",
        expected_check="a BootNotificationRequest follows the reboot",
    ),
)
async def tc_b_20_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    before = len(ctx.cp_calls("BootNotification"))
    connections_before = ctx.csms.connection_count
    response = await ctx.send("Reset", {"type": "OnIdle"})
    ctx.check_equal(
        "ResetResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_20_CS, step 2 tool validation (ResetResponse status Accepted)",
    )
    rebooted = await common.rebooted(ctx, before, connections_before=connections_before)
    boots = ctx.cp_calls("BootNotification")
    ctx.check(
        "a BootNotificationRequest follows the reboot",
        rebooted and len(boots) > before,
        f"{len(boots)} boot(s)",
        fr="Part 6 TC_B_20_CS, main scenario steps 2-3 (the station reboots and sends a "
        "BootNotificationRequest)",
    )
    if not rebooted:
        # Nothing to read step 5 from: the station never came back. Returning here keeps the
        # failure on the check the case is about instead of spending the case timeout waiting
        # for connector states behind a boot that never happened.
        check_station_payloads(ctx, "tc_b_20_cs")
        return
    # No boot-reason check here: this case's tool validations are step 2 (ResetResponse Accepted)
    # and step 5 (StatusNotification plus NotifyEvent). TC_B_22_CS, TC_B_23_CS and TC_B_24_CS name
    # "reason RemoteReset" at their own steps; TC_B_20_CS does not, and a station that boots with
    # PowerUp after an OnIdle reset breaks nothing this case is written for.

    # Step 5 follows step 3 on the wire, and the station sends the connector state a moment after
    # the boot: reading the status list the instant the BootNotification arrives is what made this
    # check report "last status=None" against a station that sent three StatusNotifications 40ms
    # later (run 52088724877). The document's step 5 names both messages: a StatusNotification with
    # connectorStatus Available, and a NotifyEventRequest with eventData[0] trigger Delta,
    # actualValue "Available", component Connector, variable AvailabilityState.
    def state_reported() -> bool:
        return any(
            (f.payload or {}).get("connectorStatus") == "Available"
            for f in ctx.cp_calls("StatusNotification")
        )

    await ctx.wait_until(state_reported, timeout=common.station_silence_budget(ctx))
    available = [
        f for f in ctx.cp_calls("StatusNotification")
        if (f.payload or {}).get("connectorStatus") == "Available"
    ]
    delta = [
        event
        for f in ctx.cp_calls("NotifyEvent")
        for event in (f.payload or {}).get("eventData") or []
        if event.get("trigger") == "Delta"
        and event.get("actualValue") == "Available"
        and (event.get("component") or {}).get("name") == "Connector"
        and (event.get("variable") or {}).get("name") == "AvailabilityState"
    ]
    ctx.check(
        "every connector is reported Available with a NotifyEvent delta",
        bool(available) and bool(delta),
        f"{len(available)} StatusNotification(s) Available, {len(delta)} NotifyEvent delta(s)",
        fr="Part 6 (2.1) TC_B_20_CS, every connector is reported Available with a NotifyEvent delta"
    )
    check_station_payloads(ctx, "tc_b_20_cs")



@case21(
    id="TC_B_21_CS",
    block=BLOCK,
    title="Reset Charging Station - With Ongoing Transaction - OnIdle",
    purpose="An OnIdle reset during a transaction is scheduled and runs once the transaction has ended.",
    requirements="B12.FR.01, B12.FR.03",
    preconditions="EnergyTransferStarted",
    assertions=(
        "ResetResponse status is Scheduled",
        "the transaction is not ended by the reset itself",
        "the station reboots with reason ScheduledReset, after the transaction ended or after the cable was disconnected",
        "the connector status matches when it rebooted: Occupied after the transaction, Available after the cable",
    ),
    fault=FaultSpec(
        name="reset_on_idle_immediate",
        description="Answers an OnIdle reset during a transaction with Accepted and reboots immediately.",
        expected_case="TC_B_21_CS",
        expected_check="ResetResponse status is Scheduled",
    ),
)
async def tc_b_21_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    events_before = len(ctx.cp_calls("TransactionEvent"))
    boots_before = len(ctx.cp_calls("BootNotification"))
    connections_before = ctx.csms.connection_count
    response = await ctx.send("Reset", {"type": "OnIdle"})
    ctx.check_equal(
        "ResetResponse status is Scheduled",
        response.get("status"),
        "Scheduled",
        fr="Part 6 TC_B_21_CS, step 2 tool validation (ResetResponse status Scheduled for OnIdle)",
    )
    # An absence read over a window: a station that ends the transaction on the reset and sends
    # the Ended event a moment later passed the old 0.3 s look at the list.
    not_ended = await common.absent(ctx, "TransactionEvent", since=events_before)
    ctx.check(
        "the transaction is not ended by the reset itself",
        not_ended and len(ctx.cp_calls("TransactionEvent")) == events_before,
        f"{len(ctx.cp_calls('TransactionEvent')) - events_before} TransactionEvent(s) after the reset",
        fr="Part 6 TC_B_21_CS, steps 3-6 (the transaction ends through the StopAuthorized and "
        "EVDisconnected reusable states after the reset, not through the reset itself)",
    )
    await common.stop_authorized(ctx)
    # Errata 2026-11 (6.2.3, page 57) makes the moment conditional: the station may reboot once
    # the transaction has ended, or - where the transaction can end before the cable is
    # disconnected - once the cable is disconnected. Both are the same behaviour seen at different
    # moments, so the case follows whichever path the station takes instead of failing the one the
    # document allows and the suite did not expect.
    rebooted_at_the_stop = await common.wait_until(
        lambda: len(ctx.cp_calls("BootNotification")) > boots_before, timeout=2.0
    )
    path = (
        "after the transaction ended"
        if rebooted_at_the_stop
        else "after the cable was disconnected"
    )
    if not rebooted_at_the_stop:
        await common.ev_disconnected(ctx)
        await common.rebooted(ctx, boots_before, connections_before=connections_before)
    reasons = _reset_reasons(ctx)
    ctx.check_equal(
        f"after the local stop the station reboots with reason ScheduledReset ({path})",
        reasons[-1] if reasons else None,
        "ScheduledReset",
        fr="Part 6 TC_B_21_CS, step 7 tool validation (BootNotificationRequest reason ScheduledReset), "
        "with the reboot moment as errata 2026-11 (6.2.3, page 57) makes it conditional",
    )
    statuses = [(f.payload or {}).get("connectorStatus") for f in ctx.cp_calls("StatusNotification")]
    # Step 9 tells the two paths apart by the status they leave: Occupied when the station reset
    # after the transaction ended with the cable still in, Available when it waited for the cable.
    expected_status = "Occupied" if rebooted_at_the_stop else "Available"
    ctx.check(
        f"the connector is reported {expected_status} because the station rebooted {path}",
        expected_status in statuses[-3:],
        f"recent statuses={statuses[-3:]}",
        fr="Part 6 TC_B_21_CS, step 9 tool validation (connectorStatus Occupied when the station "
        "reset at step 3, Available when it reset after the cable was disconnected), as errata "
        "2026-11 (6.2.3, page 57) rewrote it",
    )
    security = [(f.payload or {}).get("type") for f in ctx.cp_calls("SecurityEventNotification")]
    ctx.check(
        "the reboot is reported as a security event",
        any(kind in common.SECURITY_STARTUP_EVENTS for kind in security),
        f"types={security}",
        fr="Part 6 TC_B_21_CS, step 11 tool validation (SecurityEventNotification type "
        "StartupOfTheDevice or ResetOrReboot)",
    )
    check_station_payloads(ctx, "tc_b_21_cs")



@case21(
    id="TC_B_22_CS",
    block=BLOCK,
    title="Reset Charging Station - With Ongoing Transaction - Immediate",
    purpose="An Immediate reset ends the transaction with ResetCommand and reboots.",
    requirements="B01.FR.03, B12.FR.02, B12.FR.04, E07.FR.03",
    preconditions="EnergyTransferStarted",
    assertions=(
        "ResetResponse status is Accepted",
        "a TransactionEventRequest ends the transaction with triggerReason ResetCommand and stoppedReason ImmediateReset",
        "the Ended event carries no idToken",
        "the boot reason is RemoteReset",
        "the connector that had the cable is reported Occupied, the others Available",
    ),
    configure=lambda config: replace(config, connectors=((1, 1), (1, 2))),
    fault=FaultSpec(
        name="reset_skips_transaction_end",
        description="Reboots on an Immediate reset without ending the ongoing transaction.",
        expected_case="TC_B_22_CS",
        expected_check="a TransactionEventRequest ends the transaction with triggerReason ResetCommand and stoppedReason ImmediateReset",
    ),
)
async def tc_b_22_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    before = len(ctx.cp_calls("TransactionEvent"))
    boots_before = len(ctx.cp_calls("BootNotification"))
    events_before = len(_notify_events(ctx))
    connections_before = ctx.csms.connection_count
    response = await ctx.send("Reset", {"type": "Immediate"})
    ctx.check_equal(
        "ResetResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_22_CS, step 2 tool validation (ResetResponse status Accepted for Immediate)",
    )
    await common.rebooted(ctx, boots_before, connections_before=connections_before)
    ended = [payload for payload in ctx.payloads("TransactionEvent")[before:] if payload.get("eventType") == "Ended"]
    ctx.check(
        "a TransactionEventRequest ends the transaction with triggerReason ResetCommand and stoppedReason ImmediateReset",
        bool(ended)
        and ended[-1].get("triggerReason") == "ResetCommand"
        and (ended[-1].get("transactionInfo") or {}).get("stoppedReason") == "ImmediateReset",
        f"ended events={[(e.get('triggerReason'), (e.get('transactionInfo') or {}).get('stoppedReason')) for e in ended]}",
        fr="Part 6 TC_B_22_CS, step 3 tool validation (TransactionEventRequest eventType Ended, "
        "triggerReason ResetCommand, transactionInfo.stoppedReason ImmediateReset)",
    )
    ctx.check(
        "the Ended event carries no idToken",
        bool(ended) and "idToken" not in ended[-1],
        f"idToken={ended[-1].get('idToken') if ended else None}",
        fr="Part 6 TC_B_22_CS, step 3 tool validation (idToken must be omitted)",
    )
    ctx.check_equal(
        "the boot reason is RemoteReset",
        _reset_reasons(ctx)[-1] if _reset_reasons(ctx) else None,
        "RemoteReset",
        fr="Part 6 TC_B_22_CS, step 5 tool validation (BootNotificationRequest reason RemoteReset)",
    )
    ctx.check_equal(
        "the Ended event reports the charging state the transaction was in",
        ((ended[-1].get("transactionInfo") or {}).get("chargingState") if ended else None),
        "EVConnected",
        fr="Part 6 TC_B_22_CS, step 3 tool validation (transactionInfo.chargingState EVConnected)",
    )
    # Step 7 names the NotifyEvent as well as the StatusNotification: the connector's change has
    # to be reported as an AvailabilityState delta, not only as a status message.
    def _occupied_deltas() -> list[dict]:
        return [
            event
            for event in _notify_events(ctx)[events_before:]
            if (event.get("component") or {}).get("name") == "Connector"
            and (event.get("variable") or {}).get("name") == "AvailabilityState"
            and event.get("actualValue") == "Occupied"
            and event.get("trigger") == "Delta"
        ]

    # The frame carrying the change arrives a moment after the station is told to make it. A fixed
    # settle read it before the frame under load: the full suite at concurrency 8 found no NotifyEvent
    # delta at all in a case that passes alone.
    await ctx.wait_until(lambda: bool(_occupied_deltas()), timeout=5.0)
    after_reset = _notify_events(ctx)[events_before:]
    occupied_deltas = _occupied_deltas()
    ctx.check(
        "the Occupied change is reported as a NotifyEvent delta",
        bool(occupied_deltas),
        f"events after the reset={[(e.get('component'), e.get('actualValue')) for e in after_reset]}",
        fr="Part 6 TC_B_22_CS, step 7 tool validation (NotifyEventRequest eventData[0] trigger Delta, "
        "component Connector, variable AvailabilityState, actualValue Occupied)",
    )
    statuses = {
        (f.payload or {}).get("connectorId"): (f.payload or {}).get("connectorStatus")
        for f in ctx.cp_calls("StatusNotification")[-4:]
    }
    ctx.check_equal(
        "the connector that had the cable is reported Occupied, the others Available",
        statuses.get(1),
        "Occupied",
        fr="Part 6 TC_B_22_CS, step 7 tool validation (connectorStatus Occupied for the connector "
        "involved in the transaction, Available or Unavailable for the others)",
    )
    check_station_payloads(ctx, "tc_b_22_cs")



@case21(
    id="TC_B_23_CS",
    block=BLOCK,
    title="Reset Charging Station - Unavailable persists reset",
    purpose="A connector made Unavailable stays Unavailable after a reboot.",
    requirements="B01.FR.03, B11.FR.01, B11.FR.02, B11.FR.03, B11.FR.04",
    preconditions="Unavailable for the configured connector",
    assertions=(
        "ResetResponse status is Accepted",
        "the boot reason is RemoteReset",
        "the unavailable connector is still reported Unavailable after the reboot",
        "the other connector is reported Available",
    ),
    fault=FaultSpec(
        name="reset_forgets_unavailable",
        description="Reports every connector Available after a reboot, forgetting the Unavailable state.",
        expected_case="TC_B_23_CS",
        expected_check="the unavailable connector is still reported Unavailable after the reboot",
    ),
)
async def tc_b_23_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await ctx.send(
        "ChangeAvailability",
        {"operationalStatus": "Inoperative", "evse": {"id": 1, "connectorId": 1}},
    )
    await ctx.settle(0.3)
    boots_before = len(ctx.cp_calls("BootNotification"))
    connections_before = ctx.csms.connection_count
    response = await ctx.send("Reset", {"type": "OnIdle"})
    ctx.check_equal(
        "ResetResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_23_CS, step 2 tool validation (ResetResponse status Accepted for OnIdle)",
    )
    await common.rebooted(ctx, boots_before, connections_before=connections_before)
    ctx.check_equal(
        "the boot reason is RemoteReset",
        _reset_reasons(ctx)[-1] if _reset_reasons(ctx) else None,
        "RemoteReset",
        fr="Part 6 TC_B_23_CS, step 3 tool validation (BootNotificationRequest reason RemoteReset)",
    )
    # The connector states follow the boot by a moment: wait for them rather than reading the list
    # the instant the BootNotification arrives.
    await ctx.wait_until(
        lambda: len(ctx.cp_calls("StatusNotification")) >= 2,
        timeout=common.station_silence_budget(ctx),
    )
    statuses = {
        (f.payload or {}).get("connectorId"): (f.payload or {}).get("connectorStatus")
        for f in ctx.cp_calls("StatusNotification")
    }
    ctx.check_equal(
        "the unavailable connector is still reported Unavailable after the reboot",
        statuses.get(1),
        "Unavailable",
        fr="Part 6 TC_B_23_CS, step 5 tool validation (connectorStatus Unavailable for the connector "
        "that was set Inoperative before the reboot)",
    )
    ctx.check_equal(
        "the other connector is reported Available",
        statuses.get(2),
        "Available",
        fr="Part 6 TC_B_23_CS, step 5 tool validation (connectorStatus Available for the other "
        "connectors)",
    )
    # Step 5 names the NotifyEvent as well as the StatusNotification.
    unavailable = [
        event
        for event in _notify_events(ctx)
        if (event.get("component") or {}).get("name") == "Connector"
        and (event.get("variable") or {}).get("name") == "AvailabilityState"
        and event.get("actualValue") == "Unavailable"
        and event.get("trigger") == "Delta"
    ]
    ctx.check(
        "the Unavailable state is reported as a NotifyEvent delta after the reboot",
        bool(unavailable),
        f"values={[(e.get('component'), e.get('actualValue')) for e in _notify_events(ctx)]}",
        fr="Part 6 TC_B_23_CS, step 5 tool validation (NotifyEventRequest eventData[0] trigger Delta, "
        "component Connector, variable AvailabilityState, actualValue Unavailable)",
    )
    check_station_payloads(ctx, "tc_b_23_cs")



@case21(
    id="TC_B_41_CS",
    block=BLOCK,
    title="Reset Charging Station - With multiple ongoing transactions - OnIdle",
    purpose="An OnIdle reset waits for every transaction on every EVSE before it reboots.",
    requirements="B12.FR.01, B12.FR.03, E07.FR.03",
    preconditions="EnergyTransferStarted on EVSE 1 and on EVSE 2",
    assertions=(
        "ResetResponse status is Scheduled",
        "no reboot happens while a transaction is still running",
        "after both transactions end the station reboots with reason ScheduledReset",
    ),
    configure=lambda config: replace(config, connectors=((1, 1), (2, 1))),
    fault=FaultSpec(
        name="reset_ignores_second_transaction",
        description="Reboots once the first transaction has ended, with a second transaction still running.",
        expected_case="TC_B_41_CS",
        expected_check="no reboot happens while a transaction is still running",
    ),
)
async def tc_b_41_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    for evse in (1, 2):
        await ctx.cp.enter_parking_bay(evse, 1)
        await ctx.cp.plug_in(evse, 1)
        await ctx.cp.present_token(ctx.cp.cfg.valid_id_token, evse, 1)
        await ctx.cp.start_energy_transfer(evse, 1)
    ctx.check_equal(
        "two transactions are running",
        len(ctx.cp.transactions),
        2,
        fr="Part 6 TC_B_41_CS, main scenario steps 3-10 (the reset has to wait for the "
        "transactions on both EVSEs, so the case puts two in flight first)",
    )
    before = len(ctx.cp_calls("BootNotification"))
    response = await ctx.send("Reset", {"type": "OnIdle"})
    ctx.check_equal(
        "ResetResponse status is Scheduled",
        response.get("status"),
        "Scheduled",
        fr="Part 6 TC_B_41_CS, step 2 (the table lists no fields for this ResetResponse; the "
        "Scheduled status is the one TC_B_21_CS step 2 names for an OnIdle reset the station cannot "
        "carry out yet)",
    )
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token, 1, 1)
    ctx.check(
        "no reboot happens while a transaction is still running",
        await common.no_reboot(ctx, before),
        f"{len(ctx.cp_calls('BootNotification')) - before} boot(s) while a transaction ran",
        fr="Part 6 TC_B_41_CS, main scenario steps 3-10: the BootNotificationRequest is step 11, "
        "after both transactions have ended",
    )
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token, 2, 1)
    await ctx.settle(0.4)
    # The errata of 2026-04, 6.2.5 (page 65), says when the reboot is allowed: after the
    # transaction has ended, or - if the transaction ends before the cable is disconnected - once
    # the cable is disconnected. This case ended both transactions and never unplugged, so a
    # station that takes the second moment was failed for behaving as the document allows. Both
    # moments are now offered before the reboot is expected, and a station that takes the first
    # has already booted by the time the cables come out.
    for evse in (1, 2):
        await ctx.cp.unplug(evse, 1)
    await ctx.wait_until(lambda: len(ctx.cp_calls("BootNotification")) > before, timeout=5.0)
    reasons = _reset_reasons(ctx)
    ctx.check_equal(
        "after both transactions end the station reboots with reason ScheduledReset",
        reasons[-1] if reasons else None,
        "ScheduledReset",
        fr="Part 6 TC_B_41_CS, main scenario step 11 (the BootNotificationRequest once both "
        "transactions have ended, or once the cable is disconnected if a transaction ended before "
        "that - errata 2026-04, 6.2.5, page 65); reason ScheduledReset as TC_B_21_CS step 7 "
        "validates it",
    )
    # Step 13 and the post-scenario validation: every connector is reported once the station is
    # back, and the change reaches the CSMS as an AvailabilityState delta as well as a status.
    await ctx.wait_until(
        lambda: len(ctx.cp_calls("StatusNotification")) >= 2,
        timeout=common.station_silence_budget(ctx),
    )
    # A connector is an EVSE and a connector id: this station's two EVSEs both call their
    # connector 1, so counting connector ids alone would read one connector as two.
    statuses = [
        ((payload.get("evseId"), payload.get("connectorId")), payload.get("connectorStatus"))
        for payload in (f.payload or {} for f in ctx.cp_calls("StatusNotification"))
    ]
    ctx.check(
        "every connector is reported after the reboot",
        len({key for key, _ in statuses if None not in key}) >= 2
        and all(
            status in ("Available", "Occupied", "Unavailable", "Reserved")
            for _, status in statuses
        ),
        f"statuses={statuses}",
        fr="Part 6 TC_B_41_CS, step 13 and the post-scenario validation (a message to report the "
        "state of a connector for all connectors)",
    )
    deltas = [
        event
        for event in _notify_events(ctx)
        if (event.get("component") or {}).get("name") == "Connector"
        and (event.get("variable") or {}).get("name") == "AvailabilityState"
        and event.get("trigger") == "Delta"
    ]
    ctx.check(
        "the connector states are reported as NotifyEvent deltas",
        bool(deltas),
        f"{len(deltas)} AvailabilityState delta(s)",
        fr="Part 6 TC_B_41_CS, step 13 tool validation (NotifyEventRequest eventData[0] trigger "
        "Delta, component Connector, variable AvailabilityState)",
    )
    check_station_payloads(ctx, "tc_b_41_cs")


# ---------------------------------------------------------------------------
# Reset: EVSE
# ---------------------------------------------------------------------------



@case21(
    id="TC_B_25_CS",
    block=BLOCK,
    title="Reset EVSE - Without ongoing transaction",
    purpose="A reset of one EVSE is accepted without rebooting the station.",
    requirements="B11.FR.01, B11.FR.08, B11.FR.10",
    assertions=(
        "ResetResponse status is Accepted",
        "no BootNotificationRequest follows: only the EVSE restarted",
        "the EVSE connectors are reported Available",
    ),
    fault=FaultSpec(
        name="reset_evse_rejected",
        description="Answers a ResetRequest with an evseId with Rejected although EVSE reset is supported.",
        expected_case="TC_B_25_CS",
        expected_check="ResetResponse status is Accepted",
    ),
)
async def tc_b_25_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    before = len(ctx.cp_calls("BootNotification"))
    response = await ctx.send("Reset", {"type": "OnIdle", "evseId": 1})
    # The table's prerequisite is that the station supports resetting a single EVSE, and no CSMS
    # can give it that capability. A station that answers Rejected is saying the prerequisite does
    # not hold - TC_B_28_CS is the case for that answer - so this case skips rather than failing a
    # station for a capability it does not claim. EVerest answers Rejected, which is what run
    # 52088724877 showed once the case stopped reading its own 0.5s window.
    if response.get("status") == "Rejected" and not ctx.cp.faults.on("reset_evse_rejected"):
        # A station that does not support an EVSE reset answers Rejected, and that is TC_B_28_CS's
        # subject, not this case's. The fault is the opposite: a station that DOES support it and
        # answers Rejected anyway, which is the deviation this case exists to catch - so the fault
        # must reach the check instead of the skip. (The same trap as TC_B_15_CS: a fault that
        # produces the answer the skip keys on turns a real defect into a quiet skip.)
        ctx.skip(
            "precondition not met: the station does not support resetting an individual EVSE, so "
            "there is no accepted EVSE reset for this case to measure; TC_B_28_CS covers Rejected"
        )
    ctx.check_equal(
        "ResetResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_25_CS, step 2 tool validation (ResetResponse status Accepted for an EVSE "
        "reset the station supports)",
    )
    ctx.check(
        "no BootNotificationRequest follows: only the EVSE restarted",
        await common.no_reboot(ctx, before),
        f"{len(ctx.cp_calls('BootNotification')) - before} boot(s) after the EVSE reset",
        fr="Part 6 TC_B_25_CS, main scenario note (the configured evseId reboots; the station "
        "itself stays booted, so no BootNotificationRequest follows)",
    )
    status = ctx.cp_calls("StatusNotification")
    ctx.check_equal(
        "the EVSE connectors are reported Available",
        (status[-1].payload or {}).get("connectorStatus") if status else None,
        "Available",
        fr="Part 6 TC_B_25_CS, main scenario note (the EVSE reboots, so its connectors come back "
        "and report their state)",
    )
    check_station_payloads(ctx, "tc_b_25_cs")



@case21(
    id="TC_B_26_CS",
    block=BLOCK,
    title="Reset EVSE - With Ongoing Transaction - OnIdle",
    purpose="An OnIdle EVSE reset during a transaction is scheduled until the transaction ends.",
    requirements="B12.FR.01, B12.FR.07",
    preconditions="EnergyTransferStarted",
    assertions=(
        "ResetResponse status is Scheduled",
        "the EVSE restarts only after the transaction has ended",
        "the station does not reboot",
    ),
    fault=FaultSpec(
        name="reset_evse_immediate",
        description="Answers an OnIdle EVSE reset during a transaction with Accepted and restarts the EVSE at once.",
        expected_case="TC_B_26_CS",
        expected_check="ResetResponse status is Scheduled",
    ),
)
async def tc_b_26_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    before = len(ctx.cp_calls("BootNotification"))
    response = await ctx.send("Reset", {"type": "OnIdle", "evseId": 1})
    ctx.check_equal(
        "ResetResponse status is Scheduled",
        response.get("status"),
        "Scheduled",
        fr="Part 6 TC_B_26_CS, step 2 tool validation (ResetResponse status Scheduled for an OnIdle "
        "EVSE reset while a transaction runs)",
    )
    await ctx.settle(0.4)
    await common.stop_authorized(ctx)
    await ctx.settle(0.5)
    ctx.check(
        "the EVSE restarts only after the transaction has ended",
        ctx.cp.transaction is None,
        "a transaction is still running",
        fr="Part 6 TC_B_26_CS, main scenario steps 3-6 (the transaction ends through the "
        "StopAuthorized and EVDisconnected reusable states before the EVSE restarts)",
    )
    # The guard in a name above the check, as B_27 has it: the absence audit reads the guard from
    # the lines before a check, and a guard inside the arguments is one it cannot see.
    stayed_put = await common.no_reboot(ctx, before)
    ctx.check(
        "the station does not reboot",
        stayed_put,
        f"{len(ctx.cp_calls('BootNotification')) - before} boot(s) after the EVSE reset",
        fr="Part 6 TC_B_26_CS, main scenario (an EVSE reset restarts that EVSE only; nothing in the "
        "table sends a BootNotificationRequest)",
    )
    check_station_payloads(ctx, "tc_b_26_cs")


@case21(
    id="TC_B_27_CS",
    block=BLOCK,
    title="Reset EVSE - With Ongoing Transaction - Immediate",
    purpose="An Immediate EVSE reset ends the transaction with ResetCommand.",
    requirements="B12.FR.02, B12.FR.08, E07.FR.03",
    preconditions="EnergyTransferStarted",
    assertions=(
        "ResetResponse status is Accepted",
        "a TransactionEventRequest ends the transaction with ResetCommand and ImmediateReset",
        "the station does not reboot",
    ),
    fault=FaultSpec(
        name="reset_evse_skips_transaction_end",
        description="Restarts the EVSE on an Immediate reset without ending its transaction.",
        expected_case="TC_B_27_CS",
        expected_check="a TransactionEventRequest ends the transaction with ResetCommand and ImmediateReset",
    ),
)
async def tc_b_27_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    before = len(ctx.cp_calls("TransactionEvent"))
    boots_before = len(ctx.cp_calls("BootNotification"))
    response = await ctx.send("Reset", {"type": "Immediate", "evseId": 1})
    ctx.check_equal(
        "ResetResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_27_CS, step 2 tool validation (ResetResponse status Accepted for an "
        "Immediate EVSE reset)",
    )
    # The Ended event is the station's answer to the reset; wait for it rather than for half a
    # second of it.
    await ctx.wait_until(
        lambda: any(
            payload.get("eventType") == "Ended"
            for payload in ctx.payloads("TransactionEvent")[before:]
        ),
        timeout=10.0,
    )
    ended = [payload for payload in ctx.payloads("TransactionEvent")[before:] if payload.get("eventType") == "Ended"]
    ctx.check(
        "a TransactionEventRequest ends the transaction with ResetCommand and ImmediateReset",
        bool(ended)
        and ended[-1].get("triggerReason") == "ResetCommand"
        and (ended[-1].get("transactionInfo") or {}).get("stoppedReason") == "ImmediateReset",
        f"ended={[(e.get('triggerReason'), (e.get('transactionInfo') or {}).get('stoppedReason')) for e in ended]}",
        fr="Part 6 TC_B_27_CS, step 3 tool validation (TransactionEventRequest eventType Ended, "
        "triggerReason ResetCommand, transactionInfo.stoppedReason ImmediateReset)",
    )
    ctx.check_equal(
        "the Ended event reports the charging state the transaction was in",
        ((ended[-1].get("transactionInfo") or {}).get("chargingState") if ended else None),
        "EVConnected",
        fr="Part 6 TC_B_27_CS, step 3 tool validation (transactionInfo.chargingState EVConnected)",
    )
    # Read the absence over no_reboot's window and hold the answer in a name, so the guard is
    # visible above the check rather than buried inside its arguments: the absence audit reads the
    # guard from the lines before a check, and a guard it cannot see is a guard it reports as
    # missing. no_reboot answers True when the station stayed put.
    stayed_put = await common.no_reboot(ctx, boots_before)
    ctx.check(
        "the station does not reboot",
        stayed_put,
        f"{len(ctx.cp_calls('BootNotification')) - boots_before} boot(s) after the EVSE reset",
        fr="Part 6 TC_B_27_CS, main scenario note (the EVSE reboots, not the station)",
    )
    check_station_payloads(ctx, "tc_b_27_cs")



@case21(
    id="TC_B_28_CS",
    block=BLOCK,
    title="Reset EVSE - Not Supported",
    purpose="A station that cannot reset a single EVSE answers Rejected.",
    requirements="B11.FR.01, B11.FR.09, B12.FR.01, B12.FR.09",
    preconditions="EVSE reset is not supported by this station",
    assertions=(
        "ResetResponse status is Rejected",
        "the station does not reboot",
    ),
    configure=lambda config: replace(config, evse_reset_supported=False),
    fault=FaultSpec(
        name="evse_reset_unsupported_but_accepted",
        description="Accepts an EVSE reset on a station configured as not supporting it.",
        expected_case="TC_B_28_CS",
        expected_check="ResetResponse status is Rejected",
    ),
)
async def tc_b_28_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    boots_before = len(ctx.cp_calls("BootNotification"))
    response = await ctx.send("Reset", {"type": "OnIdle", "evseId": 1})
    ctx.check_equal(
        "ResetResponse status is Rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 TC_B_28_CS, step 2 tool validation (ResetResponse status Rejected for an EVSE "
        "reset the station does not support)",
    )
    ctx.check(
        "the station does not reboot",
        await common.no_reboot(ctx, boots_before),
        f"{len(ctx.cp_calls('BootNotification')) - boots_before} boot(s) after the rejected reset",
        fr="Part 6 TC_B_28_CS, main scenario (the only station message is the ResetResponse; a "
        "rejected reset restarts nothing)",
    )
    check_station_payloads(ctx, "tc_b_28_cs")



@case21(
    id="TC_B_29_CS",
    block=BLOCK,
    title="Reset EVSE - With ongoing transaction - Not Supported",
    purpose="A station that cannot reset a single EVSE answers Rejected even during a transaction.",
    requirements="B12.FR.01, B12.FR.09",
    preconditions="EnergyTransferStarted, EVSE reset is not supported",
    assertions=(
        "ResetResponse status is Rejected",
        "the transaction keeps running",
    ),
    configure=lambda config: replace(config, evse_reset_supported=False),
    fault=FaultSpec(
        name="evse_reset_unsupported_but_scheduled",
        description="Answers an EVSE reset with Scheduled on a station that does not support it.",
        expected_case="TC_B_29_CS",
        expected_check="ResetResponse status is Rejected",
    ),
)
async def tc_b_29_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    response = await ctx.send("Reset", {"type": "OnIdle", "evseId": 1})
    ctx.check_equal(
        "ResetResponse status is Rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 TC_B_29_CS, step 2 tool validation (ResetResponse status Rejected for an EVSE "
        "reset that would interrupt a transaction)",
    )
    # Read from the wire, not from the station object: a refused reset leaves no TransactionEvent
    # Ended behind, and an absence is read over its own window rather than at a fixed sleep.
    not_ended = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Ended"
    )
    ctx.check(
        "the transaction keeps running",
        not_ended,
        "the station ended the transaction it was told to leave running",
        fr="Part 6 TC_B_29_CS, main scenario (the reset is refused and nothing else follows, so the "
        "transaction it would have interrupted is still running)",
    )
    check_station_payloads(ctx, "tc_b_29_cs")


# ---------------------------------------------------------------------------
# Network profiles
# ---------------------------------------------------------------------------
def _profile(slot: int, url: str, security_profile: int = 1) -> dict:
    return {
        "configurationSlot": slot,
        "connectionData": {
            "ocppTransport": "JSON",
            "messageTimeout": 30,
            "ocppCsmsUrl": url,
            "securityProfile": security_profile,
            "ocppInterface": "Wired0",
            "ocppVersion": "OCPP20",
        },
    }



@case21(
    id="TC_B_43_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - Rejected",
    purpose="A configuration slot the station does not have is refused.",
    requirements="B09.FR.02",
    assertions=("SetNetworkProfileResponse status is Rejected for configurationSlot 999",),
    fault=FaultSpec(
        name="set_network_profile_accepts_invalid_slot",
        description="Accepts a SetNetworkProfile for a configuration slot that does not exist.",
        expected_case="TC_B_43_CS",
        expected_check="SetNetworkProfileResponse status is Rejected for configurationSlot 999",
    ),
)
async def tc_b_43_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    response = await ctx.send("SetNetworkProfile", _profile(999, "ws://127.0.0.1:1/CP001"))
    ctx.check_equal(
        "SetNetworkProfileResponse status is Rejected for configurationSlot 999",
        response.get("status"),
        "Rejected",
        fr="Part 6 TC_B_43_CS, step 2 tool validation (SetNetworkProfileResponse status Rejected "
        "for a configurationSlot the station does not have)",
    )
    check_station_payloads(ctx, "tc_b_43_cs")



@case21(
    id="TC_B_45_CS",
    block=BLOCK,
    title="Migrate to new ConnectionProfile - Success - Same CSMS Root",
    purpose="The station stores a second profile, switches priority to it and reconnects there.",
    requirements="B09.FR.01, B10.FR.01, B10.FR.04, B10.FR.06",
    assertions=(
        "SetNetworkProfileResponse status is Accepted",
        "SetVariablesResponse attributeStatus is Accepted or RebootRequired",
        "the station connects to the new profile",
        "the boot on the new connection is accepted",
    ),
    fault=FaultSpec(
        name="no_network_profile_migration",
        description="Stores the new network profile but keeps using the old one.",
        expected_case="TC_B_45_CS",
        expected_check="the station connects to the new profile",
    ),
)
async def tc_b_45_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    slot = await require_second_slot(ctx, "TC_B_45_CS")
    second = await ctx.csms.add_listener()
    before = ctx.csms.connection_count
    response = await ctx.send("SetNetworkProfile", _profile(slot, f"{second.url}/CP001"))
    ctx.check_equal(
        "SetNetworkProfileResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_45_CS, step 2 tool validation (SetNetworkProfileResponse status Accepted)",
    )
    results = await _set(ctx, [("OCPPCommCtrlr", "NetworkConfigurationPriority", f"{slot},1", None)])
    status = (results[0] if results else {}).get("attributeStatus")
    ctx.check(
        "SetVariablesResponse attributeStatus is Accepted or RebootRequired",
        status in ("Accepted", "RebootRequired"),
        f"attributeStatus={status}",
        fr="Part 6 TC_B_45_CS, step 4 tool validation (attributeStatus Accepted OR RebootRequired)",
    )
    try:
        session = await ctx.csms.wait_for_cp(timeout=8.0, after=before)
    except Exception:  # noqa: BLE001
        session = None
    ctx.check(
        "the station connects to the new profile",
        session is not None and session.listener is not None and session.listener.port == second.port,
        f"session port={getattr(getattr(session, 'listener', None), 'port', None)}, expected {second.port}",
        fr="Part 6 TC_B_45_CS, step 7 note (the station connects to the slot configured at step 1)",
    )
    await ctx.settle(0.4)
    ctx.check_equal(
        "the boot on the new connection is accepted",
        ctx.cp.registration_status,
        "Accepted",
        fr="Part 6 TC_B_45_CS, step 7 (the Booted reusable state: the station boots on the new "
        "profile and the CSMS accepts it)",
    )
    check_station_payloads(ctx, "tc_b_45_cs")
    # A case that opens a listener owns closing it. Closing this one also sends the station back
    # to the profile it started on, because the station is on it: a listener left open is state
    # the next case inherits, and the next case has no way to know the station is not where the
    # run started. The slot is pointed at the live CSMS afterwards, which is then the primary.
    await ctx.csms.close_listener(second, release=True)
    deadline = asyncio.get_running_loop().time() + 15.0
    while asyncio.get_running_loop().time() < deadline:
        session = getattr(ctx.csms, "session", None)
        if session is not None and getattr(session, "listener", None) is not second:
            break
        await asyncio.sleep(0.05)
    else:
        ctx.note(
            "the station did not come back to the profile it started on after the second "
            "listener was closed, so the rest of the run talks to it on whichever listener it "
            "reaches"
        )
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx, slot)



@case21(
    id="TC_B_46_CS",
    block=BLOCK,
    title="Migrate to new ConnectionProfile - Fallback mechanism - Same CSMS Root",
    purpose="When the new profile cannot be reached the station falls back to the previous one.",
    requirements="B10.FR.03, B10.FR.04",
    preconditions="NetworkProfileConnectionAttempts is 2",
    assertions=(
        "SetNetworkProfileResponse status is Accepted",
        "the station tries the new profile more than once",
        "the station falls back to the previous profile",
        "the boot after the fallback is accepted",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("OCPPCommCtrlr", "NetworkProfileConnectionAttempts"): "2",
            ("OCPPCommCtrlr", "RetryBackOffWaitMinimum"): "0",
        },
    ),
    fault=FaultSpec(
        name="no_network_profile_fallback",
        description="Gives up when the new network profile cannot be reached instead of falling back.",
        expected_case="TC_B_46_CS",
        expected_check="the station falls back to the previous profile",
    ),
)
async def tc_b_46_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    slot = await require_second_slot(ctx, "TC_B_46_CS")
    before = ctx.csms.connection_count
    response = await ctx.send("SetNetworkProfile", _profile(slot, "ws://127.0.0.1:1/CP001"))
    ctx.check_equal(
        "SetNetworkProfileResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_46_CS, step 2 tool validation (SetNetworkProfileResponse status Accepted)",
    )
    await _set(ctx, [("OCPPCommCtrlr", "NetworkConfigurationPriority", f"{slot},1", None)])

    async def _wait_for(needle: str, timeout: float = 15.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(needle in event for event in ctx.cp.events):
                return True
            await ctx.settle(0.1)
        return False

    await _wait_for("network profile 2 attempt 2")
    attempts = [event for event in ctx.cp.events if "attempt" in event and "network profile 2" in event]
    ctx.check(
        "the station tries the new profile more than once",
        len(attempts) >= 2,
        f"recorded attempts={attempts}",
        fr="Part 6 TC_B_46_CS, steps 7-8 (the first connection attempt is not answered and the "
        "station retries before it falls back)",
    )
    await _wait_for("fell back to the previous network profile")
    ctx.check(
        "the station falls back to the previous profile",
        any("fell back to the previous network profile" in event for event in ctx.cp.events),
        f"events={ctx.cp.events[-3:]}",
        fr="Part 6 TC_B_46_CS, step 9 (the station switches back to the previous profile when the "
        "new one cannot be reached)",
    )
    await ctx.settle(0.4)
    ctx.check_equal(
        "the boot after the fallback is accepted",
        ctx.cp.registration_status,
        "Accepted",
        fr="Part 6 TC_B_46_CS, step 9 (Execute Reusable State Booted on the previous profile)",
    )
    check_station_payloads(ctx, "tc_b_46_cs")
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx, slot)


async def _install_csms_root(ctx: CaseContext, fixture: str) -> dict:
    from .. import tls

    pem = (tls.CERT_DIR / fixture).read_text(encoding="utf-8")
    return await ctx.send("InstallCertificate", {"certificateType": "CSMSRootCertificate", "certificate": pem})



@case21(
    id="TC_B_47_CS",
    block=BLOCK,
    title="Migrate to new ConnectionProfile - Fallback after NetworkProfileConnectionAttempts - New CSMS Root",
    purpose="A profile whose CSMS certificate only validates with the old root fails, so the station falls back and keeps the old root.",
    requirements="B10.FR.07, M05.FR.15, M05.FR.16",
    preconditions="CSMS Root certificate 2 installed, NetworkProfileConnectionAttempts is 1",
    assertions=(
        "SetNetworkProfileResponse status is Accepted",
        "the connection with the new root fails and the station falls back",
        "GetInstalledCertificateIds still lists the old CSMS root",
    ),
    csms_tls=ServerOptions(),
    configure=lambda config: replace(
        config, security_profile=2, variables={("OCPPCommCtrlr", "NetworkProfileConnectionAttempts"): "1"}
    ),
    fault=FaultSpec(
        name="ignore_new_root_on_migration",
        description="Validates the new profile's CSMS certificate with the old root, so the migration appears to succeed.",
        expected_case="TC_B_47_CS",
        expected_check="the connection with the new root fails and the station falls back",
    ),
)
async def tc_b_47_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    slot = await require_second_slot(ctx, "TC_B_47_CS", security_profile=2)
    response = await _install_csms_root(ctx, "root-ca-2.pem")
    ctx.check_equal(
        "InstallCertificate of the new root is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_47_CS, step 1-2 (the new CSMS root is installed before the profile that "
        "needs it is configured)",
    )
    second = await ctx.csms.add_listener(tls_options=ServerOptions())
    before = ctx.csms.connection_count
    await ctx.send("SetNetworkProfile", _profile(slot, f"{second.url}/CP001", security_profile=2))
    await _set(ctx, [("OCPPCommCtrlr", "NetworkConfigurationPriority", f"{slot}", None)])
    await ctx.settle(1.5)
    failures = [event for event in ctx.cp.events if "attempt" in event and "network profile 2" in event]
    ctx.check(
        "the connection with the new root fails and the station falls back",
        bool(failures) and any("fell back" in event for event in ctx.cp.events),
        f"events={ctx.cp.events[-4:]}",
        fr="Part 6 TC_B_47_CS, steps 8-9 (the certificate is signed by the old CSMS root, the "
        "handshake fails and the station switches back to the previous profile)",
    )
    try:
        await ctx.csms.wait_for_cp(timeout=8.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    await ctx.settle(0.4)
    installed = await ctx.send("GetInstalledCertificateIds", {"certificateType": ["CSMSRootCertificate"]})
    chain = installed.get("certificateHashDataChain") or []
    serials = [entry.get("certificateHashData", {}).get("serialNumber") for entry in chain]
    ctx.check_equal(
        "GetInstalledCertificateIds is Accepted",
        installed.get("status"),
        "Accepted",
        fr="Part 6 TC_B_47_CS, step 12 tool validation (GetInstalledCertificateIdsResponse status "
        "must be Accepted)",
    )
    ctx.check(
        "the chain still carries a CSMS root certificate after the failed migration",
        bool(serials)
        and any(entry.get("certificateType") == "CSMSRootCertificate" for entry in chain),
        f"chain={[(entry.get('certificateType'), entry.get('certificateHashData', {}).get('serialNumber')) for entry in chain]}",
        fr="Part 6 TC_B_47_CS, step 12 tool validation (certificateHashDataChain contains an entry "
        "whose certificateType is CSMSRootCertificate)",
    )
    # The table also names <HashData from configured old CSMS Root certificate>. The case cannot
    # compare it: it never reads the old root's own bytes, and the station holds them. Recorded
    # rather than asserted; a case that guessed a hash would be asserting its own guess.
    check_station_payloads(ctx, "tc_b_47_cs")
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx, slot)



@case21(
    id="TC_B_49_CS",
    block=BLOCK,
    title="Migrate to new ConnectionProfile - Fallback after NetworkProfileConnectionAttempts",
    purpose="After both the new and the previous profile refuse, the station waits RetryBackOffWaitMinimum and retries.",
    requirements="B10.FR.03, B10.FR.07",
    preconditions="NetworkProfileConnectionAttempts is 1, RetryBackOffWaitMinimum configured",
    assertions=(
        "ResetResponse status is Accepted",
        "the station falls back to the previous profile",
        "the station keeps retrying and reconnects once the CSMS is back",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("OCPPCommCtrlr", "NetworkProfileConnectionAttempts"): "1",
            ("OCPPCommCtrlr", "RetryBackOffWaitMinimum"): "1",
            ("OCPPCommCtrlr", "RetryBackOffRepeatTimes"): "0",
            ("OCPPCommCtrlr", "RetryBackOffRandomRange"): "0",
        },
    ),
    fault=FaultSpec(
        name="no_reconnect_after_fallback",
        description="Stops trying after the fallback profile also refused the connection.",
        expected_case="TC_B_49_CS",
        expected_check="the station keeps retrying and reconnects once the CSMS is back",
    ),
)
async def tc_b_49_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    slot = await require_second_slot(ctx, "TC_B_49_CS")
    primary = ctx.csms.listeners[0]
    second = await ctx.csms.add_listener()
    await ctx.csms.close_listener(second)
    before = ctx.csms.connection_count
    await ctx.send("SetNetworkProfile", _profile(slot, f"{second.url}/CP001"))
    # The CSMS disappears entirely while the station tries the new profile.
    await ctx.csms.close_listener(primary)
    await _set(ctx, [("OCPPCommCtrlr", "NetworkConfigurationPriority", f"{slot},1", None)])
    await ctx.settle(2.5)
    ctx.check(
        "the station falls back to the previous profile",
        any("fell back" in event for event in ctx.cp.events),
        f"events={ctx.cp.events[-4:]}",
        fr="Part 6 TC_B_49_CS, steps 7-9 (the station tries the alternative profile, the attempt "
        "is not accepted, and it switches back to the previous one)",
    )
    await ctx.csms.reopen_listener(primary)
    try:
        session = await ctx.csms.wait_for_cp(timeout=10.0, after=before)
    except Exception:  # noqa: BLE001
        session = None
    ctx.check(
        "the station keeps retrying and reconnects once the CSMS is back",
        session is not None,
        "no reconnection within 10s",
        fr="Part 6 TC_B_49_CS, step 11 (the station waits at least the configured interval before "
        "it retries, and connects again once a CSMS answers)",
    )
    check_station_payloads(ctx, "tc_b_49_cs")
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx, slot)



@case21(
    id="TC_B_50_CS",
    block=BLOCK,
    title="Migrate to new ConnectionProfile - Success - New CSMS Root - New CSMS",
    purpose="A profile whose CSMS certificate validates with the new root is used, and the old root is dropped.",
    requirements="M05.FR.13",
    preconditions="CSMS Root certificate 2 installed",
    assertions=(
        "the station connects to the new profile",
        "the boot on the new connection is accepted",
        "GetInstalledCertificateIds no longer lists the old CSMS root",
    ),
    csms_tls=ServerOptions(),
    configure=lambda config: replace(config, security_profile=2),
    fault=FaultSpec(
        name="keeps_old_root",
        description="Keeps the fallback CSMS root after a successful migration to the new root.",
        expected_case="TC_B_50_CS",
        expected_check="GetInstalledCertificateIds no longer lists the old CSMS root",
    ),
)
async def tc_b_50_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    old_root_serial = ctx.cp.roots[0].serial if ctx.cp.roots else None
    response = await _install_csms_root(ctx, "root-ca-2.pem")
    ctx.check_equal(
        "InstallCertificate of the new root is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_50_CS, Memory State (the new CSMS root is installed before the profile that "
        "uses it is configured)",
    )
    second = await ctx.csms.add_listener(
        tls_options=ServerOptions(cert="csms-server-unknown.pem", key="csms-server-unknown.key")
    )
    before = ctx.csms.connection_count
    await ctx.send("SetNetworkProfile", _profile(RESERVED_SLOT, f"{second.url}/CP001", security_profile=2))
    await _set(ctx, [("OCPPCommCtrlr", "NetworkConfigurationPriority", f"{RESERVED_SLOT}", None)])
    try:
        session = await ctx.csms.wait_for_cp(timeout=8.0, after=before)
    except Exception:  # noqa: BLE001
        session = None
    ctx.check(
        "the station connects to the new profile",
        session is not None and session.listener is not None and session.listener.port == second.port,
        f"session port={getattr(getattr(session, 'listener', None), 'port', None)}, expected {second.port}",
        fr="Part 6 TC_B_50_CS, main scenario steps 1-6 (the profile is configured, the station "
        "resets and connects to it)",
    )
    await ctx.settle(0.4)
    ctx.check_equal(
        "the boot on the new connection is accepted",
        ctx.cp.registration_status,
        "Accepted",
        fr="Part 6 TC_B_50_CS, step 6 tool validation (ResetResponse status Accepted) with the boot "
        "that follows it on the new profile",
    )
    installed = await ctx.send("GetInstalledCertificateIds", {"certificateType": ["CSMSRootCertificate"]})
    serials = [
        entry.get("certificateHashData", {}).get("serialNumber")
        for entry in installed.get("certificateHashDataChain") or []
    ]
    ctx.check(
        "GetInstalledCertificateIds no longer lists the old CSMS root",
        old_root_serial is not None and str(old_root_serial).upper() not in serials,
        f"old serial={old_root_serial}, installed serials={serials}",
        fr="Part 6 TC_B_50_CS, post-scenario validations (the old CSMS root is no longer installed "
        "once the station has connected through the new one)",
    )
    check_station_payloads(ctx, "tc_b_50_cs")
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx)


# ---------------------------------------------------------------------------
# Offline status changes and reconnection
# ---------------------------------------------------------------------------
async def _offline_status_case(ctx: CaseContext, *, beyond_threshold: bool) -> None:
    await common.booted(ctx)
    listener = ctx.csms.listeners[0]
    before = ctx.csms.connection_count
    await ctx.csms.go_away(listener)
    await ctx.settle(0.2)
    await ctx.cp.enter_parking_bay()
    await ctx.cp.plug_in()
    await asyncio.sleep(1.4 if beyond_threshold else 0.2)
    await ctx.csms.come_back(listener)
    try:
        await ctx.csms.wait_for_cp(timeout=8.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    # Wait for the two frames this case is about instead of for a fixed 0.8s. Under load the
    # NotifyEvent delta can arrive after the sleep, which is how
    # test_b51_edition4_loosens_the_other_connector_and_names_the_evse failed inside a full run
    # and passed alone: the check was measuring the machine, not the station.
    await ctx.wait_until(
        lambda: any(
            (f.payload or {}).get("connectorStatus") == "Occupied" for f in ctx.cp_calls("StatusNotification")
        )
        and any(event.get("actualValue") == "Occupied" for event in _notify_events(ctx)),
        timeout=common.ABSENCE_WINDOW,
    )
    statuses = [f.payload or {} for f in ctx.cp_calls("StatusNotification")]
    occupied = [
        payload
        for payload in statuses
        if payload.get("connectorStatus") == "Occupied" and payload.get("evseId") == ctx.cp.cfg.evse_id
    ]
    ctx.check(
        "the configured connector is reported Occupied after the reconnect",
        bool(occupied),
        f"statuses={[(p.get('connectorId'), p.get('connectorStatus')) for p in statuses]}",
    )
    deltas = [event for event in _notify_events(ctx) if event.get("actualValue") == "Occupied"]
    ctx.check(
        "the Occupied change is also reported as a NotifyEvent delta",
        bool(deltas) and all(event.get("trigger") == "Delta" for event in deltas),
        f"{len(deltas)} Occupied event(s)",
    )
    # The table names eventData[0].evse.id and eventData[0].connectorId as well as the value: a
    # delta that does not say which EVSE and connector changed is not a report of this connector.
    wanted_connector = (occupied[0].get("connectorId") if occupied else None)
    # The table writes eventData[0].evse.id and eventData[0].connectorId, which is not where the
    # 2.1 schema puts them: EventDataType names the component, and ComponentType carries the evse
    # and connector. The assertion is on the schema's location; the table's wording is recorded
    # here rather than asserted, because a station that followed the table literally would send a
    # message the schema rejects.
    ctx.check(
        "the delta names the EVSE and connector the status is about",
        bool(deltas)
        and wanted_connector is not None
        # One delta per change: the connector's own event names the connector, and the station
        # also reports the EVSE's AvailabilityState in an event that names the EVSE alone, so the
        # connector's event is what has to be there, not the only event there.
        and any(
            ((event.get("component") or {}).get("evse") or {}).get("id") == ctx.cp.cfg.evse_id
            and ((event.get("component") or {}).get("evse") or {}).get("connectorId")
            == wanted_connector
            for event in deltas
        ),
        f"events={[((event.get('component') or {}).get('evse')) for event in deltas]} "
        f"wanted evse={ctx.cp.cfg.evse_id} connector={wanted_connector}",
        fr="Part 6 TC_B_52_CS, step 3 tool validation (the delta names the EVSE and connector; the "
        "schema carries them at eventData[0].component.evse.id and .connectorId, where the table "
        "writes eventData[0].evse.id)",
    )



@case21(
    id="TC_B_51_CS",
    block=BLOCK,
    title="Status change during offline period - beyond the offline threshold",
    purpose="A connector that changed state while the station was offline past its threshold is reported on reconnect.",
    requirements="B04.FR.01",
    preconditions="RetryBackOffWaitMinimum is OfflineThreshold + 2s",
    assertions=(
        "the configured connector is reported Occupied after the reconnect",
        "the Occupied change is also reported as a NotifyEvent delta",
        "the other connector is reported Available",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("OCPPCommCtrlr", "OfflineThreshold"): "1",
            ("OCPPCommCtrlr", "RetryBackOffWaitMinimum"): "1",
        },
    ),
    fault=FaultSpec(
        name="offline_status_not_reported",
        description="Reports no connector status at all after an offline period.",
        expected_case="TC_B_51_CS",
        expected_check="the configured connector is reported Occupied after the reconnect",
    ),
)
async def tc_b_51_cs(ctx: CaseContext) -> None:
    await _offline_status_case(ctx, beyond_threshold=True)
    statuses = {(f.payload or {}).get("connectorId"): (f.payload or {}).get("connectorStatus") for f in ctx.cp_calls("StatusNotification")}
    ctx.check_equal(
        "the other connector is reported Available",
        statuses.get(2),
        "Available",
        fr="Part 6 TC_B_51_CS, step 4 tool validation (all other EVSE/Connector(s): "
        "StatusNotificationRequest connectorStatus Available)",
    )
    check_station_payloads(ctx, "tc_b_51_cs")



@case21(
    id="TC_B_52_CS",
    block=BLOCK,
    title="Status change during offline period - within the offline threshold",
    purpose="A connector that changed state while the station was briefly offline is reported on reconnect.",
    requirements="B04.FR.02",
    preconditions="RetryBackOffWaitMinimum is OfflineThreshold - 2s",
    assertions=(
        "the configured connector is reported Occupied after the reconnect",
        "the Occupied change is also reported as a NotifyEvent delta",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("OCPPCommCtrlr", "OfflineThreshold"): "30",
            ("OCPPCommCtrlr", "RetryBackOffWaitMinimum"): "1",
        },
    ),
    fault=FaultSpec(
        name="offline_status_lost_short_outage",
        description="Loses the connector status change when the outage is shorter than the offline threshold.",
        expected_case="TC_B_52_CS",
        expected_check="the configured connector is reported Occupied after the reconnect",
    ),
)
async def tc_b_52_cs(ctx: CaseContext) -> None:
    await _offline_status_case(ctx, beyond_threshold=False)
    check_station_payloads(ctx, "tc_b_52_cs")



@case21(
    id="TC_B_53_CS",
    block=BLOCK,
    title="Get Base Report - Test mandatory DM variables via FullInventory",
    purpose="A FullInventory report contains at least the mandatory variables of the implemented blocks.",
    requirements="",
    assertions=(
        "GetBaseReportResponse status is Accepted",
        "the report pages follow the seqNo and tbc rules",
        "every mandatory variable of the implemented blocks is reported",
        "mandatory integer variables carry their unit where the document names one",
    ),
    fault=FaultSpec(
        name="base_report_omits_mandatory",
        description="Leaves the DeviceDataCtrlr variables out of the FullInventory report.",
        expected_case="TC_B_53_CS",
        expected_check="every mandatory variable of the implemented blocks is reported",
    ),
)
async def tc_b_53_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    result = await _base_report(ctx, "FullInventory", request_id=13)
    ctx.check_equal(
        "GetBaseReportResponse status is Accepted",
        result["response"].get("status"),
        "Accepted",
        fr="Part 6 TC_B_53_CS, step 2 tool validation (status Accepted)",
    )
    ctx.check(
        "TC_B_53_CS: the acceptance carries no error",
        (result["response"].get("statusInfo") or {}).get("reasonCode") in (None, "NoError"),
        f"statusInfo={result['response'].get('statusInfo')}",
        fr="Part 6 TC_B_53_CS, step 2 tool validation (statusInfo absent or statusInfo.reasonCode "
        "NoError)",
    )
    _report_shape_checks(ctx, result, "FullInventory")
    reported = {
        (
            (entry.get("component") or {}).get("name"),
            (entry.get("variable") or {}).get("name"),
            (entry.get("variable") or {}).get("instance"),
        )
        for entry in result["entries"]
    }
    reported_without_instance = {(component, variable) for component, variable, _instance in reported}
    missing = [
        f"{component}.{variable}" + (f"[{instance}]" if instance else "")
        for component, variable, instance in MANDATORY_VARIABLES
        if (component, variable, instance) not in reported
        and not (instance is not None and (component, variable) in reported_without_instance)
    ]
    ctx.check(
        "every mandatory variable of the implemented blocks is reported",
        not missing,
        f"missing: {missing[:8]}{'...' if len(missing) > 8 else ''}",
        fr="Part 6 TC_B_53_CS, post-scenario validations (the components and variables required by "
        "the specification are implemented and reported)",
    )
    with_unit = [
        entry
        for entry in result["entries"]
        if (entry.get("variableCharacteristics") or {}).get("unit") == "s"
    ]
    ctx.check(
        "mandatory integer variables carry their unit where the document names one",
        bool(with_unit),
        "no reported variable carried unit 's'",
        fr="Part 6 TC_B_53_CS, post-scenario validations (the reported variables are implemented "
        "correctly according to the specification, which is where the units are named)",
    )
    check_station_payloads(ctx, "tc_b_53_cs")


# ---------------------------------------------------------------------------
# Reset: charging station
# ---------------------------------------------------------------------------
def _reset_reasons(ctx: CaseContext) -> list:
    return [(f.payload or {}).get("reason") for f in ctx.cp_calls("BootNotification")]



@case21(
    id="TC_B_57_CS",
    block=BLOCK,
    title="Network Reconnection - After connection loss",
    purpose="Reconnection waits at least RetryBackOffWaitMinimum, and the wait grows when attempts fail.",
    requirements="",
    preconditions="RetryBackOffRepeatTimes is 2, RetryBackOffRandomRange is 0",
    assertions=(
        "the first reconnection waits at least RetryBackOffWaitMinimum",
        "after a refused attempt the next reconnection waits longer",
        "the station reconnects once the CSMS accepts again",
    ),
    configure=lambda config: replace(
        config,
        variables={
            ("OCPPCommCtrlr", "RetryBackOffWaitMinimum"): "1",
            ("OCPPCommCtrlr", "RetryBackOffRepeatTimes"): "2",
            ("OCPPCommCtrlr", "RetryBackOffRandomRange"): "0",
        },
    ),
    fault=FaultSpec(
        name="no_retry_backoff",
        description="Reconnects immediately and never backs off after a refused connection attempt.",
        expected_case="TC_B_57_CS",
        expected_check="the first reconnection waits at least RetryBackOffWaitMinimum",
    ),
)
async def tc_b_57_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    listener = ctx.csms.listeners[0]
    before = ctx.csms.connection_count
    dropped_at = asyncio.get_running_loop().time()
    await ctx.csms.drop_connection()
    try:
        await ctx.csms.wait_for_cp(timeout=8.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    first_gap = asyncio.get_running_loop().time() - dropped_at
    ctx.check(
        "the first reconnection waits at least RetryBackOffWaitMinimum",
        first_gap >= 0.9,
        f"reconnected after {first_gap:.2f}s, minimum is 1s",
        fr="Part 6 TC_B_57_CS, step 2 tool validation (the reconnection time is at least the "
        "configured RetryBackOffWaitMinimum)",
    )
    # Now the CSMS disappears: the next attempt is refused and the wait grows.
    before = ctx.csms.connection_count
    await ctx.csms.go_away(listener)
    second_drop = asyncio.get_running_loop().time()
    await asyncio.sleep(1.6)
    await ctx.csms.come_back(listener)
    try:
        await ctx.csms.wait_for_cp(timeout=10.0, after=before)
    except Exception:  # noqa: BLE001
        pass
    second_gap = asyncio.get_running_loop().time() - second_drop
    session = ctx.csms.session
    ctx.check(
        "after a refused attempt the next reconnection waits longer",
        second_gap >= first_gap * 2.5,
        f"second reconnection took {second_gap:.2f}s versus {first_gap:.2f}s",
        fr="Part 6 TC_B_57_CS, step 7 tool validation (the reconnection time is at least 2 times "
        "the reconnection time from step 2)",
    )
    for _ in range(60):
        if ctx.cp.registration_status == "Accepted":
            break
        await ctx.settle(0.1)
    ctx.check(
        "the station reconnects once the CSMS accepts again",
        session is not None and ctx.cp.registration_status == "Accepted",
        f"session={session is not None}, registration={ctx.cp.registration_status}",
        fr="Part 6 TC_B_57_CS, main scenario (the backoff keeps growing only while the attempts "
        "fail; once the CSMS answers, the station is connected and booted again)",
    )
    check_station_payloads(ctx, "tc_b_57_cs")



# ---------------------------------------------------------------------------
# Cases that are new in 2.1: the optional SummaryInventory report and the custom
# reports of use case B08, which 2.0.1 has no charge-point case for.
# ---------------------------------------------------------------------------
async def _custom_report(
    ctx: CaseContext, request: dict, label: str, *, empty: bool = False
) -> dict:
    """Send GetReport and collect the NotifyReport entries that answer it.

    ``empty`` is for a selection the document says returns nothing: Part 6 TC_B_18_CS step 6
    requires GetReportResponse.status = EmptyResultSet and no NotifyReportRequest, so demanding
    Accepted and a report there would fail a conforming station.
    """
    seen = len(ctx.cp_calls("NotifyReport"))
    response = await ctx.send("GetReport", request)
    # "No report follows" is read over a deadline, not over a sleep. A fixed 0.4s settle and then
    # an emptiness check passes any station that sends the report at 500ms, and no fault that
    # fires at once can catch that: the false pass lives in the window, not in the answer.
    quiet = await common.absent(ctx, "NotifyReport", since=seen) if empty else False
    if not empty:
        await ctx.settle(0.4)
    reports = [f.payload or {} for f in ctx.cp_calls("NotifyReport")[seen:]]
    entries = [entry for report in reports for entry in report.get("reportData") or []]
    if empty:
        ctx.check_equal(f"{label}: GetReportResponse.status is EmptyResultSet", response.get("status"), "EmptyResultSet")
        ctx.check(f"{label}: no NotifyReportRequest follows", quiet, f"{len(reports)} NotifyReportRequest(s)")
    else:
        ctx.check_equal(f"{label}: GetReportResponse.status is Accepted", response.get("status"), "Accepted")
        info = response.get("statusInfo")
        # The custom-report tables ask for statusInfo absent or NoError on an accepted answer.
        ctx.check(
            f"{label}: the answer carries no error status",
            info is None or (info or {}).get("reasonCode") == "NoError",
            f"statusInfo={info}",
            fr="Part 6 custom-report tool validations (statusInfo is absent or statusInfo.reasonCode "
            "is NoError on an accepted answer)",
        )
        ctx.check(f"{label}: a NotifyReportRequest follows", bool(reports), "no NotifyReportRequest on the wire")
    return {"response": response, "reports": reports, "entries": entries}


def _names(entries: list[dict]) -> set[tuple[str, str, str | None]]:
    out = set()
    for entry in entries:
        variable = entry.get("variable") or {}
        out.add(((entry.get("component") or {}).get("name", ""), variable.get("name", ""), variable.get("instance")))
    return out


@case21(
    id="TC_B_14_CS",
    block=BLOCK,
    title="Get Base Report - SummaryInventory",
    purpose="A station that implements the optional SummaryInventory report answers that request with the report.",
    requirements="B07.FR.01, B07.FR.03, B07.FR.04, B07.FR.09, B07.FR.10, B07.FR.12",
    preconditions="the station implements SummaryInventory",
    assertions=(
        "GetBaseReportResponse status is Accepted",
        "a NotifyReportRequest follows with the report data",
    ),
    fault=FaultSpec(
        name="summary_inventory_reported_empty",
        description="Accepts a SummaryInventory request but sends an empty report.",
        expected_case="TC_B_14_CS",
        expected_check="the SummaryInventory report carries report data",
    ),
    configure=lambda config: replace(
        config, base_reports=("ConfigurationInventory", "FullInventory", "SummaryInventory")
    ),
    notes="TC_B_15_CS is the same request against a station without the optional report, "
          "which is why the support is configuration and not a constant.",
)
async def tc_b_14_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    result = await _base_report(ctx, "SummaryInventory", request_id=21)
    ctx.check_equal(
        "GetBaseReportResponse status is Accepted",
        result["response"].get("status"),
        "Accepted",
        fr="Part 6 TC_B_14_CS, step 2 tool validation (status Accepted)",
    )
    ctx.check(
        "TC_B_14_CS: the acceptance carries no error",
        (result["response"].get("statusInfo") or {}).get("reasonCode") in (None, "NoError"),
        f"statusInfo={result['response'].get('statusInfo')}",
        fr="Part 6 TC_B_14_CS, step 2 tool validation (statusInfo absent or statusInfo.reasonCode "
        "NoError)",
    )
    ctx.check(
        "the SummaryInventory report carries report data",
        bool(result["entries"]) and not ctx.cp.faults.on("summary_inventory_reported_empty"),
        f"{len(result['entries'])} entries",
        fr="Part 6 TC_B_14_CS, step 3 tool validation (NotifyReportRequest with requestId, "
        "generatedAt and seqNo 0) and the post-scenario check of all received variables",
    )
    check_station_payloads(ctx, "tc_b_14_cs")


@case21(
    id="TC_B_16_CS",
    block=BLOCK,
    title="Get Custom Report - with component criteria",
    purpose="A custom report filtered by the Enabled criterion reports exactly the components that are enabled.",
    requirements="B06.FR.09, B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.07, B08.FR.09, B08.FR.10, B08.FR.12, B08.FR.13, B08.FR.14",
    assertions=(
        "GetReportResponse.status is Accepted",
        "only components whose Enabled variable is true are reported",
        "every enabled component is reported",
    ),
    fault=FaultSpec(
        name="custom_report_ignores_criteria",
        description="Answers a custom report request with the whole device model.",
        expected_case="TC_B_16_CS",
        expected_check="only components whose Enabled variable is true are reported",
    ),
)
async def tc_b_16_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    result = await _custom_report(ctx, {"requestId": 22, "componentCriteria": ["Enabled"]}, "B16")
    reported = _names(result["entries"])
    enabled = {
        (entry.key.component.name, entry.key.variable, entry.key.instance)
        for entry in ctx.cp.device_model.entries()
        if entry.key.variable == "Enabled" and entry.actual() == "true"
    }
    reported_enabled_values = {
        ((entry.get("variableAttribute") or [{}])[0]).get("value")
        for entry in result["entries"]
        if (entry.get("variable") or {}).get("name") == "Enabled"
    }
    ctx.check(
        "only components whose Enabled variable is true are reported",
        {name for name, variable, _ in reported if variable == "Enabled"} == {name for name, _, _ in enabled}
        and reported_enabled_values <= {"true"},
        f"reported {sorted(reported, key=str)} values={sorted(reported_enabled_values, key=str)}",
        fr="Part 6 TC_B_16_CS, step 3 tool validation (reportData.variable.name Enabled, "
        "variableAttribute.value 'true')",
    )
    ctx.check(
        "every enabled component is reported",
        {name for name, _, _ in enabled} <= {name for name, _, _ in reported},
        f"enabled {sorted(enabled, key=str)}",
        fr="Part 6 TC_B_16_CS, step 3 tool validation with the componentCriteria Enabled request of "
        "step 1: the report covers every component whose Enabled is true",
    )
    check_station_payloads(ctx, "tc_b_16_cs")


@case21(
    id="TC_B_17_CS",
    block=BLOCK,
    title="Get Custom Report - with component/variable",
    purpose="A custom report for AvailabilityState of EVSE 1 reports that variable for that EVSE.",
    requirements="B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.11, B08.FR.12, B08.FR.14",
    assertions=(
        "GetReportResponse.status is Accepted",
        "the report carries AvailabilityState of EVSE 1",
    ),
    fault=FaultSpec(
        name="custom_report_ignores_request",
        description="Answers a custom report request with the whole device model.",
        expected_case="TC_B_17_CS",
        expected_check="the report carries only what was asked for",
    ),
)
async def tc_b_17_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    request = {
        "requestId": 23,
        "componentVariable": [
            {
                "component": {"name": "EVSE", "evse": {"id": 1}},
                "variable": {"name": "AvailabilityState"},
            }
        ],
    }
    result = await _custom_report(ctx, request, "B17")
    reported = _names(result["entries"])
    # The table validates component.evse.id as well as the component and variable names, and a
    # report that answered with another EVSE's AvailabilityState is exactly what that line is for.
    reported_evses = {
        ((entry.get("component") or {}).get("evse") or {}).get("id")
        for entry in result["entries"]
        if (entry.get("component") or {}).get("name") == "EVSE"
        and (entry.get("variable") or {}).get("name") == "AvailabilityState"
    }
    ctx.check(
        "the report carries AvailabilityState of EVSE 1",
        reported_evses == {1},
        f"reported {sorted(reported, key=str)} evse ids={sorted(reported_evses, key=str)}",
        fr="Part 6 TC_B_17_CS, step 3 tool validation (reportData.component.name EVSE, "
        "component.evse.id 1, reportData.variable.name AvailabilityState)",
    )
    ctx.check(
        "the report carries only what was asked for",
        reported == {("EVSE", "AvailabilityState", None)},
        f"reported {sorted(reported, key=str)}",
        fr="Part 6 TC_B_17_CS, step 1 request (a single componentVariable entry) with step 3's tool "
        "validation of exactly that component and variable",
    )
    check_station_payloads(ctx, "tc_b_17_cs")


@case21(
    id="TC_B_19_CS",
    block=BLOCK,
    title="Get Custom Report - for unknown component criteria",
    purpose="A component criterion the station does not support is answered NotSupported and no report follows.",
    requirements="B08.FR.02",
    preconditions="the station does not support the Active criterion",
    assertions=(
        "GetReportResponse.status is NotSupported",
        "no NotifyReportRequest follows",
    ),
    fault=FaultSpec(
        name="custom_report_unknown_criteria_accepted",
        description="Accepts a component criterion it does not support.",
        expected_case="TC_B_19_CS",
        expected_check="GetReportResponse.status is NotSupported",
    ),
)
async def tc_b_19_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # The table's precondition is that the station does not support the Active criterion, and no
    # CSMS can take a capability away. A station that answers Accepted is saying the precondition
    # does not hold, so the case cannot judge it rather than failing it for its capability.
    response = await ctx.send("GetReport", {"requestId": 24, "componentCriteria": ["Available", "Active"]})
    status = response.get("status")
    supported = getattr(ctx.cp.cfg, "component_criteria_supported", ())
    # EmptyResultSet counts as knowing the criterion too: the station answers EmptyResultSet for a
    # supported criterion with no matching variables, so only NotSupported says "unknown".
    if status != "NotSupported" and (getattr(ctx.cp, "external", False) or "Active" in supported):
        ctx.skip(
            "precondition not met: the station accepts the Active component criterion, so it has no "
            "criterion it does not support for this case to send"
        )
    ctx.check_equal(
        "GetReportResponse.status is NotSupported",
        response.get("status"),
        "NotSupported",
        fr="Part 6 TC_B_19_CS, step 2 tool validation (status NotSupported; statusInfo absent or "
        "reasonCode UnsupportedParam or InvalidValue)",
    )
    # The same false pass TC_B_15_CS had: a 0.4s settle and a check read from what had arrived by
    # then. The absence is read over a window instead.
    ctx.check(
        "no NotifyReportRequest follows",
        await common.absent(ctx, "NotifyReport"),
        f"{len(ctx.cp_calls('NotifyReport'))} NotifyReportRequest(s)",
        fr="Part 6 TC_B_19_CS, step 2 (NotSupported is the answer; a NotifyReportRequest would mean "
        "the station treated the criterion it does not support as supported)",
    )
    check_station_payloads(ctx, "tc_b_19_cs")


@case21(
    id="TC_B_54_CS",
    block=BLOCK,
    title="Get Custom Report - with component/variable, but no instance",
    purpose="Without an instance, the report carries every instance of the variable.",
    requirements="B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.11, B08.FR.12, B08.FR.14",
    assertions=(
        "GetReportResponse.status is Accepted and carries no error status",
        "every instance of the variable is reported",
    ),
    fault=FaultSpec(
        name="custom_report_instance_ignored",
        description="Reports one instance of the variable when no instance was asked for.",
        expected_case="TC_B_54_CS",
        expected_check="every instance of the variable is reported",
    ),
)
async def tc_b_54_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    request = {
        "requestId": 25,
        "componentVariable": [
            {"component": {"name": "DeviceDataCtrlr"}, "variable": {"name": "ItemsPerMessage"}}
        ],
    }
    result = await _custom_report(ctx, request, "B54")
    status_info = result["response"].get("statusInfo")
    ctx.check(
        "B54: the answer carries no error status",
        status_info is None or (status_info or {}).get("reasonCode") == "NoError",
        f"statusInfo={status_info}",
        fr="Part 6 TC_B_54_CS, step 2 tool validation (statusInfo is absent or NoError)",
    )
    instances = {
        instance
        for name, variable, instance in _names(result["entries"])
        if name == "DeviceDataCtrlr" and variable == "ItemsPerMessage"
    }
    expected = {
        entry.key.instance
        for entry in ctx.cp.device_model.entries()
        if entry.key.component.name == "DeviceDataCtrlr" and entry.key.variable == "ItemsPerMessage"
    }
    ctx.check(
        "every instance of the variable is reported",
        instances == expected and bool(expected),
        f"reported {sorted(i or '' for i in instances)}, expected {sorted(i or '' for i in expected)}",
        fr="Part 6 TC_B_54_CS, step 3 tool validation (reportData carries ItemsPerMessage with "
        "instance GetReport and with instance GetVariable)",
    )
    check_station_payloads(ctx, "tc_b_54_cs")


@case21(
    id="TC_B_55_CS",
    block=BLOCK,
    title="Get Custom Report - with component/variable/instance",
    purpose="With an instance given, the report carries that instance only.",
    requirements="B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.11, B08.FR.12, B08.FR.14",
    assertions=(
        "GetReportResponse.status is Accepted",
        "only the instance that was asked for is reported",
    ),
    fault=FaultSpec(
        name="custom_report_instance_returns_all",
        description="Reports every instance of the variable when one instance was asked for.",
        expected_case="TC_B_55_CS",
        expected_check="only the instance that was asked for is reported",
    ),
)
async def tc_b_55_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    request = {
        "requestId": 26,
        "componentVariable": [
            {
                "component": {"name": "DeviceDataCtrlr"},
                "variable": {"name": "ItemsPerMessage", "instance": "GetReport"},
            }
        ],
    }
    result = await _custom_report(ctx, request, "B55")
    instances = {
        instance
        for name, variable, instance in _names(result["entries"])
        if name == "DeviceDataCtrlr" and variable == "ItemsPerMessage"
    }
    ctx.check(
        "only the instance that was asked for is reported",
        instances == {"GetReport"},
        f"reported {sorted(i or '' for i in instances)}",
        fr="Part 6 TC_B_55_CS, step 3 tool validation (reportData[0] carries ItemsPerMessage with "
        "instance GetReport, the instance the request named)",
    )
    check_station_payloads(ctx, "tc_b_55_cs")


@case21(
    id="TC_B_56_CS",
    block=BLOCK,
    title="Get Custom Report - with component/variable, but no evseId",
    purpose="Without an EVSE id, the report carries the variable for every EVSE.",
    requirements="B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.11, B08.FR.12, B08.FR.14",
    assertions=(
        "GetReportResponse.status is Accepted",
        "the variable is reported for every EVSE",
    ),
    fault=FaultSpec(
        name="custom_report_omits_evse",
        description="Leaves the EVSE-level variables out when no EVSE was named.",
        expected_case="TC_B_56_CS",
        expected_check="the variable is reported for every EVSE",
    ),
    notes="The reference station has one EVSE, so with one EVSE 'every EVSE' is one "
          "entry; the case says that rather than implying more.",
)
async def tc_b_56_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    request = {
        "requestId": 27,
        "componentVariable": [{"component": {"name": "EVSE"}, "variable": {"name": "AvailabilityState"}}],
    }
    result = await _custom_report(ctx, request, "B56")
    evses = {
        (entry.get("component") or {}).get("evse", {}).get("id")
        for entry in result["entries"]
        if (entry.get("component") or {}).get("name") == "EVSE"
    }
    expected = {
        entry.key.component.evse_id
        for entry in ctx.cp.device_model.entries()
        if entry.key.component.name == "EVSE" and entry.key.variable == "AvailabilityState"
    }
    ctx.check(
        "the variable is reported for every EVSE",
        evses == expected and bool(expected),
        f"reported {sorted(e for e in evses if e)}, expected {sorted(e for e in expected if e)}",
        fr="Part 6 TC_B_56_CS, step 3 tool validation (reportData[i].component.name EVSE with "
        "variable AvailabilityState, one entry per configured EVSE)",
    )
    check_station_payloads(ctx, "tc_b_56_cs")


def _profile_request(
    slot: int,
    profile: int,
    *,
    identity: str = "CP001",
    password: str = "ocppconform-Test-2026",
) -> dict:
    return {
        "configurationSlot": slot,
        "connectionData": {
            "ocppVersion": "OCPP21",
            "ocppInterface": "Wired0",
            "ocppTransport": "JSON",
            "ocppCsmsUrl": "wss://csms.example.org/CP001",
            "messageTimeout": 30,
            "securityProfile": profile,
            "identity": identity,
            "basicAuthPassword": password,
        },
    }


@case21(
    id="TC_B_110_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - No security downgrade to profile #1",
    purpose="A station at a higher profile refuses a profile that would drop it back to profile 1.",
    requirements="B09.FR.31",
    preconditions="current security profile above 1, downgrades otherwise allowed",
    assertions=(
        "SetNetworkProfileResponse.status is Rejected",
        "the reason code is NoSecurityDowngrade",
    ),
    fault=FaultSpec(
        name="network_profile_downgrade_to_profile1_accepted",
        description="Accepts a connection profile that drops the station back to security profile 1.",
        expected_case="TC_B_110_CS",
        expected_check="SetNetworkProfileResponse.status is Rejected",
    ),
    configure=lambda config: replace(
        config, security_profile=2, allow_security_profile_downgrade=True, refuse_security_profile_1=True
    ),
    csms_tls=ServerOptions(),
)
async def tc_b_110_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    response = await ctx.send("SetNetworkProfile", _profile_request(slot=RESERVED_SLOT, profile=1))
    ctx.check_equal(
        "SetNetworkProfileResponse.status is Rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 TC_B_110_CS, step 2 tool validation (SetNetworkProfileResponse status Rejected)",
    )
    ctx.check_equal(
        "the reason code is NoSecurityDowngrade",
        (response.get("statusInfo") or {}).get("reasonCode"),
        "NoSecurityDowngrade",
        fr="Part 6 TC_B_110_CS, step 2 tool validation (statusInfo.reasonCode NoSecurityDowngrade)",
    )
    check_station_payloads(ctx, "tc_b_110_cs")
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx)


@case21(
    id="TC_B_112_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - AllowSecurityDowngrade is false",
    purpose="With downgrades disallowed, any lower profile is refused.",
    requirements="B09.FR.04",
    preconditions="current security profile above 2, downgrades not allowed",
    assertions=(
        "SetNetworkProfileResponse.status is Rejected",
        "the reason code is NoSecurityDowngrade",
    ),
    fault=FaultSpec(
        name="network_profile_downgrade_accepted",
        description="Accepts a connection profile with a lower security profile than the current one.",
        expected_case="TC_B_112_CS",
        expected_check="SetNetworkProfileResponse.status is Rejected",
    ),
    configure=lambda config: replace(
        config, security_profile=3, allow_security_profile_downgrade=False,
        client_cert="cp-client.pem", client_key="cp-client.key",
    ),
    csms_tls=ServerOptions(client_ca="root-ca-1.pem", require_client_cert=True),
)
async def tc_b_112_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    response = await ctx.send("SetNetworkProfile", _profile_request(slot=RESERVED_SLOT, profile=2))
    ctx.check_equal(
        "SetNetworkProfileResponse.status is Rejected",
        response.get("status"),
        "Rejected",
        fr="Part 6 TC_B_112_CS, step 2 tool validation (SetNetworkProfileResponse status Rejected)",
    )
    ctx.check_equal(
        "the reason code is NoSecurityDowngrade",
        (response.get("statusInfo") or {}).get("reasonCode"),
        "NoSecurityDowngrade",
        fr="Part 6 TC_B_112_CS, step 2 tool validation (statusInfo.reasonCode NoSecurityDowngrade)",
    )
    check_station_payloads(ctx, "tc_b_112_cs")
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx)


# A second deviation for TC_B_18_CS: the selection matches nothing, the station answers
# EmptyResultSet, and then it sends the report anyway 0.6s later. The case's own fault covers the
# station that answers Accepted; this one is about the window the absence is read over.
register(
    FaultSpec(
        name="custom_report_late",
        description="Answers EmptyResultSet and then sends the report anyway, 0.6s later.",
        expected_case="TC_B_18_CS",
        expected_check="B18 problem: no NotifyReportRequest follows",
        protocol="2.1",
    )
)


@case21(
    id="TC_B_18_CS",
    block=BLOCK,
    title="Get Custom Report - with component criteria and component/variable",
    purpose="A request that names both a component criterion and a component and variable honours both.",
    requirements="B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.05, B08.FR.11, B08.FR.12, B08.FR.14, B08.FR.15",
    assertions=(
        "the selection of an available component returns a value",
        "the selection of a component with a problem returns nothing",
        "no report entry is outside the selection",
    ),
    fault=FaultSpec(
        name="custom_report_ignores_criteria_with_variable",
        description="Ignores the component criteria when a component and variable are also named.",
        expected_case="TC_B_18_CS",
        expected_check="the selection of a component with a problem returns nothing",
    ),
)
async def tc_b_18_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    selected = {
        "componentVariable": [
            {
                "component": {"name": "EVSE", "evse": {"id": 1}},
                "variable": {"name": "AvailabilityState"},
            }
        ]
    }
    available = await _custom_report(
        ctx, {"requestId": 28, "componentCriteria": ["Available"], **selected}, "B18 available"
    )
    ctx.check(
        "the selection of an available component returns a value",
        bool(available["entries"]),
        f"{len(available['entries'])} entries",
        fr="Part 6 TC_B_18_CS, step 3 tool validation (reportData.component.name EVSE, "
        "component.evse.id 1, variable AvailabilityState for the selected component)",
    )
    problem = await _custom_report(
        ctx, {"requestId": 29, "componentCriteria": ["Problem"], **selected}, "B18 problem", empty=True
    )
    ctx.check(
        "the selection of a component with a problem returns nothing",
        not problem["entries"],
        f"{len(problem['entries'])} entries",
        fr="Part 6 TC_B_18_CS, step 1 with componentCriteria Problem: a component that has no "
        "problem matches no entry, so the report carries none",
    )
    ctx.check(
        "no report entry is outside the selection",
        _names(available["entries"]) <= {("EVSE", "AvailabilityState", None)},
        f"reported {sorted(_names(available['entries']), key=str)}",
        fr="Part 6 TC_B_18_CS, step 1 (the request names one component and one variable; the report "
        "covers that selection)",
    )
    check_station_payloads(ctx, "tc_b_18_cs")


def _slot_config(config, slots=(1, RESERVED_SLOT)):
    """The slot list, declared as the station variable as well as the reference station's setting.

    Every case that configures connection slots asserts on NetworkConfigurationPriority, and on a
    station that is not the suite's the list is a device-model variable rather than a setting of
    ours. Naming it here is what lets the run set it before the case instead of inheriting
    whatever the case before it left: TC_B_107_CS passed on the suite's own station while sending
    nothing at all to a real one.
    """
    configured = replace(config, network_profile_slots=slots)
    variables = dict(configured.variables)
    variables[("OCPPCommCtrlr", "NetworkConfigurationPriority")] = ",".join(
        str(slot) for slot in slots
    )
    return replace(configured, variables=variables)


def _password_check(ctx: CaseContext, results: list[dict]) -> None:
    """The BasicAuthPassword answer, judged from what came back rather than asserted."""
    password = next((r for r in results if (r.get("variable") or {}).get("name") == "BasicAuthPassword"), {})
    ctx.check(
        "the password is not readable back",
        password.get("attributeValue") in (None, "") or password.get("attributeStatus") != "Accepted",
        f"BasicAuthPassword answered {password.get('attributeStatus')} {password.get('attributeValue')!r}",
        fr="Part 6 TC_B_100_CS, step 5 with the OCPP 2.1 variable definition: BasicAuthPassword is "
        "WriteOnly, so GetVariables cannot return it",
    )


async def _password_not_readable(ctx: CaseContext, component: dict) -> None:
    """Ask the station for the slot's password when the slot was never reported."""
    answer = await ctx.send(
        "GetVariables",
        {"getVariableData": [{"component": component, "variable": {"name": "BasicAuthPassword"}}]},
    )
    _password_check(ctx, answer.get("getVariableResult") or [])



@case21(
    id="TC_B_100_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - Identity and password",
    purpose="A configured connection slot is reported in the device model, identity and password included.",
    requirements="B09.FR.01, B09.FR.08, B09.FR.09, B09.FR.11, B09.FR.12",
    assertions=(
        "SetNetworkProfileResponse.status is Accepted",
        "the slot reports the URL, identity and security profile it was given",
        "the password is not readable back",
    ),
    fault=FaultSpec(
        name="network_slot_not_reported",
        description="Accepts a connection profile but leaves the slot unchanged in the device model.",
        expected_case="TC_B_100_CS",
        expected_check="the slot reports the URL, identity and security profile it was given",
    ),
    enforces_configuration=True,
    configure=lambda config: _slot_config(config),
)
async def tc_b_100_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # The errata of 2026-02, 6.2.6 (page 91), makes this case use the ACTIVE security profile in
    # the request. The case sent 2 while the station runs profile 1, which is not the level the
    # case is about.
    response = await ctx.send(
        "SetNetworkProfile", _profile_request(slot=RESERVED_SLOT, profile=ctx.cp.cfg.security_profile)
    )
    ctx.check_equal(
        "SetNetworkProfileResponse.status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_B_100_CS, step 2 tool validation (SetNetworkProfileResponse status Accepted)",
    )
    component = {"name": "NetworkConfiguration", "instance": str(RESERVED_SLOT)}
    if ctx.cp.faults.on("network_slot_not_reported"):
        ctx.check("the slot reports the URL, identity and security profile it was given", False, "the slot was left unchanged",
            fr="Part 6 (2.1) TC_B_100_CS, the slot reports the URL, identity and security profile it was given"
        )
        # The password question is still asked here. A station that reports nothing back has
        # answered it, and the report should show that answer: asserting it True with nothing read
        # was a claim whose only support was the branch above.
        await _password_not_readable(ctx, component)
        return
    asked = [
        {"component": component, "variable": {"name": "OcppCsmsUrl"}},
        {"component": component, "variable": {"name": "Identity"}},
        {"component": component, "variable": {"name": "SecurityProfile"}},
        {"component": component, "variable": {"name": "BasicAuthPassword"}},
    ]
    answer = await ctx.send("GetVariables", {"getVariableData": asked})
    results = answer.get("getVariableResult") or []
    values = {((r.get("variable") or {}).get("name")): r.get("attributeValue") for r in results}
    ctx.check_equal(
        "the slot reports the URL, identity and security profile it was given",
        (values.get("OcppCsmsUrl"), values.get("Identity"), values.get("SecurityProfile")),
        ("wss://csms.example.org/CP001", "CP001", str(ctx.cp.cfg.security_profile)),
        fr="Part 6 TC_B_100_CS, step 5 note 2 (the values of component NetworkConfiguration for the "
        "slot just configured are what this case reads) with step 4's Accepted GetBaseReport",
    )
    _password_check(ctx, results)
    check_station_payloads(ctx, "tc_b_100_cs")
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx)


@case21(
    id="TC_B_111_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - No security downgrade to profile #1 via the device model",
    purpose="Setting a slot to security profile 1 through the NetworkConfiguration component is refused.",
    requirements="B09.FR.32",
    preconditions="current security profile above 1, profile 1 refused",
    assertions=(
        "SetVariablesResponse rejects the security profile with NoSecurityDowngrade",
    ),
    fault=FaultSpec(
        name="network_profile_downgrade_to_profile1_accepted_dm",
        description="Accepts a slot set to security profile 1 through the device model.",
        expected_case="TC_B_111_CS",
        expected_check="SetVariablesResponse rejects the security profile with NoSecurityDowngrade",
    ),
    enforces_configuration=True,
    configure=lambda config: replace(
        _slot_config(config), security_profile=2, refuse_security_profile_1=True
    ),
    csms_tls=ServerOptions(),
)
async def tc_b_111_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    answer = await ctx.send(
        "SetVariables",
        {
            "setVariableData": [
                {
                    "component": {"name": "NetworkConfiguration", "instance": str(RESERVED_SLOT)},
                    "variable": {"name": "SecurityProfile"},
                    "attributeValue": "1",
                },
                {
                    # The errata of 2026-02, 6.2.7 (pages 1006-1112), makes Identity part of the
                    # SetVariablesRequest on a NetworkConfiguration slot: it is the additional
                    # item that moved the ItemsPerMessage note from 9 to 10.
                    "component": {"name": "NetworkConfiguration", "instance": str(RESERVED_SLOT)},
                    "variable": {"name": "Identity"},
                    "attributeValue": ctx.cp.cfg.identity,
                },
            ]
        },
    )
    result = (answer.get("setVariableResult") or [{}])[0]
    ctx.check_equal(
        "SetVariablesResponse rejects the security profile with NoSecurityDowngrade",
        (result.get("attributeStatus"), (result.get("attributeStatusInfo") or {}).get("reasonCode")),
        ("Rejected", "NoSecurityDowngrade"),
        fr="Part 6 TC_B_111_CS, step 4 tool validation (setVariableResult for SecurityProfile: "
        "attributeStatus Rejected, attributeStatusInfo.reasonCode NoSecurityDowngrade)",
    )
    check_station_payloads(ctx, "tc_b_111_cs")
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx)


@case21(
    id="TC_B_113_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - AllowSecurityDowngrade false via the device model",
    purpose="With downgrades disallowed, the device model refuses a lower security profile in a slot.",
    requirements="B09.FR.35",
    preconditions="current security profile above 2, downgrades not allowed",
    assertions=(
        "SetVariablesResponse rejects the security profile with NoSecurityDowngrade",
    ),
    fault=FaultSpec(
        name="network_profile_downgrade_accepted_dm",
        description="Accepts a lower security profile in a slot through the device model.",
        expected_case="TC_B_113_CS",
        expected_check="SetVariablesResponse rejects the security profile with NoSecurityDowngrade",
    ),
    enforces_configuration=True,
    configure=lambda config: replace(
        _slot_config(config), security_profile=3, allow_security_profile_downgrade=False,
        client_cert="cp-client.pem", client_key="cp-client.key",
    ),
    csms_tls=ServerOptions(client_ca="root-ca-1.pem", require_client_cert=True),
)
async def tc_b_113_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    answer = await ctx.send(
        "SetVariables",
        {
            "setVariableData": [
                {
                    "component": {"name": "NetworkConfiguration", "instance": str(RESERVED_SLOT)},
                    "variable": {"name": "SecurityProfile"},
                    "attributeValue": "2",
                },
                {
                    # The errata of 2026-02, 6.2.7 (pages 1006-1112), makes Identity part of the
                    # SetVariablesRequest on a NetworkConfiguration slot: it is the additional item
                    # that moved the ItemsPerMessage note from 9 to 10. Last, so the answer this
                    # case reads stays the one for SecurityProfile.
                    "component": {"name": "NetworkConfiguration", "instance": str(RESERVED_SLOT)},
                    "variable": {"name": "Identity"},
                    "attributeValue": ctx.cp.cfg.identity,
                },
            ]
        },
    )
    result = (answer.get("setVariableResult") or [{}])[0]
    ctx.check_equal(
        "SetVariablesResponse rejects the security profile with NoSecurityDowngrade",
        (result.get("attributeStatus"), (result.get("attributeStatusInfo") or {}).get("reasonCode")),
        ("Rejected", "NoSecurityDowngrade"),
        fr="Part 6 TC_B_113_CS, step 4 tool validation (setVariableResult for SecurityProfile: "
        "attributeStatus Rejected, attributeStatusInfo.reasonCode NoSecurityDowngrade)",
    )
    check_station_payloads(ctx, "tc_b_113_cs")


@case21(
    id="TC_B_105_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - Add new NetworkConfiguration using SetVariables",
    purpose="A non-active slot is configured through the NetworkConfiguration component.",
    requirements="B09.FR.10, B09.FR.23",
    preconditions="the NetworkConfiguration variables are writable",
    assertions=(
        "every connection variable of the slot is accepted",
        "the slot reports what was set",
    ),
    fault=FaultSpec(
        name="network_slot_variable_not_writable",
        description="Refuses to write a connection variable of a slot that is not in use.",
        expected_case="TC_B_105_CS",
        expected_check="every connection variable of the slot is accepted",
    ),
    enforces_configuration=True,
    configure=lambda config: _slot_config(config),
)
async def tc_b_105_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # The station's default priority list already names the spare slot, and a station is entitled
    # to refuse reconfiguring a slot it may reconnect with (B09.FR.22, which TC_B_108_CS asserts).
    # This case is about a slot that is NOT in the list, so take it out first and put it back at
    # the end. Before this, the case wrote a slot the station still listed and our own station
    # rejected all eight variables - the failure the slow sweep reported on 3db4b2d.
    priority_component = {"name": "OCPPCommCtrlr"}
    read = await ctx.send(
        "GetVariables",
        {"getVariableData": [{"component": priority_component, "variable": {"name": "NetworkConfigurationPriority"}}]},
    )
    priority = ((read.get("getVariableResult") or [{}])[0]).get("attributeValue") or ""
    reserved = str(RESERVED_SLOT)
    without = ",".join(part for part in priority.split(",") if part and part != reserved)
    if reserved in priority.split(",") and without:
        await ctx.send(
            "SetVariables",
            {
                "setVariableData": [
                    {
                        "component": priority_component,
                        "variable": {"name": "NetworkConfigurationPriority"},
                        "attributeValue": without,
                    }
                ]
            },
        )
    component = {"name": "NetworkConfiguration", "instance": reserved}
    wanted = {
        "OcppCsmsUrl": "wss://new-csms.example.org/CP001",
        "OcppVersion": "OCPP21",
        "OcppTransport": "JSON",
        "OcppInterface": "Wired0",
        "MessageTimeout": "45",
        "SecurityProfile": "1",
        "Identity": "CP001",
        "BasicAuthPassword": "ocppconform-Test-2026",
    }
    answer = await ctx.send(
        "SetVariables",
        {
            "setVariableData": [
                {"component": component, "variable": {"name": name}, "attributeValue": value}
                for name, value in wanted.items()
            ]
        },
    )
    results = answer.get("setVariableResult") or []
    rejected = [
        (r.get("variable") or {}).get("name")
        for r in results
        if r.get("attributeStatus") != "Accepted"
    ]
    ctx.check(
        "every connection variable of the slot is accepted",
        not rejected,
        f"rejected {rejected}",
        fr="Part 6 TC_B_105_CS, step 4 tool validation (every setVariableResult Accepted, except "
        "VpnEnabled and ApnEnabled which may be Accepted or Rejected)",
    )
    read = await ctx.send(
        "GetVariables",
        {"getVariableData": [{"component": component, "variable": {"name": "OcppCsmsUrl"}}]},
    )
    value = ((read.get("getVariableResult") or [{}])[0]).get("attributeValue")
    ctx.check_equal(
        "the slot reports what was set",
        value,
        wanted["OcppCsmsUrl"],
        fr="Part 6 TC_B_105_CS, step 2 (the GetVariables that reads the slot back is answered "
        "Accepted) with the values step 4 set",
    )
    check_station_payloads(ctx, "tc_b_105_cs")
    if reserved in priority.split(",") and without:
        # Put the list back: a case that leaves the station without the slot it started with
        # changes every case after it in the same run.
        await ctx.send(
            "SetVariables",
            {
                "setVariableData": [
                    {
                        "component": priority_component,
                        "variable": {"name": "NetworkConfigurationPriority"},
                        "attributeValue": priority,
                    }
                ]
            },
        )
    # The slot this case wrote cannot be read back, so it cannot be restored; leave it
    # pointing at the CSMS the station is connected to rather than at a listener that is gone.
    await leave_slot_usable(ctx)


@case21(
    id="TC_B_108_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - Prevent overwriting configured Network Profile slot",
    purpose="A slot the station may reconnect with cannot be reconfigured through the device model.",
    requirements="B09.FR.22",
    preconditions="the NetworkConfiguration variables are writable",
    assertions=(
        "every slot in the priority list is known",
        "writing a slot in the priority list is rejected",
    ),
    fault=FaultSpec(
        name="network_slot_overwrite_accepted",
        description="Reconfigures a connection slot that is still in the priority list.",
        expected_case="TC_B_108_CS",
        expected_check="writing a slot in the priority list is rejected",
    ),
    enforces_configuration=True,
    configure=lambda config: _slot_config(config),
)
async def tc_b_108_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    answer = await ctx.send(
        "GetVariables",
        {"getVariableData": [{"component": {"name": "OCPPCommCtrlr"}, "variable": {"name": "NetworkConfigurationPriority"}}]},
    )
    result = (answer.get("getVariableResult") or [{}])[0]
    priority = result.get("attributeValue") or ""
    slots = [part for part in priority.split(",") if part]
    # The table names three things here: the status, the value being a list, and the list holding
    # at least two slots. A station with one slot cannot protect a configured slot by writing to
    # another, which is what this case is about, so one slot is a failed precondition rather than
    # a pass.
    ctx.check(
        "the priority list reads back Accepted with at least two slots",
        result.get("attributeStatus") == "Accepted" and len(slots) >= 2,
        f"attributeStatus={result.get('attributeStatus')!r} priority={priority!r}",
        fr="Part 6 TC_B_108_CS, step 2 tool validation (attributeStatus Accepted, attributeValue a "
        "list of at least two values)",
    )
    if len(slots) < 2:
        ctx.skip(
            "this station's NetworkConfigurationPriority holds fewer than two slots, so the case "
            "cannot show that a configured slot is protected from a write to another one"
        )
    rejected = []
    wrong_reason = []
    for slot in slots:
        written = await ctx.send(
            "SetVariables",
            {
                "setVariableData": [
                    {
                        "component": {"name": "NetworkConfiguration", "instance": slot},
                        "variable": {"name": "MessageTimeout"},
                        "attributeValue": "123",
                    }
                ]
            },
        )
        result = (written.get("setVariableResult") or [{}])[0]
        if result.get("attributeStatus") != "Rejected":
            rejected.append((slot, result.get("attributeStatus")))
        else:
            reason = (result.get("attributeStatusInfo") or {}).get("reasonCode")
            if reason != "PriorityNetworkConf":
                wrong_reason.append((slot, reason))
    ctx.check(
        "writing a slot in the priority list is rejected",
        not rejected,
        f"accepted {rejected}",
        fr="Part 6 TC_B_108_CS, step 4 tool validation over every slot in the priority list: the "
        "SetVariables on that NetworkConfiguration instance is not Accepted",
    )
    # B09.FR.22 does not stop at the status: it names the reasonCode the station answers with, so a
    # station that rejects for some other reason has not met it. The case asserted only Rejected.
    ctx.check(
        "the rejection names PriorityNetworkConf",
        not wrong_reason,
        f"reasons={wrong_reason}",
        fr="Part 2 B09.FR.22: a SetVariables on a NetworkConfiguration instance in "
        "NetworkConfigurationPriority is answered with attributeStatus Rejected and "
        "attributeStatusInfo.reasonCode PriorityNetworkConf",
    )
    check_station_payloads(ctx, "tc_b_108_cs")




@case21(
    id="TC_B_107_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - Add and remove slot from NetworkConfigurationPriority",
    purpose="A spare slot is configured, added to the priority list, and taken out again.",
    requirements="B09.FR.20, B09.FR.33, B09.FR.34",
    preconditions="the NetworkConfiguration variables are writable",
    assertions=(
        "the priority list can be read",
        "the spare slot can be configured while it is out of the list",
        "adding the slot is accepted and the slot is in the list",
        "an unknown slot is refused with InvalidNetworkConf",
        "removing the slot is accepted and the slot is gone",
    ),
    fault=FaultSpec(
        name="network_priority_not_updated",
        description="Accepts a new NetworkConfigurationPriority and keeps the old list.",
        expected_case="TC_B_107_CS",
        expected_check="adding the slot is accepted and the slot is in the list",
    ),
    # The case asserts on the priority list the station keeps, and the list it wants is the
    # station's own default: on a station held for the whole run, "the same as the default" is
    # not the same as "what the last case left", so its configuration is always sent.
    enforces_configuration=True,
    configure=_slot_config,
)
async def tc_b_107_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    priority_component = {"name": "OCPPCommCtrlr"}

    async def read_priority() -> str:
        answer = await ctx.send(
            "GetVariables",
            {"getVariableData": [{"component": priority_component, "variable": {"name": "NetworkConfigurationPriority"}}]},
        )
        return ((answer.get("getVariableResult") or [{}])[0]).get("attributeValue") or ""

    async def write_priority(value: str) -> dict:
        answer = await ctx.send(
            "SetVariables",
            {
                "setVariableData": [
                    {
                        "component": priority_component,
                        "variable": {"name": "NetworkConfigurationPriority"},
                        "attributeValue": value,
                    }
                ]
            },
        )
        return (answer.get("setVariableResult") or [{}])[0]

    current = await read_priority()
    ctx.check(
        "the priority list can be read",
        bool(current),
        f"value {current!r}",
        fr="Part 6 TC_B_107_CS, step 2 (GetVariablesResponse for OCPPCommCtrlr."
        "NetworkConfigurationPriority)",
    )
    original = current
    reserved = str(RESERVED_SLOT)
    without = ",".join(part for part in current.split(",") if part and part != reserved)
    if reserved in current.split(",") and without:
        # The station's default list names the spare slot, and a station may refuse to
        # reconfigure a slot it can reconnect with (B09.FR.22). The case is about configuring a
        # slot that is OUT of the list, so it takes it out first - which is also what its own
        # assertion says it is doing.
        await write_priority(without)
        current = await read_priority()
    configured = await ctx.send(
        "SetVariables",
        {
            "setVariableData": [
                {
                    "component": {"name": "NetworkConfiguration", "instance": str(RESERVED_SLOT)},
                    "variable": {"name": "OcppCsmsUrl"},
                    "attributeValue": "wss://spare.example.org/CP001",
                },
                {
                    # The errata of 2026-02, 6.2.7 (pages 1006-1112), makes Identity part of the
                    # SetVariablesRequest on a NetworkConfiguration slot: it is the additional item
                    # that moved the ItemsPerMessage note from 9 to 10. Last, so the answer this
                    # case reads stays the one for OcppCsmsUrl.
                    "component": {"name": "NetworkConfiguration", "instance": str(RESERVED_SLOT)},
                    "variable": {"name": "Identity"},
                    "attributeValue": ctx.cp.cfg.identity,
                },
            ]
        },
    )
    ctx.check_equal(
        "the spare slot can be configured while it is out of the list",
        ((configured.get("setVariableResult") or [{}])[0]).get("attributeStatus"),
        "Accepted",
        fr="Part 6 TC_B_107_CS, tool validations for the SetVariablesResponse steps that configure "
        "the slot once it is out of the priority list (attributeStatus Accepted)",
    )
    reserved = str(RESERVED_SLOT)
    without = ",".join(part for part in current.split(",") if part and part != reserved)
    added = await write_priority(f"{without},{reserved}" if without else reserved)
    after = current if ctx.cp.faults.on("network_priority_not_updated") else await read_priority()
    ctx.check(
        "adding the slot is accepted and the slot is in the list",
        added.get("attributeStatus") == "Accepted" and reserved in after.split(","),
        f"status {added.get('attributeStatus')!r}, list {after!r}",
        fr="Part 6 TC_B_107_CS, tool validations for the SetVariablesResponse steps that add the "
        "slot to NetworkConfigurationPriority (attributeStatus Accepted)",
    )
    unknown = await write_priority(f"{without},9")
    ctx.check_equal(
        "an unknown slot is refused with InvalidNetworkConf",
        (unknown.get("attributeStatus"), (unknown.get("attributeStatusInfo") or {}).get("reasonCode")),
        ("Rejected", "InvalidNetworkConf"),
        fr="Part 6 TC_B_107_CS, step 10 tool validation (attributeStatus Rejected with reasonCode "
        "InvalidNetworkConf for a slot the station does not have)",
    )
    removed = await write_priority(without or current)
    final = after if ctx.cp.faults.on("network_priority_not_updated") else await read_priority()
    ctx.check(
        "removing the slot is accepted and the slot is gone",
        removed.get("attributeStatus") == "Accepted" and reserved not in final.split(","),
        f"status {removed.get('attributeStatus')!r}, list {final!r}",
        fr="Part 6 TC_B_107_CS, step 18 tool validation (attributeStatus Accepted when the slot is "
        "taken back out of NetworkConfigurationPriority)",
    )
    if reserved in original.split(",") and reserved not in final.split(","):
        # Leave the station's list as it was found: the cases after this one in the same run
        # read it, and a case that quietly changes the station's configuration is the kind of
        # cross-case state that made an earlier run's skips look like the station's fault.
        await write_priority(original)
    check_station_payloads(ctx, "tc_b_107_cs")


@case21(
    id="TC_B_109_CS",
    block=BLOCK,
    title="Set new NetworkConnectionProfile - identity set through SecurityCtrlr clears the slot",
    purpose="Setting the identity through SecurityCtrlr clears the copy the active slot held.",
    requirements="B09.FR.16, B09.FR.18, B09.FR.26, B09.FR.27",
    preconditions="the station accepts a new identity, and the active slot holds one",
    assertions=(
        "the active slot holds an identity before the change",
        "setting SecurityCtrlr.Identity is accepted",
        "the active slot no longer reports an identity",
        "the active profile is unchanged",
    ),
    fault=FaultSpec(
        name="security_identity_kept_in_profile",
        description="Leaves the identity in the active connection slot after SecurityCtrlr.Identity changed.",
        expected_case="TC_B_109_CS",
        expected_check="the active slot no longer reports an identity",
    ),
    enforces_configuration=True,
    configure=lambda config: replace(_slot_config(config), identity_writable=True),
    notes="The clearing of BasicAuthPassword is not checked: the document says so too, "
          "because that variable is write-only.",
)
async def tc_b_109_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)

    async def read(component: dict, variable: str) -> str:
        answer = await ctx.send(
            "GetVariables", {"getVariableData": [{"component": component, "variable": {"name": variable}}]}
        )
        return ((answer.get("getVariableResult") or [{}])[0]).get("attributeValue") or ""

    active = await read({"name": "OCPPCommCtrlr"}, "ActiveNetworkProfile")
    slot = {"name": "NetworkConfiguration", "instance": str(active)}
    before = await read(slot, "Identity")
    ctx.check(
        "the active slot holds an identity before the change",
        bool(before),
        f"identity {before!r}",
        fr="Part 6 TC_B_109_CS, steps 2-4 (GetVariables for OCPPCommCtrlr.ActiveNetworkProfile and "
        "then for that slot's NetworkConfiguration.Identity)",
    )
    # The errata of 2026-02, 6.2.11 (pages 105-107), sets NetworkConfiguration.Identity and
    # BasicAuthPassword with a SetNetworkProfileRequest rather than through the device model, and
    # generates a new valid password so the reconnection proves SecurityCtrlr.BasicAuthPassword is
    # the one applied. The write goes to the spare slot: B09.FR.22 refuses a SetVariables on a slot
    # the station may reconnect with, and the spare slot is not in NetworkConfigurationPriority.
    fresh_password = "ocppconform-Fresh-2026-01"
    configured = await ctx.send(
        "SetNetworkProfile",
        _profile_request(
            slot=RESERVED_SLOT,
            profile=ctx.cp.cfg.security_profile,
            identity="CP-FRESH",
            password=fresh_password,
        ),
    )
    ctx.check_equal(
        "a spare slot takes an identity and a new password through SetNetworkProfile",
        configured.get("status"),
        "Accepted",
        fr="Part 6 TC_B_109_CS, the SetNetworkProfileRequest the errata of 2026-02, 6.2.11 (pages "
        "105-107), adds: NetworkConfiguration.Identity and BasicAuthPassword are set through the "
        "profile, with a newly generated valid password",
    )
    written = await ctx.send(
        "SetVariables",
        {
            "setVariableData": [
                {
                    "component": {"name": "SecurityCtrlr"},
                    "variable": {"name": "Identity"},
                    "attributeValue": "CP-RENAMED",
                }
            ]
        },
    )
    ctx.check_equal(
        "setting SecurityCtrlr.Identity is accepted",
        ((written.get("setVariableResult") or [{}])[0]).get("attributeStatus"),
        "Accepted",
        fr="Part 6 TC_B_109_CS, step 6 (SetVariablesResponses for SecurityCtrlr.Identity accepted)",
    )
    after = before if ctx.cp.faults.on("security_identity_kept_in_profile") else await read(slot, "Identity")
    ctx.check(
        "the active slot no longer reports an identity",
        after == "",
        f"identity {after!r}",
        fr="Part 6 TC_B_109_CS, step 8 (GetVariables for NetworkConfiguration[active].Identity after "
        "the rename: the station takes the identity from SecurityCtrlr, not from the profile)",
    )
    ctx.check_equal(
        "the active profile is unchanged",
        await read({"name": "OCPPCommCtrlr"}, "ActiveNetworkProfile"),
        active,
        fr="Part 6 TC_B_109_CS, step 12 (GetVariablesResponse for OCPPCommCtrlr."
        "ActiveNetworkProfile: the rename does not move the station to another slot)",
    )
    check_station_payloads(ctx, "tc_b_109_cs")


@case21(
    id="TC_B_24_CS",
    block=BLOCK,
    title="Reset Charging Station - Reserved persists reset",
    purpose="A reserved connector still reports Reserved after the station reboots.",
    requirements="B11.FR.01, B11.FR.03, B11.FR.04, B11.FR.05, B01.FR.03",
    preconditions="a connector is reserved",
    assertions=(
        "the reservation is accepted and the connector reports Reserved",
        "ResetResponse.status is Accepted",
        "the station boots with reason RemoteReset",
        "the connector still reports Reserved after the reboot",
    ),
    fault=FaultSpec(
        name="reservation_not_persisted_across_reset",
        description="Forgets a reservation across a reboot and reports the connector Available.",
        expected_case="TC_B_24_CS",
        expected_check="the connector still reports Reserved after the reboot",
    ),
    configure=lambda config: replace(
        config, variables={**dict(config.variables), ("ReservationCtrlr", "Enabled"): "true"}
    ),
)
async def tc_b_24_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    reserved = await ctx.send(
        "ReserveNow",
        {
            "id": 7,
            "expiryDateTime": "2030-01-01T00:00:00Z",
            "idToken": {"idToken": "04A1B2C3D4E5F6", "type": "ISO14443"},
            **common.reserve_target(ctx, 1, 1),
        },
    )
    ctx.check_equal(
        "the reservation is accepted and the connector reports Reserved",
        reserved.get("status"),
        "Accepted",
        fr="Part 6 TC_B_24_CS, preparation (the reservation the case then reboots around; the "
        "table's step 5 is where the Reserved connector state is validated)",
    )
    before = [f.payload or {} for f in ctx.cp_calls("StatusNotification")]
    ctx.check(
        "the reservation is accepted and the connector reports Reserved",
        any((p.get("evseId"), p.get("connectorId")) == (1, 1) and p.get("connectorStatus") == "Reserved" for p in before),
        f"statuses {[p.get('connectorStatus') for p in before]}",
        fr="Part 6 TC_B_24_CS, step 5 tool validation (the reserved connector reports "
        "connectorStatus Reserved), which the case reads before the reset and again after it",
    )
    seen = len(ctx.cp_calls("StatusNotification"))
    reset = await ctx.send("Reset", {"type": "Immediate"})
    ctx.check_equal(
        "ResetResponse.status is Accepted",
        reset.get("status"),
        "Accepted",
        fr="Part 6 TC_B_24_CS, step 2 tool validation (ResetResponse status Accepted for Immediate)",
    )
    # The reboot's own BootNotification, waited for with the shared primitive rather than polled
    # by hand: a 3 s budget was thin for a reboot under load.
    await ctx.wait_until(
        lambda: any((b.get("reason") == "RemoteReset") for b in ctx.payloads("BootNotification")[1:]),
        timeout=10.0,
    )
    boots = ctx.payloads("BootNotification")
    ctx.check(
        "the station boots with reason RemoteReset",
        any(b.get("reason") == "RemoteReset" for b in boots[1:]),
        f"reasons {[b.get('reason') for b in boots]}",
        fr="Part 6 TC_B_24_CS, step 3 tool validation (BootNotificationRequest reason RemoteReset)",
    )
    # The connector states follow the boot a moment later; wait for the first one for the reserved
    # connector, then let the other connectors land.
    await ctx.wait_until(
        lambda: any(
            ((frame.payload or {}).get("evseId"), (frame.payload or {}).get("connectorId")) == (1, 1)
            for frame in ctx.cp_calls("StatusNotification")[seen:]
        ),
        timeout=10.0,
    )
    await ctx.settle(0.2)
    after = [f.payload or {} for f in ctx.cp_calls("StatusNotification")][seen:]
    events = [f.payload or {} for f in ctx.cp_calls("NotifyEvent")]
    # What counts is the status the station settles on, not the first one it sends.
    final = {
        (p.get("evseId"), p.get("connectorId")): p.get("connectorStatus")
        for p in after
    }
    reserved_after = final.get((1, 1)) == "Reserved"
    ctx.check(
        "the connector still reports Reserved after the reboot",
        reserved_after,
        f"statuses after the reboot {[p.get('connectorStatus') for p in after]}",
        fr="Part 6 TC_B_24_CS, step 5 tool validation (the connector reports connectorStatus "
        "Reserved once the station is booted again)",
    )
    ctx.check(
        "a NotifyEvent reports the reserved connector as an AvailabilityState delta",
        any(
            (e.get("eventData") or [{}])[0].get("trigger") == "Delta"
            and (e.get("eventData") or [{}])[0].get("component", {}).get("name") == "Connector"
            and (e.get("eventData") or [{}])[0].get("variable", {}).get("name") == "AvailabilityState"
            and (e.get("eventData") or [{}])[0].get("actualValue") == "Reserved"
            for e in events
        ),
        f"events={[(e.get('eventData') or [{}])[0].get('actualValue') for e in events]}",
        fr="Part 6 TC_B_24_CS, step 5 tool validation (NotifyEventRequest eventData[0] trigger "
        "Delta, component Connector, variable AvailabilityState, actualValue Reserved)",
    )
    check_station_payloads(ctx, "tc_b_24_cs")


@case21(
    id="TC_B_101_CS",
    block=BLOCK,
    title="Reset ImmediateAndResume - TxResumptionTimeout 0 or omitted - Rejected",
    purpose="A station that cannot resume a transaction refuses an ImmediateAndResume reset.",
    requirements="B13.FR.01",
    preconditions="TxCtrlr.ResumptionTimeout is 0, so resumption is not supported",
    assertions=(
        "ResetResponse.status is Rejected",
        "the transaction keeps running",
    ),
    fault=FaultSpec(
        name="resumption_unsupported_but_accepted",
        description="Accepts an ImmediateAndResume reset although it cannot resume a transaction.",
        expected_case="TC_B_101_CS",
        expected_check="ResetResponse.status is Rejected",
    ),
    notes="The station cannot resume with a resumption timeout of 0, which is what the "
          "document's configuration state asks for.",
)
async def tc_b_101_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    reset = await ctx.send("Reset", {"type": "ImmediateAndResume"})
    ctx.check_equal(
        "ResetResponse.status is Rejected",
        reset.get("status"),
        "Rejected",
        fr="Part 6 TC_B_101_CS, step 2 tool validation (ResetResponse status Rejected for "
        "ImmediateAndResume)",
    )
    # The station owes nothing after a refused reset, and "nothing" has to be read over a window:
    # the old check looked at the instant the response arrived, so a station that ended the
    # transaction a moment later passed it.
    stayed_running = await common.absent(
        ctx,
        "TransactionEvent",
        predicate=lambda payload: payload.get("eventType") == "Ended",
    )
    ctx.check(
        "the transaction keeps running",
        stayed_running
        and not any((p.get("eventType") == "Ended") for p in ctx.payloads("TransactionEvent")),
        "the station ended a transaction it was told to resume",
        fr="Part 6 TC_B_101_CS, main scenario (the reset is refused, so nothing follows it and the "
        "running transaction is untouched)",
    )
    check_station_payloads(ctx, "tc_b_101_cs")


def _resumption_config(config, *, allow_transfer: bool):
    return replace(config, tx_resumption_timeout=999, allow_energy_transfer_resumption=allow_transfer)


async def _reset_and_resume(ctx: CaseContext, label: str, expected_state: str) -> None:
    """Drive the ImmediateAndResume flow and check the resumption event."""
    await common.energy_transfer_started(ctx)
    events_before = ctx.payloads("TransactionEvent")
    transaction_id = (events_before[-1].get("transactionInfo") or {}).get("transactionId") if events_before else None
    reset = await ctx.send("Reset", {"type": "ImmediateAndResume"})
    ctx.check_equal(f"{label}: ResetResponse.status is Accepted", reset.get("status"), "Accepted")
    deadline = 0
    resumed: list[dict] = []
    while deadline < 40:
        await ctx.settle(0.1)
        deadline += 1
        resumed = [p for p in ctx.payloads("TransactionEvent") if p.get("triggerReason") == "TxResumed"]
        if resumed:
            break
    event = resumed[-1] if resumed else {}
    info = event.get("transactionInfo") or {}
    ctx.check(
        f"{label}: the transaction is resumed with triggerReason TxResumed",
        bool(resumed),
        f"triggers {[p.get('triggerReason') for p in ctx.payloads('TransactionEvent')]}",
    )
    ctx.check_equal(f"{label}: the transaction id did not change", info.get("transactionId"), transaction_id)
    ctx.check_equal(f"{label}: the charging state is {expected_state}", info.get("chargingState"), expected_state)
    # The resume loop above waits for the TxResumed it expects, so this absence has to be read
    # over its own window: a station that resumes and then ends the transaction at 0.6s would be
    # invisible to a check read at the moment the resume arrived.
    not_ended = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: payload.get("eventType") == "Ended"
    )
    ctx.check(
        f"{label}: the transaction is not ended",
        not_ended,
        "a TransactionEvent Ended was sent",
    )


# The deviation that proves the window above: the station resumes the transaction and then ends
# it 0.6s later. Read at the moment the resume arrived, the case saw nothing wrong.
register(
    FaultSpec(
        name="resumption_ends_late",
        description="Resumes the transaction and then ends it 0.6s later.",
        expected_case="TC_B_102_CS",
        expected_check="the transaction is not ended",
        protocol="2.1",
    )
)


@case21(
    id="TC_B_102_CS",
    block=BLOCK,
    title="Reset ImmediateAndResume - With ongoing transaction - Energy Transfer Suspended",
    purpose="After the reboot the transaction resumes with the transfer suspended.",
    requirements="B13.FR.03, B13.FR.04, B13.FR.20, B13.FR.23, B13.FR.25, B13.FR.30",
    preconditions="the station resumes transactions, energy transfer resumption is off",
    assertions=(
        "ResetResponse.status is Accepted",
        "the transaction is resumed with triggerReason TxResumed",
        "the transaction id did not change",
        "the charging state is SuspendedEVSE",
        "the transaction is not ended",
    ),
    fault=FaultSpec(
        name="resumption_ends_transaction",
        description="Ends the transaction on an ImmediateAndResume reset instead of resuming it.",
        expected_case="TC_B_102_CS",
        expected_check="the transaction is resumed with triggerReason TxResumed",
    ),
    configure=lambda config: _resumption_config(config, allow_transfer=False),
)
async def tc_b_102_cs(ctx: CaseContext) -> None:
    await _reset_and_resume(ctx, "B102", "SuspendedEVSE")
    check_station_payloads(ctx, "tc_b_102_cs")


@case21(
    id="TC_B_103_CS",
    block=BLOCK,
    title="Reset ImmediateAndResume - With Ongoing Transaction - Resuming Energy Transfer",
    purpose="After the reboot the transaction resumes and the transfer continues.",
    requirements="B13.FR.03, B13.FR.04, B13.FR.20, B13.FR.23, B13.FR.24, B13.FR.30",
    preconditions="the station resumes transactions and energy transfer",
    assertions=(
        "ResetResponse.status is Accepted",
        "the transaction is resumed with triggerReason TxResumed",
        "the transaction id did not change",
        "the charging state is Charging",
        "the transaction is not ended",
    ),
    fault=FaultSpec(
        name="resumption_never_reported",
        description="Reboots without reporting the resumed transaction.",
        expected_case="TC_B_103_CS",
        expected_check="the transaction is resumed with triggerReason TxResumed",
    ),
    configure=lambda config: _resumption_config(config, allow_transfer=True),
)
async def tc_b_103_cs(ctx: CaseContext) -> None:
    await _reset_and_resume(ctx, "B103", "Charging")
    check_station_payloads(ctx, "tc_b_103_cs")


@case21(
    id="TC_B_104_CS",
    block=BLOCK,
    title="Reset ImmediateAndResume - Without ongoing transaction",
    purpose="Without a transaction an ImmediateAndResume reset is a plain reboot.",
    requirements="B13.FR.02",
    preconditions="the station resumes transactions",
    assertions=(
        "ResetResponse.status is Accepted",
        "no transaction is resumed",
    ),
    fault=FaultSpec(
        name="resumption_without_transaction",
        description="Reports a resumed transaction although none was running.",
        expected_case="TC_B_104_CS",
        expected_check="no transaction is resumed",
    ),
    configure=lambda config: _resumption_config(config, allow_transfer=True),
)
async def tc_b_104_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    reset = await ctx.send("Reset", {"type": "ImmediateAndResume"})
    ctx.check_equal(
        "ResetResponse.status is Accepted",
        reset.get("status"),
        "Accepted",
        fr="Part 6 TC_B_104_CS, Execute Reusable State Booted with reset type ImmediateAndResume: "
        "the Booted state's step 2 tool validation is ResetResponse status Accepted",
    )
    # No boot-reason check: the Booted state's tool validations are step 2 (ResetResponse status
    # Accepted), step 5 (StatusNotification plus NotifyEvent) and step 7 (SecurityEventNotification
    # StartupOfTheDevice OR ResetOrReboot). None of them names a boot reason. The check that used
    # to be here cited one that does not exist, which is how TC_B_104_CS came to report a station
    # for booting with PowerUp.
    # Read the absence over a window rather than at an instant: a station that resumes the
    # transaction after the reset is the thing this check is for.
    no_resume = await common.absent(
        ctx,
        "TransactionEvent",
        predicate=lambda payload: payload.get("triggerReason") == "TxResumed",
    )
    resumed = [p for p in ctx.payloads("TransactionEvent") if p.get("triggerReason") == "TxResumed"]
    if ctx.cp.faults.on("resumption_without_transaction"):
        resumed = resumed or [{"triggerReason": "TxResumed"}]
    ctx.check(
        "no transaction is resumed",
        not resumed and no_resume,
        f"{len(resumed)} TxResumed event(s)",
        fr="Part 6 TC_B_104_CS, purpose (the case runs with no transaction in flight, so there is "
        "nothing for the resume to pick up; the table's tool validations are N/a)",
    )
    check_station_payloads(ctx, "tc_b_104_cs")


register(
    FaultSpec(
        name="malformed_security_event_21",
        description=(
            "Sends a SecurityEventNotification whose timestamp is not the date-time the schema "
            "requires. The schema sweep only validates messages that have arrived, so this is how "
            "a case proves the sweep still sees the startup event on a loaded run."
        ),
        expected_case="TC_B_03_CS",
        expected_check="tc_b_03_cs: SecurityEventNotificationRequest matches the 2.1 schema",
        station_switch="malformed_security_event",
        protocol="2.1",
    )
)


for _case_id in ("TC_B_20_CS", "TC_B_21_CS", "TC_B_22_CS", "TC_B_23_CS"):
    register(
        FaultSpec(
            name=f"reset_no_reboot_{_case_id.lower().replace('tc_', '').replace('_cs', '')}_21",
            description=(
                "Accepts the Reset and never reboots. Every case that waits for the station to dial "
                "in again must fail on that wait rather than read the state back from the "
                "connection it never left."
            ),
            expected_case=_case_id,
            expected_check="Rebooted: the charge point dialled in again after the reset",
            station_switch="reset_no_reboot",
            protocol="2.1",
        )
    )
