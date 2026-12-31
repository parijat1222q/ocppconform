"""1.6J core cases: boot, and a regular charging session.

Each case follows the steps of the OCPP 1.6 test case document and asserts what the
document's tool validations ask for. The assertions are written here in our own
words; the case id and the document's step numbers are the reference.
"""

from __future__ import annotations

import base64
import time

from .. import tls
from ..case16 import Case16Context, case16
from ..cp16 import ChargePoint16Config
from ..csms16 import Csms16Config
from ..faults import FaultSpec


@case16(
    id="TC_001_CS",
    title="Cold Boot Charge Point",
    section="2.1.1",
    purpose="A station that boots, is refused once, retries, and then reports itself available.",
    requirements="1.6 §4.2.1, BootNotification",
    preconditions="the station is powered off and the CSMS is reachable",
    assertions=(
        "the station sends a BootNotification when it powers up",
        "the station sends BootNotification again after the interval the CSMS gave",
        "the second BootNotification is the one the CSMS accepts",
        "the station reports connector 0 as Available after the accepted boot",
        "the station sends a Heartbeat once the CSMS interval has passed",
    ),
    fault=FaultSpec(
        name="no_boot_retry_after_rejected",
        description="Does not retry BootNotification after the CSMS rejects it.",
        expected_case="TC_001_CS",
        expected_check="the station sends BootNotification again after the interval the CSMS gave",
    ),
    csms_config=lambda cfg: setattr(cfg, "boot_status", "Rejected"),
    notes="The CSMS answers the first BootNotification with Rejected and every later one with Accepted.",
)
async def tc_001_cs(ctx: Case16Context) -> None:
    # The CSMS rejects the first boot and accepts every boot after it.
    calls = {"boots": 0}

    def boot_answer(payload):
        calls["boots"] += 1
        status = "Rejected" if calls["boots"] == 1 else "Accepted"
        return {"status": status, "currentTime": _now(), "interval": 1}

    ctx.csms.on("BootNotification", boot_answer)
    ctx.cp.configuration["HeartbeatInterval"] = "1"
    ctx.cp.cfg.auto_heartbeat = True

    await ctx.cp.boot_with_retry(attempts=3, interval=0.3)
    await ctx.settle(1.6)

    boots = ctx.cp_calls("BootNotification")
    ctx.check("the station sends a BootNotification when it powers up", len(boots) >= 1,
              f"{len(boots)} BootNotification(s) sent",
              fr="OCTT 1.6 (2026-02) TC_001_CS, step 1: the Charge Point sends a BootNotification.req after the power cycle")
    ctx.check("the station sends BootNotification again after the interval the CSMS gave",
              len(boots) >= 2, f"{len(boots)} BootNotification(s) sent",
              fr="OCTT 1.6 (2026-02) TC_001_CS, step 3 tool validation: send BootNotification after the interval specified in "
              "the BootNotification.conf from step 2")
    ctx.check("the second BootNotification is the one the CSMS accepts",
              ctx.cp.registration_status == "Accepted", f"status {ctx.cp.registration_status!r}",
              fr="OCTT 1.6 (2026-02) TC_001_CS, step 4 tool validation: the BootNotification.conf status is Accepted")

    status_calls = ctx.cp_calls("StatusNotification")
    connector0 = [call for call in status_calls if call["payload"].get("connectorId") == 0]
    ctx.check("the station reports connector 0 as Available after the accepted boot",
              bool(connector0) and connector0[0]["payload"].get("status") == "Available",
              f"connector 0 statuses {[c['payload'].get('status') for c in connector0]}",
              fr="OCTT 1.6 (2026-02) TC_001_CS, step 5 tool validation: StatusNotification.req status is Available, sent per "
              "connector and for connectorId 0")

    heartbeats = ctx.cp_calls("Heartbeat")
    ctx.check("the station sends a Heartbeat once the CSMS interval has passed",
              len(heartbeats) >= 1, f"{len(heartbeats)} Heartbeat(s) sent",
              fr="OCTT 1.6 (2026-02) TC_001_CS, step 7 tool validation: send a Heartbeat.req every x seconds, where x is the "
              "interval from step 4")


@case16(
    id="TC_003_CS",
    title="Regular Charging Session - Plugin First",
    section="2.2.1",
    purpose="A cable is plugged in first, then a tag is presented: the station prepares, "
            "authorizes, starts a transaction, reports meter values and stops it.",
    requirements="1.6 §4.2.2, §4.2.3, §4.2.4, §4.8, §4.9",
    preconditions="the station is booted and accepted",
    assertions=(
        "the connector reports Preparing when the cable is plugged in",
        "the station authorizes the tag before it starts the transaction",
        "the StartTransaction carries the tag, the connector and a meterStart",
        "the connector reports Charging once the transaction started",
        "the station reports meter values for the running transaction",
        "the StopTransaction carries the transaction id, a meterStop and a reason",
        "the connector reports Available once the transaction stopped",
    ),
    fault=FaultSpec(
        name="start_without_authorize",
        description="Starts a transaction without authorizing the tag first.",
        expected_case="TC_003_CS",
        expected_check="the station authorizes the tag before it starts the transaction",
    ),
)
async def tc_003_cs(ctx: Case16Context) -> None:
    ctx.cp.configuration["MeterValueSampleInterval"] = "1"
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    await ctx.cp.meter_values(transaction_id, 1, 123.4)
    await ctx.cp.stop_transaction(transaction_id, meter_stop=500, reason="Local")
    await ctx.cp.status_notification(1, "Available")
    await ctx.settle(0.1)

    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing when the cable is plugged in",
              "Preparing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_003_CS, step 1 tool validation: StatusNotification.req status is Preparing"
    )

    order = [call["action"] for call in ctx.cp.calls]
    ctx.check("the station authorizes the tag before it starts the transaction",
              order.index("Authorize") < order.index("StartTransaction") if "Authorize" in order and "StartTransaction" in order else False,
              f"order {order}",
              fr="OCTT 1.6 (2026-02) TC_003_CS, steps 3 and 5: the Authorize.req comes before the StartTransaction.req")

    start_payload = ctx.cp_calls("StartTransaction")[0]["payload"]
    ctx.check("the StartTransaction carries the tag, the connector and a meterStart",
              start_payload.get("idTag") == ctx.cp.cfg.id_tag
              and start_payload.get("connectorId") == 1
              and start_payload.get("meterStart") == 0,
              f"payload {start_payload}",
              fr="OCTT 1.6 (2026-02) TC_003_CS, step 5: StartTransaction.req carries the idTag, the connectorId and a meterStart")

    ctx.check("the connector reports Charging once the transaction started",
              "Charging" in statuses, f"statuses {statuses}",
              fr="OCTT 1.6 (2026-02) TC_003_CS, step 7 tool validation: StatusNotification.req status is Charging")

    meters = ctx.cp_calls("MeterValues")
    ctx.check("the station reports meter values for the running transaction",
              bool(meters) and meters[0]["payload"].get("transactionId") == transaction_id,
              f"{len(meters)} MeterValues, first {meters[0]['payload'] if meters else None}",
        fr="OCTT 1.6 (2026-02) TC_003_CS, the station reports meter values for the running transaction"
    )

    stop_payload = ctx.cp_calls("StopTransaction")[0]["payload"]
    ctx.check("the StopTransaction carries the transaction id, a meterStop and a reason",
              stop_payload.get("transactionId") == transaction_id
              and stop_payload.get("meterStop") == 500
              and stop_payload.get("reason") == "Local",
              f"payload {stop_payload}",
        fr="OCTT 1.6 (2026-02) TC_003_CS, the StopTransaction carries the transaction id, a meterStop and a reason"
    )

    ctx.check("the connector reports Available once the transaction stopped",
              statuses and statuses[-1] == "Available", f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_003_CS, the connector reports Available once the transaction stopped"
    )


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@case16(
    id="TC_002_CS",
    title="Cold Boot Charge Point - Pending",
    section="2.1.2",
    purpose="A station answered Pending retrieves and sets configuration before it retries the boot.",
    requirements="1.6 §4.2.1, §4.7, §4.8",
    preconditions="the station is powered off and the CSMS is reachable",
    assertions=(
        "the CSMS answers the first BootNotification with Pending",
        "the station answers GetConfiguration while it is pending",
        "the station accepts the ChangeConfiguration it is sent while pending",
        "the station sends BootNotification again after the interval the CSMS gave",
        "the station reports connector 0 as Available once the boot is accepted",
        "the station sends a Heartbeat once the CSMS interval has passed",
    ),
    fault=FaultSpec(
        name="no_boot_retry_after_pending",
        description="Does not retry BootNotification after the CSMS answers Pending.",
        expected_case="TC_002_CS",
        expected_check="the station sends BootNotification again after the interval the CSMS gave",
    ),
    notes="The CSMS answers the first boot Pending, configures the station, then accepts the retry.",
)
async def tc_002_cs(ctx: Case16Context) -> None:
    boots = {"count": 0, "first_status": None}
    exchange: dict = {}

    def boot_answer(payload):
        boots["count"] += 1
        status = "Pending" if boots["count"] == 1 else "Accepted"
        if boots["count"] == 1:
            boots["first_status"] = status
        return {"status": status, "currentTime": _now(), "interval": 1}

    async def while_pending() -> None:
        exchange["configuration"] = await ctx.send("GetConfiguration", {})
        exchange["changed"] = await ctx.send(
            "ChangeConfiguration", {"key": "MeterValueSampleInterval", "value": "30"}
        )

    ctx.csms.on("BootNotification", boot_answer)
    ctx.cp.configuration["HeartbeatInterval"] = "1"
    ctx.cp.cfg.auto_heartbeat = True
    ctx.cp.on_pending = while_pending

    await ctx.cp.boot_with_retry(attempts=3, interval=0.3)
    await ctx.settle(1.6)

    ctx.check_equal("the CSMS answers the first BootNotification with Pending",
                    boots["first_status"], "Pending",
                    fr="OCTT 1.6 (2026-02) TC_002_CS, step 2 tool validation: the BootNotification.conf status is Pending")
    ctx.check("the station answers GetConfiguration while it is pending",
              bool(exchange.get("configuration", {}).get("configurationKey")),
              f"answer {exchange.get('configuration')}",
              fr="OCTT 1.6 (2026-02) TC_002_CS, steps 3 and 4: the station answers GetConfiguration while the boot is Pending")
    ctx.check_equal("the station accepts the ChangeConfiguration it is sent while pending",
                    exchange.get("changed", {}).get("status"), "Accepted",
                    fr="OCTT 1.6 (2026-02) TC_002_CS, step 6 tool validation: ChangeConfiguration.conf status is Accepted")
    ctx.check("the station sends BootNotification again after the interval the CSMS gave",
              len(ctx.cp_calls("BootNotification")) >= 2,
              f"{len(ctx.cp_calls('BootNotification'))} BootNotification(s)",
              fr="OCTT 1.6 (2026-02) TC_002_CS, step 7 tool validation: send BootNotification after the interval specified in "
              "the BootNotification.conf from step 2")
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the station reports connector 0 as Available once the boot is accepted",
              "Available" in statuses, f"statuses {statuses}",
              fr="OCTT 1.6 (2026-02) TC_002_CS, step 9 tool validation: StatusNotification.req status is Available")
    ctx.check("the station sends a Heartbeat once the CSMS interval has passed",
              len(ctx.cp_calls("Heartbeat")) >= 1,
              f"{len(ctx.cp_calls('Heartbeat'))} Heartbeat(s)",
              fr="OCTT 1.6 (2026-02) TC_002_CS, step 11 tool validation: send a Heartbeat.req every x seconds, "
              "where x is the interval from step 8")


@case16(
    id="TC_004_1_CS",
    title="Regular Charging Session - Identification First",
    section="2.2.2",
    purpose="A tag is presented before the cable: the station starts the transaction without authorizing twice.",
    requirements="1.6 §4.2.2, §4.2.3",
    preconditions="the tag is authorized and the connector is Available",
    assertions=(
        "the station starts the transaction once the cable is plugged in",
        "the StartTransaction carries the tag that was authorized",
        "the station reports the connector as Charging",
    ),
    fault=FaultSpec(
        name="no_charging_status_after_start",
        description="Never reports the connector as Charging after the transaction starts.",
        expected_case="TC_004_1_CS",
        expected_check="the station reports the connector as Charging",
    ),
)
async def tc_004_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    authorized = await ctx.cp.authorize(ctx.cp.cfg.id_tag)
    ctx.check_equal("the CSMS authorizes the tag before the cable is plugged in",
                    authorized.get("idTagInfo", {}).get("status"), "Accepted",
                    fr="OCTT 1.6 (2026-02) TC_004_1_CS, step 4 tool validation: the Authorize.conf idTagInfo.status is Accepted")

    await ctx.cp.start_after_authorization(1, meter_start=0)
    await ctx.settle(0.1)

    ctx.check("the station starts the transaction once the cable is plugged in",
              bool(ctx.cp_calls("StartTransaction")),
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
              fr="OCTT 1.6 (2026-02) TC_004_1_CS, step 3: the Charge Point sends a StartTransaction.req once the cable is plugged in")
    payload = ctx.cp_calls("StartTransaction")[0]["payload"] if ctx.cp_calls("StartTransaction") else {}
    ctx.check("the StartTransaction carries the tag that was authorized",
              payload.get("idTag") == ctx.cp.cfg.id_tag, f"idTag {payload.get('idTag')!r}",
              fr="OCTT 1.6 (2026-02) TC_004_1_CS, step 3 with step 4 tool validation: the StartTransaction.req carries the tag the "
              "CSMS authorized and the conf is Accepted")
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the station reports the connector as Charging",
              "Charging" in statuses, f"statuses {statuses}",
              fr="OCTT 1.6 (2026-02) TC_004_1_CS, step 5 tool validation: StatusNotification.req status is Charging")


@case16(
    id="TC_004_2_CS",
    title="Regular Charging Session - Identification First - ConnectionTimeOut",
    section="2.2.3",
    purpose="A connector left unused after authorization goes back to Available when ConnectionTimeOut passes.",
    requirements="1.6 §4.2.2, §4.8 ConnectionTimeOut",
    preconditions="the tag is authorized and the cable is plugged in",
    assertions=(
        "the connector reports Preparing while the EV has not started",
        "the connector reports Available once ConnectionTimeOut has passed",
    ),
    fault=FaultSpec(
        name="no_available_after_connection_timeout",
        description="Leaves the connector Preparing after ConnectionTimeOut has passed.",
        expected_case="TC_004_2_CS",
        expected_check="the connector reports Available once ConnectionTimeOut has passed",
    ),
    notes="ConnectionTimeOut is configured to a fraction of a second so the case does not wait a minute.",
)
async def tc_004_2_cs(ctx: Case16Context) -> None:
    ctx.cp.configuration["ConnectionTimeOut"] = "1"
    await ctx.cp.boot()
    await ctx.cp.authorize(ctx.cp.cfg.id_tag)
    await ctx.cp.status_notification(1, "Preparing")
    await ctx.cp.connection_timeout(1, seconds=0.3)
    await ctx.settle(0.1)

    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing while the EV has not started",
              "Preparing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_004_2_CS, step 3 tool validation: StatusNotification.req status is Preparing"
    )
    ctx.check("the connector reports Available once ConnectionTimeOut has passed",
              statuses and statuses[-1] == "Available", f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_004_2_CS, step 2 tool validation: StatusNotification.req status is Available"
        "once ConnectionTimeOut passed"
    )


@case16(
    id="TC_005_1_CS",
    title="EV Side Disconnected - stop and unlock both configured true",
    section="2.3.3",
    purpose="With both disconnect keys true, pulling the cable at the EV ends the transaction and releases the connector.",
    requirements="1.6 §4.2.4, StopTransactionOnEVSideDisconnect, UnlockConnectorOnEVSideDisconnect",
    preconditions="a transaction is running and the station is not on a fixed cable",
    assertions=(
        "the station sends StopTransaction when the EV side disconnects",
        "the StopTransaction names the transaction that was running",
        "the connector reports Finishing",
        "the connector ends up Available",
    ),
    fault=FaultSpec(
        name="no_stop_on_ev_disconnect",
        description="Keeps the transaction running when the EV side disconnects.",
        expected_case="TC_005_1_CS",
        expected_check="the station sends StopTransaction when the EV side disconnects",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"StopTransactionOnEVSideDisconnect": "true", "UnlockConnectorOnEVSideDisconnect": "true"}
    ),
)
async def tc_005_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    await ctx.cp.ev_disconnected(1, meter_stop=900)
    await ctx.settle(0.1)

    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the station sends StopTransaction when the EV side disconnects", bool(stops),
              f"{len(stops)} StopTransaction(s)",
              fr="OCTT 1.6 (2026-02) TC_005_1_CS, step 1 tool validation: the StopTransaction.req reason is EVDisconnected")
    ctx.check("the StopTransaction names the transaction that was running",
              bool(stops) and stops[0]["payload"].get("transactionId") == transaction_id,
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_005_1_CS, step 1: the StopTransaction.req names the transaction that was"
        "running"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing", "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_005_1_CS, step 3 tool validation: StatusNotification.req status is Finishing"
    )
    ctx.check("the connector ends up Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_005_1_CS, step 6 tool validation: StatusNotification.req status is Available"
        "once the cable is out of the Charge Point"
    )


@case16(
    id="TC_068_CS",
    title="Stop transaction - the idTag matches the one that started it",
    section="2.3.1",
    purpose="The station stops a running transaction for the tag that started it, and only for that tag.",
    requirements="1.6 §4.2.4",
    preconditions="a transaction is running",
    assertions=(
        "a different tag does not stop the transaction",
        "the tag that started the transaction does stop it",
        "the StopTransaction carries the tag that started the transaction",
        "the connector reports Finishing",
    ),
    fault=FaultSpec(
        name="stop_with_any_tag",
        description="Stops the transaction for any tag, not only the one that started it.",
        expected_case="TC_068_CS",
        expected_check="a different tag does not stop the transaction",
    ),
)
async def tc_068_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")

    outcome = await ctx.cp.swipe_tag(ctx.cp.cfg.invalid_id_tag, 1)
    stops_after_other = len(ctx.cp_calls("StopTransaction"))
    ctx.check("a different tag does not stop the transaction", stops_after_other == 0,
              f"outcome {outcome!r}, {stops_after_other} StopTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_068_CS, 1.6 §4.2.4: only the idTag that started the transaction can stop it"
    )

    await ctx.cp.swipe_tag(ctx.cp.cfg.id_tag, 1)
    await ctx.settle(0.1)
    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the tag that started the transaction does stop it", bool(stops),
              f"{len(stops)} StopTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_068_CS, 1.6 §4.2.4: the idTag that started the transaction stops it when it is"
        "swiped again"
    )
    ctx.check("the StopTransaction carries the tag that started the transaction",
              bool(stops) and stops[0]["payload"].get("idTag") == ctx.cp.cfg.id_tag
              and stops[0]["payload"].get("transactionId") == transaction_id,
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_068_CS, step 1: the StopTransaction.req carries the idTag and transactionId of"
        "the running transaction"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing", "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_068_CS, step 3 tool validation: StatusNotification.req status is Finishing"
    )


@case16(
    id="TC_069_CS",
    title="Stop transaction - the parentIdTag matches the one that started it",
    section="2.3.2",
    purpose="A different tag that shares the parent tag of the running transaction stops it.",
    requirements="1.6 §4.2.4",
    preconditions="a transaction is running with a tag that has a parent tag",
    assertions=(
        "the station authorizes the different tag before it stops",
        "the CSMS answers with the parent tag the transaction started under",
        "the StopTransaction carries the different tag",
        "the connector reports Finishing",
    ),
    fault=FaultSpec(
        name="ignore_parent_id_tag",
        description="Ignores a different tag that shares the parent tag of the running transaction.",
        expected_case="TC_069_CS",
        expected_check="the StopTransaction carries the different tag",
    ),
    csms_config=lambda cfg: setattr(cfg, "parent_id_tag", "PARENT-16"),
)
async def tc_069_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    other_tag = "TAG-16-OTHER1"

    outcome = await ctx.cp.swipe_tag(other_tag, 1)
    await ctx.settle(0.1)

    authorizes = ctx.cp_calls("Authorize")
    ctx.check("the station authorizes the different tag before it stops",
              any(call["payload"].get("idTag") == other_tag for call in authorizes),
              f"authorized tags {[call['payload'].get('idTag') for call in authorizes]}",
        fr="OCTT 1.6 (2026-02) TC_069_CS, step 1: the Charge Point sends an Authorize.req for the tag that was"
        "swiped"
    )
    ctx.check_equal("the CSMS answers with the parent tag the transaction started under",
                    ctx.cp.cfg.parent_id_tag, "PARENT-16",
        fr="OCTT 1.6 (2026-02) TC_069_CS, step 2: the Authorize.conf carries the parentIdTag the transaction"
        "started under"
    )
    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the StopTransaction carries the different tag",
              bool(stops) and stops[0]["payload"].get("idTag") == other_tag,
              f"outcome {outcome!r}, payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_069_CS, step 3: the StopTransaction.req carries the idTag that stopped the"
        "transaction"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing", "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_069_CS, step 5 tool validation: StatusNotification.req status is Finishing"
    )


@case16(
    id="TC_005_2_CS",
    title="EV Side Disconnected - stop configured true, unlock false",
    section="2.3.4",
    purpose="With unlocking disabled, the transaction still ends but the connector stays locked.",
    requirements="1.6 §4.2.4, UnlockConnectorOnEVSideDisconnect",
    preconditions="a transaction is running and UnlockConnectorOnEVSideDisconnect is false",
    assertions=(
        "the station sends StopTransaction when the EV side disconnects",
        "the connector reports Finishing or Available",
        "the station does not release the connector",
    ),
    fault=FaultSpec(
        name="unlock_when_configured_not_to",
        description="Releases the connector although UnlockConnectorOnEVSideDisconnect is false.",
        expected_case="TC_005_2_CS",
        expected_check="the station does not release the connector",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"StopTransactionOnEVSideDisconnect": "true", "UnlockConnectorOnEVSideDisconnect": "false"}
    ),
)
async def tc_005_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    await ctx.cp.ev_disconnected(1, meter_stop=900)
    await ctx.settle(0.1)

    ctx.check("the station sends StopTransaction when the EV side disconnects",
              bool(ctx.cp_calls("StopTransaction")), f"{len(ctx.cp_calls('StopTransaction'))} stop(s)",
        fr="OCTT 1.6 (2026-02) TC_005_2_CS, 1.6 §4.2.4 with StopTransactionOnEVSideDisconnect true: the"
        "transaction is stopped"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing or Available",
              any(status in ("Finishing", "Available") for status in statuses), f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_005_2_CS, the connector reports Finishing or Available once the transaction"
        "ended"
    )
    ctx.check("the station does not release the connector", not ctx.cp.unlock_events,
              f"unlocked connectors {ctx.cp.unlock_events}",
        fr="OCTT 1.6 (2026-02) TC_005_2_CS, 1.6 §4.2.4 with UnlockConnectorOnEVSideDisconnect false: the"
        "connector is not released"
    )


@case16(
    id="TC_005_3_CS",
    title="EV Side Disconnected - stop and unlock both configured false",
    section="2.3.5",
    purpose="With both keys false the transaction survives the disconnect and only the CSMS can stop it.",
    requirements="1.6 §4.2.4, StopTransactionOnEVSideDisconnect",
    preconditions="a transaction is running, both disconnect keys are false",
    assertions=(
        "the station does not send StopTransaction when the EV side disconnects",
        "the connector reports SuspendedEV or SuspendedEVSE",
        "the CSMS can still stop the transaction with RemoteStopTransaction",
        "the connector reports Finishing once the transaction stopped",
    ),
    fault=FaultSpec(
        name="stop_on_ev_disconnect_when_disabled",
        description="Stops the transaction on EV disconnect although the key is false.",
        expected_case="TC_005_3_CS",
        expected_check="the station does not send StopTransaction when the EV side disconnects",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"StopTransactionOnEVSideDisconnect": "false", "UnlockConnectorOnEVSideDisconnect": "false"}
    ),
)
async def tc_005_3_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    await ctx.cp.ev_disconnected(1, meter_stop=900)
    await ctx.settle(0.1)

    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the station does not send StopTransaction when the EV side disconnects", not stops,
              f"{len(stops)} StopTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_005_3_CS, 1.6 §4.2.4 with StopTransactionOnEVSideDisconnect false: the"
        "transaction keeps running"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports SuspendedEV or SuspendedEVSE",
              any(status in ("SuspendedEV", "SuspendedEVSE") for status in statuses), f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_005_3_CS, the connector reports a suspended state while the transaction keeps"
        "running"
    )

    answer = await ctx.send("RemoteStopTransaction", {"transactionId": transaction_id})
    ctx.check_equal("the CSMS can still stop the transaction with RemoteStopTransaction",
                    answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_005_3_CS, 1.6 §5.12: the CSMS stops the transaction that the EV side"
        "disconnect left running"
    )
    await ctx.cp.remote_stop(transaction_id)
    await ctx.settle(0.1)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing once the transaction stopped",
              "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_005_3_CS, the connector reports Finishing once the transaction stopped"
    )


@case16(
    id="TC_007_1_CS",
    title="Regular Start Charging Session - Cached Id",
    section="2.4.1",
    purpose="A cached tag starts a session without asking the CSMS, because LocalPreAuthorize says so.",
    requirements="1.6 §4.2.2, AuthorizationCacheEnabled, LocalPreAuthorize",
    preconditions="AuthorizationCacheEnabled and LocalPreAuthorize are true and the tag is cached",
    assertions=(
        "the station does not authorize a cached tag with the CSMS",
        "the station still starts the transaction",
        "the connector reports Preparing and then Charging",
    ),
    fault=FaultSpec(
        name="authorize_ignores_cache",
        description="Authorizes with the CSMS although the tag is cached and LocalPreAuthorize is true.",
        expected_case="TC_007_1_CS",
        expected_check="the station does not authorize a cached tag with the CSMS",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"AuthorizationCacheEnabled": "true", "LocalPreAuthorize": "true"}
    ),
)
async def tc_007_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # First session fills the cache through a real authorization.
    await ctx.cp.begin_session(1, meter_start=0)
    first = ctx.cp.transactions[max(ctx.cp.transactions)]
    await ctx.cp.stop_transaction(first.transaction_id, meter_stop=100)
    before = len(ctx.cp_calls("Authorize"))

    await ctx.cp.begin_session(1, meter_start=0)
    await ctx.settle(0.1)

    ctx.check("the station does not authorize a cached tag with the CSMS",
              len(ctx.cp_calls("Authorize")) == before,
              f"{len(ctx.cp_calls('Authorize')) - before} extra Authorize.req",
        fr="OCTT 1.6 (2026-02) TC_007_1_CS, 1.6 §4.2.2: a tag in the authorization cache starts without an"
        "Authorize.req"
    )
    ctx.check("the station still starts the transaction",
              len(ctx.cp_calls("StartTransaction")) >= 2,
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_007_1_CS, the transaction starts for the cached tag"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing and then Charging",
              "Preparing" in statuses and "Charging" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_007_1_CS, the connector reports Preparing and then Charging as the session"
        "starts"
    )


@case16(
    id="TC_061_1_CS",
    title="Clear Authorization Data in Authorization Cache - Local",
    section="2.4.2",
    purpose="After the CSMS clears the cache, the station asks the CSMS again for a tag it had cached.",
    requirements="1.6 §4.5 ClearCache, AuthorizationCacheEnabled",
    preconditions="AuthorizationCacheEnabled is true and the tag is cached",
    assertions=(
        "the station answers ClearCache with Accepted",
        "the station authorizes the tag again after the cache was cleared",
        "the station still starts the transaction",
    ),
    fault=FaultSpec(
        name="clear_cache_no_effect",
        description="Keeps the authorization cache after ClearCache.",
        expected_case="TC_061_1_CS",
        expected_check="the station authorizes the tag again after the cache was cleared",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"AuthorizationCacheEnabled": "true", "LocalPreAuthorize": "true"}
    ),
)
async def tc_061_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    first = ctx.cp.transactions[max(ctx.cp.transactions)]
    await ctx.cp.stop_transaction(first.transaction_id, meter_stop=100)

    answer = await ctx.send("ClearCache", {})
    ctx.check_equal("the station answers ClearCache with Accepted", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_061_1_CS, step 2 tool validation: ClearCache.conf status is Accepted"
    )
    before = len(ctx.cp_calls("Authorize"))

    await ctx.cp.begin_session(1, meter_start=0)
    await ctx.settle(0.1)

    ctx.check("the station authorizes the tag again after the cache was cleared",
              len(ctx.cp_calls("Authorize")) > before,
              f"{len(ctx.cp_calls('Authorize')) - before} Authorize.req after ClearCache",
        fr="OCTT 1.6 (2026-02) TC_061_1_CS, 1.6 §4.5 ClearCache: with the cache cleared the tag is authorized by"
        "the CSMS again"
    )
    ctx.check("the station still starts the transaction",
              len(ctx.cp_calls("StartTransaction")) >= 2,
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_061_1_CS, the transaction starts once the CSMS accepts the tag"
    )


@case16(
    id="TC_061_2_CS",
    title="Clear Authorization Data in Authorization Cache - Remote",
    section="2.4.2",
    purpose=(
        "After the CSMS clears the cache, a remote start for the tag that was cached still starts, and the "
        "station asks the CSMS about it again."
    ),
    requirements="1.6 §4.5 ClearCache, AuthorizationCacheEnabled, AuthorizeRemoteTxRequests",
    preconditions="AuthorizationCacheEnabled, LocalPreAuthorize and AuthorizeRemoteTxRequests are true",
    assertions=(
        "the station answers ClearCache with Accepted",
        "the station accepts the remote start for that tag",
        "the station asks the CSMS about the tag again",
        "the transaction starts",
    ),
    fault=FaultSpec(
        name="clear_cache_rejected_remote",
        description="Refuses a ClearCache the CSMS sends.",
        expected_case="TC_061_2_CS",
        expected_check="the station answers ClearCache with Accepted",
        station_switch="clear_cache_rejected",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {
            "AuthorizationCacheEnabled": "true",
            "LocalPreAuthorize": "true",
            "AuthorizeRemoteTxRequests": "true",
        }
    ),
)
async def tc_061_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # The tag is in the cache before the CSMS clears it.
    await ctx.cp.begin_session(1, meter_start=0)
    first = ctx.cp.transactions[max(ctx.cp.transactions)]
    await ctx.cp.stop_transaction(first.transaction_id, meter_stop=100)

    answer = await ctx.send("ClearCache", {})
    ctx.check_equal("the station answers ClearCache with Accepted", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_061_2_CS, step 2 tool validation: ClearCache.conf status is Accepted"
    )
    before = len(ctx.cp_calls("Authorize"))

    remote = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1})
    ctx.check_equal("the station accepts the remote start for that tag", remote.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_061_2_CS, the RemoteStartTransaction for the cleared tag is answered Accepted"
    )
    await ctx.cp.plug_in(1)
    await ctx.settle(0.1)
    ctx.check(
        "the station asks the CSMS about the tag again",
        len(ctx.cp_calls("Authorize")) > before,
        f"{len(ctx.cp_calls('Authorize')) - before} Authorize.req after ClearCache",
        fr="OCTT 1.6 (2026-02) TC_061_2_CS, 1.6 §4.5 ClearCache: with the cache cleared the tag is authorized by"
        "the CSMS again"
    )
    ctx.check(
        "the transaction starts",
        len(ctx.cp_calls("StartTransaction")) >= 2,
        f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_061_2_CS, the transaction starts"
    )


@case16(
    id="TC_010_CS",
    title="Remote Start Charging Session - cable plugged in first",
    section="2.5.1",
    purpose="With the cable already in, a RemoteStartTransaction makes the station authorize and start.",
    requirements="1.6 §5.11 RemoteStartTransaction, §4.2.2",
    preconditions="the cable is plugged in and the connector reports Preparing",
    assertions=(
        "the connector reports Preparing when the cable is plugged in",
        "the station accepts the RemoteStartTransaction",
        "the station authorizes the tag the CSMS named",
        "the StartTransaction names that tag and the connector",
        "the connector reports Charging",
    ),
    fault=FaultSpec(
        name="no_start_after_remote_start",
        description="Accepts a RemoteStartTransaction but never starts the transaction.",
        expected_case="TC_010_CS",
        expected_check="the StartTransaction names that tag and the connector",
    ),
)
async def tc_010_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.status_notification(1, "Preparing")

    answer = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1})
    ctx.check_equal("the station accepts the RemoteStartTransaction", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_010_CS, the station accepts the RemoteStartTransaction"
    )
    await ctx.cp.plug_in(1)
    await ctx.settle(0.1)

    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing when the cable is plugged in",
              "Preparing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_010_CS, step 3 tool validation: StatusNotification.req with the configured"
        "connectorId"
    )
    ctx.check("the station authorizes the tag the CSMS named",
              any(call["payload"].get("idTag") == ctx.cp.cfg.id_tag for call in ctx.cp_calls("Authorize")),
              f"authorized {[c['payload'].get('idTag') for c in ctx.cp_calls('Authorize')]}",
              fr="OCTT 1.6 (2026-02) TC_010_CS, step 7: with AuthorizeRemoteTxRequests true the Charge Point sends an Authorize.req "
              "for the idTag the CSMS named")
    starts = ctx.cp_calls("StartTransaction")
    ctx.check("the StartTransaction names that tag and the connector",
              bool(starts) and starts[0]["payload"].get("idTag") == ctx.cp.cfg.id_tag
              and starts[0]["payload"].get("connectorId") == 1,
              f"payload {starts[0]['payload'] if starts else None}",
              fr="OCTT 1.6 (2026-02) TC_010_CS, step 9: the StartTransaction.req names the idTag and the connectorId")
    ctx.check("the connector reports Charging", "Charging" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_010_CS, step 11: the Charge Point sends a StatusNotification.req once the"
        "transaction started"
    )


@case16(
    id="TC_011_1_CS",
    title="Remote Start Charging Session - remote start first",
    section="2.5.2",
    purpose="With no cable yet, a RemoteStartTransaction prepares the connector, and the cable starts the session.",
    requirements="1.6 §5.11, §4.7 GetConfiguration, AuthorizeRemoteTxRequests",
    preconditions="no cable is plugged in",
    assertions=(
        "the station reports AuthorizeRemoteTxRequests when the CSMS asks for it",
        "the station accepts the RemoteStartTransaction",
        "the connector reports Preparing before the cable is plugged in",
        "the station authorizes the tag because AuthorizeRemoteTxRequests is true",
        "the StartTransaction follows the cable and the connector reports Charging",
    ),
    fault=FaultSpec(
        name="no_preparing_on_remote_start",
        description="Does not report the connector as Preparing after a RemoteStartTransaction.",
        expected_case="TC_011_1_CS",
        expected_check="the connector reports Preparing before the cable is plugged in",
    ),
)
async def tc_011_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    config = await ctx.send("GetConfiguration", {"key": ["AuthorizeRemoteTxRequests"]})
    keys = {entry["key"]: entry["value"] for entry in config.get("configurationKey", [])}
    ctx.check("the station reports AuthorizeRemoteTxRequests when the CSMS asks for it",
              "AuthorizeRemoteTxRequests" in keys, f"answer {config}",
              fr="OCTT 1.6 (2026-02) TC_011_1_CS, step 2 tool validation: the configurationKey.key is AuthorizeRemoteTxRequests")

    answer = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1})
    ctx.check_equal("the station accepts the RemoteStartTransaction", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_011_1_CS, the station accepts the RemoteStartTransaction"
    )
    await ctx.settle(0.1)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing before the cable is plugged in",
              "Preparing" in statuses, f"statuses {statuses}",
              fr="OCTT 1.6 (2026-02) TC_011_1_CS, step 7: the Charge Point sends a StatusNotification.req for the remote start "
              "before the cable is plugged in")

    await ctx.cp.plug_in(1)
    await ctx.settle(0.1)
    ctx.check("the station authorizes the tag because AuthorizeRemoteTxRequests is true",
              bool(ctx.cp_calls("Authorize")),
              f"{len(ctx.cp_calls('Authorize'))} Authorize.req",
              fr="OCTT 1.6 (2026-02) TC_011_1_CS, step 5: with AuthorizeRemoteTxRequests true the Charge Point sends an "
              "Authorize.req")
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the StartTransaction follows the cable and the connector reports Charging",
              bool(ctx.cp_calls("StartTransaction")) and "Charging" in statuses,
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s), statuses {statuses}",
              fr="OCTT 1.6 (2026-02) TC_011_1_CS, steps 9 and 11: the cable starts the transaction and the Charge Point reports "
              "the connector state again")


@case16(
    id="TC_011_2_CS",
    title="Remote Start Charging Session - time out",
    section="2.5.3",
    purpose="A remote start with no cable inside ConnectionTimeOut releases the connector again.",
    requirements="1.6 §5.11, ConnectionTimeOut",
    preconditions="ConnectionTimeOut is configured and no cable is plugged in",
    assertions=(
        "the connector reports Preparing after the RemoteStartTransaction",
        "the connector reports Available once ConnectionTimeOut has passed",
        "no transaction is started",
    ),
    fault=FaultSpec(
        name="no_available_after_remote_start_timeout",
        description="Leaves the connector Preparing after a remote start times out.",
        expected_case="TC_011_2_CS",
        expected_check="the connector reports Available once ConnectionTimeOut has passed",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"ConnectionTimeOut": "1"}),
)
async def tc_011_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1})
    ctx.check_equal("the station accepts the RemoteStartTransaction", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_011_2_CS, step 4 tool validation: RemoteStartTransaction.conf status is"
        "Accepted"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing after the RemoteStartTransaction",
              "Preparing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_011_2_CS, step 5 tool validation: StatusNotification.req status is Preparing"
    )

    await ctx.cp.remote_start_timeout(1, seconds=0.3)
    await ctx.settle(0.1)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Available once ConnectionTimeOut has passed",
              statuses and statuses[-1] == "Available", f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_011_2_CS, step 7 tool validation: StatusNotification.req status is Available"
        "once ConnectionTimeOut has passed"
    )
    ctx.check("no transaction is started", not ctx.cp_calls("StartTransaction"),
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_011_2_CS, expected result: no transaction starts because the cable never"
        "arrived"
    )


@case16(
    id="TC_012_CS",
    title="Remote Stop Charging Session",
    section="2.5.4",
    purpose="The CSMS stops a running transaction and the station reports the connector Finishing.",
    requirements="1.6 §5.12 RemoteStopTransaction, §4.2.4",
    preconditions="a transaction is running",
    assertions=(
        "the station accepts the RemoteStopTransaction",
        "the station sends StopTransaction with the transaction id",
        "the connector reports Finishing",
        "the connector ends up Available",
    ),
    fault=FaultSpec(
        name="no_stop_on_remote_stop",
        description="Accepts a RemoteStopTransaction but never stops the transaction.",
        expected_case="TC_012_CS",
        expected_check="the station sends StopTransaction with the transaction id",
    ),
)
async def tc_012_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")

    answer = await ctx.send("RemoteStopTransaction", {"transactionId": transaction_id})
    ctx.check_equal("the station accepts the RemoteStopTransaction", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_012_CS, step 2 tool validation: RemoteStopTransaction.conf status is Accepted"
    )
    await ctx.settle(0.2)

    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the station sends StopTransaction with the transaction id",
              bool(stops) and stops[0]["payload"].get("transactionId") == transaction_id,
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_012_CS, step 3: the Charge Point sends a StopTransaction.req for the"
        "transaction the CSMS named"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing", "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_012_CS, step 5 tool validation: StatusNotification.req status is Finishing"
    )
    ctx.check("the connector ends up Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_012_CS, the connector ends up Available"
    )


@case16(
    id="TC_013_CS",
    title="Hard Reset Without transaction",
    section="2.6.1",
    purpose="A hard reset with no transaction running takes the connectors out of service and boots again.",
    requirements="1.6 §5.16 Reset, §4.2.1",
    preconditions="no transaction is running",
    assertions=(
        "the station accepts the Reset",
        "the connector reports Unavailable before the station boots again",
        "the station sends BootNotification after the reset",
        "the connector reports Available once the station is back",
    ),
    fault=FaultSpec(
        name="no_boot_after_reset",
        description="Never boots again after a Reset.",
        expected_case="TC_013_CS",
        expected_check="the station sends BootNotification after the reset",
    ),
)
async def tc_013_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    boots_before = len(ctx.cp_calls("BootNotification"))
    answer = await ctx.send("Reset", {"type": "Hard"})
    ctx.check_equal("the station accepts the Reset", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_013_CS, step 6: the Charge Point responds to the Reset.req with a Reset.conf"
    )
    await ctx.settle(0.3)

    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Unavailable before the station boots again",
              "Unavailable" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_013_CS, steps 9 and 10: the connector reports its state before the reboot"
        "completes"
    )
    ctx.check("the station sends BootNotification after the reset",
              len(ctx.cp_calls("BootNotification")) > boots_before,
              f"{len(ctx.cp_calls('BootNotification')) - boots_before} BootNotification(s) after the reset",
        fr="OCTT 1.6 (2026-02) TC_013_CS, step 7: the Charge Point sends a BootNotification.req after the hard"
        "reset"
    )
    ctx.check("the connector reports Available once the station is back",
              statuses and statuses[-1] == "Available", f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_013_CS, step 9: the Charge Point sends a StatusNotification.req per connector"
        "once it is back"
    )


@case16(
    id="TC_014_CS",
    title="Soft Reset Without Transaction",
    section="2.6.2",
    purpose="A soft reset with no transaction running takes the connectors out of service, boots, and returns.",
    requirements="1.6 §5.16 Reset",
    preconditions="no transaction is running",
    assertions=(
        "the station accepts the Soft Reset",
        "the connector reports Unavailable",
        "the station sends BootNotification after the soft reset",
        "the connector reports Available again",
    ),
    fault=FaultSpec(
        name="no_available_after_soft_reset",
        description="Leaves the connector Unavailable after a soft reset.",
        expected_case="TC_014_CS",
        expected_check="the connector reports Available again",
    ),
)
async def tc_014_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    boots_before = len(ctx.cp_calls("BootNotification"))
    answer = await ctx.send("Reset", {"type": "Soft"})
    ctx.check_equal("the station accepts the Soft Reset", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_014_CS, step 2 tool validation: Reset.conf status is Accepted"
    )
    # The reboot is the station's to take: wait for the boot this case asserts on rather
    # than for the reference station's fixed settle, which no real station meets.
    await ctx.wait_for_cp_call("BootNotification", count=boots_before + 1, timeout=15)
    await ctx.settle(0.2)

    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Unavailable", "Unavailable" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_014_CS, the connector reports Unavailable while the station is down"
    )
    ctx.check("the station sends BootNotification after the soft reset",
              len(ctx.cp_calls("BootNotification")) > boots_before,
              f"{len(ctx.cp_calls('BootNotification')) - boots_before} BootNotification(s)",
        fr="OCTT 1.6 (2026-02) TC_014_CS, the Charge Point sends a BootNotification.req after the soft reset"
    )
    ctx.check("the connector reports Available again", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_014_CS, the connector reports Available again once the station is back"
    )


@case16(
    id="TC_015_CS",
    title="Hard Reset With Transaction",
    section="2.6.3",
    purpose="A hard reset with a transaction running stops it with reason HardReset before the station reboots.",
    requirements="1.6 §5.16 Reset, §4.2.4",
    preconditions="a transaction is running",
    assertions=(
        "the station accepts the Reset",
        "the station sends StopTransaction with reason HardReset",
        "the connector reports Finishing",
        "the station boots again and the connector ends up Available",
    ),
    fault=FaultSpec(
        name="no_stop_on_hard_reset",
        description="Resets without stopping the running transaction.",
        expected_case="TC_015_CS",
        expected_check="the station sends StopTransaction with reason HardReset",
    ),
)
async def tc_015_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    boots_before = len(ctx.cp_calls("BootNotification"))
    answer = await ctx.send("Reset", {"type": "Hard"})
    ctx.check_equal("the station accepts the Reset", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_015_CS, step 2 tool validation: Reset.conf status is Accepted"
    )
    # A station takes as long as it takes to reboot; waiting for the boot is what the case
    # asserts on, where a fixed settle is only the reference station's timing.
    await ctx.wait_for_cp_call("BootNotification", count=boots_before + 1, timeout=15)
    await ctx.settle(0.2)

    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the station sends StopTransaction with reason HardReset",
              bool(stops) and stops[0]["payload"].get("reason") == "HardReset",
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_015_CS, step 3 tool validation: StopTransaction.req reason is HardReset"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing", "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_015_CS, step 5 tool validation: StatusNotification.req status is Finishing"
    )
    ctx.check("the station boots again and the connector ends up Available",
              len(ctx.cp_calls("BootNotification")) > boots_before and statuses and statuses[-1] == "Available",
              f"{len(ctx.cp_calls('BootNotification')) - boots_before} boot(s), last status "
              f"{statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_015_CS, steps 7 and 9: the Charge Point boots again and reports the connector"
        "state"
    )


@case16(
    id="TC_016_CS",
    title="Soft Reset With Transaction",
    section="2.6.4",
    purpose="A soft reset with a transaction running stops it with reason SoftReset before the station reboots.",
    requirements="1.6 §5.16 Reset, §4.2.4",
    preconditions="a transaction is running",
    assertions=(
        "the station accepts the Soft Reset",
        "the station sends StopTransaction with reason SoftReset",
        "the connector reports Finishing",
        "the connector ends up Available after the reboot",
    ),
    fault=FaultSpec(
        name="no_stop_on_soft_reset",
        description="Soft resets without stopping the running transaction.",
        expected_case="TC_016_CS",
        expected_check="the station sends StopTransaction with reason SoftReset",
    ),
)
async def tc_016_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    boots_before = len(ctx.cp_calls("BootNotification"))
    answer = await ctx.send("Reset", {"type": "Soft"})
    ctx.check_equal("the station accepts the Soft Reset", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_016_CS, step 2 tool validation: Reset.conf status is Accepted"
    )
    await ctx.wait_for_cp_call("BootNotification", count=boots_before + 1, timeout=15)
    await ctx.settle(0.2)

    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the station sends StopTransaction with reason SoftReset",
              bool(stops) and stops[0]["payload"].get("reason") == "SoftReset",
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_016_CS, step 3 tool validation: StopTransaction.req reason is SoftReset"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing", "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_016_CS, step 5 tool validation: StatusNotification.req status is Finishing"
    )
    ctx.check("the connector ends up Available after the reboot",
              statuses and statuses[-1] == "Available", f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_016_CS, step 9: the connector reports Available once the station is back"
    )


@case16(
    id="TC_017_1_CS",
    title="Unlock connector - no charging session running (not a fixed cable)",
    section="2.7.1",
    purpose="The CSMS can release a connector that has no session on it.",
    requirements="1.6 §5.15 UnlockConnector",
    preconditions="the connector is Available and the cable is not fixed",
    assertions=(
        "the station answers UnlockConnector with Unlocked",
        "the connector stays Available",
    ),
    fault=FaultSpec(
        name="unlock_refused_without_session",
        description="Refuses to unlock a connector that has no session.",
        expected_case="TC_017_1_CS",
        expected_check="the station answers UnlockConnector with Unlocked",
    ),
)
async def tc_017_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.status_notification(1, "Available")
    answer = await ctx.send("UnlockConnector", {"connectorId": 1})
    ctx.check_equal("the station answers UnlockConnector with Unlocked", answer.get("status"), "Unlocked",
        fr="OCTT 1.6 (2026-02) TC_017_1_CS, step 2 tool validation: UnlockConnector.conf status is Unlocked"
    )
    ctx.check_equal("the connector stays Available", ctx.cp.connector_status.get(1), "Available",
        fr="OCTT 1.6 (2026-02) TC_017_1_CS, 1.6 §5.15: unlocking a connector with no session leaves it Available"
    )


@case16(
    id="TC_017_2_CS",
    title="Unlock connector - no charging session running (fixed cable)",
    section="2.7.2",
    purpose="A station with a fixed cable cannot release the connector, and says so.",
    requirements="1.6 §5.15 UnlockConnector",
    preconditions="the station has a fixed cable and no session is running",
    assertions=("the station answers UnlockConnector with NotSupported",),
    fault=FaultSpec(
        name="unlock_fixed_cable",
        description="Claims to unlock a connector on a station with a fixed cable.",
        expected_case="TC_017_2_CS",
        expected_check="the station answers UnlockConnector with NotSupported",
    ),
    cp_config=lambda cfg: setattr(cfg, "fixed_cable", True),
)
async def tc_017_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.status_notification(1, "Available")
    answer = await ctx.send("UnlockConnector", {"connectorId": 1})
    ctx.check_equal("the station answers UnlockConnector with NotSupported", answer.get("status"), "NotSupported",
        fr="OCTT 1.6 (2026-02) TC_017_2_CS, the station answers UnlockConnector with NotSupported"
    )


@case16(
    id="TC_018_1_CS",
    title="Unlock Connector - with a charging session (not a fixed cable)",
    section="2.7.3",
    purpose="Unlocking a connector that is charging ends the transaction and frees the connector.",
    requirements="1.6 §5.15 UnlockConnector, §4.2.4",
    preconditions="a transaction is running and the cable is not fixed",
    assertions=(
        "the station answers UnlockConnector with Unlocked",
        "the station sends StopTransaction for the running transaction",
        "the connector reports Finishing",
        "the connector ends up Available",
    ),
    fault=FaultSpec(
        name="no_stop_on_unlock",
        description="Unlocks a charging connector without stopping the transaction.",
        expected_case="TC_018_1_CS",
        expected_check="the station sends StopTransaction for the running transaction",
    ),
)
async def tc_018_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    answer = await ctx.send("UnlockConnector", {"connectorId": 1})
    ctx.check_equal("the station answers UnlockConnector with Unlocked", answer.get("status"), "Unlocked",
        fr="OCTT 1.6 (2026-02) TC_018_1_CS, step 2 tool validation: UnlockConnector.conf status is Unlocked"
    )
    await ctx.settle(0.2)

    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the station sends StopTransaction for the running transaction",
              bool(stops) and stops[0]["payload"].get("transactionId") == transaction_id,
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_018_1_CS, step 3: the Charge Point sends a StopTransaction.req for the running"
        "transaction"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing", "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_018_1_CS, step 5 tool validation: StatusNotification.req status is Finishing"
    )
    ctx.check("the connector ends up Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_018_1_CS, step 7 tool validation: StatusNotification.req status is Available"
        "once the connector is free"
    )


@case16(
    id="TC_019_CS",
    title="Retrieve configuration",
    section="2.8.1",
    purpose="The station can report all its configuration keys, a named key, and say which keys it does not have.",
    requirements="1.6 §4.7 GetConfiguration",
    preconditions="the station is booted",
    assertions=(
        "a request for all keys returns the keys the supported profiles require",
        "a request for a named key returns that key with its value",
        "a request for a key the station does not have returns it in unknownKey",
        "a request for a list of keys returns every one of them and no unknown keys",
    ),
    fault=FaultSpec(
        name="config_missing_required_key",
        description="Does not report a configuration key its supported profiles require.",
        expected_case="TC_019_CS",
        expected_check="a request for all keys returns the keys the supported profiles require",
    ),
)
async def tc_019_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    everything = await ctx.send("GetConfiguration", {})
    keys = {entry["key"]: entry for entry in everything.get("configurationKey", [])}
    required = ("SupportedFeatureProfiles", "HeartbeatInterval", "MeterValueSampleInterval", "ConnectionTimeOut")
    ctx.check("a request for all keys returns the keys the supported profiles require",
              all(name in keys for name in required),
              f"missing {[name for name in required if name not in keys]}",
        fr="OCTT 1.6 (2026-02) TC_019_CS, step 2 tool validation: GetConfiguration.conf carries the"
        "configurationKey entries"
    )

    one = await ctx.send("GetConfiguration", {"key": ["HeartbeatInterval"]})
    returned = {entry["key"]: entry["value"] for entry in one.get("configurationKey", [])}
    ctx.check("a request for a named key returns that key with its value",
              returned.get("HeartbeatInterval") == ctx.cp.configuration["HeartbeatInterval"],
              f"returned {returned}",
        fr="OCTT 1.6 (2026-02) TC_019_CS, step 2: a GetConfiguration.req with key names the entry it asks for"
    )

    missing = await ctx.send("GetConfiguration", {"key": ["NotAKeyThisStationHas"]})
    ctx.check("a request for a key the station does not have returns it in unknownKey",
              "NotAKeyThisStationHas" in missing.get("unknownKey", []), f"answer {missing}",
        fr="OCTT 1.6 (2026-02) TC_019_CS, step 2 tool validation: an unknown key is returned in unknownKey"
    )

    # The document's last validation step: a request for a list of keys must come back with every
    # one of them and nothing in unknownKey (OCPP 1.6 test case document 2026-02, TC_019_CS step 8).
    wanted = ["HeartbeatInterval", "MeterValueSampleInterval", "ConnectionTimeOut"]
    listed = await ctx.send("GetConfiguration", {"key": wanted})
    returned_keys = {entry.get("key") for entry in listed.get("configurationKey", [])}
    ctx.check(
        "a request for a list of keys returns every one of them and no unknown keys",
        not listed.get("unknownKey") and all(name in returned_keys for name in wanted),
        f"asked {wanted} got {sorted(k for k in returned_keys if k)} unknown {listed.get('unknownKey')}",
        fr="OCTT 1.6 (2026-02) TC_019_CS, a request for a list of keys returns every one of them and no unknown keys"
    )


@case16(
    id="TC_021_CS",
    title="Change/set Configuration",
    section="2.8.2",
    purpose="A configuration change is accepted, stored, and reported back; an unknown key is refused.",
    requirements="1.6 §4.6 ChangeConfiguration",
    preconditions="the station is booted",
    assertions=(
        "the station accepts a change to a writable key",
        "the new value is what GetConfiguration reports afterwards",
        "the station refuses a key it does not have",
    ),
    fault=FaultSpec(
        name="change_config_not_persisted",
        description="Accepts a configuration change without storing it.",
        expected_case="TC_021_CS",
        expected_check="the new value is what GetConfiguration reports afterwards",
    ),
)
async def tc_021_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("ChangeConfiguration", {"key": "HeartbeatInterval", "value": "120"})
    ctx.check_equal("the station accepts a change to a writable key", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_021_CS, step 2 tool validation: ChangeConfiguration.conf status is Accepted"
    )
    read_back = await ctx.send("GetConfiguration", {"key": ["HeartbeatInterval"]})
    values = {entry["key"]: entry["value"] for entry in read_back.get("configurationKey", [])}
    ctx.check_equal("the new value is what GetConfiguration reports afterwards",
                    values.get("HeartbeatInterval"), "120",
        fr="OCTT 1.6 (2026-02) TC_021_CS, 1.6 §4.6: the value a ChangeConfiguration wrote is the one"
        "GetConfiguration reads back"
    )
    refused = await ctx.send("ChangeConfiguration", {"key": "NotAKeyThisStationHas", "value": "1"})
    ctx.check_equal("the station refuses a key it does not have", refused.get("status"), "NotSupported",
        fr="OCTT 1.6 (2026-02) TC_021_CS, tool validation on the ChangeConfiguration.conf: an unknown key is"
        "answered NotSupported"
    )


@case16(
    id="TC_023_4_CS",
    title="Start local Charging Session - Authorize invalid",
    section="2.10.1",
    purpose="A refused tag never starts a transaction, and the connector goes back to Available.",
    requirements="1.6 §4.2.2 Authorize",
    preconditions="the tag is not authorized and LocalPreAuthorize is true",
    assertions=(
        "the station asks the CSMS about the tag",
        "the connector never reports Charging",
        "the station does not start a transaction",
        "the connector ends up Available",
    ),
    fault=FaultSpec(
        name="start_with_invalid_tag",
        description="Starts a transaction although the CSMS refused the tag.",
        expected_case="TC_023_4_CS",
        expected_check="the station does not start a transaction",
    ),
    csms_config=lambda cfg: setattr(cfg, "id_tag_status", "Invalid"),
    cp_config=lambda cfg: cfg.configuration.update({"LocalPreAuthorize": "true"}),
)
async def tc_023_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.status_notification(1, "Preparing")
    answer = await ctx.cp.authorize(ctx.cp.cfg.invalid_id_tag)
    if not ctx.cp.faults.on("start_with_invalid_tag"):
        await ctx.cp.status_notification(1, "Available")
    else:
        await ctx.cp.start_transaction(1, id_tag=ctx.cp.cfg.invalid_id_tag, meter_start=0)
    await ctx.settle(0.1)

    ctx.check("the station asks the CSMS about the tag", bool(ctx.cp_calls("Authorize")),
              f"{len(ctx.cp_calls('Authorize'))} Authorize.req",
        fr="OCTT 1.6 (2026-02) TC_023_4_CS, 1.6 §4.2.1: the Charge Point authorizes the idTag before it starts a"
        "transaction"
    )
    ctx.check_equal("the CSMS answers Invalid", answer.get("idTagInfo", {}).get("status"), "Invalid",
        fr="OCTT 1.6 (2026-02) TC_023_4_CS, step 4 tool validation: Authorize.conf idTagInfo.status is Invalid"
    )
    ctx.check("the station does not start a transaction", not ctx.cp_calls("StartTransaction"),
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_023_4_CS, expected result: the Charge Point does NOT start a transaction for an"
        "invalid idTag"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector ends up Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_023_4_CS, the connector returns to Available once the authorization fails"
    )


@case16(
    id="TC_023_5_CS",
    title="Start remote Charging Session - Authorize invalid",
    section="2.11.1",
    purpose=(
        "A remote start for a tag the CSMS then refuses authorizes before the cable arrives, and no "
        "transaction starts."
    ),
    requirements="1.6 §5.11 RemoteStartTransaction, §4.2.2 Authorize, AuthorizeRemoteTxRequests",
    preconditions="AuthorizeRemoteTxRequests and LocalPreAuthorize are true",
    assertions=(
        "the station accepts the RemoteStartTransaction",
        "the station asks the CSMS about the tag when the remote start arrives",
        "the CSMS answers Invalid",
        "the station does not start a transaction",
        "the connector reports Preparing",
    ),
    fault=FaultSpec(
        name="remote_start_starts_with_invalid_tag",
        description="Starts the transaction although the CSMS refused the tag of a remote start.",
        expected_case="TC_023_5_CS",
        expected_check="the station does not start a transaction",
        station_switch="start_with_invalid_tag",
    ),
    csms_config=lambda cfg: setattr(cfg, "id_tag_status", "Invalid"),
    cp_config=lambda cfg: cfg.configuration.update(
        {"LocalPreAuthorize": "true", "AuthorizeRemoteTxRequests": "true", "MinimumStatusDuration": "10"}
    ),
    notes=(
        "The 2026-02 edition of the 1.6 test case document flips this case's post-scenario "
        "validation from the configured valid idTag to the configured invalid idTag (page 33). "
        "Checked against that edition: the case already authorizes the invalid tag and requires "
        "the CSMS to answer Invalid, so it implements the current text and needed no change when "
        "the edition moved. Recorded here so nobody reopens it from a diff alone.",
    ),
)
async def tc_023_5_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    tag = ctx.cp.cfg.invalid_id_tag
    answer = await ctx.send("RemoteStartTransaction", {"idTag": tag, "connectorId": 1})
    ctx.check_equal("the station accepts the RemoteStartTransaction", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_023_5_CS, step 2 tool validation: RemoteStartTransaction.conf status should be"
        "Accepted"
    )
    await ctx.settle(0.1)
    authorizes = ctx.cp_calls("Authorize")
    ctx.check(
        "the station asks the CSMS about the tag when the remote start arrives",
        bool(authorizes) and authorizes[0]["payload"].get("idTag") == tag,
        f"authorized {[c['payload'].get('idTag') for c in authorizes]}",
        fr="OCTT 1.6 (2026-02) TC_023_5_CS, steps 3 and 4: the Charge Point sends an Authorize.req for the idTag"
        "the CSMS named"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check(
        "the connector never reports Charging",
        "Charging" not in statuses,
        f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_023_5_CS, expected result: the Charge Point does NOT start a transaction after"
        "Authorization fails"
    )

    await ctx.cp.plug_in(1)
    await ctx.settle(0.1)
    ctx.check(
        "the station does not start a transaction",
        not ctx.cp_calls("StartTransaction"),
        f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_023_5_CS, expected result: the Charge Point does NOT start a transaction after"
        "Authorization fails"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing", "Preparing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_023_5_CS, step 5 tool validation: StatusNotification.req status is Preparing"
    )


@case16(
    id="TC_070_CS",
    title="Sampled Meter Values",
    section="2.9.1",
    purpose="While a transaction runs the station reports periodic meter values with the context and measurand it is configured with.",
    requirements="1.6 §4.9 MeterValues, MeterValueSampleInterval, MeterValuesSampledData",
    preconditions="MeterValueSampleInterval is configured and a transaction is running",
    assertions=(
        "the station sends at least two MeterValues for the transaction",
        "every sampled value carries context Sample.Periodic",
        "every sampled value names a measurand",
        "the reported energy increases between samples",
    ),
    fault=FaultSpec(
        name="meter_values_wrong_context",
        description="Reports periodic meter values with the clock-aligned context.",
        expected_case="TC_070_CS",
        expected_check="every sampled value carries context Sample.Periodic",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"MeterValueSampleInterval": "1"}),
)
async def tc_070_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    await ctx.cp.sampled_meter_values(transaction_id, 1, count=3, interval=0.05)

    calls = ctx.cp_calls("MeterValues")
    ctx.check("the station sends at least two MeterValues for the transaction", len(calls) >= 2,
              f"{len(calls)} MeterValues",
        fr="OCTT 1.6 (2026-02) TC_070_CS, 1.6 §4.9 MeterValues: the station sends a MeterValues.req every"
        "MeterValueSampleInterval while a transaction runs"
    )
    samples = [call["payload"]["meterValue"][0]["sampledValue"][0] for call in calls]
    ctx.check("every sampled value carries context Sample.Periodic",
              all(sample.get("context") == "Sample.Periodic" for sample in samples),
              f"contexts {[sample.get('context') for sample in samples]}",
        fr="OCTT 1.6 (2026-02) TC_070_CS, 1.6 §4.9: sampled values carry context Sample.Periodic"
    )
    ctx.check("every sampled value names a measurand",
              all(sample.get("measurand") for sample in samples),
              f"measurands {[sample.get('measurand') for sample in samples]}",
        fr="OCTT 1.6 (2026-02) TC_070_CS, 1.6 §4.9: a sampled value names its measurand"
    )
    values = [float(sample["value"]) for sample in samples]
    ctx.check("the reported energy increases between samples",
              values == sorted(values) and values[-1] > values[0], f"values {values}",
        fr="OCTT 1.6 (2026-02) TC_070_CS, the meter values the station reports follow the energy it measures"
    )


@case16(
    id="TC_071_CS",
    title="Clock-aligned Meter Values",
    section="2.9.2",
    purpose="With sampling off and ClockAlignedDataInterval set, the station reports values on the clock boundary.",
    requirements="1.6 §4.9 MeterValues, ClockAlignedDataInterval, MeterValuesAlignedData",
    preconditions="MeterValueSampleInterval is 0 and a transaction is running",
    assertions=(
        "the station sends clock-aligned MeterValues while the transaction runs",
        "every sampled value carries context Sample.Clock",
        "every timestamp falls on a boundary of the configured interval",
    ),
    fault=FaultSpec(
        name="clock_aligned_not_aligned",
        description="Sends clock-aligned meter values with timestamps that are not on the interval boundary.",
        expected_case="TC_071_CS",
        expected_check="every timestamp falls on a boundary of the configured interval",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"MeterValueSampleInterval": "0", "ClockAlignedDataInterval": "2"}
    ),
)
async def tc_071_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    interval = 2  # the ClockAlignedDataInterval this case configured
    await ctx.cp.clock_aligned_meter_values(transaction_id, 1, count=3, interval=interval)

    calls = ctx.cp_calls("MeterValues")
    ctx.check("the station sends clock-aligned MeterValues while the transaction runs", bool(calls),
              f"{len(calls)} MeterValues",
        fr="OCTT 1.6 (2026-02) TC_071_CS, 1.6 §4.9: clock-aligned meter values are sent at the configured"
        "interval"
    )
    samples = [call["payload"]["meterValue"][0] for call in calls]
    ctx.check("every sampled value carries context Sample.Clock",
              all(value["sampledValue"][0].get("context") == "Sample.Clock" for value in samples),
              f"contexts {[v['sampledValue'][0].get('context') for v in samples]}",
        fr="OCTT 1.6 (2026-02) TC_071_CS, 1.6 §4.9: clock-aligned sampled values carry context Sample.Clock"
    )
    seconds = [int(value["timestamp"][17:19]) for value in samples]
    ctx.check("every timestamp falls on a boundary of the configured interval",
              all(second % interval == 0 for second in seconds), f"seconds {seconds}",
        fr="OCTT 1.6 (2026-02) TC_071_CS, 1.6 §4.9: a clock-aligned timestamp falls on a boundary of the"
        "sampling interval"
    )


@case16(
    id="TC_030_CS",
    title="Unlock Connector - unlock failure",
    section="2.12.1",
    purpose="When the lock cannot be released the station says so instead of claiming success.",
    requirements="1.6 §5.15 UnlockConnector",
    preconditions="the connector lock is stuck",
    assertions=(
        "the station answers UnlockConnector with UnlockFailed",
        "the connector reports Faulted after the failed unlock, and the CSMS answers",
    ),
    fault=FaultSpec(
        name="unlock_reports_unlocked",
        description="Reports Unlocked although the connector lock could not be released.",
        expected_case="TC_030_CS",
        expected_check="the station answers UnlockConnector with UnlockFailed",
    ),
    cp_config=lambda cfg: setattr(cfg, "stuck_connector", 1),
)
async def tc_030_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.status_notification(1, "Available")
    answer = await ctx.send("UnlockConnector", {"connectorId": 1})
    ctx.check_equal("the station answers UnlockConnector with UnlockFailed", answer.get("status"), "UnlockFailed",
        fr="OCTT 1.6 (2026-02) TC_030_CS, step 2 tool validation: UnlockConnector.conf status is UnlockFailed"
    )
    await ctx.settle(0.3)
    reported = [call["payload"] for call in ctx.cp_calls("StatusNotification")
                if (call["payload"] or {}).get("connectorId") == 1]
    # The document allows Faulted or the connector's current status here and leaves the choice to
    # the test tool, so both pass (OCPP 1.6 test case document 2026-02, TC_030_CS steps 3-4).
    allowed = ("Faulted", ctx.cp.connector_status.get(1))
    ctx.check(
        "the connector reports Faulted after the failed unlock, and the CSMS answers",
        bool(reported) and reported[-1].get("status") in allowed,
        f"statuses {[payload.get('status') for payload in reported]}",
        fr="OCTT 1.6 (2026-02) TC_030_CS, steps 3 and 4: the connector reports Faulted or keeps its current"
        "status, as the document allows"
    )


@case16(
    id="TC_031_CS",
    title="Unlock Connector - unknown connector",
    section="2.12.2",
    purpose="An UnlockConnector for a connector the station does not have is refused.",
    requirements="1.6 §5.15 UnlockConnector",
    preconditions="the station has connectors 1 and 2",
    assertions=(
        "the station answers UnlockConnector for connector 9 with NotSupported",
        "no connector was released",
    ),
    fault=FaultSpec(
        name="unlock_unknown_connector",
        description="Claims to unlock a connector that does not exist.",
        expected_case="TC_031_CS",
        expected_check="the station answers UnlockConnector for connector 9 with NotSupported",
    ),
)
async def tc_031_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("UnlockConnector", {"connectorId": 9})
    ctx.check_equal("the station answers UnlockConnector for connector 9 with NotSupported",
                    answer.get("status"), "NotSupported",
        fr="OCTT 1.6 (2026-02) TC_031_CS, step 2 tool validation: UnlockConnector.conf status is NotSupported"
        "for an unknown connectorId"
    )
    ctx.check("no connector was released", not ctx.cp.unlock_events, f"unlocked {ctx.cp.unlock_events}",
        fr="OCTT 1.6 (2026-02) TC_031_CS, an unknown connectorId names no connector, so none is unlocked"
    )


@case16(
    id="TC_024_CS",
    title="Start Charging Session - Lock Failure",
    section="2.10.2",
    purpose="When the connector cannot be locked the station reports Faulted and starts no transaction.",
    requirements="1.6 §5.11 RemoteStartTransaction, §4.8 StatusNotification",
    preconditions="a remote start is pending and the cable is plugged in halfway",
    assertions=(
        "the connector reports Preparing before the lock is attempted",
        "the connector reports Faulted with errorCode ConnectorLockFailure",
        "the station does not start a transaction",
    ),
    fault=FaultSpec(
        name="start_despite_lock_failure",
        description="Starts a transaction although the connector lock failed.",
        expected_case="TC_024_CS",
        expected_check="the connector reports Faulted with errorCode ConnectorLockFailure",
    ),
)
async def tc_024_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1})
    ctx.check_equal("the station accepts the RemoteStartTransaction", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_024_CS, step 4 tool validation: RemoteStartTransaction.conf status is Accepted"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing before the lock is attempted",
              "Preparing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_024_CS, step 7 tool validation: StatusNotification.req status is Preparing"
    )

    await ctx.cp.lock_failure(1)
    await ctx.settle(0.1)
    faults = [call["payload"] for call in ctx.cp_calls("StatusNotification")
              if call["payload"].get("status") == "Faulted"]
    ctx.check("the connector reports Faulted with errorCode ConnectorLockFailure",
              bool(faults) and faults[0].get("errorCode") == "ConnectorLockFailure",
              f"faulted payloads {faults}",
        fr="OCTT 1.6 (2026-02) TC_024_CS, step 9 tool validation: errorCode is ConnectorLockFailure and status"
        "is Faulted"
    )
    ctx.check("the station does not start a transaction", not ctx.cp_calls("StartTransaction"),
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_024_CS, expected result: the Charging Station does NOT start a transaction"
    )


@case16(
    id="TC_026_CS",
    title="Remote Start Charging Session - Rejected",
    section="2.11.1",
    purpose="A remote start for a connector that is already charging is refused.",
    requirements="1.6 §5.11 RemoteStartTransaction",
    preconditions="a transaction is running on the requested connector",
    assertions=(
        "the station refuses the RemoteStartTransaction",
        "the running transaction is left alone",
    ),
    fault=FaultSpec(
        name="accept_remote_start_when_busy",
        description="Accepts a RemoteStartTransaction for a connector that is already charging.",
        expected_case="TC_026_CS",
        expected_check="the station refuses the RemoteStartTransaction",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"LocalPreAuthorize": "false"}),
)
async def tc_026_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    answer = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1})
    ctx.check_equal("the station refuses the RemoteStartTransaction", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_026_CS, step 2 tool validation: RemoteStartTransaction.conf status is Rejected"
    )
    ctx.check("the running transaction is left alone",
              transaction_id in ctx.cp.transactions and not ctx.cp_calls("StopTransaction"),
              f"transactions {list(ctx.cp.transactions)}, "
              f"{len(ctx.cp_calls('StopTransaction'))} StopTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_026_CS, the rejected remote start leaves the running session untouched"
        "(Reusable State Charging)"
    )


@case16(
    id="TC_027_CS",
    title="Remote start transaction - connector id shall not be 0",
    section="2.11.2",
    purpose="A remote start aimed at connector 0 is refused, because 0 is the station, not a connector.",
    requirements="1.6 §5.11 RemoteStartTransaction",
    preconditions="the station is booted",
    assertions=(
        "the station refuses a RemoteStartTransaction for connector 0",
        "no transaction is started",
    ),
    fault=FaultSpec(
        name="accept_remote_start_connector_zero",
        description="Accepts a RemoteStartTransaction for connector 0.",
        expected_case="TC_027_CS",
        expected_check="the station refuses a RemoteStartTransaction for connector 0",
    ),
)
async def tc_027_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 0})
    ctx.check_equal("the station refuses a RemoteStartTransaction for connector 0",
                    answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_027_CS, step 2 tool validation: RemoteStartTransaction.conf status is Rejected"
        "(or a CallError)"
    )
    ctx.check("no transaction is started", not ctx.cp_calls("StartTransaction"),
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_027_CS, step 1 tool validation: connectorId is 0, which is not a connector, so"
        "no transaction starts"
    )


@case16(
    id="TC_028_CS",
    title="Remote Stop Transaction - Rejected",
    section="2.11.3",
    purpose="A stop for a transaction the station does not know is refused.",
    requirements="1.6 §5.12 RemoteStopTransaction",
    preconditions="a transaction is running",
    assertions=(
        "the station refuses a RemoteStopTransaction for an unknown transaction id",
        "the running transaction is not stopped",
    ),
    fault=FaultSpec(
        name="accept_unknown_transaction_id",
        description="Accepts a RemoteStopTransaction for a transaction id it does not know.",
        expected_case="TC_028_CS",
        expected_check="the station refuses a RemoteStopTransaction for an unknown transaction id",
    ),
)
async def tc_028_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    answer = await ctx.send("RemoteStopTransaction", {"transactionId": transaction_id + 999})
    ctx.check_equal("the station refuses a RemoteStopTransaction for an unknown transaction id",
                    answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_028_CS, step 2 tool validation: RemoteStopTransaction.conf status is Rejected"
    )
    ctx.check("the running transaction is not stopped", not ctx.cp_calls("StopTransaction"),
              f"{len(ctx.cp_calls('StopTransaction'))} StopTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_028_CS, step 1: the request names an unknown transactionId, so the running"
        "transaction is untouched"
    )


@case16(
    id="TC_007_2_CS",
    title="Remote Start Charging Session - Cached Id",
    section="2.4.2",
    purpose=(
        "A RemoteStartTransaction for a tag the station already holds starts without an Authorize.req, "
        "because the station is allowed to pre-authorize it."
    ),
    requirements="1.6 §5.11 RemoteStartTransaction, §4.2.2, AuthorizeRemoteTxRequests",
    preconditions="AuthorizationCacheEnabled, LocalPreAuthorize and AuthorizeRemoteTxRequests are true",
    assertions=(
        "the station accepts the RemoteStartTransaction",
        "the connector reports Preparing",
        "the station does not authorize a tag it already holds",
        "the cable starts the transaction for that tag",
        "the connector reports Charging",
    ),
    fault=FaultSpec(
        name="remote_start_authorizes_cached_tag",
        description="Asks the CSMS about a tag it already holds before a remote start.",
        expected_case="TC_007_2_CS",
        expected_check="the station does not authorize a tag it already holds",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {
            "AuthorizationCacheEnabled": "true",
            "LocalPreAuthorize": "true",
            "AuthorizeRemoteTxRequests": "true",
        }
    ),
)
async def tc_007_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # First session fills the cache through a real authorization.
    await ctx.cp.begin_session(1, meter_start=0)
    first = ctx.cp.transactions[max(ctx.cp.transactions)]
    await ctx.cp.stop_transaction(first.transaction_id, meter_stop=100)
    before = len(ctx.cp_calls("Authorize"))

    answer = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1})
    ctx.check_equal("the station accepts the RemoteStartTransaction", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_007_2_CS, step 2 tool validation: RemoteStartTransaction.conf status should be"
        "Accepted"
    )
    await ctx.settle(0.1)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing", statuses[-1:] == ["Preparing"], f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_007_2_CS, step 3 tool validation: StatusNotification.req status is Preparing"
    )

    await ctx.cp.plug_in(1)
    await ctx.settle(0.1)
    ctx.check(
        "the station does not authorize a tag it already holds",
        len(ctx.cp_calls("Authorize")) == before,
        f"{len(ctx.cp_calls('Authorize')) - before} extra Authorize.req",
        fr="OCTT 1.6 (2026-02) TC_007_2_CS, the note after step 2: the Charge Point does NOT send an"
        "Authorize.req for a tag it holds in the authorization cache"
    )
    starts = ctx.cp_calls("StartTransaction")
    ctx.check(
        "the cable starts the transaction for that tag",
        bool(starts) and starts[-1]["payload"].get("idTag") == ctx.cp.cfg.id_tag,
        f"payload {starts[-1]['payload'] if starts else None}",
        fr="OCTT 1.6 (2026-02) TC_007_2_CS, step 5: the Charge Point sends a StartTransaction.req for the idTag"
        "once the cable is plugged in"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Charging", "Charging" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_007_2_CS, step 7 tool validation: StatusNotification.req status is Charging"
    )


@case16(
    id="TC_008_1_CS",
    title="Regular Start Charging Session - Id in Local Authorization List",
    section="2.17.3",
    purpose="A tag the CSMS put in the local authorization list starts a session without another Authorize.",
    requirements="1.6 §5.9 SendLocalList, §5.11 LocalAuthorizeOffline",
    preconditions="the tag is in the local authorization list",
    assertions=(
        "the station accepts the local authorization list",
        "the station does not ask the CSMS to authorize a tag it already holds locally",
        "the station still starts the transaction",
    ),
    fault=FaultSpec(
        name="authorize_ignores_local_list",
        description="Asks the CSMS to authorize a tag it already has in its local authorization list.",
        expected_case="TC_008_1_CS",
        expected_check="the station does not ask the CSMS to authorize a tag it already holds locally",
    ),
)
async def tc_008_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    tag = "TAG-16-LOCAL1"
    answer = await ctx.send(
        "SendLocalList",
        {"listVersion": 1, "updateType": "Full", "localAuthorizationList": [{"idTag": tag, "idTagInfo": {"status": "Accepted"}}]},
    )
    ctx.check_equal("the station accepts the local authorization list", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_008_1_CS, step 4 tool validation: SendLocalList.conf status is Accepted"
    )
    before = len(ctx.cp_calls("Authorize"))

    await ctx.cp.begin_session(1, id_tag=tag, meter_start=0)
    await ctx.settle(0.1)

    ctx.check("the station does not ask the CSMS to authorize a tag it already holds locally",
              len(ctx.cp_calls("Authorize")) == before,
              f"{len(ctx.cp_calls('Authorize')) - before} Authorize.req",
        fr="OCTT 1.6 (2026-02) TC_008_1_CS, the Charge Point does NOT send an Authorize.req for a tag in the"
        "local authorization list"
    )
    ctx.check("the station still starts the transaction", bool(ctx.cp_calls("StartTransaction")),
              f"{len(ctx.cp_calls('StartTransaction'))} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_008_1_CS, the session starts for the tag the local list holds"
    )


@case16(
    id="TC_008_2_CS",
    title="Remote Start Charging Session - Id in Local Authorization List",
    section="2.18.4",
    purpose=(
        "A RemoteStartTransaction for a tag the CSMS put in the local authorization list starts without "
        "an Authorize.req."
    ),
    requirements="1.6 §5.9 SendLocalList, §5.11 RemoteStartTransaction, AuthorizeRemoteTxRequests",
    preconditions="LocalPreAuthorize, LocalAuthListEnabled and AuthorizeRemoteTxRequests are true",
    assertions=(
        "the station accepts the local authorization list",
        "the station accepts the RemoteStartTransaction",
        "the connector reports Preparing",
        "the station does not ask the CSMS about a tag it holds locally",
        "the cable starts the transaction for that tag",
        "the connector reports Charging",
    ),
    fault=FaultSpec(
        name="remote_start_authorizes_local_tag",
        description="Asks the CSMS about a tag it holds in its local authorization list before a remote start.",
        expected_case="TC_008_2_CS",
        expected_check="the station does not ask the CSMS about a tag it holds locally",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {
            "AuthorizationCacheEnabled": "false",
            "LocalPreAuthorize": "true",
            "LocalAuthListEnabled": "true",
            "AuthorizeRemoteTxRequests": "true",
        }
    ),
)
async def tc_008_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    tag = "TAG-16-LOCAL1"
    answer = await ctx.send(
        "SendLocalList",
        {
            "listVersion": 1,
            "updateType": "Full",
            "localAuthorizationList": [{"idTag": tag, "idTagInfo": {"status": "Accepted"}}],
        },
    )
    ctx.check_equal("the station accepts the local authorization list", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_008_2_CS, step 4 tool validation: SendLocalList.conf status is Accepted"
    )
    before = len(ctx.cp_calls("Authorize"))

    remote = await ctx.send("RemoteStartTransaction", {"idTag": tag, "connectorId": 1})
    ctx.check_equal("the station accepts the RemoteStartTransaction", remote.get("status"), "Accepted",
                    fr="OCTT 1.6 (2026-02) TC_008_2_CS, step 6 tool validation: RemoteStartTransaction.conf status should be Accepted")
    await ctx.settle(0.1)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Preparing", statuses[-1:] == ["Preparing"], f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_008_2_CS, step 7: the Charge Point sends a StatusNotification.req for the"
        "remote start"
    )

    await ctx.cp.plug_in(1)
    await ctx.settle(0.1)
    ctx.check(
        "the station does not ask the CSMS about a tag it holds locally",
        len(ctx.cp_calls("Authorize")) == before,
        f"{len(ctx.cp_calls('Authorize')) - before} Authorize.req",
        fr="OCTT 1.6 (2026-02) TC_008_2_CS, the note after step 6: the Charge Point does NOT send an Authorize.req for a tag it "
        "holds in the local authorization list",
    )
    starts = ctx.cp_calls("StartTransaction")
    ctx.check(
        "the cable starts the transaction for that tag",
        bool(starts) and starts[-1]["payload"].get("idTag") == tag,
        f"payload {starts[-1]['payload'] if starts else None}",
        fr="OCTT 1.6 (2026-02) TC_008_2_CS, step 9: the Charge Point sends a StartTransaction.req for the idTag after the cable is "
        "plugged in",
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Charging", "Charging" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_008_2_CS, the connector reports Charging"
    )


@case16(
    id="TC_018_2_CS",
    title="Unlock Connector - with a charging session (fixed cable)",
    section="2.7.4",
    purpose="A station with a fixed cable cannot release a connector even while it is charging.",
    requirements="1.6 §5.15 UnlockConnector",
    preconditions="the station has a fixed cable and a transaction is running",
    assertions=(
        "the station answers UnlockConnector with NotSupported",
        "the transaction keeps running",
    ),
    fault=FaultSpec(
        name="unlock_fixed_cable_with_session",
        description="Claims to unlock a fixed cable while a transaction runs.",
        expected_case="TC_018_2_CS",
        expected_check="the station answers UnlockConnector with NotSupported",
    ),
    cp_config=lambda cfg: setattr(cfg, "fixed_cable", True),
)
async def tc_018_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    answer = await ctx.send("UnlockConnector", {"connectorId": 1})
    ctx.check_equal("the station answers UnlockConnector with NotSupported", answer.get("status"), "NotSupported",
        fr="OCTT 1.6 (2026-02) TC_018_2_CS, step 2 tool validation: UnlockConnector.conf status is NotSupported"
        "for a fixed cable"
    )
    await ctx.settle(0.1)
    ctx.check("the transaction keeps running", not ctx.cp_calls("StopTransaction"),
              f"{len(ctx.cp_calls('StopTransaction'))} StopTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_018_2_CS, 1.6 §5.15: a refused unlock leaves the transaction running"
    )


@case16(
    id="TC_032_1_CS",
    title="Power failure boot - configured to stop the transaction before going down",
    section="2.13.1",
    purpose="With StopTransactionOnPowerLoss true the station reports the stop before it boots again.",
    requirements="1.6 §4.2.4, StopTransactionOnPowerLoss",
    preconditions="a transaction is running and the station loses power",
    assertions=(
        "the station sends StopTransaction with reason PowerLoss",
        "the StopTransaction comes before the BootNotification",
        "the connector reports Finishing",
        "the connector ends up Available",
    ),
    fault=FaultSpec(
        name="no_stop_after_power_loss",
        description="Never reports the transaction it lost to a power failure.",
        expected_case="TC_032_1_CS",
        expected_check="the station sends StopTransaction with reason PowerLoss",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"StopTransactionOnPowerLoss": "true"}),
)
async def tc_032_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    before = len(ctx.cp.calls)
    await ctx.cp.power_loss(stop_before_down=True)
    await ctx.settle(0.1)

    after = [call["action"] for call in ctx.cp.calls[before:]]
    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the station sends StopTransaction with reason PowerLoss",
              bool(stops) and stops[0]["payload"].get("reason") == "PowerLoss",
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_032_1_CS, 1.6 §4.2.4 with StopTransactionOnPowerLoss true: the transaction is"
        "stopped with reason PowerLoss"
    )
    ctx.check("the StopTransaction comes before the BootNotification",
              "StopTransaction" in after and "BootNotification" in after
              and after.index("StopTransaction") < after.index("BootNotification"),
              f"order {after}",
        fr="OCTT 1.6 (2026-02) TC_032_1_CS, step 1 and 3: the StopTransaction.req is sent before the station"
        "boots again"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Finishing", "Finishing" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_032_1_CS, the connector reports Finishing"
    )
    ctx.check("the connector ends up Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_032_1_CS, the connector ends up Available"
    )


@case16(
    id="TC_032_2_CS",
    title="Power failure boot - configured to stop the transaction after coming back",
    section="2.13.2",
    purpose="With StopTransactionOnPowerLoss false the station boots first and reports the lost transaction afterwards.",
    requirements="1.6 §4.2.4, StopTransactionOnPowerLoss",
    preconditions="a transaction is running and the station loses power",
    assertions=(
        "the station boots before it reports the lost transaction",
        "the station sends StopTransaction with reason PowerLoss",
        "the connector ends up Available",
    ),
    fault=FaultSpec(
        name="no_stop_after_power_loss_late",
        description="Never reports the transaction it lost to a power failure when it boots first.",
        expected_case="TC_032_2_CS",
        expected_check="the station sends StopTransaction with reason PowerLoss",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"StopTransactionOnPowerLoss": "false"}),
)
async def tc_032_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    before = len(ctx.cp.calls)
    await ctx.cp.power_loss(stop_before_down=False)
    await ctx.settle(0.1)

    after = [call["action"] for call in ctx.cp.calls[before:]]
    ctx.check("the station boots before it reports the lost transaction",
              "BootNotification" in after and "StopTransaction" in after
              and after.index("BootNotification") < after.index("StopTransaction"),
              f"order {after}",
        fr="OCTT 1.6 (2026-02) TC_032_2_CS, with StopTransactionOnPowerLoss false the station boots first and"
        "reports the transaction after"
    )
    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the station sends StopTransaction with reason PowerLoss",
              bool(stops) and stops[0]["payload"].get("reason") == "PowerLoss",
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_032_2_CS, 1.6 §4.2.4: the lost transaction is stopped with reason PowerLoss"
        "after the boot"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector ends up Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_032_2_CS, the connector reports Available once the station is back"
    )


@case16(
    id="TC_036_CS",
    title="Connection Loss During Transaction",
    section="2.14.1",
    purpose="The station keeps the transaction when the link drops and reports the stop once it is back.",
    requirements="1.6 §4.2.4, offline behaviour",
    preconditions="a transaction is running and the CSMS connection drops",
    assertions=(
        "nothing reaches the CSMS while the link is down",
        "the meter values sampled while the link was down arrive after the reconnect",
        "they arrive in chronological order",
    ),
    fault=FaultSpec(
        name="drop_offline_queue",
        description="Forgets the messages it queued while offline.",
        expected_case="TC_036_CS",
        expected_check="the meter values sampled while the link was down arrive after the reconnect",
    ),
)
async def tc_036_cs(ctx: Case16Context) -> None:
    """The document's TC_036 is about the meter values sampled while the link is down.

    It was asserting a queued StopTransaction instead, which is TC_038_CS's subject and which that
    case already makes - so a station that queued no meter values at all passed this one. The
    queued StopTransaction checks live in TC_038_CS and were removed from here rather than
    duplicated under the wrong case id.
    """
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    await ctx.cp.disconnect_network()
    # The station samples while the link is down: these are the values the case is about.
    await ctx.cp.sampled_meter_values(transaction_id, 1, count=3, interval=0.05)
    await ctx.settle(0.1)
    answered = [call for call in ctx.cp_calls("MeterValues") if call.get("response") is not None]
    ctx.check("nothing reaches the CSMS while the link is down", not answered,
              f"{len(answered)} MeterValues answered while offline",
        fr="OCTT 1.6 (2026-02) TC_036_CS, 1.6 §4.2.4 offline behaviour: nothing reaches the CSMS while the "
        "link is down"
    )

    await ctx.cp.reconnect()
    await ctx.settle(0.3)
    queued = [call for call in ctx.cp_calls("MeterValues") if call.get("response") is not None]
    values = [
        ((call["payload"].get("meterValue") or [{}])[0].get("sampledValue") or [{}])[0].get("value")
        for call in queued
    ]
    ctx.check("the meter values sampled while the link was down arrive after the reconnect",
              len(queued) >= 3 and {"100.0", "110.0", "120.0"} <= set(values),
              f"{len(queued)} MeterValues answered after the reconnect, values={values}",
        fr="OCTT 1.6 (2026-02) TC_036_CS, step 1 tool validation: the values the station sampled while the "
        "link was down are sent once it is back"
    )
    stamps = [
        ((call["payload"].get("meterValue") or [{}])[0].get("timestamp")) for call in queued
    ]
    ctx.check("they arrive in chronological order",
              bool(stamps) and all(stamps) and stamps == sorted(stamps),
              f"timestamps={stamps}",
        fr="OCTT 1.6 (2026-02) TC_036_CS, step 1 tool validation: the queued meter values are sent in "
        "chronological order"
    )


@case16(
    id="TC_037_1_CS",
    title="Offline Start Transaction - valid IdTag",
    section="2.14.2",
    purpose="With LocalAuthorizeOffline true the station starts a session offline and reports it on reconnect.",
    requirements="1.6 §4.2.3, LocalAuthorizeOffline",
    preconditions="the station is offline and the tag is in the local authorization list",
    assertions=(
        "the station starts the transaction while offline",
        "the queued StartTransaction is sent after the reconnect",
    ),
    fault=FaultSpec(
        name="no_offline_start",
        description="Refuses to start a transaction while offline although LocalAuthorizeOffline is true.",
        expected_case="TC_037_1_CS",
        expected_check="the station starts the transaction while offline",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"LocalAuthorizeOffline": "true"}),
)
async def tc_037_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    tag = ctx.cp.cfg.id_tag
    await ctx.send(
        "SendLocalList",
        {"listVersion": 1, "updateType": "Full", "localAuthorizationList": [{"idTag": tag, "idTagInfo": {"status": "Accepted"}}]},
    )
    await ctx.cp.disconnect_network()
    if ctx.cp.faults.on("no_offline_start"):
        started: dict = {}
    else:
        started = await ctx.cp.begin_session(1, id_tag=tag, meter_start=0)
    await ctx.settle(0.1)
    ctx.check("the station starts the transaction while offline",
              bool(started.get("transactionId")), f"start answer {started}",
        fr="OCTT 1.6 (2026-02) TC_037_1_CS, 1.6 §4.2.3 with LocalAuthorizeOffline: the station starts the"
        "session while offline"
    )

    await ctx.cp.reconnect()
    await ctx.settle(0.2)
    starts = ctx.cp_calls("StartTransaction")
    ctx.check("the queued StartTransaction is sent after the reconnect",
              any(call.get("queued") or call["response"] is not None for call in starts) and bool(starts),
              f"{len(starts)} StartTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_037_1_CS, the queued StartTransaction is sent once the link is back"
    )


@case16(
    id="TC_038_CS",
    title="Offline Stop Transaction",
    section="2.14.3",
    purpose="A stop that happens offline is queued and reported when the station reconnects.",
    requirements="1.6 §4.2.4, offline behaviour",
    preconditions="a transaction is running and the link drops before the stop",
    assertions=(
        "the StopTransaction is queued while offline",
        "the StopTransaction is sent after the reconnect",
        "the connector ends up Available",
    ),
    fault=FaultSpec(
        name="drop_offline_stop",
        description="Forgets a StopTransaction queued while offline.",
        expected_case="TC_038_CS",
        expected_check="the StopTransaction is sent after the reconnect",
    ),
)
async def tc_038_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    transaction_id = started.get("transactionId")
    await ctx.cp.disconnect_network()
    await ctx.cp.stop_transaction(transaction_id, meter_stop=640, reason="Local")
    ctx.check("the StopTransaction is queued while offline", bool(ctx.cp.outbox),
              f"outbox {[action for action, _ in ctx.cp.outbox]}",
        fr="OCTT 1.6 (2026-02) TC_038_CS, 1.6 §4.2.4 offline behaviour: the message is queued while the link is"
        "down"
    )
    if ctx.cp.faults.on("drop_offline_stop"):
        ctx.cp.outbox.clear()

    await ctx.cp.reconnect()
    await ctx.settle(0.2)
    stops = ctx.cp_calls("StopTransaction")
    ctx.check("the StopTransaction is sent after the reconnect",
              any(call["response"] is not None for call in stops),
              f"{len(stops)} StopTransaction(s), queued {[bool(c.get('queued')) for c in stops]}",
        fr="OCTT 1.6 (2026-02) TC_038_CS, the queued StopTransaction is sent once the link is back"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector ends up Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_038_CS, the connector reports Available once the transaction ended"
    )


@case16(
    id="TC_037_2_CS",
    title="Offline Start Transaction - invalid tag, StopTransactionOnInvalidId false",
    section="2.14.3",
    purpose="A session started offline with a tag the CSMS later refuses is suspended, not stopped.",
    requirements="1.6 §4.2.3, StopTransactionOnInvalidId",
    preconditions="the station is offline, LocalAuthorizeOffline is true, StopTransactionOnInvalidId is false",
    assertions=(
        "the station starts the session while offline",
        "the CSMS answers the queued StartTransaction with Invalid after the reconnect",
        "the connector reports SuspendedEVSE",
        "the station does not stop the transaction",
    ),
    fault=FaultSpec(
        name="stop_on_invalid_when_disabled",
        description="Stops the transaction although StopTransactionOnInvalidId is false.",
        expected_case="TC_037_2_CS",
        expected_check="the station does not stop the transaction",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"LocalAuthorizeOffline": "true", "StopTransactionOnInvalidId": "false"}
    ),
    csms_config=lambda cfg: setattr(cfg, "id_tag_status", "Invalid"),
)
async def tc_037_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.disconnect_network()
    started = await ctx.cp.begin_session(1, meter_start=0)
    ctx.check("the station starts the session while offline", bool(started.get("transactionId")),
              f"start answer {started}",
        fr="OCTT 1.6 (2026-02) TC_037_2_CS, 1.6 §4.2.4 offline behaviour: the station starts a session it can"
        "serve locally"
    )
    await ctx.cp.reconnect()
    await ctx.settle(0.2)

    answers = [call["response"] for call in ctx.cp_calls("StartTransaction") if call.get("response")]
    statuses_answered = [answer.get("idTagInfo", {}).get("status") for answer in answers]
    ctx.check("the CSMS answers the queued StartTransaction with Invalid after the reconnect",
              "Invalid" in statuses_answered, f"answers {statuses_answered}",
        fr="OCTT 1.6 (2026-02) TC_037_2_CS, 1.6 §4.2.3 with StopTransactionOnInvalidId: an Invalid answer ends"
        "the transaction"
    )
    connector_statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports SuspendedEVSE", "SuspendedEVSE" in connector_statuses,
              f"statuses {connector_statuses}",
        fr="OCTT 1.6 (2026-02) TC_037_2_CS, the connector reports SuspendedEVSE while the authorization is"
        "unresolved"
    )
    ctx.check("the station does not stop the transaction", not ctx.cp_calls("StopTransaction"),
              f"{len(ctx.cp_calls('StopTransaction'))} StopTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_037_2_CS, StopTransactionOnInvalidId decides whether the Invalid answer stops"
        "the transaction"
    )


@case16(
    id="TC_037_3_CS",
    title="Offline Start Transaction - invalid tag, StopTransactionOnInvalidId true",
    section="2.14.4",
    purpose="A session started offline with a tag the CSMS later refuses is stopped when the key says so.",
    requirements="1.6 §4.2.3, StopTransactionOnInvalidId",
    preconditions="the station is offline, LocalAuthorizeOffline is true, StopTransactionOnInvalidId is true",
    assertions=(
        "the station starts the session while offline",
        "the station stops the transaction once the CSMS refuses the tag",
        "the connector ends up Available",
    ),
    fault=FaultSpec(
        name="keep_running_on_invalid",
        description="Keeps the transaction running although StopTransactionOnInvalidId is true.",
        expected_case="TC_037_3_CS",
        expected_check="the station stops the transaction once the CSMS refuses the tag",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"LocalAuthorizeOffline": "true", "StopTransactionOnInvalidId": "true"}
    ),
    csms_config=lambda cfg: setattr(cfg, "id_tag_status", "Invalid"),
)
async def tc_037_3_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.disconnect_network()
    started = await ctx.cp.begin_session(1, meter_start=0)
    ctx.check("the station starts the session while offline", bool(started.get("transactionId")),
              f"start answer {started}",
        fr="OCTT 1.6 (2026-02) TC_037_3_CS, 1.6 §4.2.4 offline behaviour: the session starts locally"
    )
    await ctx.cp.reconnect()
    await ctx.settle(0.2)

    stops = [call for call in ctx.cp_calls("StopTransaction") if call.get("response") is not None]
    ctx.check("the station stops the transaction once the CSMS refuses the tag", bool(stops),
              f"{len(stops)} StopTransaction(s) answered",
        fr="OCTT 1.6 (2026-02) TC_037_3_CS, 1.6 §4.2.3 with StopTransactionOnInvalidId true: the Invalid answer"
        "stops the transaction"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector ends up Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_037_3_CS, the connector reports Available once the transaction stopped"
    )


@case16(
    id="TC_040_1_CS",
    title="Configuration key - NotSupported",
    section="2.15.1",
    purpose="A change to a configuration key the station does not have is refused.",
    requirements="1.6 §4.6 ChangeConfiguration",
    preconditions="the station is booted",
    assertions=(
        "the station answers NotSupported for a key it does not have",
        "the key still does not exist afterwards",
    ),
    fault=FaultSpec(
        name="accept_unknown_config_key",
        description="Accepts a change to a configuration key it does not have.",
        expected_case="TC_040_1_CS",
        expected_check="the station answers NotSupported for a key it does not have",
    ),
)
async def tc_040_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("ChangeConfiguration", {"key": "Testing", "value": "1"})
    ctx.check_equal("the station answers NotSupported for a key it does not have",
                    answer.get("status"), "NotSupported",
        fr="OCTT 1.6 (2026-02) TC_040_1_CS, step 2 tool validation: ChangeConfiguration.conf status is"
        "NotSupported"
    )
    read_back = await ctx.send("GetConfiguration", {"key": ["Testing"]})
    ctx.check("the key still does not exist afterwards",
              "Testing" in read_back.get("unknownKey", []), f"answer {read_back}",
        fr="OCTT 1.6 (2026-02) TC_040_1_CS, a refused change leaves the configuration as it was"
    )


@case16(
    id="TC_040_2_CS",
    title="Configuration key - invalid value",
    section="2.15.2",
    purpose="A configuration value the station cannot accept is refused, not stored.",
    requirements="1.6 §4.6 ChangeConfiguration",
    preconditions="the station is booted",
    assertions=(
        "the station refuses a value that is not valid for the key",
        "the key keeps the value it had",
    ),
    fault=FaultSpec(
        name="accept_invalid_config_value",
        description="Accepts a configuration value that is not valid for the key.",
        expected_case="TC_040_2_CS",
        expected_check="the station refuses a value that is not valid for the key",
    ),
)
async def tc_040_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    before = ctx.cp.configuration["HeartbeatInterval"]
    answer = await ctx.send("ChangeConfiguration", {"key": "HeartbeatInterval", "value": "not-a-number"})
    ctx.check_equal("the station refuses a value that is not valid for the key",
                    answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_040_2_CS, step 2 tool validation: an invalid value for a known key is Rejected"
    )
    ctx.check_equal("the key keeps the value it had", ctx.cp.configuration["HeartbeatInterval"], before,
        fr="OCTT 1.6 (2026-02) TC_040_2_CS, a rejected change leaves the value it had"
    )


@case16(
    id="TC_042_1_CS",
    title="Get Local List Version - not supported",
    section="2.16.1",
    purpose="A station without a local authorization list says so with listVersion -1.",
    requirements="1.6 §5.8 GetLocalListVersion",
    preconditions="the station does not support a local authorization list",
    assertions=("the station answers with listVersion -1",),
    fault=FaultSpec(
        name="local_list_claims_supported",
        description="Claims a local authorization list it does not have.",
        expected_case="TC_042_1_CS",
        expected_check="the station answers with listVersion -1",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"LocalAuthListEnabled": "false"}),
)
async def tc_042_1_cs(ctx: Case16Context) -> None:
    ctx.cp.local_auth_supported = False
    await ctx.cp.boot()
    answer = await ctx.send("GetLocalListVersion", {})
    ctx.check_equal("the station answers with listVersion -1", answer.get("listVersion"), -1,
        fr="OCTT 1.6 (2026-02) TC_042_1_CS, step 2 tool validation: GetLocalListVersion.conf listVersion is -1"
        "when no list is stored"
    )


@case16(
    id="TC_042_2_CS",
    title="Get Local List Version - empty list",
    section="2.16.2",
    purpose="A station that supports a local authorization list and has not been sent one reports version 0.",
    requirements="1.6 §5.8 GetLocalListVersion",
    preconditions="the local authorization list has never been set",
    assertions=("the station answers with listVersion 0",),
    fault=FaultSpec(
        name="empty_list_reports_version_one",
        description="Reports a list version before any list was sent.",
        expected_case="TC_042_2_CS",
        expected_check="the station answers with listVersion 0",
    ),
)
async def tc_042_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    if ctx.cp.faults.on("empty_list_reports_version_one"):
        ctx.cp.local_auth_version = 1
    answer = await ctx.send("GetLocalListVersion", {})
    ctx.check_equal("the station answers with listVersion 0", answer.get("listVersion"), 0,
        fr="OCTT 1.6 (2026-02) TC_042_2_CS, step 2 tool validation: GetLocalListVersion.conf listVersion is 0"
        "when an empty list is stored"
    )


@case16(
    id="TC_043_2_CS",
    title="Send Local Authorization List - VersionMismatch",
    section="2.17.2",
    purpose="A list with a version older than the one the station holds is refused.",
    requirements="1.6 §5.9 SendLocalList",
    preconditions="the station holds version 2 of the list",
    assertions=(
        "the station accepts a list at the current version",
        "the station refuses a list with an older version",
        "the station still reports the newer version",
    ),
    fault=FaultSpec(
        name="accept_stale_list_version",
        description="Accepts a local authorization list with an older version.",
        expected_case="TC_043_2_CS",
        expected_check="the station refuses a list with an older version",
    ),
)
async def tc_043_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    first = await ctx.send(
        "SendLocalList",
        {"listVersion": 2, "updateType": "Full",
         "localAuthorizationList": [{"idTag": ctx.cp.cfg.id_tag, "idTagInfo": {"status": "Accepted"}}]},
    )
    ctx.check_equal("the station accepts a list at the current version", first.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_043_2_CS, step 4 tool validation: SendLocalList.conf status is Accepted for"
        "the current version"
    )
    stale = await ctx.send(
        "SendLocalList",
        {"listVersion": 1, "updateType": "Full",
         "localAuthorizationList": [{"idTag": ctx.cp.cfg.invalid_id_tag, "idTagInfo": {"status": "Accepted"}}]},
    )
    ctx.check_equal("the station refuses a list with an older version", stale.get("status"), "VersionMismatch",
        fr="OCTT 1.6 (2026-02) TC_043_2_CS, 1.6 §5.9 SendLocalList: a list older than the stored version is"
        "answered VersionMismatch"
    )
    version = await ctx.send("GetLocalListVersion", {})
    ctx.check_equal("the station still reports the newer version", version.get("listVersion"), 2,
        fr="OCTT 1.6 (2026-02) TC_043_2_CS, the refused update leaves the stored listVersion where it was"
    )


@case16(
    id="TC_034_CS",
    title="Power Failure with Unavailable Status",
    section="2.13.3",
    purpose="A connector that was Unavailable before the power failed is still Unavailable after the boot.",
    requirements="1.6 §4.2.1, ChangeAvailability",
    preconditions="connector 1 is Unavailable and the station loses power",
    assertions=(
        "the connector is Unavailable before the power failure",
        "the station boots again after the power failure",
        "the connector is still Unavailable afterwards",
    ),
    fault=FaultSpec(
        name="unavailable_lost_on_power_failure",
        description="Brings an Unavailable connector back as Available after a power failure.",
        expected_case="TC_034_CS",
        expected_check="the connector is still Unavailable afterwards",
    ),
)
async def tc_034_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("ChangeAvailability", {"connectorId": 1, "type": "Inoperative"})
    ctx.check_equal("the connector is Unavailable before the power failure",
                    answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_034_CS, 1.6 §4.2.1 ChangeAvailability: the connector is Inoperative before the"
        "power failure"
    )
    if ctx.cp.faults.on("unavailable_lost_on_power_failure"):
        ctx.cp.connector_status[1] = "Available"
    boots_before = len(ctx.cp_calls("BootNotification"))
    await ctx.cp.boot()
    await ctx.settle(0.1)
    ctx.check("the station boots again after the power failure",
              len(ctx.cp_calls("BootNotification")) > boots_before,
              f"{len(ctx.cp_calls('BootNotification')) - boots_before} boot(s)",
        fr="OCTT 1.6 (2026-02) TC_034_CS, the station boots again once power returns"
    )
    ctx.check_equal("the connector is still Unavailable afterwards", ctx.cp.connector_status.get(1), "Unavailable",
        fr="OCTT 1.6 (2026-02) TC_034_CS, 1.6 §4.2.1: a ChangeAvailability survives the restart"
    )


@case16(
    id="TC_043_1_CS",
    title="Send Local Authorization List - NotSupported",
    section="2.17.1",
    purpose="A station without a local authorization list refuses to store one.",
    requirements="1.6 §5.9 SendLocalList",
    preconditions="the station does not support a local authorization list",
    assertions=("the station answers NotSupported",),
    fault=FaultSpec(
        name="accept_list_when_unsupported",
        description="Accepts a local authorization list although it does not support one.",
        expected_case="TC_043_1_CS",
        expected_check="the station answers NotSupported",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"LocalAuthListEnabled": "false"}),
)
async def tc_043_1_cs(ctx: Case16Context) -> None:
    ctx.cp.local_auth_supported = False
    await ctx.cp.boot()
    if ctx.cp.faults.on("accept_list_when_unsupported"):
        ctx.cp.local_auth_supported = True
    answer = await ctx.send(
        "SendLocalList",
        {"listVersion": 1, "updateType": "Full",
         "localAuthorizationList": [{"idTag": ctx.cp.cfg.id_tag, "idTagInfo": {"status": "Accepted"}}]},
    )
    ctx.check_equal("the station answers NotSupported", answer.get("status"), "NotSupported",
        fr="OCTT 1.6 (2026-02) TC_043_1_CS, the station answers NotSupported"
    )


@case16(
    id="TC_043_3_CS",
    title="Send Local Authorization List - Failed",
    section="2.17.3",
    purpose="A list the station cannot store is refused with Failed rather than silently accepted.",
    requirements="1.6 §5.9 SendLocalList, LocalAuthListMaxLength",
    preconditions="the station holds at most LocalAuthListMaxLength entries",
    assertions=(
        "the station refuses a list longer than it can store",
        "the version it reports does not move",
    ),
    fault=FaultSpec(
        name="accept_oversized_list",
        description="Accepts a local authorization list longer than it can store.",
        expected_case="TC_043_3_CS",
        expected_check="the station refuses a list longer than it can store",
    ),
    cp_config=lambda cfg: cfg.configuration.update({"LocalAuthListMaxLength": "2"}),
)
async def tc_043_3_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    entries = [{"idTag": f"TAG-16-BULK{i}", "idTagInfo": {"status": "Accepted"}} for i in range(5)]
    answer = await ctx.send("SendLocalList", {"listVersion": 3, "updateType": "Full", "localAuthorizationList": entries})
    ctx.check_equal("the station refuses a list longer than it can store", answer.get("status"), "Failed",
        fr="OCTT 1.6 (2026-02) TC_043_3_CS, step 2 tool validation: SendLocalList.conf status is Failed when the"
        "list exceeds LocalAuthListMaxLength"
    )
    version = await ctx.send("GetLocalListVersion", {})
    ctx.check_equal("the version it reports does not move", version.get("listVersion"), 0,
        fr="OCTT 1.6 (2026-02) TC_043_3_CS, a refused list leaves the stored listVersion unchanged"
    )


@case16(
    id="TC_039_CS",
    title="Offline Transaction",
    section="2.14.5",
    purpose="A whole session started and stopped offline is queued and reported in order when the link returns.",
    requirements="1.6 §4.2.3, §4.2.4, LocalAuthorizeOffline",
    preconditions="the station is offline and the tag is in the local authorization list",
    assertions=(
        "the session starts and stops while the station is offline",
        "the StartTransaction is queued before the StopTransaction",
        "both messages are sent after the reconnect, in that order",
        "the StopTransaction names the same transaction as the StartTransaction",
    ),
    fault=FaultSpec(
        name="offline_tx_out_of_order",
        description="Sends the queued StopTransaction before the StartTransaction.",
        expected_case="TC_039_CS",
        expected_check="both messages are sent after the reconnect, in that order",
    ),
    cp_config=lambda cfg: cfg.configuration.update(
        {"LocalAuthorizeOffline": "true", "LocalAuthListEnabled": "true"}
    ),
)
async def tc_039_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    tag = ctx.cp.cfg.id_tag
    await ctx.send(
        "SendLocalList",
        {"listVersion": 1, "updateType": "Full", "localAuthorizationList": [{"idTag": tag, "idTagInfo": {"status": "Accepted"}}]},
    )
    await ctx.cp.disconnect_network()
    started = await ctx.cp.begin_session(1, id_tag=tag, meter_start=0)
    transaction_id = started.get("transactionId")
    await ctx.cp.stop_transaction(transaction_id, meter_stop=321, reason="Local")
    ctx.check("the session starts and stops while the station is offline", bool(transaction_id),
              f"start answer {started}",
        fr="OCTT 1.6 (2026-02) TC_039_CS, 1.6 §4.2.4 offline behaviour: the station serves the session locally"
        "while the link is down"
    )
    queued_tx = [action for action, _ in ctx.cp.outbox if action in ("StartTransaction", "StopTransaction")]
    ctx.check_equal("the StartTransaction is queued before the StopTransaction",
                    queued_tx, ["StartTransaction", "StopTransaction"],
        fr="OCTT 1.6 (2026-02) TC_039_CS, the queued messages keep the order the session gave them"
    )
    if ctx.cp.faults.on("offline_tx_out_of_order"):
        ctx.cp.outbox.reverse()

    await ctx.cp.reconnect()
    await ctx.settle(0.2)
    sent_order = [call["action"] for call in ctx.cp.calls
                  if call["action"] in ("StartTransaction", "StopTransaction") and call.get("response") is not None]
    ctx.check("both messages are sent after the reconnect, in that order",
              sent_order == ["StartTransaction", "StopTransaction"], f"order {sent_order}",
        fr="OCTT 1.6 (2026-02) TC_039_CS, the queued StartTransaction and StopTransaction are sent after the"
        "reconnect, in the order the session made them"
    )
    stops = [call for call in ctx.cp_calls("StopTransaction") if call.get("response") is not None]
    ctx.check("the StopTransaction names the same transaction as the StartTransaction",
              bool(stops) and stops[0]["payload"].get("transactionId") == transaction_id,
              f"payload {stops[0]['payload'] if stops else None}",
        fr="OCTT 1.6 (2026-02) TC_039_CS, the StopTransaction names the same transaction as the StartTransaction"
    )


@case16(
    id="TC_043_CS",
    title="Send Local Authorization List",
    section="2.18.1",
    purpose="A full list and a differential update are both accepted, and the station then authorizes from the list.",
    requirements="1.6 §5.9 SendLocalList",
    preconditions="the station supports a local authorization list",
    assertions=(
        "the station accepts a full list",
        "the station accepts a differential update",
        "the tag from the list starts a session with no Authorize.req",
        "the reported version is the last one the CSMS sent",
    ),
    fault=FaultSpec(
        name="local_list_differential_ignored",
        description="Ignores the entries of a differential update.",
        expected_case="TC_043_CS",
        expected_check="the tag from the list starts a session with no Authorize.req",
    ),
)
async def tc_043_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    first_tag = "TAG-16-LIST1"
    second_tag = "TAG-16-LIST2"
    full = await ctx.send(
        "SendLocalList",
        {"listVersion": 1, "updateType": "Full",
         "localAuthorizationList": [{"idTag": first_tag, "idTagInfo": {"status": "Accepted"}}]},
    )
    ctx.check_equal("the station accepts a full list", full.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_043_CS, step 4 tool validation: SendLocalList.conf status is Accepted for a"
        "Full update"
    )
    differential = await ctx.send(
        "SendLocalList",
        {"listVersion": 2, "updateType": "Differential",
         "localAuthorizationList": [{"idTag": second_tag, "idTagInfo": {"status": "Accepted"}}]},
    )
    ctx.check_equal("the station accepts a differential update", differential.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_043_CS, step 4 tool validation: SendLocalList.conf status is Accepted for a"
        "Differential update"
    )
    if ctx.cp.faults.on("local_list_differential_ignored"):
        ctx.cp.local_auth_list.pop(second_tag, None)

    before = len(ctx.cp_calls("Authorize"))
    await ctx.cp.begin_session(1, id_tag=second_tag, meter_start=0)
    await ctx.settle(0.1)
    ctx.check("the tag from the list starts a session with no Authorize.req",
              len(ctx.cp_calls("Authorize")) == before,
              f"{len(ctx.cp_calls('Authorize')) - before} Authorize.req",
        fr="OCTT 1.6 (2026-02) TC_043_CS, a tag in the local authorization list starts a session without an"
        "Authorize.req"
    )
    version = await ctx.send("GetLocalListVersion", {})
    ctx.check_equal("the reported version is the last one the CSMS sent", version.get("listVersion"), 2,
        fr="OCTT 1.6 (2026-02) TC_043_CS, the version the CSMS last sent is the one the station reports back"
        "after the list is set"
    )


@case16(
    id="TC_041_CS",
    title="Fault Behavior",
    section="2.16.3",
    purpose="A connector with a fault reports Faulted with the error code that names the fault.",
    requirements="1.6 §4.8 StatusNotification",
    preconditions="the station is booted",
    assertions=(
        "the connector reports Faulted",
        "the StatusNotification carries the error code that names the fault",
    ),
    fault=FaultSpec(
        name="fault_reported_available",
        description="Reports a faulty connector as Available.",
        expected_case="TC_041_CS",
        expected_check="the connector reports Faulted",
    ),
)
async def tc_041_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    if ctx.cp.faults.on("fault_reported_available"):
        await ctx.cp.status_notification(1, "Available")
    else:
        await ctx.cp.report_fault(1, "GroundFailure")
    await ctx.settle(0.1)
    faulted = [call["payload"] for call in ctx.cp_calls("StatusNotification")
               if call["payload"].get("status") == "Faulted"]
    ctx.check("the connector reports Faulted", bool(faulted),
              f"statuses {[c['payload'].get('status') for c in ctx.cp_calls('StatusNotification')]}",
        fr="OCTT 1.6 (2026-02) TC_041_CS, 1.6 §4.8 StatusNotification: the connector reports Faulted when it"
        "detects the fault"
    )
    ctx.check_equal("the StatusNotification carries the error code that names the fault",
                    faulted[0].get("errorCode") if faulted else None, "GroundFailure",
        fr="OCTT 1.6 (2026-02) TC_041_CS, tool validation on the StatusNotification.req: the errorCode names the"
        "fault"
    )


@case16(
    id="TC_044_1_CS",
    title="Firmware Update - Download and Install",
    section="2.19.1",
    purpose="An UpdateFirmware request is followed by the four firmware statuses a 1.6 station reports.",
    requirements="1.6 §5.4 UpdateFirmware, FirmwareStatusNotification",
    preconditions="the station is booted and can reach the firmware location",
    assertions=(
        "the station reports Downloading",
        "the station reports Downloaded",
        "the station reports Installing",
        "the station reports Installed",
    ),
    fault=FaultSpec(
        name="no_firmware_installed",
        description="Never reports the firmware as installed.",
        expected_case="TC_044_1_CS",
        expected_check="the station reports Installed",
    ),
)
async def tc_044_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # The image is served by this run's own file server, so the location the station is given
    # is one it can really fetch; with no server the placeholder stands in and the case can
    # only speak for the statuses it reports.
    location = ctx.firmware_url(b"ocppconform firmware image\n", "tc_044_1_fw.bin")
    await ctx.send("UpdateFirmware", {"location": location, "retrieveDate": _now()})
    # The fetch is read after the settle window, not before it: a station fetches the image
    # while it is reporting, and a check taken too early sees nothing and passes.
    await ctx.settle(0.4)
    fetched = ctx.files.fetches_of("tc_044_1_fw.bin") if ctx.files is not None else []
    if fetched or (ctx.files is not None and getattr(ctx.cp, "external", False)):
        # A station that fetched the image is held to it: the fetch has to be the whole file,
        # not a partial read it then reported as installed. The reference station reports the
        # statuses without fetching, so for it this stays optional; a station that dials in
        # has no such excuse, and reporting Installed without moving a byte is exactly what
        # this case is for.
        fetch = fetched[0] if fetched else None
        ctx.check(
            "the image the station fetched was served whole",
            fetch is not None and fetch.status == 200 and fetch.bytes_sent > 0,
            f"status {fetch.status}, {fetch.bytes_sent} bytes" if fetch is not None else "the station never fetched the image",
            fr="OCTT 1.6 (2026-02) TC_044_1_CS, the image the station fetched was served whole"
        )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("FirmwareStatusNotification")]
    for expected in ("Downloading", "Downloaded", "Installing", "Installed"):
        ctx.check(f"the station reports {expected}", expected in statuses, f"statuses {statuses}",
            fr="OCTT 1.6 (2026-02) TC_044_1_CS, the station reports"
        )


@case16(
    id="TC_045_1_CS",
    title="Get Diagnostics",
    section="2.20.1",
    purpose="GetDiagnostics makes the station upload its log and report Uploading then Uploaded.",
    requirements="1.6 §5.5 GetDiagnostics, DiagnosticsStatusNotification",
    preconditions="the station is booted and can reach the upload location",
    assertions=(
        "the station answers GetDiagnostics with a file name",
        "the station reports Uploading",
        "the station reports Uploaded",
    ),
    fault=FaultSpec(
        name="no_diagnostics_upload",
        description="Never reports the diagnostics upload.",
        expected_case="TC_045_1_CS",
        expected_check="the station reports Uploaded",
    ),
)
async def tc_045_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # The upload goes to this run's own server when there is one, so a station that really
    # uploads has somewhere to upload to; with no server the placeholder stands in and the case
    # can only speak for the statuses it reports.
    location = ctx.files.upload_url("diag.log") if ctx.files is not None else "http://example.invalid/diag.log"
    answer = await ctx.send("GetDiagnostics", {"location": location})
    await ctx.settle(0.3)
    ctx.check("the station answers GetDiagnostics with a file name", bool(answer.get("fileName")),
              f"answer {answer}",
        fr="OCTT 1.6 (2026-02) TC_045_1_CS, step 2 tool validation: GetDiagnostics.conf carries the fileName of"
        "the diagnostics"
    )
    uploaded = ctx.files.uploads_of("diag.log") if ctx.files is not None else []
    if uploaded or (ctx.files is not None and getattr(ctx.cp, "external", False)):
        # The station really uploaded: say what arrived rather than only what it reported.
        # Optional for the reference station, which reports the statuses without uploading; a
        # station that dials in has to move the bytes it says it moved.
        upload = uploaded[-1] if uploaded else None
        ctx.check("the station uploaded the diagnostics to the location it was given",
                  upload is not None and upload.size > 0,
                  f"{upload.size} bytes arrived" if upload is not None else "the station never uploaded the file",
            fr="OCTT 1.6 (2026-02) TC_045_1_CS, step 3: the station uploads the diagnostics file to the location it"
            "was given"
        )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("DiagnosticsStatusNotification")]
    if ctx.cp.faults.on("no_diagnostics_upload"):
        statuses = []
    ctx.check("the station reports Uploading", "Uploading" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_045_1_CS, step 3 tool validation: DiagnosticsStatusNotification.req status is"
        "Uploading"
    )
    ctx.check("the station reports Uploaded", "Uploaded" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_045_1_CS, the station reports Uploaded"
    )


@case16(
    id="TC_044_2_CS",
    title="Firmware Update - Download Failed",
    section="2.19.2",
    purpose="A firmware download that fails is reported as DownloadFailed, and nothing claims to be installed.",
    requirements="1.6 §5.4 UpdateFirmware, FirmwareStatusNotification",
    preconditions="the firmware location cannot be read",
    assertions=(
        "the station reports Downloading",
        "the station reports DownloadFailed",
        "the station never reports Installed",
    ),
    fault=FaultSpec(
        name="download_failure_reported_installed",
        description="Reports a failed firmware download as installed.",
        expected_case="TC_044_2_CS",
        expected_check="the station reports DownloadFailed",
    ),
)
async def tc_044_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    ctx.cp.cfg.firmware_download_fails = True
    await ctx.cp.firmware_update("http://example.invalid/fw.bin")
    await ctx.settle(0.2)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("FirmwareStatusNotification")]
    ctx.check("the station reports Downloading", "Downloading" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_044_2_CS, step 3 tool validation: FirmwareStatusNotification.req status is"
        "Downloading"
    )
    ctx.check("the station reports DownloadFailed", "DownloadFailed" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_044_2_CS, step 5 tool validation: FirmwareStatusNotification.req status is"
        "DownloadFailed"
    )
    ctx.check("the station never reports Installed", "Installed" not in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_044_2_CS, a download that failed never reaches Installed"
    )


@case16(
    id="TC_044_3_CS",
    title="Firmware Update - Installation Failed",
    section="2.19.3",
    purpose="An installation that fails is reported as InstallationFailed.",
    requirements="1.6 §5.4 UpdateFirmware, FirmwareStatusNotification",
    preconditions="the downloaded firmware cannot be installed",
    assertions=(
        "the station reports Downloaded",
        "the station reports InstallationFailed",
        "the station never reports Installed",
    ),
    fault=FaultSpec(
        name="install_failure_reported_installed",
        description="Reports a failed firmware installation as installed.",
        expected_case="TC_044_3_CS",
        expected_check="the station reports InstallationFailed",
    ),
)
async def tc_044_3_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    ctx.cp.cfg.firmware_install_fails = True
    await ctx.cp.firmware_update("http://example.invalid/fw.bin")
    await ctx.settle(0.2)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("FirmwareStatusNotification")]
    ctx.check("the station reports Downloaded", "Downloaded" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_044_3_CS, step 3 tool validation: FirmwareStatusNotification.req status is"
        "Downloaded"
    )
    ctx.check("the station reports InstallationFailed", "InstallationFailed" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_044_3_CS, step 5 tool validation: FirmwareStatusNotification.req status is"
        "InstallationFailed"
    )
    ctx.check("the station never reports Installed", "Installed" not in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_044_3_CS, an installation that failed never reaches Installed"
    )


@case16(
    id="TC_045_2_CS",
    title="Get Diagnostics - Upload Failed",
    section="2.20.2",
    purpose="A diagnostics upload that fails is reported as UploadFailed rather than Uploaded.",
    requirements="1.6 §5.5 GetDiagnostics, DiagnosticsStatusNotification",
    preconditions="the upload location cannot be reached",
    assertions=(
        "the station reports Uploading",
        "the station reports UploadFailed",
        "the station never reports Uploaded",
    ),
    fault=FaultSpec(
        name="upload_failure_reported_uploaded",
        description="Reports a failed diagnostics upload as uploaded.",
        expected_case="TC_045_2_CS",
        expected_check="the station reports UploadFailed",
    ),
)
async def tc_045_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    ctx.cp.cfg.diagnostics_upload_fails = True
    await ctx.send("GetDiagnostics", {"location": "http://example.invalid/diag.log"})
    await ctx.settle(0.3)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("DiagnosticsStatusNotification")]
    ctx.check("the station reports Uploading", "Uploading" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_045_2_CS, step 3 tool validation: DiagnosticsStatusNotification.req status is"
        "Uploading"
    )
    ctx.check("the station reports UploadFailed", "UploadFailed" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_045_2_CS, step 5 tool validation: DiagnosticsStatusNotification.req status is"
        "UploadFailed"
    )
    ctx.check("the station never reports Uploaded", "Uploaded" not in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_045_2_CS, an upload that failed never reaches Uploaded"
    )


@case16(
    id="TC_046_1_CS",
    title="Reservation of a Connector - local start transaction",
    section="2.21.1",
    purpose="Only the tag the connector was reserved for starts it, and the StartTransaction names the reservation.",
    requirements="1.6 §5.13 ReserveNow, §4.2.3",
    preconditions="connector 1 is reserved for a tag",
    assertions=(
        "the station accepts the reservation",
        "the connector reports Reserved",
        "a different tag does not start the transaction",
        "the reserved tag starts it and the StartTransaction carries the reservation id",
    ),
    fault=FaultSpec(
        name="start_without_reservation_id",
        description="Starts a reserved session without naming the reservation.",
        expected_case="TC_046_1_CS",
        expected_check="the reserved tag starts it and the StartTransaction carries the reservation id",
    ),
)
async def tc_046_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send(
        "ReserveNow",
        {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 7},
    )
    ctx.check_equal("the station accepts the reservation", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_046_1_CS, step 2 tool validation: ReserveNow.conf status is Accepted"
    )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Reserved", "Reserved" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_046_1_CS, step 3 tool validation: StatusNotification.req status is Reserved"
    )

    other = await ctx.cp.begin_session(1, id_tag=ctx.cp.cfg.invalid_id_tag, meter_start=0)
    ctx.check("a different tag does not start the transaction", not other.get("transactionId"),
              f"start answer {other}",
        fr="OCTT 1.6 (2026-02) TC_046_1_CS, 1.6 §5.16 ReserveNow: a reservation is for the idTag that made it"
    )

    started = await ctx.cp.begin_session(1, id_tag=ctx.cp.cfg.id_tag, meter_start=0)
    starts = ctx.cp_calls("StartTransaction")
    ctx.check("the reserved tag starts it and the StartTransaction carries the reservation id",
              bool(started.get("transactionId")) and bool(starts)
              and starts[-1]["payload"].get("reservationId") == 7,
              f"payload {starts[-1]['payload'] if starts else None}",
        fr="OCTT 1.6 (2026-02) TC_046_1_CS, step 5: the StartTransaction.req carries the reservationId of the"
        "reservation it uses"
    )


@case16(
    id="TC_046_2_CS",
    title="Reservation of a Connector - remote start transaction",
    section="2.21.2",
    purpose="A remote start for a connector reserved to that tag is accepted and carries the reservation id.",
    requirements="1.6 §5.13 ReserveNow, §5.11 RemoteStartTransaction",
    preconditions="connector 1 is reserved for a tag",
    assertions=(
        "the station accepts the reservation",
        "the station accepts the remote start for the reserved tag",
        "the StartTransaction carries the reservation id",
    ),
    fault=FaultSpec(
        name="remote_start_without_reservation_id",
        description="Starts a reserved session remotely without naming the reservation.",
        expected_case="TC_046_2_CS",
        expected_check="the StartTransaction carries the reservation id",
    ),
)
async def tc_046_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 9})
    answer = await ctx.send("RemoteStartTransaction", {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1})
    ctx.check_equal("the station accepts the remote start for the reserved tag", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_046_2_CS, the station accepts the remote start for the reserved tag"
    )
    await ctx.cp.plug_in(1)
    await ctx.settle(0.1)
    starts = ctx.cp_calls("StartTransaction")
    ctx.check("the StartTransaction carries the reservation id",
              bool(starts) and starts[-1]["payload"].get("reservationId") == 9,
              f"payload {starts[-1]['payload'] if starts else None}",
        fr="OCTT 1.6 (2026-02) TC_046_2_CS, the StartTransaction carries the reservation id"
    )


@case16(
    id="TC_047_CS",
    title="Reservation of a Connector - Expire",
    section="2.21.3",
    purpose="A reservation that runs out releases the connector again.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="connector 1 is reserved and the reservation expires",
    assertions=(
        "the connector reports Reserved",
        "the connector reports Available once the reservation expired",
    ),
    fault=FaultSpec(
        name="reservation_never_expires",
        description="Keeps a connector Reserved after the reservation expired.",
        expected_case="TC_047_CS",
        expected_check="the connector reports Available once the reservation expired",
    ),
)
async def tc_047_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 3})
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Reserved", "Reserved" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_047_CS, the connector reports Reserved"
    )
    await ctx.cp.expire_reservation(3)
    await ctx.settle(0.1)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Available once the reservation expired",
              statuses and statuses[-1] == "Available", f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_047_CS, the connector reports Available once the reservation expired"
    )


@case16(
    id="TC_048_2_CS",
    title="Reservation of a Connector - Occupied",
    section="2.21.5",
    purpose="A connector that is already charging cannot be reserved.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="a transaction is running on the connector",
    assertions=(
        "the station refuses the reservation",
        "the running transaction is untouched",
    ),
    fault=FaultSpec(
        name="reserve_occupied_connector",
        description="Reserves a connector that is already charging.",
        expected_case="TC_048_2_CS",
        expected_check="the station refuses the reservation",
    ),
)
async def tc_048_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    answer = await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 4})
    ctx.check_equal("the station refuses the reservation", answer.get("status"), "Occupied",
        fr="OCTT 1.6 (2026-02) TC_048_2_CS, the station refuses the reservation"
    )
    ctx.check("the running transaction is untouched", not ctx.cp_calls("StopTransaction"),
              f"{len(ctx.cp_calls('StopTransaction'))} StopTransaction(s)",
        fr="OCTT 1.6 (2026-02) TC_048_2_CS, the running transaction is untouched"
    )


@case16(
    id="TC_048_1_CS",
    title="Reservation of a Connector - Faulted",
    section="2.21.4",
    purpose="A connector that reports Faulted cannot be reserved.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="connector 1 is Faulted",
    assertions=("the station refuses the reservation",),
    fault=FaultSpec(
        name="reserve_faulted_connector",
        description="Reserves a connector that reports Faulted.",
        expected_case="TC_048_1_CS",
        expected_check="the station refuses the reservation",
    ),
)
async def tc_048_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.report_fault(1, "GroundFailure")
    if ctx.cp.faults.on("reserve_faulted_connector"):
        ctx.cp.connector_status[1] = "Available"
    answer = await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 11})
    ctx.check_equal("the station refuses the reservation", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_048_1_CS, the station refuses the reservation"
    )


@case16(
    id="TC_048_3_CS",
    title="Reservation of a Connector - Unavailable",
    section="2.21.6",
    purpose="A connector taken out of service cannot be reserved.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="connector 1 is Unavailable",
    assertions=("the station refuses the reservation",),
    fault=FaultSpec(
        name="reserve_unavailable_connector",
        description="Reserves a connector that is out of service.",
        expected_case="TC_048_3_CS",
        expected_check="the station refuses the reservation",
    ),
)
async def tc_048_3_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.send("ChangeAvailability", {"connectorId": 1, "type": "Inoperative"})
    answer = await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 12})
    ctx.check_equal("the station refuses the reservation", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_048_3_CS, the station refuses the reservation"
    )


@case16(
    id="TC_048_4_CS",
    title="Reservation of a Connector - Rejected",
    section="2.21.7",
    purpose="A reservation for a connector the station does not have is refused.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="the station has connectors 1 and 2",
    assertions=("the station refuses the reservation for connector 9",),
    fault=FaultSpec(
        name="reserve_unknown_connector",
        description="Accepts a reservation for a connector that does not exist.",
        expected_case="TC_048_4_CS",
        expected_check="the station refuses the reservation for connector 9",
    ),
)
async def tc_048_4_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("ReserveNow", {"connectorId": 9, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 13})
    ctx.check_equal("the station refuses the reservation for connector 9", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_048_4_CS, the station refuses the reservation for connector 9"
    )


@case16(
    id="TC_049_CS",
    title="Reservation of a Charge Point - Transaction",
    section="2.21.8",
    purpose="A reservation for the whole station is honoured on whichever connector is used, and names the reservation.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="the whole station is reserved for a tag",
    assertions=(
        "the station accepts a reservation for the whole station",
        "a session on a connector starts with that tag and carries the reservation id",
        "the reservation is gone once it was used",
    ),
    fault=FaultSpec(
        name="station_reservation_not_honoured",
        description="Ignores a reservation made for the whole station.",
        expected_case="TC_049_CS",
        expected_check="a session on a connector starts with that tag and carries the reservation id",
    ),
)
async def tc_049_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("ReserveNow", {"connectorId": 0, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 21})
    ctx.check_equal("the station accepts a reservation for the whole station", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_049_CS, step 2 tool validation: ReserveNow.conf status is Accepted for"
        "connectorId 0"
    )
    if ctx.cp.faults.on("station_reservation_not_honoured"):
        ctx.cp.reservations.clear()
    started = await ctx.cp.begin_session(2, id_tag=ctx.cp.cfg.id_tag, meter_start=0)
    starts = ctx.cp_calls("StartTransaction")
    ctx.check("a session on a connector starts with that tag and carries the reservation id",
              bool(started.get("transactionId")) and bool(starts)
              and starts[-1]["payload"].get("reservationId") == 21,
              f"payload {starts[-1]['payload'] if starts else None}",
        fr="OCTT 1.6 (2026-02) TC_049_CS, 1.6 §5.13 ReserveNow: a station-wide reservation is used by the first"
        "session that presents the tag"
    )
    ctx.check("the reservation is gone once it was used", 21 not in ctx.cp.reservations,
              f"reservations {list(ctx.cp.reservations)}",
        fr="OCTT 1.6 (2026-02) TC_049_CS, a reservation is consumed by the session that used it"
    )


@case16(
    id="TC_050_1_CS",
    title="Reservation of a Charge Point - Faulted",
    section="2.21.9",
    purpose="A station with a faulty connector cannot be reserved for that connector.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="connector 1 reports Faulted",
    assertions=("the station refuses the reservation",),
    fault=FaultSpec(
        name="station_reserve_faulted",
        description="Reserves a station whose connector reports Faulted.",
        expected_case="TC_050_1_CS",
        expected_check="the station refuses the reservation",
    ),
)
async def tc_050_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.report_fault(1, "GroundFailure")
    answer = await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 31})
    ctx.check_equal("the station refuses the reservation", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_050_1_CS, the station refuses the reservation"
    )


@case16(
    id="TC_050_2_CS",
    title="Reservation of a Charge Point - Occupied",
    section="2.21.10",
    purpose="A station that is already charging on the requested connector cannot be reserved there.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="a transaction is running on connector 1",
    assertions=("the station answers Occupied",),
    fault=FaultSpec(
        name="station_reserve_occupied",
        description="Reserves a station that is already charging on that connector.",
        expected_case="TC_050_2_CS",
        expected_check="the station answers Occupied",
    ),
)
async def tc_050_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    answer = await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 32})
    ctx.check_equal("the station answers Occupied", answer.get("status"), "Occupied",
        fr="OCTT 1.6 (2026-02) TC_050_2_CS, the station answers Occupied"
    )


@case16(
    id="TC_050_3_CS",
    title="Reservation of a Charge Point - Unavailable",
    section="2.21.11",
    purpose="A connector taken out of service cannot be reserved even as part of a station reservation.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="connector 1 is Unavailable",
    assertions=("the station refuses the reservation",),
    fault=FaultSpec(
        name="station_reserve_unavailable",
        description="Reserves a station whose connector is out of service.",
        expected_case="TC_050_3_CS",
        expected_check="the station refuses the reservation",
    ),
)
async def tc_050_3_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.send("ChangeAvailability", {"connectorId": 1, "type": "Inoperative"})
    answer = await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 33})
    ctx.check_equal("the station refuses the reservation", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_050_3_CS, the station refuses the reservation"
    )


@case16(
    id="TC_050_4_CS",
    title="Reservation of a Charge Point - Rejected",
    section="2.21.12",
    purpose="A second reservation with the same id is refused rather than silently replacing the first.",
    requirements="1.6 §5.13 ReserveNow",
    preconditions="a reservation with this id already exists",
    assertions=(
        "the first reservation is accepted",
        "the station refuses the duplicate reservation id",
    ),
    fault=FaultSpec(
        name="accept_duplicate_reservation",
        description="Accepts a reservation id it already holds.",
        expected_case="TC_050_4_CS",
        expected_check="the station refuses the duplicate reservation id",
    ),
)
async def tc_050_4_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    first = await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 34})
    ctx.check_equal("the first reservation is accepted", first.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_050_4_CS, the first reservation is accepted"
    )
    if ctx.cp.faults.on("accept_duplicate_reservation"):
        ctx.cp.reservations.pop(34, None)
    duplicate = await ctx.send("ReserveNow", {"connectorId": 2, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 34})
    ctx.check_equal("the station refuses the duplicate reservation id", duplicate.get("status"), "Occupied",
        fr="OCTT 1.6 (2026-02) TC_050_4_CS, the station refuses the duplicate reservation id"
    )


@case16(
    id="TC_051_CS",
    title="Cancel Reservation",
    section="2.21.13",
    purpose="The CSMS can cancel a reservation, and the connector goes back to Available.",
    requirements="1.6 §5.14 CancelReservation",
    preconditions="connector 1 is reserved",
    assertions=(
        "the station accepts the cancellation",
        "the connector reports Available",
    ),
    fault=FaultSpec(
        name="cancel_keeps_connector_reserved",
        description="Accepts a cancellation but leaves the connector Reserved.",
        expected_case="TC_051_CS",
        expected_check="the connector reports Available",
    ),
)
async def tc_051_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": ctx.cp.cfg.id_tag, "reservationId": 41})
    answer = await ctx.send("CancelReservation", {"reservationId": 41})
    ctx.check_equal("the station accepts the cancellation", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_051_CS, the station accepts the cancellation"
    )
    if not ctx.cp.faults.on("cancel_keeps_connector_reserved"):
        ctx.cp.connector_status[1] = "Available"
        await ctx.cp.status_notification(1, "Available")
    await ctx.settle(0.1)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check("the connector reports Available", statuses and statuses[-1] == "Available",
              f"last status {statuses[-1] if statuses else None}",
        fr="OCTT 1.6 (2026-02) TC_051_CS, the connector reports Available"
    )


@case16(
    id="TC_052_CS",
    title="Cancel Reservation - Rejected",
    section="2.21.14",
    purpose="A cancellation for a reservation the station does not hold is refused.",
    requirements="1.6 §5.14 CancelReservation",
    preconditions="no reservation with that id exists",
    assertions=("the station refuses the cancellation",),
    fault=FaultSpec(
        name="accept_unknown_cancellation",
        description="Accepts a cancellation for a reservation it does not hold.",
        expected_case="TC_052_CS",
        expected_check="the station refuses the cancellation",
    ),
)
async def tc_052_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    if ctx.cp.faults.on("accept_unknown_cancellation"):
        ctx.cp.reservations[99] = {"reservationId": 99, "connectorId": 1}
    answer = await ctx.send("CancelReservation", {"reservationId": 99})
    ctx.check_equal("the station refuses the cancellation", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_052_CS, the station refuses the cancellation"
    )


@case16(
    id="TC_053_1_CS",
    title="Use a reserved Connector with parentIdTag - Local",
    section="2.21.15",
    purpose="A reservation made for a parent tag is honoured by a child tag of that parent.",
    requirements="1.6 §5.13 ReserveNow, idTagInfo.parentIdTag",
    preconditions="connector 1 is reserved for a parent tag and the CSMS answers the child tag with that parent",
    assertions=(
        "the station accepts the reservation for the parent tag",
        "the child tag is authorized with the parent tag",
        "the session starts and carries the reservation id",
    ),
    fault=FaultSpec(
        name="parent_tag_ignores_reservation",
        description="Starts a session for a child tag without honouring the parent tag's reservation.",
        expected_case="TC_053_1_CS",
        expected_check="the session starts and carries the reservation id",
    ),
    csms_config=lambda cfg: setattr(cfg, "parent_id_tag", "PARENT-16"),
)
async def tc_053_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    parent = ctx.cp.cfg.parent_id_tag
    answer = await ctx.send("ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": parent, "reservationId": 51})
    ctx.check_equal("the station accepts the reservation for the parent tag", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_053_1_CS, step 2 tool validation: ReserveNow.conf status is Accepted"
    )
    child = "TAG-16-CHILD1"
    authorized = await ctx.cp.authorize(child)
    ctx.check_equal("the child tag is authorized with the parent tag",
                    authorized.get("idTagInfo", {}).get("parentIdTag"), parent,
        fr="OCTT 1.6 (2026-02) TC_053_1_CS, 1.6 §5.13: a child tag is authorized under its parent tag"
    )
    if ctx.cp.faults.on("parent_tag_ignores_reservation"):
        ctx.cp.reservations.clear()
    started = await ctx.cp.begin_session(1, id_tag=child, meter_start=0)
    starts = ctx.cp_calls("StartTransaction")
    ctx.check("the session starts and carries the reservation id",
              bool(started.get("transactionId")) and bool(starts)
              and starts[-1]["payload"].get("reservationId") == 51,
              f"payload {starts[-1]['payload'] if starts else None}",
        fr="OCTT 1.6 (2026-02) TC_053_1_CS, step 5: the StartTransaction.req carries the reservationId"
    )


@case16(
    id="TC_053_2_CS",
    title="Use a reserved Connector with parentIdTag - Remote",
    section="2.21.15",
    purpose="A remote start with a child tag uses the reservation made for its parent tag.",
    requirements="1.6 §5.13 ReserveNow, §5.11 RemoteStartTransaction, idTagInfo.parentIdTag",
    preconditions="connector 1 is reserved for a parent tag and the CSMS answers the child tag with that parent",
    assertions=(
        "the station accepts the reservation for the parent tag",
        "the station accepts the remote start for the child tag",
        "the session starts and carries the reservation id",
    ),
    fault=FaultSpec(
        name="parent_tag_ignores_reservation_remote",
        description="Starts a remote session for a child tag without honouring the parent tag's reservation.",
        expected_case="TC_053_2_CS",
        expected_check="the session starts and carries the reservation id",
    ),
    csms_config=lambda cfg: setattr(cfg, "parent_id_tag", "PARENT-16"),
    cp_config=lambda cfg: cfg.configuration.update({"AuthorizeRemoteTxRequests": "true"}),
)
async def tc_053_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    parent = ctx.cp.cfg.parent_id_tag
    answer = await ctx.send(
        "ReserveNow", {"connectorId": 1, "expiryDate": _now(), "idTag": parent, "reservationId": 52}
    )
    ctx.check_equal("the station accepts the reservation for the parent tag", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_053_2_CS, step 2 tool validation: ReserveNow.conf status is Accepted"
    )
    child = "TAG-16-CHILD1"
    remote = await ctx.send("RemoteStartTransaction", {"idTag": child, "connectorId": 1})
    ctx.check_equal("the station accepts the remote start for the child tag", remote.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_053_2_CS, 1.6 §5.13: a remote start for a child tag uses its parent's"
        "reservation"
    )
    await ctx.cp.plug_in(1)
    await ctx.settle(0.1)
    starts = ctx.cp_calls("StartTransaction")
    ctx.check(
        "the session starts and carries the reservation id",
        bool(starts) and starts[-1]["payload"].get("reservationId") == 52,
        f"payload {starts[-1]['payload'] if starts else None}",
        fr="OCTT 1.6 (2026-02) TC_053_2_CS, the session starts and carries the reservation id"
    )


@case16(
    id="TC_054_CS",
    title="Trigger Message",
    section="2.21.16",
    purpose="A TriggerMessage for a supported message makes the station send it.",
    requirements="1.6 §5.17 TriggerMessage",
    preconditions="the station is booted",
    assertions=(
        "the station accepts a TriggerMessage for BootNotification",
        "the station sends the BootNotification it was asked for",
        "the station accepts a TriggerMessage for Heartbeat",
        "the station sends the Heartbeat it was asked for",
    ),
    fault=FaultSpec(
        name="trigger_accepted_not_sent",
        description="Accepts a TriggerMessage and then sends nothing.",
        expected_case="TC_054_CS",
        expected_check="the station sends the BootNotification it was asked for",
    ),
)
async def tc_054_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    boots_before = len(ctx.cp_calls("BootNotification"))
    beats_before = len(ctx.cp_calls("Heartbeat"))
    boot_answer = await ctx.send("TriggerMessage", {"requestedMessage": "BootNotification"})
    beat_answer = await ctx.send("TriggerMessage", {"requestedMessage": "Heartbeat"})
    await ctx.settle(0.2)
    ctx.check_equal("the station accepts a TriggerMessage for BootNotification",
                    boot_answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_054_CS, step 2 tool validation: TriggerMessage.conf status is Accepted"
    )
    boots_sent = len(ctx.cp_calls("BootNotification")) - boots_before
    ctx.check("the station sends the BootNotification it was asked for", boots_sent >= 1,
              f"{boots_sent} BootNotification(s) after the trigger",
        fr="OCTT 1.6 (2026-02) TC_054_CS, the station sends the BootNotification the TriggerMessage asked for"
    )
    ctx.check_equal("the station accepts a TriggerMessage for Heartbeat", beat_answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_054_CS, step 5 tool validation: TriggerMessage.conf status is Accepted for"
        "Heartbeat"
    )
    beats_sent = len(ctx.cp_calls("Heartbeat")) - beats_before
    ctx.check("the station sends the Heartbeat it was asked for", beats_sent >= 1,
              f"{beats_sent} Heartbeat(s) after the trigger",
        fr="OCTT 1.6 (2026-02) TC_054_CS, step 6: the Charge Point sends the Heartbeat.req the TriggerMessage"
        "asked for"
    )


@case16(
    id="TC_055_CS",
    title="Trigger Message - Rejected",
    section="2.21.17",
    purpose="A TriggerMessage the station cannot satisfy is refused.",
    requirements="1.6 §5.17 TriggerMessage",
    preconditions="no transaction is running, so there are no meter values to send",
    assertions=(
        "the station refuses a TriggerMessage for MeterValues with no transaction",
        "no MeterValues are sent",
    ),
    fault=FaultSpec(
        name="trigger_accepts_impossible",
        description="Accepts a TriggerMessage it cannot satisfy.",
        expected_case="TC_055_CS",
        expected_check="the station refuses a TriggerMessage for MeterValues with no transaction",
    ),
)
async def tc_055_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    if ctx.cp.faults.on("trigger_accepts_impossible"):
        ctx.cp.pending_remote[1] = {"idTag": ctx.cp.cfg.id_tag}
    answer = await ctx.send("TriggerMessage", {"requestedMessage": "MeterValues", "connectorId": 1})
    ctx.check_equal("the station refuses a TriggerMessage for MeterValues with no transaction",
                    answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_055_CS, the station refuses a TriggerMessage for MeterValues with no transaction"
    )
    ctx.check("no MeterValues are sent", not ctx.cp_calls("MeterValues"),
              f"{len(ctx.cp_calls('MeterValues'))} MeterValues",
        fr="OCTT 1.6 (2026-02) TC_055_CS, no MeterValues are sent"
    )


@case16(
    id="TC_062_CS",
    title="Data Transfer to a Charge Point",
    section="2.23.1",
    purpose="A DataTransfer the station does not know is answered with UnknownVendorId or UnknownMessageId.",
    requirements="1.6 §5.18 DataTransfer",
    preconditions="the station is booted",
    assertions=(
        "the station answers an unknown vendor with UnknownVendorId",
        "the station answers an unknown message for a known vendor with UnknownMessageId",
    ),
    cp_config=lambda cfg: setattr(cfg, "known_vendors", ("com.example.known",)),
    fault=FaultSpec(
        name="data_transfer_always_accepted",
        description="Accepts every DataTransfer, even for vendors and messages it does not know.",
        expected_case="TC_062_CS",
        expected_check="the station answers an unknown vendor with UnknownVendorId",
    ),
)
async def tc_062_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    unknown_vendor = await ctx.send("DataTransfer", {"vendorId": "com.example.unknown"})
    ctx.check_equal("the station answers an unknown vendor with UnknownVendorId",
                    unknown_vendor.get("status"), "UnknownVendorId",
        fr="OCTT 1.6 (2026-02) TC_062_CS, the station answers an unknown vendor with UnknownVendorId"
    )
    unknown_message = await ctx.send(
        "DataTransfer", {"vendorId": "com.example.known", "messageId": "SomethingElse", "data": "x"}
    )
    ctx.check_equal("the station answers an unknown message for a known vendor with UnknownMessageId",
                    unknown_message.get("status"), "UnknownMessageId",
        fr="OCTT 1.6 (2026-02) TC_062_CS, the station answers an unknown message for a known vendor with UnknownMessageId"
    )


def _profile(purpose: str = "TxDefaultProfile", profile_id: int = 1) -> dict:
    return {
        "chargingProfileId": profile_id,
        # stackLevel is required by the 1.6 ChargingProfile type; a profile without one is
        # not a message a station has to accept, and the schema says so.
        "stackLevel": 0,
        "chargingProfilePurpose": purpose,
        "chargingProfileKind": "Absolute",
        "chargingSchedule": {
            "chargingRateUnit": "A",
            "chargingSchedulePeriod": [{"startPeriod": 0, "limit": 16.0}],
        },
    }


@case16(
    id="TC_056_CS",
    title="Central Smart Charging - TxDefaultProfile",
    section="2.22.1",
    purpose="A default charging profile sent by the CSMS is accepted and applies to the next transaction.",
    requirements="1.6 §5.6 SetChargingProfile",
    preconditions="no transaction is running",
    assertions=(
        "the station accepts a TxDefaultProfile",
        "the profile is the one the CSMS sent",
    ),
    fault=FaultSpec(
        name="reject_valid_charging_profile",
        description="Refuses a valid charging profile.",
        expected_case="TC_056_CS",
        expected_check="the station accepts a TxDefaultProfile",
    ),
)
async def tc_056_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("SetChargingProfile", {"connectorId": 1, "csChargingProfiles": _profile()})
    ctx.check_equal("the station accepts a TxDefaultProfile", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_056_CS, the station accepts a TxDefaultProfile"
    )
    ctx.check("the profile is the one the CSMS sent",
              bool(ctx.cp.charging_profiles)
              and ctx.cp.charging_profiles[0].get("chargingProfilePurpose") == "TxDefaultProfile",
              f"profiles {ctx.cp.charging_profiles}",
        fr="OCTT 1.6 (2026-02) TC_056_CS, the profile is the one the CSMS sent"
    )


@case16(
    id="TC_057_CS",
    title="Central Smart Charging - TxProfile",
    section="2.22.2",
    purpose="A transaction-specific profile is accepted while its transaction runs.",
    requirements="1.6 §5.6 SetChargingProfile",
    preconditions="a transaction is running",
    assertions=(
        "the station accepts a TxProfile for the running transaction",
        "the profile is stored against the transaction",
    ),
    fault=FaultSpec(
        name="reject_valid_tx_profile",
        description="Refuses a valid TxProfile while its transaction runs.",
        expected_case="TC_057_CS",
        expected_check="the station accepts a TxProfile for the running transaction",
    ),
)
async def tc_057_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    answer = await ctx.send(
        "SetChargingProfile",
        {"connectorId": 1, "csChargingProfiles": _profile("TxProfile", 2)},
    )
    ctx.check_equal("the station accepts a TxProfile for the running transaction",
                    answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_057_CS, the station accepts a TxProfile for the running transaction"
    )
    ctx.check("the profile is stored against the transaction",
              any(p.get("chargingProfilePurpose") == "TxProfile" for p in ctx.cp.charging_profiles),
              f"profiles {[p.get('chargingProfilePurpose') for p in ctx.cp.charging_profiles]}",
        fr="OCTT 1.6 (2026-02) TC_057_CS, the profile is stored against the transaction"
    )


@case16(
    id="TC_058_1_CS",
    title="Central Smart Charging - no ongoing transaction",
    section="2.22.3",
    purpose="A TxProfile with no transaction to attach it to is refused.",
    requirements="1.6 §5.6 SetChargingProfile",
    preconditions="no transaction is running",
    assertions=(
        "the station refuses a TxProfile with no transaction",
        "no profile is stored",
    ),
    fault=FaultSpec(
        name="accept_tx_profile_without_transaction",
        description="Accepts a TxProfile although no transaction is running.",
        expected_case="TC_058_1_CS",
        expected_check="the station refuses a TxProfile with no transaction",
    ),
)
async def tc_058_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("SetChargingProfile", {"connectorId": 1, "csChargingProfiles": _profile("TxProfile", 3)})
    ctx.check_equal("the station refuses a TxProfile with no transaction", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_058_1_CS, the station refuses a TxProfile with no transaction"
    )
    ctx.check("no profile is stored", not ctx.cp.charging_profiles, f"profiles {ctx.cp.charging_profiles}",
        fr="OCTT 1.6 (2026-02) TC_058_1_CS, no profile is stored"
    )


@case16(
    id="TC_066_CS",
    title="Get Composite Schedule",
    section="2.22.4",
    purpose="The CSMS can read back the schedule that applies to a connector.",
    requirements="1.6 §5.7 GetCompositeSchedule",
    preconditions="a charging profile was set on the connector",
    assertions=(
        "the station accepts the request",
        "the answer carries the profile that was set",
    ),
    fault=FaultSpec(
        name="composite_schedule_ignores_profiles",
        description="Answers a composite schedule request without the profiles that apply.",
        expected_case="TC_066_CS",
        expected_check="the answer carries the profile that was set",
    ),
)
async def tc_066_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.send("SetChargingProfile", {"connectorId": 1, "csChargingProfiles": _profile("TxDefaultProfile", 5)})
    answer = await ctx.send("GetCompositeSchedule", {"connectorId": 1, "duration": 600})
    ctx.check_equal("the station accepts the request", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_066_CS, the station accepts the request"
    )
    schedule = answer.get("chargingSchedule") or {}
    periods = schedule.get("chargingSchedulePeriod") or []
    ctx.check("the answer carries the profile that was set",
              any(abs(float(period.get("limit", 0)) - 16.0) < 0.01 for period in periods),
              f"schedule {schedule}",
        fr="OCTT 1.6 (2026-02) TC_066_CS, the answer carries the profile that was set"
    )


@case16(
    id="TC_067_CS",
    title="Clear Charging Profile",
    section="2.22.5",
    purpose="Clearing the profiles removes them, and a later schedule request has nothing to report.",
    requirements="1.6 §5.6 ClearChargingProfile, §5.7 GetCompositeSchedule",
    preconditions="a charging profile was set on the connector",
    assertions=(
        "the station accepts the clear",
        "the profile is gone afterwards",
    ),
    fault=FaultSpec(
        name="clear_profile_does_nothing",
        description="Accepts a ClearChargingProfile and keeps the profiles.",
        expected_case="TC_067_CS",
        expected_check="the profile is gone afterwards",
    ),
)
async def tc_067_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.send("SetChargingProfile", {"connectorId": 1, "csChargingProfiles": _profile("TxDefaultProfile", 6)})
    answer = await ctx.send("ClearChargingProfile", {})
    ctx.check_equal("the station accepts the clear", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_067_CS, the station accepts the clear"
    )
    ctx.check("the profile is gone afterwards", not ctx.cp.charging_profiles,
              f"profiles {[p.get('chargingProfileId') for p in ctx.cp.charging_profiles]}",
        fr="OCTT 1.6 (2026-02) TC_067_CS, the profile is gone afterwards"
    )


@case16(
    id="TC_058_2_CS",
    title="Central Smart Charging - Wrong transactionId",
    section="2.22.4",
    purpose="A TxProfile naming a transaction the station is not running is refused.",
    requirements="1.6 §5.6 SetChargingProfile",
    preconditions="a transaction is running with a different id",
    assertions=(
        "the station refuses a TxProfile for another transaction",
        "no profile is stored",
    ),
    fault=FaultSpec(
        name="accept_mismatched_tx_profile",
        description="Accepts a TxProfile that names a transaction it is not running.",
        expected_case="TC_058_2_CS",
        expected_check="the station refuses a TxProfile for another transaction",
    ),
)
async def tc_058_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    started = await ctx.cp.begin_session(1, meter_start=0)
    wrong_id = int(started.get("transactionId", 1)) + 500
    # 1.6 puts transactionId inside csChargingProfiles, where a TxProfile carries it; a
    # top-level field is not part of the message the station has to accept.
    profile = dict(_profile("TxProfile", 7), transactionId=wrong_id)
    answer = await ctx.send(
        "SetChargingProfile",
        {"connectorId": 1, "csChargingProfiles": profile},
    )
    ctx.check_equal("the station refuses a TxProfile for another transaction",
                    answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_058_2_CS, the station refuses a TxProfile for another transaction"
    )
    ctx.check("no profile is stored", not ctx.cp.charging_profiles, f"profiles {ctx.cp.charging_profiles}",
        fr="OCTT 1.6 (2026-02) TC_058_2_CS, no profile is stored"
    )


@case16(
    id="TC_059_CS",
    title="Remote Start Transaction with Charging Profile",
    section="2.22.6",
    purpose="A remote start that carries a charging profile is accepted and the profile is kept.",
    requirements="1.6 §5.11 RemoteStartTransaction, §5.6 SetChargingProfile",
    preconditions="the station is booted and no transaction is running",
    assertions=(
        "the station accepts the remote start with a profile",
        "the profile it carried is stored",
    ),
    fault=FaultSpec(
        name="remote_start_drops_profile",
        description="Accepts a remote start and drops the charging profile it carried.",
        expected_case="TC_059_CS",
        expected_check="the profile it carried is stored",
    ),
)
async def tc_059_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send(
        "RemoteStartTransaction",
        {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1, "chargingProfile": _profile("TxProfile", 8)},
    )
    ctx.check_equal("the station accepts the remote start with a profile", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_059_CS, the station accepts the remote start with a profile"
    )
    # The document's case asks the station what schedule it is running, not what it has in a list:
    # GetCompositeSchedule is how a CSMS can see the stored profile, and reading the station's own
    # list instead was evidence weaker than the case's own method. The list stays as the detail.
    schedule = await ctx.send(
        "GetCompositeSchedule", {"connectorId": 1, "duration": 60, "chargingRateUnit": "A"}
    )
    periods = (schedule.get("chargingSchedule") or {}).get("chargingSchedulePeriod") or []
    stored = [profile.get("chargingProfileId") for profile in ctx.cp.charging_profiles]
    ctx.check("the profile it carried is stored",
              schedule.get("status") == "Accepted"
              and any(period.get("limit") == 16.0 for period in periods),
              f"GetCompositeSchedule answered {schedule.get('status')} with periods={periods}; "
              f"the station's own profile list holds {stored}",
        fr="OCTT 1.6 (2026-02) TC_059_CS, step 3 tool validation: the composite schedule the station answers "
        "with is the profile the remote start carried"
    )


@case16(
    id="TC_072_CS",
    title="Stacking Charging Profiles",
    section="2.22.7",
    purpose="Two profiles on one connector are both kept, and the stack level decides their order.",
    requirements="1.6 §5.6 SetChargingProfile",
    preconditions="no transaction is running",
    assertions=(
        "the station accepts both profiles",
        "both are stored in stack level order",
    ),
    fault=FaultSpec(
        name="stacking_ignores_stack_level",
        description="Stores stacked profiles in the order they arrived instead of by stack level.",
        expected_case="TC_072_CS",
        expected_check="both are stored in stack level order",
    ),
)
async def tc_072_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    high = dict(_profile("TxDefaultProfile", 12), stackLevel=5)
    low = dict(_profile("TxDefaultProfile", 11), stackLevel=1)
    first = await ctx.send("SetChargingProfile", {"connectorId": 1, "csChargingProfiles": high})
    second = await ctx.send("SetChargingProfile", {"connectorId": 1, "csChargingProfiles": low})
    ctx.check("the station accepts both profiles",
              first.get("status") == "Accepted" and second.get("status") == "Accepted",
              f"answers {first.get('status')}, {second.get('status')}",
        fr="OCTT 1.6 (2026-02) TC_072_CS, step 2 tool validation: SetChargingProfile.conf status is Accepted for"
        "both profiles"
    )
    levels = [int(p.get("stackLevel", 0)) for p in ctx.cp.charging_profiles]
    ctx.check("both are stored in stack level order", levels == sorted(levels), f"levels {levels}",
        fr="OCTT 1.6 (2026-02) TC_072_CS, 1.6 §5.6 SetChargingProfile: profiles are stored by stackLevel"
    )


@case16(
    id="TC_082_CS",
    title="Central Smart Charging - TxDefaultProfile with an ongoing transaction",
    section="2.22.8",
    purpose="A default profile sent while a transaction runs is accepted and stored beside it.",
    requirements="1.6 §5.6 SetChargingProfile",
    preconditions="a transaction is running",
    assertions=(
        "the station accepts a TxDefaultProfile during a transaction",
        "the profile is stored",
    ),
    fault=FaultSpec(
        name="reject_default_profile_during_transaction",
        description="Refuses a default profile while a transaction runs.",
        expected_case="TC_082_CS",
        expected_check="the station accepts a TxDefaultProfile during a transaction",
    ),
)
async def tc_082_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    await ctx.cp.begin_session(1, meter_start=0)
    answer = await ctx.send("SetChargingProfile", {"connectorId": 1, "csChargingProfiles": _profile("TxDefaultProfile", 13)})
    ctx.check_equal("the station accepts a TxDefaultProfile during a transaction",
                    answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_082_CS, step 2 tool validation: SetChargingProfile.conf status is Accepted for"
        "a TxDefaultProfile sent during a transaction"
    )
    ctx.check("the profile is stored", bool(ctx.cp.charging_profiles),
              f"profiles {[p.get('chargingProfileId') for p in ctx.cp.charging_profiles]}",
        fr="OCTT 1.6 (2026-02) TC_082_CS, 1.6 §5.6: a profile the CSMS sets during a transaction is stored"
    )


@case16(
    id="TC_060_CS",
    title="Remote Start Transaction with Charging Profile - Rejected",
    section="2.22.6",
    purpose="A remote start carrying a profile the station cannot accept is refused.",
    requirements="1.6 §5.11 RemoteStartTransaction",
    preconditions="the station is booted and the profile is not acceptable",
    assertions=(
        "the station refuses the remote start",
        "no profile is stored",
    ),
    fault=FaultSpec(
        name="accept_unusable_remote_profile",
        description="Accepts a remote start carrying a charging profile it cannot use.",
        expected_case="TC_060_CS",
        expected_check="the station refuses the remote start",
    ),
)
async def tc_060_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # Unusable, not malformed: a TxProfile that names a transaction the station is not
    # running. Missing required fields would be an invalid message, and a station is entitled
    # to reject that for a reason this case is not testing.
    unusable = dict(_profile("TxProfile", 31), transactionId=9999)
    if ctx.cp.faults.on("accept_unusable_remote_profile"):
        ctx.cp.charging_profiles.append(dict(unusable, connectorId=1))
    answer = await ctx.send(
        "RemoteStartTransaction",
        {"idTag": ctx.cp.cfg.id_tag, "connectorId": 1, "chargingProfile": unusable},
    )
    ctx.check_equal("the station refuses the remote start", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_060_CS, the station refuses the remote start"
    )
    ctx.check("no profile is stored", not ctx.cp.charging_profiles, f"profiles {ctx.cp.charging_profiles}",
        fr="OCTT 1.6 (2026-02) TC_060_CS, no profile is stored"
    )


@case16(
    id="TC_085_CS",
    title="Basic Authentication - valid username/password combination",
    section="2.27.1",
    purpose="A station on security profile 1 authenticates with its identity and password.",
    requirements="1.6 security profile 1, Basic authentication",
    preconditions="the CSMS requires basic authentication",
    assertions=(
        "the station authenticates as the identity in its connection URL",
        "the station authenticates with the configured password",
        "the CSMS accepted the handshake",
        "the station can boot on that connection",
        "the station reports its connector status on that connection",
    ),
    fault=FaultSpec(
        name="basic_auth_wrong_password",
        description="Connects with the wrong password.",
        expected_case="TC_085_CS",
        expected_check="the CSMS accepted the handshake",
    ),
    csms_config=lambda cfg: (
        setattr(cfg, "require_basic_auth", True),
        setattr(cfg, "basic_auth_password", "ocppconform-Test-2016"),
    ),
)
async def tc_085_cs(ctx: Case16Context) -> None:
    session = ctx.csms.session
    headers = session.socket.request_headers if session is not None else {}
    if getattr(ctx.cp, "connect_error", None) is not None:
        headers = {}
    # Table 105 step 1 is the whole tool validation: the header is Basic base64(id:password), the
    # id equals the one at the end of the connection URL, and the password is the configured one.
    # Checking only that the word "Basic" was there passed a station that sent anything at all.
    scheme, _, credentials = str(headers.get("authorization", "")).partition(" ")
    decoded = ""
    if scheme.lower() == "basic" and credentials:
        try:
            decoded = base64.b64decode(credentials, validate=True).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - a header that does not decode is the finding
            decoded = ""
    identity, _, password = decoded.partition(":")
    ctx.check_equal(
        "the station authenticates as the identity in its connection URL", identity,
        ctx.cp.cfg.identity,
        fr="OCTT 1.6 (2026-02) TC_085_CS, step 1 tool validation: the ChargePointId in the Authorization "
        "header equals the ChargePointId at the end of the connection URL"
    )
    # The password itself is never printed: the check reports whether it matched, not what it was.
    ctx.check(
        "the station authenticates with the configured password",
        password == "ocppconform-Test-2016",
        "the password matched" if password == "ocppconform-Test-2016" else "the password did not match",
        fr="OCTT 1.6 (2026-02) TC_085_CS, step 1 tool validation: the header carries the configured "
        "BasicAuthPassword"
    )
    ctx.check("the CSMS accepted the handshake", not ctx.csms.auth_failures,
              f"{len(ctx.csms.auth_failures)} rejected handshake(s)",
        fr="OCTT 1.6 (2026-02) TC_085_CS, the CSMS accepts the basic authentication handshake"
    )
    try:
        boot = await ctx.cp.boot()
    except Exception as exc:  # noqa: BLE001 - a refused connection is the finding
        ctx.check("the station can boot on that connection", False,
                  f"the connection was refused: {type(exc).__name__}: {exc}",
            fr="OCTT 1.6 (2026-02) TC_085_CS, the station can boot on that connection"
        )
        return
    ctx.check_equal("the station can boot on that connection", boot.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_085_CS, step 2: the BootNotification on the authenticated connection is"
        "answered Accepted"
    )
    await ctx.settle(0.2)
    reported = {
        (call.get("payload") or {}).get("connectorId") for call in ctx.cp_calls("StatusNotification")
    }
    wanted = {0, *ctx.cp.cfg.connectors}
    ctx.check(
        "the station reports its connector status on that connection", wanted <= reported,
        f"connectorIds {sorted(cid for cid in reported if cid is not None)} of {sorted(wanted)}",
        fr="OCTT 1.6 (2026-02) TC_085_CS, steps 5 and 6: a StatusNotification.req per connector and "
        "connectorId 0 is answered"
    )


@case16(
    id="TC_086_CS",
    title="TLS - server-side certificate - valid certificate",
    section="2.28.1",
    purpose="On security profile 2 the station connects over TLS and verifies the CSMS certificate.",
    requirements="1.6 security profile 2",
    preconditions="the CSMS presents a certificate the station trusts",
    assertions=(
        "the connection is TLS",
        "the station accepts the server certificate",
        "the station's TLS version and cipher meet the table's requirement",
        "the station boots on that connection",
        "the station reports its connector status on that connection",
    ),
    fault=FaultSpec(
        name="plain_ws_on_profile_2",
        description="Connects over plain WebSocket although the profile requires TLS.",
        expected_case="TC_086_CS",
        expected_check="the connection is TLS",
    ),
    cp_config=lambda cfg: setattr(cfg, "security_profile", 2),
    csms_tls=True,
)
async def tc_086_cs(ctx: Case16Context) -> None:
    socket = ctx.cp.socket
    info = getattr(socket, "tls", None)
    ctx.check("the connection is TLS", info is not None, f"tls {info}",
        fr="OCTT 1.6 (2026-02) TC_086_CS, 1.6 security profile 2: the connection to the CSMS is TLS"
    )
    certificate = getattr(info, "peer_certificate", None)
    ctx.check("the station accepts the server certificate", certificate is not None,
              f"certificate {certificate}",
        fr="OCTT 1.6 (2026-02) TC_086_CS, the station accepts the CSMS server certificate"
    )
    # Table 106 step 2: the station must use TLS 1.2 or above and one of the named suites. The
    # helper is the one the 2.0.1 and 2.1 A cases use, and its docstring says what it widens.
    version = getattr(info, "version", "") or ""
    cipher = getattr(info, "cipher", "") or ""
    accepted, sentence = tls.cipher_verdict(cipher)
    ctx.check(
        "the station's TLS version and cipher meet the table's requirement",
        version in ("TLSv1.2", "TLSv1.3") and accepted,
        f"{version or 'no version'}: {sentence}",
        fr="OCTT 1.6 (2026-02) TC_086_CS, step 2 tool validation: TLS 1.2 or above and one of the "
        "named cipher suites"
    )
    boot = await ctx.cp.boot()
    ctx.check_equal("the station boots on that connection", boot.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_086_CS, step 2: the BootNotification on the TLS connection is answered"
        "Accepted"
    )
    await ctx.settle(0.2)
    reported = {
        (call.get("payload") or {}).get("connectorId") for call in ctx.cp_calls("StatusNotification")
    }
    wanted = {0, *ctx.cp.cfg.connectors}
    ctx.check(
        "the station reports its connector status on that connection", wanted <= reported,
        f"connectorIds {sorted(cid for cid in reported if cid is not None)} of {sorted(wanted)}",
        fr="OCTT 1.6 (2026-02) TC_086_CS, steps 9 and 10: a StatusNotification.req per connector and "
        "connectorId 0 is answered"
    )


@case16(
    id="TC_087_CS",
    title="TLS - Client-side certificate - valid certificate",
    section="2.28.2",
    purpose="On security profile 3 the station presents a client certificate the CSMS accepts.",
    requirements="1.6 security profile 3",
    preconditions="the CSMS requires a client certificate and trusts the issuing root",
    assertions=(
        "the CSMS received a client certificate",
        "the client certificate is the one the station was given",
        "the certificate's key length meets the table's requirement",
        "the certificate carries a serial number",
        "the station's TLS version and cipher meet the table's requirement",
        "the station boots on that connection",
    ),
    fault=FaultSpec(
        name="no_client_certificate",
        description="Connects on profile 3 without presenting a client certificate.",
        expected_case="TC_087_CS",
        expected_check="the CSMS received a client certificate",
    ),
    cp_config=lambda cfg: (
        setattr(cfg, "security_profile", 3),
        setattr(cfg, "client_cert", "cp-client.pem"),
        setattr(cfg, "client_key", "cp-client.key"),
    ),
    csms_tls="client",
)
async def tc_087_cs(ctx: Case16Context) -> None:
    session = ctx.csms.session
    certificate = None
    if session is not None and session.socket.tls is not None:
        certificate = session.socket.tls.peer_certificate
    ctx.check("the CSMS received a client certificate", certificate is not None,
              f"certificate {certificate}",
        fr="OCTT 1.6 (2026-02) TC_087_CS, 1.6 §4.1: with security profile 3 the station connects with a client"
        "certificate"
    )
    ctx.check("the client certificate is the one the station was given",
              certificate is not None and certificate.common_name == ctx.cp.cfg.identity,
              f"commonName {getattr(certificate, 'common_name', None)!r}",
        fr="OCTT 1.6 (2026-02) TC_087_CS, the client certificate the CSMS receives is the one the station was"
        "given"
    )
    # Table 107 step 4: 2048-bit RSA or 224-bit EC, a serial number, and the PEM X.509 form the
    # CSMS received - the certificate object exists only because it parsed as X.509.
    strong = certificate is not None and (
        (certificate.key_type == "RSA" and certificate.key_bits >= 2048)
        or (certificate.key_type == "EC" and certificate.key_bits >= 224)
    )
    ctx.check(
        "the certificate's key length meets the table's requirement", strong,
        f"{getattr(certificate, 'key_type', '')} {getattr(certificate, 'key_bits', 0)} bits",
        fr="OCTT 1.6 (2026-02) TC_087_CS, step 4 tool validation: 2048-bit RSA or 224-bit elliptic curve"
    )
    ctx.check(
        "the certificate carries a serial number",
        certificate is not None and bool(certificate.serial),
        f"serial {getattr(certificate, 'serial', '')!r}",
        fr="OCTT 1.6 (2026-02) TC_087_CS, step 4 tool validation: the certificate includes a serial number"
    )
    version = getattr(session.socket.tls, "version", "") if session is not None and session.socket.tls else ""
    cipher = getattr(session.socket.tls, "cipher", "") if session is not None and session.socket.tls else ""
    accepted, sentence = tls.cipher_verdict(cipher)
    ctx.check(
        "the station's TLS version and cipher meet the table's requirement",
        version in ("TLSv1.2", "TLSv1.3") and accepted,
        f"{version or 'no version'}: {sentence}",
        fr="OCTT 1.6 (2026-02) TC_087_CS, step 4 tool validation: TLS 1.2 or above and one of the "
        "named cipher suites"
    )
    try:
        boot = await ctx.cp.boot()
    except Exception as exc:  # noqa: BLE001 - a refused handshake is the finding
        ctx.check("the station boots on that connection", False,
                  f"the connection was refused: {type(exc).__name__}: {exc}",
            fr="OCTT 1.6 (2026-02) TC_087_CS, the station boots on that connection"
        )
        return
    ctx.check_equal("the station boots on that connection", boot.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_087_CS, step 2: the BootNotification on the certificate connection is answered"
        "Accepted"
    )


@case16(
    id="TC_073_CS",
    title="Update Charge Point Password for HTTP Basic Authentication",
    section="2.26.1",
    purpose="A password change is accepted and the station reconnects with the new password.",
    requirements="1.6 §4.6 ChangeConfiguration, BasicAuthPassword",
    preconditions="the station is connected with basic authentication",
    assertions=(
        "the station accepts the new password",
        "the station reconnects with the new password",
    ),
    fault=FaultSpec(
        name="password_update_not_applied",
        description="Accepts a new basic authentication password and keeps using the old one.",
        expected_case="TC_073_CS",
        expected_check="the station reconnects with the new password",
    ),
    csms_config=lambda cfg: (
        setattr(cfg, "require_basic_auth", True),
        setattr(cfg, "basic_auth_password", "ocppconform-Test-2016"),
    ),
)
async def tc_073_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    answer = await ctx.send("ChangeConfiguration", {"key": "BasicAuthPassword", "value": "new-secret-2016"})
    ctx.check_equal("the station accepts the new password", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_073_CS, step 2 tool validation: ChangeConfiguration.conf status is Accepted"
        "for AuthorizationKey"
    )
    ctx.csms.cfg.basic_auth_password = "new-secret-2016"
    failures_before = len(ctx.csms.auth_failures)
    await ctx.cp.disconnect_network()
    try:
        await ctx.cp.reconnect()
    except Exception:  # noqa: BLE001 - a refused reconnect is the finding this case looks for
        pass
    await ctx.settle(0.1)
    ctx.check("the station reconnects with the new password",
              len(ctx.csms.auth_failures) == failures_before,
              f"{len(ctx.csms.auth_failures) - failures_before} rejected handshake(s)",
        fr="OCTT 1.6 (2026-02) TC_073_CS, the station reconnects with the new basic authentication password"
    )


@case16(
    id="TC_077_CS",
    title="Invalid ChargePointCertificate Security Event",
    section="2.24.1",
    purpose=(
        "A signed certificate the station cannot accept is refused, and the station tells the CSMS "
        "with a SecurityEventNotification of type InvalidChargePointCertificate."
    ),
    requirements="1.6 security extension, CertificateSigned, SecurityEventNotification",
    preconditions="the CSMS signs the station's request with an invalid certificate",
    assertions=(
        "the station refuses the invalid signed certificate",
        "the station sends SecurityEventNotification with type InvalidChargePointCertificate",
    ),
    fault=FaultSpec(
        name="security_event_not_sent",
        description="Refuses the invalid certificate and tells the CSMS nothing about it.",
        expected_case="TC_077_CS",
        expected_check="the station sends SecurityEventNotification with type InvalidChargePointCertificate",
    ),
    notes=(
        "Steps 5 to 7 of the OCTT 2026-02 table 98 are what this case runs: the CSMS sends a "
        "CertificateSigned.req with an invalid certificate, the station answers Rejected, and it "
        "sends the security event. Steps 1 to 4 - ExtendedTriggerMessage(SignChargePointCertificate), "
        "the station's SignCertificate.req and the CSMS's answer - need a station that can generate "
        "a key pair and a CSR. This package has no third-party runtime dependency (pyproject lists "
        "only tomli, and only below Python 3.11), and adding one so the reference station can "
        "perform a step a real station performs anyway would put that install cost on every user. "
        "Those steps stay rig-only and this case runs the half that needs no key generation. It "
        "says so rather than manufacturing the evidence: it used to call the station's own "
        "record_security_event() and assert that the list it had just written to was not empty."
    ),
)
async def tc_077_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # A certificate that is not a certificate. The document's step 5 says <An invalid certificate>;
    # this is the invalid kind no station can accept, and the station's answer to it is the subject.
    invalid = "-----BEGIN CERTIFICATE-----\nnot a certificate\n-----END CERTIFICATE-----\n"
    answer = await ctx.send("CertificateSigned", {"certificateChain": invalid})
    ctx.check_equal(
        "the station refuses the invalid signed certificate", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_077_CS, step 6 tool validation: CertificateSigned.conf status is Rejected"
    )
    await ctx.settle(0.1)
    events = [
        call["payload"] for call in ctx.cp_calls("SecurityEventNotification")
        if (call.get("payload") or {}).get("type") == "InvalidChargePointCertificate"
    ]
    ctx.check(
        "the station sends SecurityEventNotification with type InvalidChargePointCertificate",
        bool(events),
        f"types {[(call.get('payload') or {}).get('type') for call in ctx.cp_calls('SecurityEventNotification')]}",
        fr="OCTT 1.6 (2026-02) TC_077_CS, step 7 tool validation: SecurityEventNotification.req type is "
        "InvalidChargePointCertificate"
    )


@case16(
    id="TC_079_CS",
    title="Get Security Log",
    section="2.25.1",
    purpose="The station uploads its security log and reports Idle, Uploading and Uploaded.",
    requirements="1.6 §5.5 GetLog, LogStatusNotification",
    preconditions="the station supports a security profile",
    assertions=(
        "the station accepts the request and names the file",
        "the station reports Idle",
        "the station reports Uploading",
        "the station reports Uploaded",
    ),
    fault=FaultSpec(
        name="log_upload_failed",
        description="Fails the security log upload.",
        expected_case="TC_079_CS",
        expected_check="the station reports Uploaded",
    ),
)
async def tc_079_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # GetLog names where the log goes: `log` with a remoteLocation is required by the security
    # extension, and a request without it is incomplete, not a request a station must answer.
    # The target is this run's own server when there is one, as the diagnostics case does.
    location = ctx.files.upload_url("security.log") if ctx.files is not None else "http://example.invalid/security.log"
    answer = await ctx.send(
        "GetLog", {"logType": "SecurityLog", "requestId": 1, "log": {"remoteLocation": location}}
    )
    await ctx.settle(0.5)
    ctx.check("the station accepts the request and names the file", bool(answer.get("filename")),
              f"answer {answer}",
        fr="OCTT 1.6 (2026-02) TC_079_CS, step 2 tool validation: GetLog.conf status is Accepted and the file is"
        "named"
    )
    uploaded = ctx.files.uploads_of("security.log") if ctx.files is not None else []
    if uploaded or (ctx.files is not None and getattr(ctx.cp, "external", False)):
        # The log the station says it uploaded has to arrive: a station that dials in and
        # reports Uploaded without moving a byte is the thing this case exists to catch.
        upload = uploaded[-1] if uploaded else None
        ctx.check("the station uploaded the security log to the location it was given",
                  upload is not None and upload.size > 0,
                  f"{upload.size} bytes arrived" if upload is not None else "the station never uploaded the log",
            fr="OCTT 1.6 (2026-02) TC_079_CS, step 3: the Charge Point uploads the security log to the"
            "log.remoteLocation it was given"
        )
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("LogStatusNotification")]
    ctx.check("the station reports Idle", "Idle" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_079_CS, step 5 tool validation: LogStatusNotification.req status Idle once the"
        "upload finished"
    )
    ctx.check("the station reports Uploading", "Uploading" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_079_CS, step 3 tool validation: LogStatusNotification.req status Uploading"
        "with the requestId of the GetLog.req"
    )
    ctx.check("the station reports Uploaded", "Uploaded" in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_079_CS, the station reports Uploaded"
    )


#: The invalid server certificates the OCTT 2026-02 table 99 loops over, in the note's order:
#: "Expired", "Future validity date", "Not signed by installed Central System Root certificate",
#: "CommonName that does not equal the FQDN of the server", "CommonName containing a wildcard
#: hostname matching the FQDN".
INVALID_CSMS_CERTIFICATES = (
    ("expired", "csms-server-expired.pem", "csms-server-expired.key"),
    ("not yet valid", "csms-server-future.pem", "csms-server-future.key"),
    ("signed by a root the station does not hold", "csms-server-root2.pem", "csms-server-root2.key"),
    ("named for another host", "csms-server-unknown.pem", "csms-server-unknown.key"),
    ("named with a wildcard", "csms-server-wildcard.pem", "csms-server-wildcard.key"),
)


@case16(
    id="TC_078_CS",
    title="Invalid CentralSystemCertificate Security Event",
    section="2.24.2",
    purpose=(
        "A CSMS certificate the station does not trust is refused for each kind of invalidity the "
        "table names, each refusal is recorded as a security event, and the station accepts the "
        "valid certificate again afterwards."
    ),
    requirements="1.6 security profile 2 or 3, security events",
    preconditions="the CSMS presents a certificate from a root the station does not trust",
    assertions=(
        "the station refuses each invalid CSMS certificate",
        "the station reports each refusal as a security event",
        "the station accepts the valid certificate again afterwards",
    ),
    fault=FaultSpec(
        name="untrusted_csms_accepted",
        description="Connects to a CSMS whose certificate it does not trust.",
        expected_case="TC_078_CS",
        expected_check="the station refuses each invalid CSMS certificate",
    ),
    cp_config=lambda cfg: (
        setattr(cfg, "security_profile", 2),
        setattr(cfg, "csms_root", "root-ca-1.pem"),
        # The Before state of this case, with the key name the 2026-02 edition uses: a station
        # that implements wildcard matching has it off for this case (page 90).
        cfg.configuration.update({"AllowCentralSystemTLSWildcards": "false"}),
    ),
    csms_tls="untrusted",
    notes=(
        "The 2026-02 edition renamed the Before-state key from AllowCSMSTLSWildcards to "
        "AllowCentralSystemTLSWildcards; the case sets the current name, and a station that only "
        "knows the old spelling is a station implementing a key the document no longer names. "
        "The table's tool validation is step 10: a SecurityEventNotification.req of type "
        "InvalidCentralSystemCertificate for each refusal."
    ),
)
async def tc_078_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    # The table measures the station's reconnection time on the first valid handshake (step 3) and
    # the CSMS waits twice that before switching certificates back. The measurement is procedure,
    # not a station assertion, so it is taken and reported rather than checked.
    started = time.perf_counter()
    events_before = len(ctx.cp.security_events)
    refused: list[str] = []
    for label, cert, key in INVALID_CSMS_CERTIFICATES:
        await ctx.csms.restart(tls_options=tls.ServerOptions(cert=cert, key=key))
        error = None
        try:
            await ctx.cp.connect()
        except Exception as exc:  # noqa: BLE001 - a refused handshake is the finding
            error = exc
        if getattr(ctx.cp, "socket", None) is not None:
            # A station that accepted the invalid certificate is still connected; close it so the
            # next attempt starts from the same place, and let the check below record the failure.
            await ctx.cp.close()
        if error is not None:
            refused.append(label)
    ctx.check(
        "the station refuses each invalid CSMS certificate",
        len(refused) == len(INVALID_CSMS_CERTIFICATES),
        f"refused {refused} of {[label for label, _c, _k in INVALID_CSMS_CERTIFICATES]}",
        fr="OCTT 1.6 (2026-02) TC_078_CS, steps 4 to 7: the station deems each generated invalid "
        "server certificate invalid and terminates the connection"
    )
    reported = [
        event for event in ctx.cp.security_events[events_before:]
        if event["type"] == "InvalidCentralSystemCertificate"
    ]
    ctx.check(
        "the station reports each refusal as a security event",
        len(reported) == len(INVALID_CSMS_CERTIFICATES),
        f"{len(reported)} InvalidCentralSystemCertificate event(s) for "
        f"{len(INVALID_CSMS_CERTIFICATES)} refusal(s); types "
        f"{[event['type'] for event in ctx.cp.security_events[events_before:]]}",
        fr="OCTT 1.6 (2026-02) TC_078_CS, step 10 tool validation: SecurityEventNotification.req type "
        "is InvalidCentralSystemCertificate"
    )
    await ctx.csms.restart(tls_options=tls.ServerOptions())
    accepted = None
    try:
        await ctx.cp.connect()
        accepted = await ctx.cp.boot()
    except Exception as exc:  # noqa: BLE001 - failing to come back is the finding
        accepted = {"status": f"{type(exc).__name__}: {exc}"}
    ctx.check_equal(
        "the station accepts the valid certificate again afterwards", accepted.get("status"),
        "Accepted",
        fr="OCTT 1.6 (2026-02) TC_078_CS, steps 8 and 9: the station reconnects when the CSMS "
        "presents the configured valid certificate"
    )
    ctx.check(
        "note: the table's reconnection measurement is procedure, not a station assertion",
        True,
        f"the five refusals and the recovery took {time.perf_counter() - started:.3f}s",
        fr="OCTT 1.6 (2026-02) TC_078_CS, step 3 note: the CSMS uses the measured reconnection time "
        "as an indication of how long the station takes to come back, and waits twice it before "
        "switching the certificate back",
    )


@case16(
    id="TC_080_CS",
    title="Secure Firmware Update",
    section="2.29.1",
    purpose="Firmware whose digest matches the one the station holds is installed.",
    requirements="1.6 §5.4 UpdateFirmware with a signature",
    preconditions="the station holds the digest of the firmware image",
    assertions=(
        "SignedUpdateFirmwareResponse status is Accepted",
        "SignedFirmwareStatusNotification runs Downloading, Downloaded, SignatureVerified, Installing, Installed",
        "the station reports Available again after the update",
    ),
    notes="What is verified here is a SHA-256 digest match against the configured image, "
          "not a signature chain. The case says so rather than implying more.",
    fault=FaultSpec(
        name="reject_valid_signature",
        description="Refuses firmware whose digest does match.",
        expected_case="TC_080_CS",
        expected_check="SignedFirmwareStatusNotification runs Downloading, Downloaded, "
                       "SignatureVerified, Installing, Installed",
    ),
    cp_config=lambda cfg: setattr(
        cfg, "firmware_signature", __import__("hashlib").sha256(cfg.firmware_bytes).hexdigest()
    ),
)
async def tc_080_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    signature = ctx.cp.cfg.firmware_signature
    signing_certificate = (tls.CERT_DIR / "root-ca-1.pem").read_text(encoding="utf-8")
    # Table 101 of the 1.6 document drives SignedUpdateFirmware and reads
    # SignedFirmwareStatusNotification: steps 3 Downloading, 5 Downloaded, 7 SignatureVerified,
    # 9 Installing, 17 Installed, and step 15 a StatusNotification Available. The note on steps 11
    # to 17 lets those arrive in a different order, so the statuses are read in order rather than
    # required to be adjacent.
    answer = await ctx.send(
        "SignedUpdateFirmware",
        {
            "requestId": 801,
            "retries": 1,
            "retryInterval": 0,
            "firmware": {
                "location": "http://example.invalid/fw.bin",
                "retrieveDateTime": "2026-01-01T00:00:00Z",
                "signingCertificate": signing_certificate,
                "signature": signature,
            },
        },
    )
    ctx.check_equal(
        "SignedUpdateFirmwareResponse status is Accepted",
        answer.get("status"),
        "Accepted",
        fr="Part 6 TC_080_CS, step 2 tool validation (SignedUpdateFirmware.conf status Accepted)",
    )
    await ctx.settle(0.3)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("SignedFirmwareStatusNotification")]
    expected = ["Downloading", "Downloaded", "SignatureVerified", "Installing", "Installed"]
    cursor = 0
    for status in statuses:
        if cursor < len(expected) and status == expected[cursor]:
            cursor += 1
    ctx.check(
        "SignedFirmwareStatusNotification runs Downloading, Downloaded, SignatureVerified, Installing, Installed",
        cursor == len(expected),
        f"statuses {statuses}",
        fr="Part 6 TC_080_CS, steps 3, 5, 7, 9 and 17 tool validations (SignedFirmwareStatusNotification status)",
    )
    connector = [call["payload"].get("status") for call in ctx.cp_calls("StatusNotification")]
    ctx.check(
        "the station reports Available again after the update",
        "Available" in connector,
        f"statuses {connector}",
        fr="Part 6 TC_080_CS, step 15 tool validation (StatusNotification status Available)",
    )


@case16(
    id="TC_081_CS",
    title="Secure Firmware Update - Invalid Signature",
    section="2.29.2",
    purpose="Firmware whose digest does not match is refused and recorded as a security event.",
    requirements="1.6 §5.4 UpdateFirmware with a signature",
    preconditions="the station holds a different digest for the image",
    assertions=(
        "SignedFirmwareStatusNotification runs Downloading, Downloaded then InvalidSignature",
        "the station never reports Installed",
        "the station records the invalid signature as a security event",
    ),
    fault=FaultSpec(
        name="install_with_wrong_digest",
        description="Installs firmware whose digest does not match.",
        expected_case="TC_081_CS",
        expected_check="SignedFirmwareStatusNotification runs Downloading, Downloaded then InvalidSignature",
    ),
    cp_config=lambda cfg: setattr(
        cfg, "firmware_signature", __import__("hashlib").sha256(cfg.firmware_bytes).hexdigest()
    ),
)
async def tc_081_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    signing_certificate = (tls.CERT_DIR / "root-ca-1.pem").read_text(encoding="utf-8")
    # Table 102: step 3 Downloading, step 5 Downloaded, step 7 InvalidSignature, and a
    # SecurityEventNotification for the signature. The case used to assert DownloadFailed on the
    # plain FirmwareStatusNotification, which is the download failing, not the signature - and
    # that message has no InvalidSignature status at all.
    await ctx.send(
        "SignedUpdateFirmware",
        {
            "requestId": 811,
            "retries": 1,
            "retryInterval": 0,
            "firmware": {
                "location": "http://example.invalid/fw.bin",
                "retrieveDateTime": "2026-01-01T00:00:00Z",
                "signingCertificate": signing_certificate,
                "signature": "0" * 64,
            },
        },
    )
    await ctx.settle(0.3)
    statuses = [call["payload"].get("status") for call in ctx.cp_calls("SignedFirmwareStatusNotification")]
    expected = ["Downloading", "Downloaded", "InvalidSignature"]
    cursor = 0
    for status in statuses:
        if cursor < len(expected) and status == expected[cursor]:
            cursor += 1
    ctx.check(
        "SignedFirmwareStatusNotification runs Downloading, Downloaded then InvalidSignature",
        cursor == len(expected),
        f"statuses {statuses}",
        fr="Part 6 TC_081_CS, steps 3, 5 and 7 tool validations (SignedFirmwareStatusNotification status)",
    )
    ctx.check("the station never reports Installed", "Installed" not in statuses, f"statuses {statuses}",
        fr="OCTT 1.6 (2026-02) TC_081_CS, the station never reports Installed"
    )
    events = [event for event in ctx.cp.security_events if event["type"] == "InvalidFirmwareSignature"]
    ctx.check("the station records the invalid signature as a security event", bool(events),
              f"events {[event['type'] for event in ctx.cp.security_events]}",
        fr="OCTT 1.6 (2026-02) TC_081_CS, the station records the invalid signature as a security event"
    )


@case16(
    id="TC_074_CS",
    title="Update Charge Point Certificate by request of Central System",
    section="2.27.2",
    purpose="A certificate chain the CSMS signs is installed as the station certificate.",
    requirements="1.6 security extension, CertificateSigned",
    preconditions="the station asked for a certificate and the CSMS signed it",
    assertions=(
        "the station accepts the signed certificate",
        "the station holds it as its station certificate",
        "the station rejects an empty chain",
    ),
    fault=FaultSpec(
        name="accept_empty_certificate_chain",
        description="Accepts an empty certificate chain.",
        expected_case="TC_074_CS",
        expected_check="the station rejects an empty chain",
    ),
)
async def tc_074_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    chain = (tls.CERT_DIR / "chain-valid.pem").read_text(encoding="utf-8")
    answer = await ctx.send("CertificateSigned", {"certificateChain": chain})
    ctx.check_equal("the station accepts the signed certificate", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_074_CS, step 2 tool validation: CertificateSigned.conf status is Accepted"
    )
    ctx.check("the station holds it as its station certificate",
              "ChargingStationCertificate" in ctx.cp.certificates,
              f"certificates {list(ctx.cp.certificates)}",
        fr="OCTT 1.6 (2026-02) TC_074_CS, the station stores the certificate it was sent as its station"
        "certificate"
    )
    empty = await ctx.send("CertificateSigned", {"certificateChain": ""})
    ctx.check_equal("the station rejects an empty chain", empty.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_074_CS, an empty certificateChain is answered Rejected"
    )


@case16(
    id="TC_075_1_CS",
    title="Install a certificate on the Charge Point - ManufacturerRoot",
    section="2.28.1",
    purpose="A manufacturer root certificate sent by the CSMS is installed.",
    requirements="1.6 security extension, InstallCertificate",
    preconditions="the station is booted",
    assertions=(
        "the station accepts the manufacturer root certificate",
        "the station reports it as installed",
    ),
    fault=FaultSpec(
        name="certificate_install_fails",
        description="Refuses a certificate it should install.",
        expected_case="TC_075_1_CS",
        expected_check="the station accepts the manufacturer root certificate",
    ),
)
async def tc_075_1_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    pem = (tls.CERT_DIR / "root-ca-1.pem").read_text(encoding="utf-8")
    answer = await ctx.send("InstallCertificate", {"certificateType": "ManufacturerRootCertificate", "certificate": pem})
    ctx.check_equal("the station accepts the manufacturer root certificate", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_075_1_CS, step 2 tool validation: InstallCertificate.conf status is Accepted"
    )
    listed = await ctx.send("GetInstalledCertificateIds", {"certificateType": "ManufacturerRootCertificate"})
    ctx.check("the station reports it as installed", listed.get("status") == "Accepted",
              f"answer {listed}",
        fr="OCTT 1.6 (2026-02) TC_075_1_CS, the certificate the station was given is the one"
        "GetInstalledCertificateIds reports"
    )


@case16(
    id="TC_075_2_CS",
    title="Install a certificate on the Charge Point - CentralSystemRoot",
    section="2.28.2",
    purpose="A central system root certificate sent by the CSMS is installed.",
    requirements="1.6 security extension, InstallCertificate",
    preconditions="the station is booted",
    assertions=(
        "the station accepts the central system root certificate",
        "the station reports it as installed",
    ),
    fault=FaultSpec(
        name="certificate_install_fails_cs",
        description="Refuses a central system root certificate it should install.",
        expected_case="TC_075_2_CS",
        expected_check="the station accepts the central system root certificate",
    ),
)
async def tc_075_2_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    pem = (tls.CERT_DIR / "root-ca-1.pem").read_text(encoding="utf-8")
    answer = await ctx.send("InstallCertificate", {"certificateType": "CentralSystemRootCertificate", "certificate": pem})
    ctx.check_equal("the station accepts the central system root certificate", answer.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_075_2_CS, the station accepts the central system root certificate"
    )
    listed = await ctx.send("GetInstalledCertificateIds", {"certificateType": "CentralSystemRootCertificate"})
    ctx.check("the station reports it as installed", listed.get("status") == "Accepted", f"answer {listed}",
        fr="OCTT 1.6 (2026-02) TC_075_2_CS, the station reports it as installed"
    )


@case16(
    id="TC_076_CS",
    title="Delete a specific certificate from the Charge Point",
    section="2.29.1",
    purpose="A certificate the CSMS asks to delete is removed and no longer reported.",
    requirements="1.6 security extension, DeleteCertificate",
    preconditions="the station holds a central system root certificate",
    assertions=(
        "the station accepts the deletion",
        "the certificate is no longer reported",
        "deleting it again answers NotFound",
    ),
    fault=FaultSpec(
        name="certificate_delete_fails",
        description="Accepts a deletion but keeps the certificate.",
        expected_case="TC_076_CS",
        expected_check="the certificate is no longer reported",
    ),
)
async def tc_076_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    pem = (tls.CERT_DIR / "root-ca-1.pem").read_text(encoding="utf-8")
    await ctx.send("InstallCertificate", {"certificateType": "CentralSystemRootCertificate", "certificate": pem})
    deletion = await ctx.send(
        "DeleteCertificate",
        {"certificateHashData": {"hashAlgorithm": "SHA256", "issuerNameHash": "configured",
                                 "issuerKeyHash": "configured", "serialNumber": "01"}},
    )
    ctx.check_equal("the station accepts the deletion", deletion.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_076_CS, step 2 tool validation: DeleteCertificate.conf status is Accepted"
    )
    listed = await ctx.send("GetInstalledCertificateIds", {"certificateType": "CentralSystemRootCertificate"})
    ctx.check("the certificate is no longer reported", listed.get("status") == "NotFound", f"answer {listed}",
        fr="OCTT 1.6 (2026-02) TC_076_CS, the deleted certificate is no longer in the list the station reports"
    )
    again = await ctx.send(
        "DeleteCertificate",
        {"certificateHashData": {"hashAlgorithm": "SHA256", "issuerNameHash": "configured",
                                 "issuerKeyHash": "configured", "serialNumber": "01"}},
    )
    ctx.check_equal("deleting it again answers NotFound", again.get("status"), "NotFound",
        fr="OCTT 1.6 (2026-02) TC_076_CS, deleting a certificate the station no longer holds answers NotFound"
    )


@case16(
    id="TC_083_CS",
    title="Upgrade security profile",
    section="2.27.1",
    purpose="A station moves from security profile 1 to profile 2 when the CSMS raises it.",
    requirements="1.6 §4.6 ChangeConfiguration, §4.7 Reset, security profile 2",
    preconditions="the station is connected with security profile 1",
    assertions=(
        "the station accepts the higher security profile",
        "the station accepts a hard reset",
        "the station boots again after the reset",
        "the station reports every connector Available after the reboot",
        "the station does not come back on security profile 1",
        "the station reconnects using security profile 2",
        "the station boots on the upgraded connection",
    ),
    fault=FaultSpec(
        name="security_profile_not_upgraded",
        description="Accepts a higher security profile and then reconnects on the old one.",
        expected_case="TC_083_CS",
        expected_check="the station reconnects using security profile 2",
    ),
)
async def tc_083_cs(ctx: Case16Context) -> None:
    cp, csms = ctx.cp, ctx.csms
    await cp.boot()

    answer = await ctx.send("ChangeConfiguration", {"key": "SecurityProfile", "value": "2"})
    ctx.check_in("the station accepts the higher security profile", answer.get("status"), ("Accepted", "RebootRequired"),
        fr="OCTT 1.6 (2026-02) TC_083_CS, step 2 tool validation: ChangeConfiguration.conf status is Accepted or"
        "RebootRequired"
    )

    reset = await ctx.send("Reset", {"type": "Hard"})
    ctx.check_equal("the station accepts a hard reset", reset.get("status"), "Accepted",
        fr="OCTT 1.6 (2026-02) TC_083_CS, step 4 tool validation: Reset.conf status is Accepted"
    )

    try:
        await csms.wait_for_calls("BootNotification", 2, timeout=5.0)
        booted = csms.last("BootNotification")
        ctx.check_equal("the station boots again after the reset", (booted or {}).get("response", {}).get("status"), "Accepted",
            fr="OCTT 1.6 (2026-02) TC_083_CS, step 5: the Charge Point sends a BootNotification.req after the reset"
        )
    except TimeoutError as exc:
        ctx.check("the station boots again after the reset", False, str(exc),
            fr="OCTT 1.6 (2026-02) TC_083_CS, the station boots again after the reset"
        )

    available = {
        int(call["payload"].get("connectorId", -1))
        for call in csms.calls_of("StatusNotification")
        if call["payload"].get("status") == "Available"
    }
    ctx.check(
        "the station reports every connector Available after the reboot",
        set(cp.cfg.connectors) <= available,
        f"available {sorted(available)}, connectors {list(cp.cfg.connectors)}",
        fr="OCTT 1.6 (2026-02) TC_083_CS, step 6: the Charge Point reports the state of its connectors after the"
        "reboot"
    )

    async def drop() -> None:
        if cp.socket is not None or cp.peer is not None:
            await cp.disconnect_network()

    # The CSMS closes the connection and offers only profile 1 again: the station
    # must not come back on the profile it is leaving.
    await csms.restart(tls_options=None)
    await drop()
    accepted_before = len(csms.connections)
    errors = await cp.reconnect_with_retry(attempts=3, interval=0.1)
    ctx.check(
        "the station does not come back on security profile 1",
        len(csms.connections) == accepted_before and not cp.online.is_set(),
        f"attempts: {errors}",
        fr="OCTT 1.6 (2026-02) TC_083_CS, 1.6 §4.6: the station uses the security profile it was given, not the"
        "one it is leaving"
    )

    # The CSMS comes up on profile 2, which is the profile the station now has.
    await csms.restart(
        tls_options=tls.ServerOptions(cert="csms-server.pem", key="csms-server.key", client_ca="root-ca-1.pem")
    )
    await drop()
    detail = ""
    try:
        await cp.reconnect()
        came_back = cp.socket is not None and cp.socket.tls is not None
    except Exception as exc:  # noqa: BLE001 - a station that cannot get back is the finding
        came_back = False
        detail = f"{type(exc).__name__}: {exc}"
    ctx.check("the station reconnects using security profile 2", came_back, detail or f"url {cp.url}",
        fr="OCTT 1.6 (2026-02) TC_083_CS, the station reconnects with the higher security profile"
    )
    ctx.check("the CSMS sees the connection arrive over TLS", csms.tls_connections >= 1,
              f"tls connections {csms.tls_connections}",
        fr="OCTT 1.6 (2026-02) TC_083_CS, the connection to the CSMS uses TLS, which is what security profile 2"
        "means"
    )
    ctx.check_equal("the station boots on the upgraded connection", cp.registration_status, "Accepted",
        fr="OCTT 1.6 (2026-02) TC_083_CS, step 5: the boot on the upgraded connection is answered Accepted"
    )


@case16(
    id="TC_084_CS",
    title="Downgrade security profile - Rejected",
    section="2.27.2",
    purpose="A station refuses to go back to a lower security profile.",
    requirements="1.6 §4.6 ChangeConfiguration, security profile 2",
    preconditions="the station is connected with security profile 2",
    assertions=(
        "the station is connected with security profile 2",
        "the station rejects the lower security profile",
        "the station keeps its security profile",
    ),
    fault=FaultSpec(
        name="security_profile_downgrade_accepted",
        description="Accepts a lower security profile instead of rejecting it.",
        expected_case="TC_084_CS",
        expected_check="the station rejects the lower security profile",
    ),
    cp_config=lambda cfg: (
        setattr(cfg, "security_profile", 2),
        setattr(cfg, "csms_root", "root-ca-1.pem"),
    ),
    csms_tls=True,
)
async def tc_084_cs(ctx: Case16Context) -> None:
    await ctx.cp.boot()
    ctx.check_equal("the station is connected with security profile 2",
                    ctx.cp.configuration.get("SecurityProfile"), "2",
        fr="OCTT 1.6 (2026-02) TC_084_CS, the station is connected with security profile 2 before the downgrade"
        "is attempted"
    )
    answer = await ctx.send("ChangeConfiguration", {"key": "SecurityProfile", "value": "1"})
    ctx.check_equal("the station rejects the lower security profile", answer.get("status"), "Rejected",
        fr="OCTT 1.6 (2026-02) TC_084_CS, 1.6 §4.6 ChangeConfiguration: a station refuses to lower its security"
        "profile"
    )
    ctx.check_equal("the station keeps its security profile",
                    ctx.cp.configuration.get("SecurityProfile"), "2",
        fr="OCTT 1.6 (2026-02) TC_084_CS, the rejected change leaves SecurityProfile at 2"
    )
