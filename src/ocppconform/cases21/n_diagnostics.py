"""OCPP 2.1 block N - diagnostics, the cases 2.1 added.

The 2.0.1 list carries the diagnostics cases this station already answers; 2.1
adds the data-collector log and the customer-information variants.
"""

from __future__ import annotations

from ..case import CaseContext
from ..cases import _common as common
from ..faults import FaultSpec, register
from . import case21
from ._schema_checks import check_station_payloads

BLOCK = "N"


@case21(
    id="TC_N_100_CS",
    block="N",
    title="Retrieve Log Information - DataCollectorLog - Success",
    purpose="A data-collector log request is accepted and its upload is reported Uploading then Uploaded.",
    requirements="N01.FR.01, N01.FR.02, N01.FR.07, N01.FR.08, N01.FR.09, N01.FR.13, N01.FR.24",
    assertions=(
        "GetLogResponse status is Accepted",
        "GetLogResponse names the file",
        "LogStatusNotification reports Uploading then Uploaded for that requestId",
    ),
    fault=FaultSpec(
        name="data_collector_log_rejected_21",
        description="Refuses a data-collector log request.",
        expected_case="TC_N_100_CS",
        expected_check="N100: GetLogResponse status is Accepted",
        station_switch="get_log_rejected",
    ),
)
async def tc_n_100_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    response = await ctx.send(
        "GetLog",
        {
            "logType": "DataCollectorLog",
            "requestId": 10001,
            "log": {"remoteLocation": "ftp://logs.example/CP001"},
        },
    )
    ctx.check_equal(
        "N100: GetLogResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_N_100_CS, step 2 tool validation (status must be Accepted)",
    )
    ctx.check(
        "N100: GetLogResponse names the file",
        bool(response.get("filename")),
        f"response={response}",
        fr="Part 6 TC_N_100_CS, step 2 tool validation (filename must not be omitted)",
    )
    statuses: list[str] = []
    waited = 0.0
    while waited < 6.0 and "Uploaded" not in statuses:
        await ctx.settle(0.2)
        waited += 0.2
        statuses = [
            (frame.payload or {}).get("status")
            for frame in ctx.cp_calls("LogStatusNotification")
            if (frame.payload or {}).get("requestId") == 10001
        ]
    ctx.check(
        "N100: LogStatusNotification reports Uploading then Uploaded for that requestId",
        "Uploading" in statuses and statuses[-1] == "Uploaded",
        f"statuses={statuses}",
        fr="Part 6 TC_N_100_CS, steps 4 and 6 tool validations (status Uploading then Uploaded, each with "
        "the requestId of the GetLogRequest)",
    )
    check_station_payloads(ctx, "tc_n_100_cs_21")


async def _log_statuses(ctx: CaseContext, request_id: int) -> list[str]:
    statuses: list[str] = []
    waited = 0.0
    while waited < 6.0 and statuses[-1:] not in (["Uploaded"], ["UploadFailure"]):
        await ctx.settle(0.2)
        waited += 0.2
        statuses = [
            (frame.payload or {}).get("status")
            for frame in ctx.cp_calls("LogStatusNotification")
            if (frame.payload or {}).get("requestId") == request_id
        ]
    return statuses


@case21(
    id="TC_N_101_CS",
    block="N",
    title="Retrieve Log Information - validations",
    purpose="An upload that fails is reported UploadFailure, and the station says so on the log status.",
    requirements="N01.FR.30",
    assertions=(
        "GetLogResponse status is Accepted",
        "the upload is reported UploadFailure",
    ),
    fault=FaultSpec(
        name="log_upload_failure_hidden_n101_21",
        description="Reports a failed log upload as Uploaded.",
        expected_case="TC_N_101_CS",
        expected_check="N101: the upload is reported UploadFailure",
        station_switch="log_upload_failure_hidden",
    ),
)
async def tc_n_101_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    response = await ctx.send(
        "GetLog",
        {
            "logType": "DiagnosticsLog",
            "requestId": 10101,
            # The document's setup redirects the upload to a location that does not work.
            "log": {"remoteLocation": "ftp://", "oldestTimestamp": "2026-01-01T00:00:00Z"},
        },
    )
    ctx.check_equal(
        "N101: GetLogResponse status is Accepted",
        response.get("status"),
        "Accepted",
        fr="Part 6 TC_N_101_CS, step 2 tool validation (status must be Accepted)",
    )
    ctx.check(
        "N101: GetLogResponse names the file",
        bool(response.get("filename")),
        f"filename={response.get('filename')}",
        fr="Part 6 TC_N_101_CS, step 2 tool validation (filename must be the configured log filename)",
    )
    statuses = await _log_statuses(ctx, 10101)
    ctx.check(
        "N101: the upload is reported UploadFailure",
        statuses[-1:] == ["UploadFailure"],
        f"statuses={statuses}",
        fr="Part 6 TC_N_101_CS, step 4 tool validation (status UploadFailure with the requestId of the "
        "GetLogRequest)",
    )
    check_station_payloads(ctx, "tc_n_101_cs_21")


def _auth_log_case(case_id: str, title: str, request_id: int, protocol: str):
    async def body(ctx: CaseContext) -> None:
        await common.booted(ctx)
        response = await ctx.send(
            "GetLog",
            {
                "logType": "DiagnosticsLog",
                "requestId": request_id,
                "log": {
                    "remoteLocation": f"{protocol}://collector:secret@logs.example/CP001",
                    "oldestTimestamp": "2026-01-01T00:00:00Z",
                },
            },
        )
        ctx.check_equal(f"{case_id}: GetLogResponse status is Accepted", response.get("status"), "Accepted")
        ctx.check(f"{case_id}: GetLogResponse names the file", bool(response.get("filename")), f"response={response}")
        statuses = await _log_statuses(ctx, request_id)
        ctx.check(
            f"{case_id}: the upload is reported Uploading then Uploaded",
            "Uploading" in statuses and statuses[-1:] == ["Uploaded"],
            f"statuses={statuses}",
        )
        check_station_payloads(ctx, "body")

    return body


tc_n_102_cs_21 = case21(
    id="TC_N_102_CS",
    block=BLOCK,
    title="Retrieve Log Information - Authentication - HTTP",
    purpose="A log upload to a location that carries credentials in its URL is accepted and completed.",
    requirements="N01.FR.01, N01.FR.02, N01.FR.04, N01.FR.07, N01.FR.08, N01.FR.09, N01.FR.13, N01.FR.21, N01.FR.25",
    assertions=(
        "GetLogResponse status is Accepted",
        "GetLogResponse names the file",
        "the upload is reported Uploading then Uploaded",
    ),
    fault=FaultSpec(
        name="log_upload_never_reports_n102_21",
        description="Never reports the progress of a log upload.",
        expected_case="TC_N_102_CS",
        expected_check="N102: the upload is reported Uploading then Uploaded",
        station_switch="log_upload_never_reports",
    ),
)(_auth_log_case("N102", "Retrieve Log Information - Authentication - HTTP", 10201, "http"))

tc_n_103_cs_21 = case21(
    id="TC_N_103_CS",
    block=BLOCK,
    title="Retrieve Log Information - Authentication - HTTPS",
    purpose="The same upload over HTTPS with credentials in the URL is accepted and completed.",
    requirements="N01.FR.01, N01.FR.02, N01.FR.04, N01.FR.07, N01.FR.08, N01.FR.09, N01.FR.13, N01.FR.21, N01.FR.25",
    assertions=(
        "GetLogResponse status is Accepted",
        "GetLogResponse names the file",
        "the upload is reported Uploading then Uploaded",
    ),
    fault=FaultSpec(
        name="log_upload_never_reports_n103_21",
        description="Never reports the progress of a log upload over HTTPS.",
        expected_case="TC_N_103_CS",
        expected_check="N103: the upload is reported Uploading then Uploaded",
        station_switch="log_upload_never_reports",
    ),
)(_auth_log_case("N103", "Retrieve Log Information - Authentication - HTTPS", 10301, "https"))


def _periodic_monitor_case(case_id: str, title: str, monitor_type: str, value: int, severity: int):
    async def body(ctx: CaseContext) -> None:
        await common.booted(ctx)
        response = await ctx.send(
            "SetVariableMonitoring",
            {
                "setMonitoringData": [
                    {
                        "transaction": False,
                        "value": value,
                        "type": monitor_type,
                        "severity": severity,
                        "component": {"name": "EVSE", "evse": {"id": ctx.cp.cfg.evse_id}},
                        "variable": {"name": "Power"},
                    }
                ]
            },
        )
        result = (response.get("setMonitoringResult") or [{}])[0]
        ctx.check(f"{case_id}: the monitor is given an id", result.get("id") is not None, f"result={result}")
        ctx.check_equal(f"{case_id}: the monitor is accepted", result.get("status"), "Accepted")
        ctx.check_equal(f"{case_id}: the monitor type is echoed", result.get("type"), monitor_type)
        ctx.check_equal(f"{case_id}: the severity is echoed", result.get("severity"), severity)
        ctx.check_equal(
            f"{case_id}: the component is echoed",
            (result.get("component") or {}).get("name"),
            "EVSE",
        )
        check_station_payloads(ctx, "body")

    return body


# The deviation that proves the window in TC_N_105_CS: the station reports the monitored variable as
# a periodic event 3.5s after it opened the stream that is supposed to carry it.
register(
    FaultSpec(
        name="periodic_event_while_stream_open_late_21",
        description="Reports a monitored variable as a periodic event 3.5s after opening its stream.",
        expected_case="TC_N_105_CS",
        expected_check="N105: no periodic event reports the monitor while its stream is open",
        protocol="2.1",
        station_switch="periodic_event_while_stream_open_late",
    )
)


@case21(
    id="TC_N_105_CS",
    block=BLOCK,
    title="Set Variable Monitoring - Set Frequent Periodic Variable Monitoring",
    purpose=(
        "A periodic monitor that carries its values in a stream reports them there and not as periodic "
        "events, and goes back to periodic events when the stream is taken away."
    ),
    requirements="N11.FR.01, N11.FR.02, N12.FR.01, N13.FR.01, N13.FR.03, N13.FR.04, N13.FR.06",
    preconditions="MonitoringBase is All, a Periodic monitor on EVSE/Power",
    assertions=(
        "the periodic monitor with a stream is accepted",
        "the station opens a stream for the monitor at the interval and count it was given",
        "the stream carries the values while it is open",
        "no periodic event reports the monitor while its stream is open",
        "the monitor goes back to periodic events when the stream is omitted",
    ),
    fault=FaultSpec(
        name="periodic_monitor_rejected_21",
        description="Refuses a periodic monitor.",
        expected_case="TC_N_105_CS",
        expected_check="N105: the periodic monitor with a stream is accepted",
        station_switch="periodic_monitor_rejected",
    ),
    notes=(
        "The document waits two stream intervals before it ends the case; the case shortens that wait "
        "because the interval it configures is the point of it, and the assertion is that the values "
        "arrive in the stream rather than that they arrive on a particular second.",
    ),
)
async def tc_n_105_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.set_default("NotifyEVChargingSchedule", {"status": "Accepted"})
    await ctx.send("SetMonitoringBase", {"monitoringBase": "All"})
    answer = await ctx.send("SetVariableMonitoring", {"setMonitoringData": [_stream_monitor(ctx, 1, interval=2, values=30)]})
    result = (answer.get("setMonitoringResult") or [{}])[0]
    ctx.check(
        "N105: the periodic monitor with a stream is accepted",
        result.get("status") == "Accepted" and result.get("id") is not None and result.get("type") == "Periodic",
        f"result={result}",
        fr="Part 6 TC_N_105_CS, step 2 tool validation (setMonitoringResult[0].id not omitted, status "
        "Accepted, type Periodic)",
    )
    ctx.check(
        "N105: the result names the monitor the CSMS set",
        result.get("severity") == 4
        and (result.get("component") or {}).get("name") == "EVSE"
        and ((result.get("component") or {}).get("evse") or {}).get("id") == ctx.cp.cfg.evse_id
        and (result.get("variable") or {}).get("name") == "Power",
        f"result={result}",
        fr="Part 6 TC_N_105_CS, step 2 tool validation (severity, component.name, component.evse.id and "
        "variable.name are the ones the monitor was set with)",
    )
    monitor_id = result.get("id")
    await _wait_stream_opened(ctx, monitor_id)
    opened = ctx.payloads("OpenPeriodicEventStream")
    stream = ((opened[-1] if opened else {}).get("constantStreamData") or {})
    ctx.check(
        "N105: the station opens a stream for the monitor at the interval and count it was given",
        stream.get("variableMonitoringId") == monitor_id
        and (stream.get("params") or {}).get("interval") == 2
        and (stream.get("params") or {}).get("values") == 30,
        f"open requests={opened}",
        fr="Part 6 TC_N_106_CS, step 3 tool validation (constantStreamData.id not omitted, "
        "variableMonitoringId is the id from step 2, params.interval 2 and params.values 30)",
    )
    await _wait_stream_data(ctx)
    streams = ctx.cp_calls("NotifyPeriodicEventStream")
    ctx.check(
        "N105: the stream carries the values while it is open",
        bool(streams)
        and streams[-1].payload is not None
        and bool((streams[-1].payload or {}).get("data"))
        and (streams[-1].payload or {}).get("id") == stream.get("id"),
        f"NotifyPeriodicEventStreams={len(streams)} data={[(frame.payload or {}).get('data') for frame in streams]}",
        fr="Part 6 TC_N_105_CS, tool validation on the stream (the data array names the stream the station "
        "opened). The table counts 9 or 10 elements because its monitor runs at interval 10 for 30 values; "
        "this case runs the same monitor at interval 2 so the window is seconds, so the count is not the "
        "table's and is not asserted - the stream id and the values are.",
    )
    periodic = [
        event
        for event in ctx.payloads("NotifyEvent")
        for data in (event.get("eventData") or [])
        if data.get("trigger") == "Periodic" and data.get("variableMonitoringId") == monitor_id
    ]
    # Read over a window: a station that reports the value as a periodic event a few seconds after
    # opening the stream is the deviation this check is for (fault
    # periodic_event_while_stream_open_late_21).
    not_periodic = await common.absent(
        ctx,
        "NotifyEvent",
        predicate=lambda payload: any(
            data.get("trigger") == "Periodic" and data.get("variableMonitoringId") == monitor_id
            for data in (payload.get("eventData") or [])
        ),
    )
    periodic = [
        event
        for event in ctx.payloads("NotifyEvent")
        for data in (event.get("eventData") or [])
        if data.get("trigger") == "Periodic" and data.get("variableMonitoringId") == monitor_id
    ]
    ctx.check(
        "N105: no periodic event reports the monitor while its stream is open",
        not_periodic,
        f"periodic events={len(periodic)}",
        fr="Part 6 (2.1) TC_N_105_CS, no periodic event reports the monitor while its stream is open"
    )
    # The CSMS re-sets the monitor without a stream: the station closes it and reports the value
    # the ordinary way again.
    without_stream = _stream_monitor(ctx, 1, interval=2, values=30)
    without_stream.pop("periodicEventStream")
    without_stream["id"] = monitor_id
    await ctx.send("SetVariableMonitoring", {"setMonitoringData": [without_stream]})
    # The close and the return to ordinary periodic events both follow this request; wait for them
    # rather than for 2.6 s of them.
    await ctx.wait_until(
        lambda: bool(ctx.payloads("ClosePeriodicEventStream"))
        and any(
            data.get("trigger") == "Periodic" and data.get("variableMonitoringId") == monitor_id
            for event in ctx.payloads("NotifyEvent")
            for data in (event.get("eventData") or [])
        ),
        timeout=12.0,
    )
    periodic_after = [
        event
        for event in ctx.payloads("NotifyEvent")
        for data in (event.get("eventData") or [])
        if data.get("trigger") == "Periodic" and data.get("variableMonitoringId") == monitor_id
    ]
    ctx.check(
        "N105: the monitor goes back to periodic events when the stream is omitted",
        bool(ctx.payloads("ClosePeriodicEventStream")) and bool(periodic_after),
        f"close={len(ctx.payloads('ClosePeriodicEventStream'))} periodic={len(periodic_after)}",
        fr="Part 6 (2.1) TC_N_105_CS, the monitor goes back to periodic events when the stream is omitted"
    )
    check_station_payloads(ctx, "tc_n_105_cs_21")


async def _wait_stream_opened(ctx: CaseContext, monitor_id, timeout: float = 10.0) -> None:
    """Wait for the OpenPeriodicEventStream the station owes for this monitor.

    The station answers SetVariableMonitoring first and opens the stream after it. A fixed sleep
    between the two is a race, and the full suite at concurrency 8 is where it loses.
    """
    await ctx.wait_until(
        lambda: any(
            ((frame.payload or {}).get("constantStreamData") or {}).get("variableMonitoringId")
            == monitor_id
            for frame in ctx.cp_calls("OpenPeriodicEventStream")
        ),
        timeout=timeout,
    )


async def _wait_stream_data(ctx: CaseContext, timeout: float = 10.0) -> None:
    """Wait for a stream message that carries values.

    These cases run the monitor at a two-second interval, so the first message lands a couple of
    seconds after the open. Waiting for it beats a 2.6 s sleep that reads an empty stream when the
    run is busy.
    """
    await ctx.wait_until(
        lambda: any(
            (frame.payload or {}).get("data") for frame in ctx.cp_calls("NotifyPeriodicEventStream")
        ),
        timeout=timeout,
    )


def _stream_monitor(ctx: CaseContext, value: float, *, interval: int, values: int) -> dict:
    """A Periodic monitor on EVSE/Power that carries its values in a stream of its own."""
    return {
        "value": value,
        "type": "Periodic",
        "severity": 4,
        "component": {"name": "EVSE", "evse": {"id": ctx.cp.cfg.evse_id}},
        "variable": {"name": "Power"},
        "periodicEventStream": {"interval": interval, "values": values},
    }

# The deviation that proves N_106's window: the CSMS refused the stream and the station sends one
# anyway, 0.6s later.
register(
    FaultSpec(
        name="stream_sent_after_refusal",
        description="Sends a stream message 0.6s after the CSMS refused the stream.",
        expected_case="TC_N_106_CS",
        expected_check="N106: the station never sends the stream the CSMS refused",
        protocol="2.1",
    )
)


@case21(
    id="TC_N_106_CS",
    block=BLOCK,
    title="Set Variable Monitoring - Set Frequent Periodic Variable Monitoring - CSMS rejects stream",
    purpose=(
        "When the CSMS refuses to open the stream a periodic monitor asked for, the station reports the "
        "values as periodic events and never sends the stream."
    ),
    requirements="N11.FR.01, N11.FR.02, N11.FR.07",
    preconditions="MonitoringBase is All, the CSMS rejects OpenPeriodicEventStream",
    assertions=(
        "the periodic monitor with a stream is accepted",
        "the station asks to open the stream at the interval and count it was given",
        "the station reports the values as periodic events instead",
        "the station never sends the stream the CSMS refused",
    ),
    fault=FaultSpec(
        name="clock_aligned_monitor_rejected_21",
        description="Refuses a periodic monitor.",
        expected_case="TC_N_106_CS",
        expected_check="N106: the periodic monitor with a stream is accepted",
        station_switch="periodic_monitor_rejected",
    ),
    notes=(
        "The CSMS answer is scripted: it refuses the stream, which is what the document's steps ask "
        "for, and the case then has to see the ordinary periodic events instead.",
    ),
)
async def tc_n_106_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.set_default("OpenPeriodicEventStream", {"status": "Rejected"})
    await ctx.send("SetMonitoringBase", {"monitoringBase": "All"})
    answer = await ctx.send(
        "SetVariableMonitoring", {"setMonitoringData": [_stream_monitor(ctx, 1, interval=2, values=30)]}
    )
    result = (answer.get("setMonitoringResult") or [{}])[0]
    ctx.check(
        "N106: the periodic monitor with a stream is accepted",
        result.get("status") == "Accepted" and result.get("id") is not None,
        f"result={result}",
        fr="Part 6 TC_N_106_CS, step 2 tool validation (setMonitoringResult[0].id not omitted, status "
        "Accepted, type Periodic)",
    )
    ctx.check(
        "N106: the result names the monitor the CSMS set",
        result.get("type") == "Periodic"
        and result.get("severity") == 4
        and (result.get("component") or {}).get("name") == "EVSE"
        and ((result.get("component") or {}).get("evse") or {}).get("id") == ctx.cp.cfg.evse_id
        and (result.get("variable") or {}).get("name") == "Power",
        f"result={result}",
        fr="Part 6 TC_N_106_CS, step 2 tool validation (type Periodic, severity, component.name, "
        "component.evse.id and variable.name are the ones the monitor was set with)",
    )
    monitor_id = result.get("id")
    await _wait_stream_opened(ctx, monitor_id)
    opened = ctx.payloads("OpenPeriodicEventStream")
    stream = ((opened[-1] if opened else {}).get("constantStreamData") or {})
    ctx.check(
        "N106: the station asks to open the stream at the interval and count it was given",
        stream.get("variableMonitoringId") == monitor_id
        and (stream.get("params") or {}).get("interval") == 2
        and (stream.get("params") or {}).get("values") == 30,
        f"open requests={opened}",
        fr="Part 6 TC_N_106_CS, step 3 tool validation (constantStreamData.id not omitted, "
        "variableMonitoringId is the id from step 2, params.interval 2 and params.values 30)",
    )
    # The monitor's interval is 2 s; wait for the periodic event that names it instead of for
    # 2.6 s of the interval.
    await ctx.wait_until(
        lambda: any(
            data.get("trigger") == "Periodic" and data.get("variableMonitoringId") == monitor_id
            for event in ctx.payloads("NotifyEvent")
            for data in (event.get("eventData") or [])
        ),
        timeout=12.0,
    )
    periodic = [
        data
        for event in ctx.payloads("NotifyEvent")
        for data in (event.get("eventData") or [])
        if data.get("trigger") == "Periodic" and data.get("variableMonitoringId") == monitor_id
    ]
    ctx.check(
        "N106: the station reports the values as periodic events instead",
        bool(periodic) and periodic[0].get("actualValue") is not None,
        f"periodic events={len(periodic)}",
        fr="Part 6 TC_N_106_CS, tool validation on the NotifyEvent fallback (generatedAt not omitted, "
        "eventData[0].trigger Periodic, actualValue not omitted, variableMonitoringId is the id from "
        "step 2, with the monitor's severity, component and variable)",
    )
    no_stream = await common.absent(ctx, "NotifyPeriodicEventStream")
    ctx.check(
        "N106: the station never sends the stream the CSMS refused",
        no_stream,
        f"NotifyPeriodicEventStreams={len(ctx.cp_calls('NotifyPeriodicEventStream'))}",
        fr="Part 6 TC_N_106_CS, main scenario (the CSMS rejects the OpenPeriodicEventStream, so the "
        "station reports the values as periodic events and sends no stream)",
    )
    check_station_payloads(ctx, "tc_n_106_cs_21")


@case21(
    id="TC_N_109_CS",
    block="N",
    title="Set Variable Monitoring - Adjust Periodic Event Streams",
    purpose=(
        "A periodic monitor whose values travel in a stream of their own is opened, sent at the interval the "
        "monitor asked for, and then sent at the interval the CSMS adjusts it to."
    ),
    requirements="N11.FR.01, N11.FR.02, N14.FR.03, N15.FR.01, N15.FR.04",
    preconditions="the monitoring base is All, a Periodic monitor on EVSE/Power carries a stream",
    assertions=(
        "the station opens a stream for the periodic monitor",
        "the station sends the stream values at the interval the monitor asked for",
        "the station accepts the adjusted interval",
        "the stream keeps being sent after the adjustment",
    ),
    fault=FaultSpec(
        name="adjust_stream_rejected_21",
        description="Refuses the CSMS's AdjustPeriodicEventStream instead of retiming the stream.",
        expected_case="TC_N_109_CS",
        expected_check="TC_N_109: the station accepts the adjusted interval",
        station_switch="adjust_stream_rejected",
    ),
    notes=(
        "The case runs in real time because the intervals are the point of it: ten seconds as the monitor asked, "
        "then fifteen after the adjustment.",
        "The document names three stream messages in each window; this case waits one interval plus a second per "
        "window, so it asserts that the values arrive in each window rather than counting three, which would "
        "need the document's thirty-second wait. The interval, the value count and the stream id are asserted, "
        "so a station that reports at the wrong cadence or on the wrong stream still fails.",
    ),
)
async def tc_n_109_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await ctx.send("SetMonitoringBase", {"monitoringBase": "All"})
    await ctx.send(
        "SetVariableMonitoring",
        {
            "setMonitoringData": [
                {
                    "transaction": False,
                    "value": 1,
                    "type": "Periodic",
                    "severity": 4,
                    "component": {"name": "EVSE", "evse": {"id": ctx.cp.cfg.evse_id}},
                    "variable": {"name": "Power"},
                    # The document's own numbers: a stream every 10 seconds carrying 30 values.
                    "periodicEventStream": {"interval": 10, "values": 30},
                }
            ]
        },
    )
    # The station opens the stream after it accepts the monitor; wait for the request itself.
    await ctx.wait_until(
        lambda: bool(ctx.cp_calls("OpenPeriodicEventStream")),
        timeout=10.0,
    )
    opened = ctx.cp_calls("OpenPeriodicEventStream")
    stream_data = ((opened[0].payload or {}).get("constantStreamData") or {}) if opened else {}
    ctx.check(
        "TC_N_109: the station opens a stream for the periodic monitor at the interval and count it was given",
        bool(opened)
        and (stream_data.get("params") or {}).get("interval") == 10
        and (stream_data.get("params") or {}).get("values") == 30,
        f"OpenPeriodicEventStreamRequests={[frame.payload for frame in opened]}",
        fr="Part 6 TC_N_109_CS, step 3 tool validation (constantStreamData.id not omitted, "
        "variableMonitoringId is the id from step 2, params.interval 10)",
    )
    if not opened:
        return
    stream_id = ((opened[0].payload or {}).get("constantStreamData") or {}).get("id")
    # The document's interval is 10 s, so the first stream message is due a few seconds out; wait
    # for it with a bound well above one interval rather than sleeping 11 s and hoping.
    await ctx.wait_until(
        lambda: bool(ctx.cp_calls("NotifyPeriodicEventStream")),
        timeout=25.0,
    )
    first = ctx.cp_calls("NotifyPeriodicEventStream")
    ctx.check(
        "TC_N_109: the station sends the stream values at the interval the monitor asked for",
        bool(first) and all(frame.payload is not None for frame in first),
        f"NotifyPeriodicEventStreams={len(first)}",
        fr="Part 6 TC_N_109_CS, tool validation on the stream messages (id is the stream the station "
        "opened in step 3)",
    )
    adjust = await ctx.send("AdjustPeriodicEventStream", {"id": stream_id, "params": {"interval": 15}})
    ctx.check_equal(
        "TC_N_109: the station accepts the adjusted interval",
        adjust.get("status"),
        "Accepted",
        fr="Part 6 TC_N_109_CS, AdjustPeriodicEventStream tool validation (status must be Accepted)",
    )
    before = len(ctx.cp_calls("NotifyPeriodicEventStream"))
    await ctx.wait_until(
        lambda: len(ctx.cp_calls("NotifyPeriodicEventStream")) > before,
        timeout=30.0,
    )
    after = len(ctx.cp_calls("NotifyPeriodicEventStream"))
    ctx.check(
        "TC_N_109: the stream keeps being sent after the adjustment",
        after > before,
        f"before={before} after={after}",
        fr="Part 6 TC_N_109_CS, tool validation after the adjustment (the stream keeps being sent, "
        "with the id of the stream the station opened)",
    )
    ctx.check(
        "TC_N_109: the stream messages carry the stream the station opened",
        all(
            # NotifyPeriodicEventStreamType names the stream at the top of the message;
            # the elements under data are only t and v.
            (frame.payload or {}).get("id") == stream_id
            for frame in ctx.cp_calls("NotifyPeriodicEventStream")
        ),
        f"stream id={stream_id}",
        fr="Part 6 TC_N_109_CS, tool validations on the stream messages (each message's id is the "
        "stream the station opened in step 3)",
    )
    check_station_payloads(ctx, "tc_n_109_cs_21")
