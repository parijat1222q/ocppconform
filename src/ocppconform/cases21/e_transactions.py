"""OCPP 2.1 block E - transactions, the ISO 15118 session end.

The 2.1 document asks for what the Edition 4 2.0.1 case asks for, so the body
lives once, in ``cases/e_edition4.py``, and this list keeps its own identity and
its own fault name.
"""

from __future__ import annotations

from ..case import CaseContext
from ..cases import _common as common
from ..cases.e_edition4 import _config, run_e_46_cs
from ..faults import FaultSpec
from . import case21
from ._schema_checks import check_station_payloads

BLOCK = "E"


@case21(
    id="TC_E_46_CS",
    block=BLOCK,
    title="End of charging process 15118",
    purpose="The EV ending its ISO 15118 session ends the transaction only where TxStopPoint says so.",
    requirements="E15.FR.04, E15.FR.05",
    preconditions="EVConnectedPreSession, Authorized15118, EnergyTransferStarted",
    assertions=(
        "the TransactionEventRequest ends the transaction",
        "the event names StopAuthorized",
        "the stopped reason is StoppedByEV",
        "the charging state is EVConnected",
        "the TransactionEventRequest only updates the transaction",
        "the transaction stays open when no configured stop point ends it",
    ),
    fault=FaultSpec(
        name="session_stop_keeps_transaction_21",
        description="Reports the EV's session end as an update even where TxStopPoint ends the transaction.",
        expected_case="TC_E_46_CS",
        expected_check="E46: the TransactionEventRequest ends the transaction",
        station_switch="session_stop_keeps_transaction",
    ),
    configure=_config("Authorized,PowerPathClosed,EnergyTransfer"),
    notes="Both branches of the document's tool validation run in this case, as in the 2.0.1 case.",
)
async def tc_e_46_cs(ctx: CaseContext) -> None:
    await run_e_46_cs(ctx)
    check_station_payloads(ctx, "tc_e_46_cs")


@case21(
    id="TC_E_100_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CSMS specifies energy limit",
    purpose="A transaction limit the CSMS sets is reported back on the transaction it applies to.",
    requirements="E16.FR.02, E16.FR.05, E16.FR.06, E16.FR.08",
    assertions=(
        "the Started event carries no transaction limit",
        "an Updated event with triggerReason LimitSet carries the energy limit",
        "the limit is the one the CSMS set",
        "the limit is not repeated on the next update",
        "the lowered limit is reported on the transaction",
        "the lowered limit is not repeated on the next update",
        "the session reports the energy limit being reached",
    ),
    fault=FaultSpec(
        name="transaction_limit_not_applied_21",
        description="Ignores a transaction limit the CSMS sets.",
        expected_case="TC_E_100_CS",
        expected_check="E100: an Updated event with triggerReason LimitSet carries the energy limit",
        station_switch="transaction_limit_not_applied",
    ),
    timeout=120.0,
)
async def tc_e_100_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.cp.device_model.set_value("SampledDataCtrlr", "TxUpdatedInterval", "1")
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxEnergy": 2000}})
    await common.energy_transfer_started(ctx)
    started = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("eventType") == "Started"
    ]
    ctx.check(
        "E100: the Started event carries no transaction limit",
        bool(started) and not (started[0].get("transactionInfo") or {}).get("transactionLimit"),
        f"started={started[:1]}",
        fr="Part 6 TC_E_100_CS, step 1 tool validation (the Started TransactionEventRequest carries no "
        "transactionInfo.transactionLimit)",
    )
    await ctx.settle(0.8)
    limit_events = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
    ]
    first_limit = (limit_events[0].get("transactionInfo") or {}).get("transactionLimit", {}) if limit_events else {}
    ctx.check(
        "E100: an Updated event with triggerReason LimitSet carries the energy limit",
        bool(limit_events)
        and limit_events[0].get("eventType") == "Updated"
        and first_limit.get("maxEnergy") == 2000
        and "maxTime" not in first_limit
        and "maxCost" not in first_limit,
        f"events={[p.get('triggerReason') for p in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_100_CS, step 3 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying transactionInfo.transactionLimit.maxEnergy 2000 with maxTime "
        "and maxCost omitted)",
    )
    ctx.check_equal(
        "E100: the limit is the one the CSMS set", first_limit.get("maxEnergy"), 2000,
        fr="Part 6 TC_E_100_CS, step 3 tool validation (transactionInfo.transactionLimit.maxEnergy must "
        "be the 2000 Wh the CSMS set)",
    )
    await ctx.cp.suspend_evse()
    await ctx.settle(0.8)
    after_first = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") not in ("LimitSet", "Started")
    ]
    ctx.check(
        "E100: the limit is not repeated on the next update",
        bool(after_first)
        and after_first[-1].get("eventType") == "Updated"
        and "transactionLimit" not in (after_first[-1].get("transactionInfo") or {}),
        f"events={[p.get('triggerReason') for p in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_100_CS, step 5 tool validation (an Updated TransactionEventRequest whose "
        "transactionInfo.transactionLimit is omitted)",
    )
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxEnergy": 200}})
    await ctx.cp.resume_evse()
    await ctx.settle(0.8)
    limits = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
    ]
    second = (limits[-1].get("transactionInfo") or {}).get("transactionLimit", {}) if limits else {}
    ctx.check(
        "E100: the lowered limit is reported on the transaction",
        len(limits) >= 2
        and limits[-1].get("eventType") == "Updated"
        and second.get("maxEnergy") == 200
        and "maxTime" not in second
        and "maxCost" not in second,
        f"limits={[((p.get('transactionInfo') or {}).get('transactionLimit')) for p in limits]}",
        fr="Part 6 TC_E_100_CS, step 7 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying transactionInfo.transactionLimit.maxEnergy 200 with maxTime "
        "and maxCost omitted)",
    )
    await ctx.settle(1.2)
    after_second = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") not in ("LimitSet", "Started")
    ]
    ctx.check(
        "E100: the lowered limit is not repeated on the next update",
        len(after_second) >= 2
        and after_second[-1].get("eventType") == "Updated"
        and "transactionLimit" not in (after_second[-1].get("transactionInfo") or {}),
        f"events={[p.get('triggerReason') for p in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_100_CS, step 9 tool validation (an Updated TransactionEventRequest whose "
        "transactionInfo.transactionLimit is omitted)",
    )
    for _ in range(40):
        if [
            payload
            for payload in ctx.payloads("TransactionEvent")
            if payload.get("triggerReason") == "EnergyLimitReached"
        ]:
            break
        await ctx.settle(1.0)
    reached = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "EnergyLimitReached"
    ]
    reached_limit = (reached[-1].get("transactionInfo") or {}).get("transactionLimit", {}) if reached else {}
    ctx.check(
        "E100: the session reports the energy limit being reached",
        bool(reached)
        and reached[-1].get("eventType") == "Updated"
        and (reached[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        and "transactionLimit" not in (reached[-1].get("transactionInfo") or {}),
        f"reached={[(p.get('triggerReason'), (p.get('transactionInfo') or {}).get('chargingState')) for p in reached]}",
        fr="Part 6 TC_E_100_CS, step 11 tool validation (an Updated TransactionEventRequest with "
        "triggerReason EnergyLimitReached and chargingState SuspendedEVSE). The table also asks for "
        "transactionInfo.transactionLimit.maxEnergy 200 on this event, which Part 2 section 1.5 "
        "contradicts: transactionInfo.transactionLimits 'should only be sent once and should not be "
        "repeated in every TransactionEventRequest', and E16.FR.03 has the station include the limit "
        "'once' in the LimitSet event. Five of the nine E16 tables (TC_E_101 to TC_E_105) ask for it "
        "omitted here and four (E_100, E_106, E_107, E_108) ask for it repeated; Part 2 decides for "
        "omitted, so that is what this case asserts.",
    )
    check_station_payloads(ctx, "tc_e_100_cs_21")
