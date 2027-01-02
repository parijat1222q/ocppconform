"""OCPP 2.1 block C - settlement at the end of a paid session (C21)."""

from __future__ import annotations

from ..case import CaseAborted, CaseContext
from ..cases import _common as common
from ..cases import o_display as _o_display
from ..faults import FaultSpec
from . import case21, register
from ._schema_checks import check_station_payloads

BLOCK = "C"


def _payment_config(settled_by_csms: bool = False, receipt_by_csms: bool = False):
    """The station of these cases: an integrated payment terminal with the given settlement settings."""

    def configure(config):
        from dataclasses import replace

        return replace(config)

    return configure


def _set_payment(settlement_by_csms: str, receipt_by_csms: str, outcome: str = "Settled"):
    def apply(ctx: CaseContext) -> None:
        ctx.cp.cfg.payment_settlement_outcome = outcome
        model = ctx.cp.device_model
        model.set_value("PaymentCtrlr", "Enabled", "true")
        model.set_value("PaymentCtrlr", "AuthorizationAmount", "50.00")
        model.set_value("PaymentCtrlr", "AuthorizeDirectPayment", "false")
        model.set_value("PaymentCtrlr", "SettlementByCSMS", settlement_by_csms)
        model.set_value("PaymentCtrlr", "ReceiptByCSMS", receipt_by_csms)
        model.set_value("TariffCostCtrlr", "Currency", "EUR")

    return apply


async def _fixed_fee_tariff(ctx: CaseContext) -> str:
    answer = await ctx.send(
        "SetDefaultTariff",
        {
            "evseId": 0,
            "tariff": {
                "tariffId": "Test System1",
                "currency": "EUR",
                "fixedFee": {
                    "prices": [{"priceFixed": 15.0}],
                    "taxRates": [{"type": "MyTax", "tax": 21.0}],
                },
            },
        },
    )
    return str(answer.get("status"))


def _settlements(ctx: CaseContext) -> list[dict]:
    return ctx.payloads("NotifySettlement")


@case21(
    id="TC_C_114_CS",
    block=BLOCK,
    title="Settlement at end of transaction - settled by CS, receipt by CS",
    purpose=(
        "A session paid at the station's own terminal is settled by the station when it ends, and the station "
        "gives the receipt: the CSMS hears the amount, the status and the receipt link."
    ),
    requirements="C21.FR.01, C21.FR.02, C21.FR.04",
    preconditions="an integrated payment terminal, SettlementByCSMS false, ReceiptByCSMS false",
    assertions=(
        "the default tariff is accepted",
        "the session is authorized with a direct payment token and its limit",
        "the session reports the fixed cost with its tax",
        "the station reports the settlement with its amount and receipt",
    ),
    fault=FaultSpec(
        name="paid_session_settlement_missing_21",
        description="Ends a paid session without telling the CSMS how it was settled.",
        expected_case="TC_C_114_CS",
        expected_check="TC_C_114: the station reports the settlement",
        station_switch="payment_settlement_not_sent",
    ),
    notes=(
        "The document writes the tax of a cost group as a single taxRate object; the published 2.1 schema has a "
        "taxRates array, which is what the station sends and what the case checks."
    ),
)
async def tc_c_114_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _set_payment("false", "false")(ctx)
    ctx.check_equal(
        "TC_C_114: the default tariff is accepted",
        await _fixed_fee_tariff(ctx),
        "Accepted",
        fr="Part 6 TC_C_114_CS, step 2 tool validation (SetDefaultTariffResponse status must be "
        "Accepted)",
    )
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_payment_token("4242", amount=50.0)
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    paid = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if (payload.get("idToken") or {}).get("type") == "DirectPayment"
    ]
    ctx.check(
        "TC_C_114: the session is authorized with a direct payment token and its limit",
        bool(paid)
        and (paid[0].get("idToken") or {}).get("idToken")
        and float(((paid[0].get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0) == 50.0,
        f"paid events={paid[:1]}",
        fr="Part 6 TC_C_114_CS, tool validation on steps 3, 4 and 5 combined (the first "
        "TransactionEventRequest carries a DirectPayment idToken and "
        "transactionInfo.transactionLimit.maxCost 50.00); the sibling cases validate the same event",
    )
    await ctx.settle(2.0)
    transaction = ctx.cp.transaction
    if transaction is None:
        raise CaseAborted("no running transaction to stop")
    await ctx.send("RequestStopTransaction", {"transactionId": transaction.transaction_id})
    await ctx.settle(0.5)
    await common.ev_disconnected(ctx)
    await ctx.settle(0.4)
    ended = [event for event in common.tx_events(ctx) if event.get("eventType") == "Ended"]
    final = ((ended[-1].get("costDetails") or {}) if ended else {})
    total = final.get("totalCost") or {}
    fixed = total.get("fixed") or {}
    ctx.check(
        "TC_C_114: the session reports the fixed cost with its tax",
        total.get("currency") == "EUR"
        and abs(float(fixed.get("exclTax") or 0) - 15.0) <= 0.01
        and abs(float(fixed.get("inclTax") or 0) - 18.15) <= 0.01
        and [rate.get("type") for rate in (fixed.get("taxRates") or [])] == ["MyTax"]
        and abs(float(((fixed.get("taxRates") or [{}])[0]).get("tax") or 0) - 21.0) <= 0.01,
        f"totalCost={total}",
        fr="Part 6 TC_C_114_CS, tool validation on steps 6 and 7 combined (costDetails.totalCost."
        "currency EUR, fixed.exclTax 15.00, fixed.inclTax 18.15, fixed.taxRate.type MyTax, "
        "fixed.taxRate.tax 21)",
    )
    settlements = _settlements(ctx)
    settlement = settlements[-1] if settlements else {}
    ctx.check(
        "TC_C_114: the station reports the settlement",
        bool(settlements)
        and settlement.get("transactionId") == transaction.transaction_id
        and settlement.get("pspRef") == "PAY-4242"
        and bool(settlement.get("status"))
        and common.near_now(settlement.get("settlementTime"))
        and abs(float(settlement.get("settlementAmount") or 0) - 18.15) <= 0.01
        and bool(settlement.get("receiptUrl")),
        f"settlements={settlements}",
        fr="Part 6 TC_C_114_CS, step 8 tool validation (transactionId, pspRef equal to the idToken of "
        "the Authorized or RemoteStart event, status and settlementTime not omitted, "
        "settlementAmount 18.15, receiptUrl not omitted)",
    )
    check_station_payloads(ctx, "tc_c_114_cs_21")


async def _paid_session(
    ctx: CaseContext, settlement_by_csms: str, receipt_by_csms: str, outcome: str = "Settled"
) -> tuple[dict, list[dict], str]:
    """A paid session from the terminal to ParkingBayUnoccupied."""
    await common.booted(ctx)
    _set_payment(settlement_by_csms, receipt_by_csms, outcome)(ctx)
    status = await _fixed_fee_tariff(ctx)
    ctx.check_equal(
        "the default tariff is accepted",
        status,
        "Accepted",
        fr="Part 6 TC_C_114_CS, step 2 tool validation (SetDefaultTariffResponse status must be "
        "Accepted); C_115, C_116, C_119 and C_120 validate the same response",
    )
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_payment_token("4242", amount=50.0)
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    paid = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if (payload.get("idToken") or {}).get("type") == "DirectPayment"
    ]
    ctx.check(
        "the session is authorized with a direct payment token and its limit",
        bool(paid)
        and (paid[0].get("idToken") or {}).get("idToken")
        and float(((paid[0].get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0)
        == 50.0,
        f"paid events={paid[:1]}",
        fr="Part 6 TC_C_114_CS, tool validation on steps 3, 4 and 5 combined (the first "
        "TransactionEventRequest carries a DirectPayment idToken and "
        "transactionInfo.transactionLimit.maxCost 50.00); the sibling cases validate the same event",
    )
    await ctx.settle(2.0)
    transaction = ctx.cp.transaction
    if transaction is None:
        raise CaseAborted("no running transaction to stop")
    await ctx.send("RequestStopTransaction", {"transactionId": transaction.transaction_id})
    await ctx.settle(0.5)
    await common.ev_disconnected(ctx)
    await ctx.settle(0.4)
    ended = [event for event in common.tx_events(ctx) if event.get("eventType") == "Ended"]
    final = (ended[-1].get("costDetails") or {}) if ended else {}
    return final, _settlements(ctx), transaction.transaction_id


@case21(
    id="TC_C_115_CS",
    block=BLOCK,
    title="Settlement at end of transaction - settled by CSMS",
    purpose=(
        "When the CSMS settles the session, the station still reports what the session cost and sends no "
        "settlement of its own."
    ),
    requirements="C21.FR.06",
    preconditions="an integrated payment terminal, SettlementByCSMS true",
    assertions=(
        "the default tariff is accepted",
        "the session is authorized with a direct payment token and its limit",
        "the session reports the fixed cost with its tax",
        "the station sends no settlement of its own",
    ),
    fault=FaultSpec(
        name="settlement_sent_despite_csms_21",
        description="Settles a paid session itself although the CSMS does the settling.",
        expected_case="TC_C_115_CS",
        expected_check="TC_C_115: the station sends no settlement of its own",
        station_switch="settlement_sent_despite_csms",
    ),
)
async def tc_c_115_cs_21(ctx: CaseContext) -> None:
    final, settlements, _transaction_id = await _paid_session(ctx, "true", "false")
    total = final.get("totalCost") or {}
    fixed = total.get("fixed") or {}
    ctx.check(
        "TC_C_115: the session reports the fixed cost with its tax",
        total.get("currency") == "EUR"
        and abs(float(fixed.get("exclTax") or 0) - 15.0) <= 0.01
        and abs(float(fixed.get("inclTax") or 0) - 18.15) <= 0.01
        and [rate.get("type") for rate in (fixed.get("taxRates") or [])] == ["MyTax"]
        and abs(float(((fixed.get("taxRates") or [{}])[0]).get("tax") or 0) - 21.0) <= 0.01,
        f"totalCost={total}",
        fr="Part 6 TC_C_115_CS, tool validation on steps 6 and 7 combined (costDetails.totalCost."
        "currency EUR, fixed.exclTax 15.00, fixed.inclTax 18.15, fixed.taxRate.type MyTax, "
        "fixed.taxRate.tax 21)",
    )
    ctx.check(
        "TC_C_115: the station sends no settlement of its own",
        not settlements,
        f"settlements={settlements}",
        fr="Part 6 TC_C_115_CS, post-scenario validation (the Charging Station does not send any "
        "NotifySettlementRequest as the settlement is handled by the CSMS)",
    )
    check_station_payloads(ctx, "tc_c_115_cs_21")


@case21(
    id="TC_C_116_CS",
    block=BLOCK,
    title="Settlement at end of transaction - settled by CS, receipt by CSMS",
    purpose=(
        "When the CSMS gives the receipt, the station settles the session and reports the amount without a "
        "receipt link."
    ),
    requirements="C21.FR.01, C21.FR.02, C21.FR.04",
    preconditions="an integrated payment terminal, SettlementByCSMS false, ReceiptByCSMS true",
    assertions=(
        "the default tariff is accepted",
        "the session is authorized with a direct payment token and its limit",
        "the session reports the fixed cost with its tax",
        "the station reports the settlement without a receipt link",
    ),
    fault=FaultSpec(
        name="receipt_url_sent_despite_csms_21",
        description="Sends a receipt link although the CSMS gives the receipt.",
        expected_case="TC_C_116_CS",
        expected_check="TC_C_116: the station reports the settlement without a receipt link",
        station_switch="receipt_url_sent_despite_csms",
    ),
)
async def tc_c_116_cs_21(ctx: CaseContext) -> None:
    final, settlements, transaction_id = await _paid_session(ctx, "false", "true")
    total = final.get("totalCost") or {}
    fixed = total.get("fixed") or {}
    ctx.check(
        "TC_C_116: the session reports the fixed cost with its tax",
        total.get("currency") == "EUR"
        and abs(float(fixed.get("exclTax") or 0) - 15.0) <= 0.01
        and abs(float(fixed.get("inclTax") or 0) - 18.15) <= 0.01
        and [rate.get("type") for rate in (fixed.get("taxRates") or [])] == ["MyTax"]
        and abs(float(((fixed.get("taxRates") or [{}])[0]).get("tax") or 0) - 21.0) <= 0.01,
        f"totalCost={total}",
        fr="Part 6 TC_C_116_CS, tool validation on steps 6 and 7 combined (costDetails.totalCost."
        "currency EUR, fixed.exclTax 15.00, fixed.inclTax 18.15, fixed.taxRate.type MyTax, "
        "fixed.taxRate.tax 21)",
    )
    settlement = settlements[-1] if settlements else {}
    ctx.check(
        "TC_C_116: the station reports the settlement without a receipt link",
        bool(settlements)
        and settlement.get("transactionId") == transaction_id
        and settlement.get("pspRef") == "PAY-4242"
        and common.near_now(settlement.get("settlementTime"))
        and abs(float(settlement.get("settlementAmount") or 0) - 18.15) <= 0.01
        and "receiptUrl" not in settlement,
        f"settlements={settlements}",
        fr="Part 6 TC_C_116_CS, step 8 tool validation (transactionId, pspRef, status and "
        "settlementTime not omitted, settlementAmount 18.15, receiptUrl must be omitted because the "
        "CSMS provides the receipt)",
    )
    check_station_payloads(ctx, "tc_c_116_cs_21")


@case21(
    id="TC_C_119_CS",
    block=BLOCK,
    title="Settlement - is rejected or fails - Failed",
    purpose=(
        "When the payment terminal fails to settle a paid session, the station reports the failure with the "
        "amount and gives no receipt link."
    ),
    requirements="C22.FR.02",
    preconditions="an integrated payment terminal whose settlement can fail",
    assertions=(
        "the default tariff is accepted",
        "the session is authorized with a direct payment token and its limit",
        "the session reports the fixed cost with its tax",
        "the station reports the failed settlement",
    ),
    fault=FaultSpec(
        name="settlement_failure_reported_as_settled_21",
        description="Reports a failed settlement as settled.",
        expected_case="TC_C_119_CS",
        expected_check="TC_C_119: the station reports the failed settlement",
        station_switch="settlement_outcome_ignored",
    ),
)
async def tc_c_119_cs_21(ctx: CaseContext) -> None:
    final, settlements, transaction_id = await _paid_session(ctx, "false", "false", "Failed")
    total = final.get("totalCost") or {}
    fixed = total.get("fixed") or {}
    ctx.check(
        "TC_C_119: the session reports the fixed cost with its tax",
        total.get("currency") == "EUR"
        and abs(float(fixed.get("exclTax") or 0) - 15.0) <= 0.01
        and abs(float(fixed.get("inclTax") or 0) - 18.15) <= 0.01
        # The table writes fixed.taxRate.type and fixed.taxRate.tax; the 2.1 schema carries
        # taxRates as an array, so the assertion reads the first entry.
        and [rate.get("type") for rate in (fixed.get("taxRates") or [])] == ["MyTax"]
        and abs(float(((fixed.get("taxRates") or [{}])[0]).get("tax") or 0) - 21.0) <= 0.01,
        f"totalCost={total}",
        fr="Part 6 TC_C_119_CS, tool validation on steps 6 and 7 combined (costDetails.totalCost."
        "currency EUR, fixed.exclTax 15.00, fixed.inclTax 18.15, fixed.taxRate.type MyTax, "
        "fixed.taxRate.tax 21)",
    )
    settlement = settlements[-1] if settlements else {}
    ctx.check(
        "TC_C_119: the station reports the failed settlement",
        bool(settlements)
        and settlement.get("transactionId") == transaction_id
        and settlement.get("status") == "Failed"
        and abs(float(settlement.get("settlementAmount") or 0) - 18.15) <= 0.01
        and "receiptUrl" not in settlement,
        f"settlements={settlements}",
        fr="Part 6 TC_C_119_CS, step 8 tool validation (status must be Failed, settlementAmount "
        "18.15, receiptUrl and receiptId omitted)",
    )
    check_station_payloads(ctx, "tc_c_119_cs_21")


@case21(
    id="TC_C_120_CS",
    block=BLOCK,
    title="Settlement - is rejected or fails - Rejected",
    purpose=(
        "When the payment terminal rejects the settlement of a paid session, the station reports the rejection "
        "with the amount and gives no receipt link."
    ),
    requirements="C22.FR.01",
    preconditions="an integrated payment terminal that can be told to reject the settlement",
    assertions=(
        "the default tariff is accepted",
        "the session is authorized with a direct payment token and its limit",
        "the session reports the fixed cost with its tax",
        "the station reports the rejected settlement",
    ),
    fault=FaultSpec(
        name="settlement_rejection_reported_as_settled_21",
        description="Reports a rejected settlement as settled.",
        expected_case="TC_C_120_CS",
        expected_check="TC_C_120: the station reports the rejected settlement",
        station_switch="settlement_outcome_ignored",
    ),
)
async def tc_c_120_cs_21(ctx: CaseContext) -> None:
    final, settlements, transaction_id = await _paid_session(ctx, "false", "false", "Rejected")
    total = final.get("totalCost") or {}
    fixed = total.get("fixed") or {}
    ctx.check(
        "TC_C_120: the session reports the fixed cost with its tax",
        total.get("currency") == "EUR"
        and abs(float(fixed.get("exclTax") or 0) - 15.0) <= 0.01
        and abs(float(fixed.get("inclTax") or 0) - 18.15) <= 0.01
        # The table writes fixed.taxRate.type and fixed.taxRate.tax; the 2.1 schema carries
        # taxRates as an array, so the assertion reads the first entry.
        and [rate.get("type") for rate in (fixed.get("taxRates") or [])] == ["MyTax"]
        and abs(float(((fixed.get("taxRates") or [{}])[0]).get("tax") or 0) - 21.0) <= 0.01,
        f"totalCost={total}",
        fr="Part 6 TC_C_120_CS, tool validation on steps 6 and 7 combined (costDetails.totalCost."
        "currency EUR, fixed.exclTax 15.00, fixed.inclTax 18.15, fixed.taxRate.type MyTax, "
        "fixed.taxRate.tax 21)",
    )
    settlement = settlements[-1] if settlements else {}
    ctx.check(
        "TC_C_120: the station reports the rejected settlement",
        bool(settlements)
        and settlement.get("transactionId") == transaction_id
        and settlement.get("status") == "Rejected"
        and abs(float(settlement.get("settlementAmount") or 0) - 18.15) <= 0.01
        and "receiptUrl" not in settlement,
        f"settlements={settlements}",
        fr="Part 6 TC_C_120_CS, step 8 tool validation (status must be Rejected, settlementAmount "
        "18.15, receiptUrl and receiptId omitted)",
    )
    check_station_payloads(ctx, "tc_c_120_cs_21")


@case21(
    id="TC_C_121_CS",
    block=BLOCK,
    title="Incremental authorization - increasing enabled",
    purpose=(
        "As a paid session nears what the terminal authorized, the station asks for more and raises the limit "
        "on the transaction by the same amount, again and again."
    ),
    requirements="C23.FR.01, C23.FR.02",
    preconditions="PaymentCtrlr.IncrementalAuthorizationAmount is 5.00, the threshold 2.00, authorized 10.00",
    assertions=(
        "the default tariff is accepted",
        "the session starts with the authorized limit",
        "the limit is raised before the session outgrows it",
        "the limit is raised again as the session grows",
    ),
    fault=FaultSpec(
        name="incremental_authorization_ignored_21",
        description="Lets a paid session run past the amount the terminal authorized.",
        expected_case="TC_C_121_CS",
        expected_check="TC_C_121: the limit is raised before the session outgrows it",
        station_switch="incremental_authorization_ignored",
    ),
    timeout=240.0,
    notes=(
        "The document reaches each threshold after about 48, 78 and 102 seconds of charging at 8.00 per minute "
        "plus 25% tax; the case watches the same session and checks the limit sequence it produces."
    ),
)
async def tc_c_121_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _set_payment("false", "false")(ctx)
    model = ctx.cp.device_model
    model.set_value("PaymentCtrlr", "AuthorizationAmount", "10.00")
    model.set_value("PaymentCtrlr", "IncrementalAuthorizationAmount", "5.00")
    model.set_value("PaymentCtrlr", "IncrementalAuthorizationThreshold", "2.00")
    answer = await ctx.send(
        "SetDefaultTariff",
        {
            "evseId": 0,
            "tariff": {
                "tariffId": "Test System1",
                "currency": "EUR",
                "chargingTime": {
                    "prices": [{"priceMinute": 8.0}],
                    "taxRates": [{"type": "MyTax", "tax": 25.0}],
                },
            },
        },
    )
    ctx.check_equal(
        "TC_C_121: the default tariff is accepted",
        answer.get("status"),
        "Accepted",
        fr="Part 6 TC_C_121_CS, step 2 tool validation (SetDefaultTariffResponse status must be "
        "Accepted)",
    )
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_payment_token("4242", amount=10.0)
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    limits = [
        float(((payload.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0)
        for payload in ctx.payloads("TransactionEvent")
        if (payload.get("idToken") or {}).get("type") == "DirectPayment"
    ]
    ctx.check(
        "TC_C_121: the session starts with the authorized limit",
        bool(limits) and abs(limits[0] - 10.0) <= 0.01,
        f"limits={limits}",
        fr="Part 6 TC_C_121_CS, tool validation on steps 3, 4 and 5 combined (the first "
        "TransactionEventRequest carries transactionInfo.transactionLimit.maxCost 10.00)",
    )
    await ctx.settle(110.0)
    # The errata of 2026-02, 6.2.20 (page 209), adds the tool validation that the event raising the
    # limit carries triggerReason LimitSet. Without it a station that raises the limit under any
    # other reason passed, which is not the message the document describes.
    raised = [
        float(((payload.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0)
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("eventType") == "Updated"
        and payload.get("triggerReason") == "LimitSet"
        and (payload.get("transactionInfo") or {}).get("transactionLimit")
    ]
    ctx.check(
        "TC_C_121: the limit is raised before the session outgrows it",
        any(abs(value - 15.0) <= 0.01 for value in raised),
        f"raised limits={raised}",
        fr="Part 6 TC_C_121_CS, step 6 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet and transactionInfo.transactionLimit.maxCost 15.00 - the triggerReason "
        "is the errata of 2026-02, 6.2.20, page 209)",
    )
    ctx.check(
        "TC_C_121: the limit is raised again as the session grows",
        any(abs(value - 20.0) <= 0.01 for value in raised),
        f"raised limits={raised}",
        fr="Part 6 TC_C_121_CS, step 8 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet and transactionInfo.transactionLimit.maxCost 20.00 - the triggerReason "
        "is the errata of 2026-02, 6.2.20, page 209)",
    )
    check_station_payloads(ctx, "tc_c_121_cs_21")


@case21(
    id="TC_C_122_CS",
    block=BLOCK,
    title="Incremental authorization - increasing disabled",
    purpose=(
        "Without incremental authorization the station does not ask for more: when the session reaches what "
        "the terminal authorized, it suspends the EVSE and says why."
    ),
    requirements="C23.FR.01, E16.FR.05, E16.FR.06",
    preconditions="PaymentCtrlr.IncrementalAuthorizationAmount is 0, authorized 10.00",
    assertions=(
        "the default tariff is accepted",
        "the session starts with the authorized limit",
        "the session stops at the authorized amount",
        "the station does not raise the limit",
    ),
    fault=FaultSpec(
        name="cost_limit_not_enforced_21",
        description="Keeps charging past the amount the terminal authorized when it cannot ask for more.",
        expected_case="TC_C_122_CS",
        expected_check="TC_C_122: the session stops at the authorized amount",
        station_switch="cost_limit_not_enforced",
    ),
    timeout=200.0,
    notes=(
        "At 8.00 per minute plus 25% tax the session reaches the authorized 10.00 after about a minute, which is "
        "the moment the document expects the station to suspend."
    ),
)
async def tc_c_122_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _set_payment("false", "false")(ctx)
    model = ctx.cp.device_model
    model.set_value("PaymentCtrlr", "AuthorizationAmount", "10.00")
    model.set_value("PaymentCtrlr", "IncrementalAuthorizationAmount", "0")
    model.set_value("PaymentCtrlr", "IncrementalAuthorizationThreshold", "2.00")
    answer = await ctx.send(
        "SetDefaultTariff",
        {
            "evseId": 0,
            "tariff": {
                "tariffId": "Test System1",
                "currency": "EUR",
                "chargingTime": {
                    "prices": [{"priceMinute": 8.0}],
                    "taxRates": [{"type": "MyTax", "tax": 25.0}],
                },
            },
        },
    )
    ctx.check_equal(
        "TC_C_122: the default tariff is accepted",
        answer.get("status"),
        "Accepted",
        fr="Part 6 TC_C_122_CS, step 2 tool validation (SetDefaultTariffResponse status must be "
        "Accepted)",
    )
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    await ctx.cp.present_payment_token("4242", amount=10.0)
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    limits = [
        float(((payload.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0)
        for payload in ctx.payloads("TransactionEvent")
        if (payload.get("idToken") or {}).get("type") == "DirectPayment"
    ]
    ctx.check(
        "TC_C_122: the session starts with the authorized limit",
        bool(limits) and abs(limits[0] - 10.0) <= 0.01,
        f"limits={limits}",
        fr="Part 6 TC_C_122_CS, tool validation on steps 3, 4 and 5 combined (the first "
        "TransactionEventRequest carries a DirectPayment idToken and "
        "transactionInfo.transactionLimit.maxCost 10.00)",
    )
    await ctx.settle(70.0)
    stopped = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "CostLimitReached"
    ]
    ctx.check(
        "TC_C_122: the session stops at the authorized amount",
        bool(stopped)
        and (stopped[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        and "transactionLimit" not in (stopped[-1].get("transactionInfo") or {}),
        f"cost-limit events={stopped}",
        fr="Part 6 TC_C_122_CS, step 6 tool validation (triggerReason CostLimitReached, no "
        "transactionLimit, chargingState SuspendedEVSE)",
    )
    # Read over a window, not at an instant. The limit was set 70 seconds before this point, and a
    # station that raises it just after the settle would be invisible to a read taken once: the
    # check is that the station does not raise the limit, and "does not" has to cover the moments
    # after the case stopped waiting. The station's own fault `cost_limit_raised_late` raises it
    # 1.5s after the suspension and this check fails on it; an instant read passes it, which is the
    # false pass the window removes.

    def raised_limit(payload: dict) -> bool:
        if payload.get("eventType") != "Updated":
            return False
        limit = ((payload.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost")
        return float(limit or 0) > 10.0

    mark = len(ctx.cp_calls("TransactionEvent"))
    still_low = await common.absent(ctx, "TransactionEvent", since=mark, predicate=raised_limit)
    ctx.check(
        "TC_C_122: the station does not raise the limit",
        still_low,
        "a TransactionEvent carried a limit above the authorized 10.00",
        fr="Part 2 Specification, Edition 2 (2025-12-03), E16.FR.04: the Charging Station SHALL NOT "
        "send a TransactionEventRequest with a transactionInfo.transactionLimit that exceeds a limit "
        "that was previously set by CSMS",
    )
    check_station_payloads(ctx, "tc_c_122_cs_21")


# The deviation that proves the window in TC_C_122_CS: the station raises the limit 1.5s after it
# suspended for reaching it. The case's own fault keeps charging past the limit; this one raises the
# limit afterwards, which is the shape an instant read after the settle cannot see.
register(
    FaultSpec(
        name="cost_limit_raised_late",
        description="Raises the transaction limit 1.5s after suspending for reaching it.",
        expected_case="TC_C_122_CS",
        expected_check="TC_C_122: the station does not raise the limit",
        protocol="2.1",
        station_switch="cost_limit_raised_late",
    )
)


@case21(
    id="TC_C_123_CS",
    block=BLOCK,
    title="Ad hoc payment via stand-alone payment terminal - local cost calculation",
    purpose=(
        "A session paid at a payment kiosk is started with a direct payment token, and the limit the CSMS puts on "
        "it is reported on the transaction while the station prices the session itself."
    ),
    requirements="C24.FR.03, C24.FR.04",
    preconditions="no integrated payment terminal, AuthorizeRemoteStart true",
    assertions=(
        "the default tariff is accepted",
        "the session starts with a direct payment token",
        "the limit the CSMS set is reported on the transaction",
    ),
    fault=FaultSpec(
        name="remote_payment_limit_ignored_21",
        description="Starts a kiosk-paid session without the limit the CSMS put on it.",
        expected_case="TC_C_123_CS",
        expected_check="TC_C_123: the limit the CSMS set is reported on the transaction",
        station_switch="transaction_limit_not_applied",
    ),
    notes=(
        "The document expects the first TransactionEvent with the payment token to carry the limit, while the same "
        "step says the CSMS sends that limit in its TransactionEventResponse, which answers the Started event. The "
        "case checks that the limit appears on the transaction as soon as the CSMS sets it, which is the only order "
        "the messages allow."
    ),
)
async def tc_c_123_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    model = ctx.cp.device_model
    model.set_value("PaymentCtrlr", "Enabled", "false")
    model.set_value("AuthCtrlr", "AuthorizeRemoteStart", "true")
    model.set_value("TariffCostCtrlr", "Currency", "EUR")
    answer = await ctx.send(
        "SetDefaultTariff",
        {
            "evseId": 0,
            "tariff": {
                "tariffId": "Test System1",
                "currency": "EUR",
                "fixedFee": {
                    "prices": [{"priceFixed": 12.45}],
                    "taxRates": [{"type": "MyTax", "tax": 21.0}],
                },
            },
        },
    )
    ctx.check_equal(
        "TC_C_123: the default tariff is accepted",
        answer.get("status"),
        "Accepted",
        fr="Part 6 TC_C_123_CS, step 2 tool validation (SetDefaultTariffResponse status must be "
        "Accepted)",
    )
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    ctx.csms.set_default("TransactionEvent", {"transactionLimit": {"maxCost": 50.0}})
    await common.ev_connected_pre_session(ctx)
    started = await ctx.send(
        "RequestStartTransaction",
        {
            "idToken": {"idToken": "PAY-4242", "type": "DirectPayment"},
            "remoteStartId": 5,
            "evseId": ctx.cp.cfg.evse_id,
        },
    )
    ctx.check_equal(
        "TC_C_123: the remote start is accepted",
        started.get("status"),
        "Accepted",
        fr="Part 6 TC_C_123_CS, step 3 (Execute Reusable State AuthorizedPaymentTerminal (Remote), "
        "whose main scenario B has the Test System send a RequestStartTransactionRequest and the "
        "Charging Station answer with a RequestStartTransactionResponse)",
    )
    await ctx.settle(0.6)
    await common.energy_transfer_started(ctx)
    await ctx.settle(0.5)
    paid = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if (payload.get("idToken") or {}).get("type") == "DirectPayment"
    ]
    ctx.check(
        "TC_C_123: the session starts with a direct payment token",
        bool(paid) and bool((paid[0].get("idToken") or {}).get("idToken")),
        f"payment events={paid[:1]}",
        fr="Part 6 TC_C_123_CS, tool validation on steps 3, 4 and 5 combined (the first "
        "TransactionEventRequest carries a DirectPayment idToken and "
        "transactionInfo.transactionLimit.maxCost 50.00)",
    )
    limits = [
        float(((payload.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0)
        for payload in ctx.payloads("TransactionEvent")
    ]
    ctx.check(
        "TC_C_123: the limit the CSMS set is reported on the transaction",
        any(abs(value - 50.0) <= 0.01 for value in limits),
        f"limits={limits}",
        fr="Part 6 TC_C_123_CS, tool validation on steps 3, 4 and 5 combined "
        "(transactionInfo.transactionLimit.maxCost 50.00)",
    )
    check_station_payloads(ctx, "tc_c_123_cs_21")


# The deviation that proves the window in TC_C_124_CS: the station reports a cost of its own 2.5s
# after the session ended, after the settle the case reads behind.
register(
    FaultSpec(
        name="cost_details_reported_late_21",
        description="Reports a cost of its own 2.5s after the session ended.",
        expected_case="TC_C_124_CS",
        expected_check="TC_C_124: the station reports no cost of its own",
        protocol="2.1",
        station_switch="cost_details_reported_late",
    )
)


@case21(
    id="TC_C_124_CS",
    block=BLOCK,
    title="Ad hoc payment via stand-alone payment terminal - central cost calculation",
    purpose=(
        "A kiosk-paid session on a station that does not calculate cost itself: it reports the limit the CSMS set "
        "and leaves the cost to the CSMS."
    ),
    # Errata 2026-11 6.2.22 (page 214): the requirement reference was corrected from C24.FR.03 to
    # E16.FR.03 and C24.FR.03 was removed from this case. C24.FR.04 stands.
    requirements="E16.FR.03, C24.FR.04",
    preconditions="no integrated payment terminal, TariffCostCtrlr.Enabled[Cost] false",
    assertions=(
        "the session starts with a direct payment token",
        "the limit the CSMS set is reported on the transaction",
        "the station reports no cost of its own",
    ),
    fault=FaultSpec(
        name="cost_reported_without_cost_enabled_21",
        description="Calculates and reports a cost although local cost calculation is switched off.",
        expected_case="TC_C_124_CS",
        expected_check="TC_C_124: the station reports no cost of its own",
        station_switch="cost_reported_without_cost_enabled",
    ),
)
async def tc_c_124_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    model = ctx.cp.device_model
    model.set_value("PaymentCtrlr", "Enabled", "false")
    model.set_value("AuthCtrlr", "AuthorizeRemoteStart", "true")
    model.set_value("TariffCostCtrlr", "Enabled", "false", instance="Cost")
    model.set_value("TariffCostCtrlr", "Currency", "EUR")
    await ctx.send(
        "SetDefaultTariff",
        {
            "evseId": 0,
            "tariff": {
                "tariffId": "Test System1",
                "currency": "EUR",
                "fixedFee": {
                    "prices": [{"priceFixed": 12.45}],
                    "taxRates": [{"type": "MyTax", "tax": 21.0}],
                },
            },
        },
    )
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    ctx.csms.set_default("TransactionEvent", {"transactionLimit": {"maxCost": 50.0}})
    await common.ev_connected_pre_session(ctx)
    await ctx.send(
        "RequestStartTransaction",
        {
            "idToken": {"idToken": "PAY-4242", "type": "DirectPayment"},
            "remoteStartId": 6,
            "evseId": ctx.cp.cfg.evse_id,
        },
    )
    await ctx.settle(0.6)
    await common.energy_transfer_started(ctx)
    await ctx.settle(0.5)
    paid = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if (payload.get("idToken") or {}).get("type") == "DirectPayment"
    ]
    ctx.check(
        "TC_C_124: the session starts with a direct payment token",
        bool(paid) and bool((paid[0].get("idToken") or {}).get("idToken")),
        f"payment events={paid[:1]}",
        fr="Part 6 TC_C_124_CS, tool validation on steps 3, 4 and 5 combined (the first "
        "TransactionEventRequest carries a DirectPayment idToken and "
        "transactionInfo.transactionLimit.maxCost 50.00)",
    )
    limit_events = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
        and abs(float(((payload.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0) - 50.0)
        <= 0.01
    ]
    ctx.check(
        "TC_C_124: the limit the CSMS set is reported on the transaction",
        bool(limit_events),
        f"triggerReasons={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_C_124_CS, step 6 tool validation (triggerReason LimitSet with "
        "transactionInfo.transactionLimit.maxCost 50.00)",
    )
    transaction = ctx.cp.transaction
    if transaction is None:
        raise CaseAborted("no running transaction to stop")
    await ctx.send("RequestStopTransaction", {"transactionId": transaction.transaction_id})
    await ctx.settle(0.5)
    await common.ev_disconnected(ctx)
    await ctx.settle(0.4)
    # Read over a window, not at the instant the settle ends: a station that prices the session
    # itself and reports it a moment later is the deviation this check is for
    # (fault cost_details_reported_late_21).
    # The window has to outlast a station's own late report: the fault this check exists for
    # prices the session 2.5s after it ended, and a shorter window let that station pass the
    # check that is meant to catch it.
    not_costed = await common.absent(
        ctx, "TransactionEvent", predicate=lambda payload: "costDetails" in payload, window=4.0
    )
    with_cost = [payload for payload in ctx.payloads("TransactionEvent") if "costDetails" in payload]
    ctx.check(
        "TC_C_124: the station reports no cost of its own",
        not_costed,
        f"events with cost details={with_cost}",
        fr="Part 6 TC_C_124_CS, configuration state (TariffCostCtrlr.Enabled[Cost] is false: the "
        "station does not calculate cost, so it reports none of its own); a configuration line, not "
        "a tool validation",
    )
    check_station_payloads(ctx, "tc_c_124_cs_21")


# The deviation that proves the window in TC_C_111_CS: the terminal settles the cancelled payment
# 0.6s after the cancelation. The case's own fault keeps the authorization instead.
register(
    FaultSpec(
        name="settlement_after_cancel_late_21",
        description="Settles a cancelled payment 0.6s after the cancelation.",
        expected_case="TC_C_111_CS",
        expected_check="TC_C_111: the station reports no settlement of a payment no session used",
        protocol="2.1",
        station_switch="settlement_after_cancel_late",
    )
)


@case21(
    id="TC_C_111_CS",
    block=BLOCK,
    title="Integrated Payment Terminal - Cancelation prior to transaction - stopped by EV driver",
    purpose=(
        "A card is authorized at the terminal before any session starts, and the driver stops at the station: the "
        "station gives the authorization back and cancels the payment without settling anything."
    ),
    requirements="C18.FR.01, C18.FR.02, C18.FR.03, C19.FR.01",
    preconditions="an integrated payment terminal, the transaction starts on the EV connecting",
    assertions=(
        "the terminal authorizes the card for the configured amount",
        "the station gives the authorization back",
        "the station reports no settlement of a payment no session used",
    ),
    fault=FaultSpec(
        name="canceled_payment_not_released_21",
        description="Keeps the driver's authorization when they stop before a session starts.",
        expected_case="TC_C_111_CS",
        expected_check="TC_C_111: the station gives the authorization back",
        station_switch="payment_not_released",
    ),
    notes=(
        "This is the case that separates the two cancelation paths: a payment the CSMS authorized is reported with "
        "NotifySettlement when it is cancelled, while a payment the terminal authorized on its own is released and "
        "cancelled without a settlement, which is what this document expects here."
    ),
)
async def tc_c_111_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _set_payment("false", "false")(ctx)
    ctx.cp.device_model.set_value("PaymentCtrlr", "AuthorizationAmount", "25.00")
    await ctx.send(
        "SetDefaultTariff",
        {
            "evseId": 0,
            "tariff": {
                "tariffId": "Test System1",
                "currency": "EUR",
                "fixedFee": {"prices": [{"priceFixed": 12.45}]},
            },
        },
    )
    ctx.csms.set_default("Authorize", {"idTokenInfo": {"status": "Accepted"}})
    status = await ctx.cp.present_payment_token("4242", amount=25.0)
    record = ctx.cp.payments.get("PAY-4242") or {}
    ctx.check(
        "TC_C_111: the terminal authorizes the card for the configured amount",
        status == "Accepted" and abs(float(record.get("amount") or 0) - 25.0) <= 0.01,
        f"status={status} record={record}",
        fr="Part 6 TC_C_111_CS, configuration state and main-scenario note (PaymentCtrlr."
        "AuthorizationAmount is 25.00 and the terminal requests authorization for that amount); "
        "this is a configuration line, not a tool validation",
    )
    seen = len(_settlements(ctx))
    await ctx.cp.cancel_payment(notify=False)
    await ctx.settle(0.3)
    record = ctx.cp.payments.get("PAY-4242") or {}
    ctx.check(
        "TC_C_111: the station gives the authorization back",
        bool(record.get("released")) and bool(record.get("cancelled")),
        f"record={record}",
        fr="Part 6 TC_C_111_CS, post-scenario validation (the authorization amount of 25.00 EUR is "
        "released and the payment is cancelled)",
    )
    # Read over a window: a terminal that settles the cancelled payment 0.6s later is the
    # deviation this case is for, and a check read after a fixed 0.3s settle passed it
    # (fault settlement_after_cancel_late_21).
    not_settled = await common.absent(ctx, "NotifySettlement", since=seen)
    ctx.check(
        "TC_C_111: the station reports no settlement of a payment no session used",
        not_settled,
        f"settlements={_settlements(ctx)}",
        fr="Part 6 TC_C_111_CS, post-scenario validation (the Charging Station does not send any "
        "NotifySettlementRequest)",
    )
    check_station_payloads(ctx, "tc_c_111_cs_21")


def _resumption_config(allow_energy_transfer: bool, timeout: int = 999):
    """The station of the resumption cases: how long a transaction may be picked up again, and how."""

    def configure(config):
        from dataclasses import replace

        return replace(
            config,
            tx_resumption_timeout=timeout,
            allow_energy_transfer_resumption=allow_energy_transfer,
        )

    return configure


async def _power_loss_session(ctx: CaseContext, label: str) -> str:
    """A running session, the power cut, and the power back: returns the transaction id."""
    await common.booted(ctx)
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    transaction = ctx.cp.transaction
    if transaction is None:
        raise CaseAborted("no running transaction to interrupt")
    transaction_id = transaction.transaction_id
    await ctx.cp.power_loss(1.0)
    await ctx.settle(0.6)
    return transaction_id


@case21(
    id="TC_E_112_CS",
    block="E",
    title="Resuming transaction after interruption - TxAllowEnergyTransferResumption is false",
    purpose=(
        "After a power cut the station picks the transaction up again but does not let energy flow until the EV "
        "asks for it, so the session reports SuspendedEVSE."
    ),
    requirements="E17.FR.01, E17.FR.10, E17.FR.12, E17.FR.14",
    preconditions="TxCtrlr.ResumptionTimeout 999, TxCtrlr.AllowEnergyTransferResumption false",
    assertions=(
        "the connector is reported occupied after the restart",
        "the restart is reported as a SecurityEventNotification",
        "the transaction is resumed with the same id",
        "energy transfer is not resumed",
    ),
    fault=FaultSpec(
        name="resumption_ignores_energy_transfer_setting_21",
        description="Resumes energy transfer although the station is configured not to.",
        expected_case="TC_E_112_CS",
        expected_check="TC_E_112: energy transfer is not resumed",
        station_switch="resumption_ignores_energy_transfer_setting",
    ),
    configure=_resumption_config(False),
)
async def tc_e_112_cs_21(ctx: CaseContext) -> None:
    transaction_id = await _power_loss_session(ctx, "TC_E_112")
    statuses = [payload.get("connectorStatus") for payload in ctx.payloads("StatusNotification")]
    ctx.check(
        "TC_E_112: the connector is reported occupied after the restart",
        "Occupied" in statuses,
        f"statuses={statuses}",
        fr="Part 6 TC_E_112_CS, step 3 tool validation (StatusNotificationRequest with connectorStatus "
        "Occupied for the configured connector, Available for the others)",
    )
    security = [(frame.payload or {}).get("type") for frame in ctx.cp_calls("SecurityEventNotification")]
    ctx.check(
        "TC_E_112: the restart is reported as a SecurityEventNotification",
        any(kind in ("StartupOfTheDevice", "ResetOrReboot") for kind in security),
        f"types={security}",
        fr="Part 6 TC_E_112_CS, step 5 tool validation (SecurityEventNotificationRequest type must be "
        "StartupOfTheDevice OR ResetOrReboot)",
    )
    availability = [
        event
        for frame in ctx.cp_calls("NotifyEvent")
        for event in (frame.payload or {}).get("eventData") or []
        if (event.get("component") or {}).get("name") == "Connector"
        and (event.get("variable") or {}).get("name") == "AvailabilityState"
        and event.get("trigger") == "Delta"
    ]
    ctx.check(
        "TC_E_112: the connector availability is reported as a NotifyEvent delta",
        any(event.get("actualValue") == "Occupied" for event in availability),
        f"values={[event.get('actualValue') for event in availability]}",
        fr="Part 6 TC_E_112_CS, step 3 tool validation (NotifyEventRequest eventData[0].trigger Delta, "
        "component Connector, variable AvailabilityState, actualValue Occupied for the configured connector)",
    )
    resumed = [payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "TxResumed"]
    ctx.check(
        "TC_E_112: the transaction is resumed with the same id",
        bool(resumed)
        and (resumed[-1].get("transactionInfo") or {}).get("transactionId") == transaction_id,
        f"resumed={resumed}",
        fr="Part 6 TC_E_112_CS, step 13 tool validation (a TransactionEventRequest with eventType "
        "Updated and triggerReason TxResumed for the transaction that was running)",
    )
    ctx.check_equal(
        "TC_E_112: energy transfer is not resumed",
        ((resumed[-1].get("transactionInfo") or {}) if resumed else {}).get("chargingState"),
        "SuspendedEVSE",
        fr="Part 6 TC_E_112_CS, step 13 tool validation "
        "(transactionInfo.chargingState SuspendedEVSE on the TxResumed event)",
    )
    check_station_payloads(ctx, "tc_e_112_cs_21")


@case21(
    id="TC_E_113_CS",
    block="E",
    title="Resuming transaction after interruption - TxAllowEnergyTransferResumption is true",
    purpose=(
        "After a power cut the station picks the transaction up again and carries on charging, with the same "
        "transaction id."
    ),
    requirements="E17.FR.01, E17.FR.10, E17.FR.11, E17.FR.14",
    preconditions="TxCtrlr.ResumptionTimeout 999, TxCtrlr.AllowEnergyTransferResumption true",
    assertions=(
        "the connector is reported occupied after the restart",
        "the restart is reported as a SecurityEventNotification",
        "the transaction is resumed with the same id",
        "energy transfer is resumed",
    ),
    fault=FaultSpec(
        name="resumption_never_reported_21",
        description="Picks the transaction up after a power cut without telling the CSMS.",
        expected_case="TC_E_113_CS",
        expected_check="TC_E_113: the transaction is resumed with the same id",
        station_switch="resumption_never_reported",
    ),
    configure=_resumption_config(True),
)
async def tc_e_113_cs_21(ctx: CaseContext) -> None:
    transaction_id = await _power_loss_session(ctx, "TC_E_113")
    statuses = [payload.get("connectorStatus") for payload in ctx.payloads("StatusNotification")]
    ctx.check(
        "TC_E_113: the connector is reported occupied after the restart",
        "Occupied" in statuses,
        f"statuses={statuses}",
        fr="Part 6 TC_E_113_CS, step 3 tool validation (StatusNotificationRequest with connectorStatus "
        "Occupied for the configured connector, Available for the others)",
    )
    security = [(frame.payload or {}).get("type") for frame in ctx.cp_calls("SecurityEventNotification")]
    ctx.check(
        "TC_E_113: the restart is reported as a SecurityEventNotification",
        any(kind in ("StartupOfTheDevice", "ResetOrReboot") for kind in security),
        f"types={security}",
        fr="Part 6 TC_E_113_CS, step 5 tool validation (SecurityEventNotificationRequest type must be "
        "StartupOfTheDevice OR ResetOrReboot)",
    )
    availability = [
        event
        for frame in ctx.cp_calls("NotifyEvent")
        for event in (frame.payload or {}).get("eventData") or []
        if (event.get("component") or {}).get("name") == "Connector"
        and (event.get("variable") or {}).get("name") == "AvailabilityState"
        and event.get("trigger") == "Delta"
    ]
    ctx.check(
        "TC_E_113: the connector availability is reported as a NotifyEvent delta",
        any(event.get("actualValue") == "Occupied" for event in availability),
        f"values={[event.get('actualValue') for event in availability]}",
        fr="Part 6 TC_E_113_CS, step 3 tool validation (NotifyEventRequest eventData[0].trigger Delta, "
        "component Connector, variable AvailabilityState, actualValue Occupied for the configured connector)",
    )
    resumed = [payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "TxResumed"]
    ctx.check(
        "TC_E_113: the transaction is resumed with the same id",
        bool(resumed)
        and (resumed[-1].get("transactionInfo") or {}).get("transactionId") == transaction_id,
        f"resumed={resumed}",
        fr="Part 6 TC_E_113_CS, step 13 tool validation (a TransactionEventRequest with eventType "
        "Updated and triggerReason TxResumed for the transaction that was running)",
    )
    ctx.check_equal(
        "TC_E_113: energy transfer is resumed",
        ((resumed[-1].get("transactionInfo") or {}) if resumed else {}).get("chargingState"),
        "Charging",
        fr="Part 6 TC_E_113_CS, step 13 tool validation (the TxResumed event's "
        "transactionInfo.chargingState reports the transfer as running again)",
    )
    check_station_payloads(ctx, "tc_e_113_cs_21")


# A second deviation for TC_E_112_CS: the station restarts without the security event the
# table's step 5 requires. Registered rather than declared through the decorator, which carries
# one fault per case, because the case's own fault is about energy transfer resumption.
register(
    FaultSpec(
        name="reboot_security_event_missing_21",
        description="Restarts after a power cut without sending the SecurityEventNotification.",
        expected_case="TC_E_112_CS",
        expected_check="TC_E_112: the restart is reported as a SecurityEventNotification",
        station_switch="reboot_security_event_missing",
        protocol="2.1",
    )
)


def _resumption_config_value(timeout):
    """The station of the resumption cases, with the given TxCtrlr.ResumptionTimeout."""

    def configure(config):
        from dataclasses import replace

        return replace(config, tx_resumption_timeout=timeout, allow_energy_transfer_resumption=True)

    return configure


def _resumed_events(ctx: CaseContext) -> list[dict]:
    return [payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "TxResumed"]


def _ended_after_restart(ctx: CaseContext) -> list[dict]:
    return [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("eventType") == "Ended" and payload.get("triggerReason") == "AbnormalCondition"
    ]


@case21(
    id="TC_E_114_CS",
    block="E",
    title="Resuming transaction after interruption - Powerloss - TxResumptionTimeout absent",
    purpose=(
        "A station that does not support resumption boots normally after a power cut and never claims to have "
        "resumed the transaction."
    ),
    requirements="E17.FR.01",
    preconditions="TxCtrlr.ResumptionTimeout is absent",
    assertions=(
        "the station boots after the restart",
        "the station does not claim to have resumed the transaction",
    ),
    fault=FaultSpec(
        name="resumed_without_resumption_support_21",
        description="Claims to resume a transaction although it does not support resumption.",
        expected_case="TC_E_114_CS",
        expected_check="TC_E_114: the station does not claim to have resumed the transaction",
        station_switch="resumed_without_resumption_support",
    ),
    configure=_resumption_config_value(None),
)
async def tc_e_114_cs_21(ctx: CaseContext) -> None:
    await _power_loss_session(ctx, "TC_E_114")
    ctx.check(
        "TC_E_114: the station boots after the restart",
        any(payload.get("reason") == "PowerUp" for payload in ctx.payloads("BootNotification")),
        f"boot reasons={[payload.get('reason') for payload in ctx.payloads('BootNotification')]}",
        fr="Part 6 TC_E_114_CS, post-scenario validation (the Charging Station boots normally after "
        "the restart)",
    )
    ctx.check(
        "TC_E_114: the station does not claim to have resumed the transaction",
        not _resumed_events(ctx),
        f"resumed={_resumed_events(ctx)}",
        fr="Part 6 TC_E_114_CS, post-scenario validation (no Transaction related message with "
        "triggerReason TxResumed is sent, since resuming is not supported)",
    )
    check_station_payloads(ctx, "tc_e_114_cs_21")


@case21(
    id="TC_E_115_CS",
    block="E",
    title="Resuming transaction after interruption - Powerloss - TxResumptionTimeout = 0",
    purpose=(
        "With a resumption timeout of zero the transaction cannot be picked up after a power cut, so the station "
        "reports it ended because of the power loss."
    ),
    requirements="E17.FR.01, E17.FR.20, E17.FR.21, E18.FR.22",
    preconditions="TxCtrlr.ResumptionTimeout is 0",
    assertions=(
        "the transaction is reported ended after the restart",
        "the end names the power loss",
        "the station does not claim to have resumed it",
    ),
    fault=FaultSpec(
        name="ended_transaction_not_reported_21",
        description="Keeps a transaction that could not be resumed without telling the CSMS it ended.",
        expected_case="TC_E_115_CS",
        expected_check="TC_E_115: the transaction is reported ended after the restart",
        station_switch="ended_transaction_not_reported",
    ),
    configure=_resumption_config_value(0),
)
async def tc_e_115_cs_21(ctx: CaseContext) -> None:
    await _power_loss_session(ctx, "TC_E_115")
    ended = _ended_after_restart(ctx)
    ctx.check(
        "TC_E_115: the transaction is reported ended after the restart",
        bool(ended),
        f"triggerReasons={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_115_CS, post-scenario validation (a TransactionEventRequest with eventType "
        "Ended and triggerReason AbnormalCondition reports the transaction the power loss "
        "interrupted)",
    )
    ctx.check_equal(
        "TC_E_115: the end names the power loss",
        ((ended[-1].get("transactionInfo") or {}) if ended else {}).get("stoppedReason"),
        "PowerLoss",
        fr="Part 6 TC_E_115_CS, post-scenario validation (stoppedReason must be either PowerLoss "
        "or Reboot; this station names the power loss)",
    )
    ctx.check(
        "TC_E_115: the station does not claim to have resumed it",
        not _resumed_events(ctx),
        f"resumed={_resumed_events(ctx)}",
        fr="Part 6 TC_E_115_CS, post-scenario validation (with TxResumptionTimeout 0 the station "
        "ends the interrupted transaction rather than resuming it)",
    )
    check_station_payloads(ctx, "tc_e_115_cs_21")


@case21(
    id="TC_E_116_CS",
    block="E",
    title="Resuming transaction after interruption - Powerloss - TxResumptionTimeout expired",
    purpose=(
        "When the outage lasts longer than the resumption timeout the transaction cannot be picked up, and the "
        "station reports it ended because of the power loss."
    ),
    requirements="E17.FR.01, E17.FR.20, E17.FR.21",
    preconditions="TxCtrlr.ResumptionTimeout 1, an outage longer than that",
    assertions=(
        "the transaction is reported ended after the restart",
        "the end names the power loss",
    ),
    fault=FaultSpec(
        name="expired_transaction_resumed_21",
        description="Picks a transaction up again although the resumption timeout has passed.",
        expected_case="TC_E_116_CS",
        expected_check="TC_E_116: the transaction is reported ended after the restart",
        station_switch="ended_transaction_not_reported",
    ),
    configure=_resumption_config_value(1),
)
async def tc_e_116_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    await ctx.cp.power_loss(3.0)
    await ctx.settle(0.6)
    ended = _ended_after_restart(ctx)
    ctx.check(
        "TC_E_116: the transaction is reported ended after the restart",
        bool(ended),
        f"triggerReasons={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_116_CS, post-scenario validation (the interrupted transaction is reported "
        "ended once TxResumptionTimeout has expired)",
    )
    ctx.check_equal(
        "TC_E_116: the end names the power loss",
        ((ended[-1].get("transactionInfo") or {}) if ended else {}).get("stoppedReason"),
        "PowerLoss",
        fr="Part 6 TC_E_116_CS, post-scenario validation (stoppedReason names the power loss)",
    )
    check_station_payloads(ctx, "tc_e_116_cs_21")


@case21(
    id="TC_E_107_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CS specifies time limit",
    purpose=(
        "The CSMS puts a time limit on a running transaction, the station reports it, and when the time is up the "
        "station reports that the limit was reached and stops the energy flow."
    ),
    requirements="E16.FR.01, E16.FR.05, E16.FR.06",
    preconditions="State is EnergyTransferStarted",
    assertions=(
        "the time limit the CSMS set is reported on the transaction",
        "the changed limit is reported again",
        "the session reports the time limit being reached",
    ),
    fault=FaultSpec(
        name="transaction_limit_not_enforced_21",
        description="Ignores a time limit the CSMS put on the transaction.",
        expected_case="TC_E_107_CS",
        expected_check="TC_E_107: the session reports the time limit being reached",
        station_switch="transaction_limit_not_enforced",
    ),
    timeout=180.0,
    notes=(
        "The document sets 3600 seconds and then 20. The case keeps the second change at a few seconds so it "
        "finishes quickly; the limit itself is the CSMS's to choose, and the rule under test is that the station "
        "reports and enforces it."
    ),
)
async def tc_e_107_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # Steps 3 and 7 validate a MeterValuePeriodic event, so the station has to be reporting them.
    ctx.cp.device_model.set_value("SampledDataCtrlr", "TxUpdatedInterval", "1")
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    # The CSMS answers a TransactionEvent with the limit it wants.
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxTime": 3600}})
    await ctx.cp.suspend_evse()
    await ctx.settle(0.6)
    first = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
        and float(((payload.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxTime") or 0) == 3600
    ]
    first_limit = (first[0].get("transactionInfo") or {}).get("transactionLimit") or {} if first else {}
    ctx.check(
        "TC_E_107: the time limit the CSMS set is reported on the transaction",
        bool(first)
        and first[0].get("eventType") == "Updated"
        and "maxEnergy" not in first_limit
        and "maxCost" not in first_limit,
        f"triggerReasons={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_107_CS, step 1 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying maxTime 3600, maxEnergy and maxCost omitted)",
    )
    await ctx.settle(1.6)
    periodic = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "MeterValuePeriodic"
    ]
    ctx.check(
        "TC_E_107: the session keeps reporting meter values while the limit runs",
        bool(periodic) and periodic[-1].get("eventType") == "Updated",
        f"events={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_107_CS, step 3 tool validation (an Updated TransactionEventRequest with "
        "triggerReason MeterValuePeriodic)",
    )
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxTime": 5}})
    await ctx.cp.resume_evse()
    await ctx.settle(0.6)
    second = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
        and float(((payload.get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxTime") or 0) == 5
    ]
    second_limit = (second[0].get("transactionInfo") or {}).get("transactionLimit") or {} if second else {}
    ctx.check(
        "TC_E_107: the changed limit is reported again",
        bool(second)
        and second[0].get("eventType") == "Updated"
        and "maxEnergy" not in second_limit
        and "maxCost" not in second_limit,
        f"limits={[((payload.get('transactionInfo') or {}).get('transactionLimit')) for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_107_CS, step 5 tool validation (a further Updated LimitSet event carrying the "
        "changed maxTime with maxEnergy and maxCost omitted; the document's value is larger, this case "
        "uses 5 seconds so the limit is reached inside the run)",
    )
    await ctx.settle(1.0)
    periodic_after = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "MeterValuePeriodic"
    ]
    ctx.check(
        "TC_E_107: the session reports meter values after the change",
        len(periodic_after) > len(periodic) and periodic_after[-1].get("eventType") == "Updated",
        f"events={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_107_CS, step 7 tool validation (an Updated TransactionEventRequest with "
        "triggerReason MeterValuePeriodic after the limit changed)",
    )
    await ctx.settle(6.0)
    reached = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "TimeLimitReached"
    ]
    ctx.check(
        "TC_E_107: the session reports the time limit being reached",
        bool(reached)
        and reached[-1].get("eventType") == "Updated"
        and (reached[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        and "transactionLimit" not in (reached[-1].get("transactionInfo") or {}),
        f"reached={reached}",
        fr="Part 6 TC_E_107_CS, step 9 tool validation (an Updated TransactionEventRequest with "
        "triggerReason TimeLimitReached and chargingState SuspendedEVSE). The table also asks for "
        "transactionInfo.transactionLimit.maxTime 20 on that event; Part 2 section 1.5 has the limit sent "
        "once and not repeated, and five of the nine E16 tables ask for it omitted there, so this case "
        "asserts it omitted.",
    )
    check_station_payloads(ctx, "tc_e_107_cs_21")


@case21(
    id="TC_E_105_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CSMS specifies time limit",
    purpose=(
        "The CSMS sets a time limit on a session as it starts, the station reports it, and a later, shorter limit "
        "is reported and then enforced."
    ),
    requirements="E16.FR.02, E16.FR.05, E16.FR.06, E16.FR.08, E16.FR.09",
    preconditions="State is EVConnectedPreSession",
    assertions=(
        "the limit that came with the first event is reported",
        "the shortened limit is reported",
        "the session reports the time limit being reached",
    ),
    fault=FaultSpec(
        name="changed_transaction_limit_ignored_21",
        description="Keeps the first time limit and ignores the shorter one the CSMS sets later.",
        expected_case="TC_E_105_CS",
        expected_check="TC_E_105: the session reports the time limit being reached",
        station_switch="transaction_limit_not_enforced",
    ),
    timeout=180.0,
    notes=(
        "The document uses 3600 seconds and then 180 (errata 2026-02, 6.2.32); the case shortens the second limit "
        "to a few seconds so it finishes quickly, and the rule under test is the same."
    ),
)
async def tc_e_105_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxTime": 3600}})
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    await ctx.settle(0.6)
    started = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("eventType") == "Started"
    ]
    ctx.check(
        "TC_E_105: the Started event carries no transaction limit",
        bool(started) and "transactionLimit" not in (started[0].get("transactionInfo") or {}),
        f"started={started[:1]}",
        fr="Part 6 TC_E_105_CS, step 1 tool validation (the Started TransactionEventRequest carries no "
        "transactionInfo.transactionLimit)",
    )
    first_events = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
    ]
    first_limits = [(payload.get("transactionInfo") or {}).get("transactionLimit") or {} for payload in first_events]
    ctx.check(
        "TC_E_105: the limit that came with the first event is reported",
        any(
            abs(float(limit.get("maxTime") or 0) - 3600) <= 0.01
            and "maxEnergy" not in limit
            and "maxCost" not in limit
            and event.get("eventType") == "Updated"
            for limit, event in zip(first_limits, first_events)
        ),
        f"limits={first_limits}",
        fr="Part 6 TC_E_105_CS, step 3 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying maxTime 3600, maxEnergy and maxCost omitted)",
    )
    between = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") not in ("LimitSet", "Started")
    ]
    ctx.check(
        "TC_E_105: the limit is not repeated on the next update",
        bool(between)
        and between[-1].get("eventType") == "Updated"
        and "transactionLimit" not in (between[-1].get("transactionInfo") or {}),
        f"events={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_105_CS, step 5 tool validation (an Updated TransactionEventRequest whose "
        "transactionInfo.transactionLimit is omitted)",
    )
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxTime": 5}})
    await ctx.cp.suspend_evse()
    await ctx.settle(0.6)
    second_events = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
    ][len(first_events):]
    second_limits = [(payload.get("transactionInfo") or {}).get("transactionLimit") or {} for payload in second_events]
    ctx.check(
        "TC_E_105: the shortened limit is reported",
        any(
            abs(float(limit.get("maxTime") or 0) - 5) <= 0.01
            and "maxEnergy" not in limit
            and "maxCost" not in limit
            and event.get("eventType") == "Updated"
            for limit, event in zip(second_limits, second_events)
        ),
        f"limits={second_limits}",
        fr="Part 6 TC_E_105_CS, step 7 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying the shortened maxTime, maxEnergy and maxCost omitted; the "
        "document's value is 180 seconds and this case uses 5 so the limit is reached inside the run)",
    )
    await ctx.settle(1.0)
    after_second = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") not in ("LimitSet", "Started")
    ]
    ctx.check(
        "TC_E_105: the shortened limit is not repeated on the next update",
        bool(after_second)
        and after_second[-1].get("eventType") == "Updated"
        and "transactionLimit" not in (after_second[-1].get("transactionInfo") or {}),
        f"events={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_105_CS, step 9 tool validation (an Updated TransactionEventRequest whose "
        "transactionInfo.transactionLimit is omitted)",
    )
    await ctx.settle(6.0)
    reached = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "TimeLimitReached"
    ]
    ctx.check(
        "TC_E_105: the session reports the time limit being reached",
        bool(reached)
        and reached[-1].get("eventType") == "Updated"
        and (reached[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        and "transactionLimit" not in (reached[-1].get("transactionInfo") or {}),
        f"triggerReasons={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_105_CS, step 11 tool validation (an Updated TransactionEventRequest with "
        "triggerReason TimeLimitReached, transactionInfo.transactionLimit omitted and chargingState "
        "SuspendedEVSE; the errata of 2026-02, 6.2.32, corrected this step's triggerReason from "
        "EnergyLimitReached to TimeLimitReached, which is what the case asserts)",
    )
    check_station_payloads(ctx, "tc_e_105_cs_21")


@case21(
    id="TC_E_106_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CS specifies energy limit",
    purpose=(
        "The station reports the energy limit the CSMS puts on a session, and when the session reaches it the "
        "station reports the limit being reached and stops the energy flow."
    ),
    requirements="E16.FR.01, E16.FR.05, E16.FR.06",
    preconditions="State is EnergyTransferStarted",
    assertions=(
        "the energy limit the CSMS set is reported on the transaction",
        "the shortened energy limit is reported",
        "the session reports the energy limit being reached",
    ),
    fault=FaultSpec(
        name="energy_limit_not_enforced_21",
        description="Ignores an energy limit the CSMS put on the transaction.",
        expected_case="TC_E_106_CS",
        expected_check="TC_E_106: the session reports the energy limit being reached",
        station_switch="transaction_limit_not_enforced",
    ),
    timeout=180.0,
    notes=(
        "The document sets 20 kWh and then 2 kWh, which at the station's power would take minutes of real time; "
        "the case keeps the first limit as the document has it and shortens the second to a few watt hours, so the "
        "rule under test is the same and the case finishes in seconds."
    ),
)
async def tc_e_106_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.cp.device_model.set_value("SampledDataCtrlr", "TxUpdatedInterval", "1")
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxEnergy": 20000}})
    await ctx.cp.suspend_evse()
    await ctx.settle(0.8)
    def _limit_event(wanted: float) -> dict | None:
        for payload in ctx.payloads("TransactionEvent"):
            limit = (payload.get("transactionInfo") or {}).get("transactionLimit") or {}
            if abs(float(limit.get("maxEnergy") or 0) - wanted) <= 0.01:
                return limit
        return None

    first_limit = _limit_event(20000)
    ctx.check(
        "TC_E_106: the energy limit the CSMS set is reported on the transaction",
        # The section's tool validation has three parts, and the check asserts all three: the
        # value the CSMS set, and the two other limits omitted. Asserting only the value let a
        # station repeat a stale maxTime pass a check whose own text says it must be absent.
        first_limit is not None
        and "maxTime" not in first_limit
        and "maxCost" not in first_limit,
        f"limit={first_limit}",
        fr="Part 6 TC_E_106_CS, step 1 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet or MeterValuePeriodic carrying maxEnergy 20000, maxTime and maxCost "
        "omitted)",
    )
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxEnergy": 30}})
    await ctx.cp.resume_evse()
    await ctx.settle(0.8)
    second_limit = _limit_event(30)
    ctx.check(
        "TC_E_106: the shortened energy limit is reported",
        second_limit is not None and "maxTime" not in second_limit and "maxCost" not in second_limit,
        f"limit={second_limit}",
        fr="Part 6 TC_E_106_CS, step 5 tool validation (a LimitSet or MeterValuePeriodic event "
        "carries the changed energy limit; the document's value is larger, this case uses 30 Wh so "
        "the limit is reached inside the run)",
    )
    await ctx.settle(8.0)
    reached = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "EnergyLimitReached"
    ]
    ctx.check(
        "TC_E_106: the session reports the energy limit being reached",
        bool(reached)
        and (reached[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        and "transactionLimit" not in (reached[-1].get("transactionInfo") or {}),
        f"reached={reached}",
        fr="Part 6 TC_E_106_CS, the tool validation that follows step 5 (a TransactionEventRequest "
        "with triggerReason EnergyLimitReached once the energy limit is spent). The table's step 9 "
        "also asks for transactionLimit.maxEnergy 2000 on that event; Part 2 section 1.5 has the limit "
        "sent once and not repeated, and five of the nine E16 tables (TC_E_101 to TC_E_105) ask for it "
        "omitted here, so this case asserts it omitted.",
    )
    check_station_payloads(ctx, "tc_e_106_cs_21")


@case21(
    id="TC_E_101_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CSMS calculates costs and CS specifies limit",
    purpose=(
        "A cost limit is entered at the station and the CSMS reports the running cost: the station reports the "
        "limit, keeps charging while the cost is below it, and suspends the session when the cost reaches it."
    ),
    requirements="E16.FR.03, E16.FR.05, E16.FR.06, E16.FR.08, E16.FR.11",
    preconditions="no local cost calculation, TxCtrlr.SupportedLimits contains maxCost, State is EnergyTransferStarted",
    assertions=(
        "the cost limit is reported on the transaction",
        "the session keeps going while the cost is below the limit",
        "the session reports the cost limit being reached",
    ),
    fault=FaultSpec(
        name="cost_limit_ignored_21",
        description="Keeps charging past the cost limit the station was given.",
        expected_case="TC_E_101_CS",
        expected_check="TC_E_101: the session reports the cost limit being reached",
        station_switch="cost_limit_ignored",
    ),
)
async def tc_e_101_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    model = ctx.cp.device_model
    model.set_value("TariffCostCtrlr", "Enabled", "false", instance="Cost")
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    transaction = ctx.cp.transaction
    if transaction is None:
        raise CaseAborted("no running transaction to limit")
    ctx.cp.set_transaction_limit(45.30)
    await ctx.settle(0.6)
    limit_events = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "LimitSet"
    ]
    ctx.check(
        "TC_E_101: the cost limit is reported on the transaction",
        bool(limit_events)
        and limit_events[-1].get("eventType") == "Updated"
        and abs(
            float(((limit_events[-1].get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0)
            - 45.30
        )
        <= 0.01
        and "maxTime" not in ((limit_events[-1].get("transactionInfo") or {}).get("transactionLimit") or {})
        and "maxEnergy" not in ((limit_events[-1].get("transactionInfo") or {}).get("transactionLimit") or {}),
        f"limit events={limit_events}",
        fr="Part 6 TC_E_101_CS, step 1 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying transactionLimit.maxCost 45.30 and neither maxEnergy nor "
        "maxTime)",
    )
    await ctx.send(
        "CostUpdated", {"totalCost": 44.30, "transactionId": transaction.transaction_id}
    )
    await ctx.settle(0.4)
    await ctx.cp.suspend_evse()
    await ctx.settle(0.5)
    between = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") not in ("LimitSet", "Started")
        and "transactionLimit" not in (payload.get("transactionInfo") or {})
    ]
    ctx.check(
        "TC_E_101: the session keeps going while the cost is below the limit",
        bool(between)
        and not [p for p in ctx.payloads("TransactionEvent") if p.get("triggerReason") == "CostLimitReached"],
        f"events={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_101_CS, step 5 tool validation (an Updated TransactionEventRequest whose "
        "triggerReason is not LimitSet and whose transactionInfo carries no transactionLimit)",
    )
    await ctx.cp.resume_evse()
    await ctx.settle(0.3)
    await ctx.send(
        "CostUpdated", {"totalCost": 45.30, "transactionId": transaction.transaction_id}
    )
    await ctx.settle(0.6)
    reached = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "CostLimitReached"
    ]
    ctx.check(
        "TC_E_101: the session reports the cost limit being reached",
        bool(reached)
        and (reached[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        and "transactionLimit" not in (reached[-1].get("transactionInfo") or {}),
        f"reached={reached}",
        fr="Part 6 TC_E_101_CS, step 9 tool validation (an Updated TransactionEventRequest with "
        "triggerReason CostLimitReached, no transactionLimit, and chargingState SuspendedEVSE)",
    )
    check_station_payloads(ctx, "tc_e_101_cs_21")


@case21(
    id="TC_E_108_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CS calculates costs and specifies limit",
    purpose=(
        "The station prices the session itself and holds a cost limit entered at the station: it reports the "
        "running cost below the limit, then reports the limit being reached and stops the energy flow."
    ),
    requirements="E16.FR.03, E16.FR.05, E16.FR.06",
    preconditions="local cost calculation with RunningCost, TxCtrlr.SupportedLimits contains maxCost",
    assertions=(
        "the running cost is reported without a limit",
        "the cost limit is reported on the transaction",
        "the running cost stays below the limit until it is reached",
        "the session reports the cost limit being reached",
    ),
    fault=FaultSpec(
        name="local_cost_limit_ignored_21",
        description="Keeps charging past a cost limit the station holds while pricing the session itself.",
        expected_case="TC_E_108_CS",
        expected_check="TC_E_108: the session reports the cost limit being reached",
        station_switch="cost_limit_ignored",
    ),
    timeout=180.0,
    notes=(
        "The document runs the session at 1.00 per minute against a limit of 2.00, which needs two minutes; the "
        "case keeps the price and shortens the limit so the same rule is reached in seconds.",
        "Part 6 step 10 also requires transactionInfo.transactionLimit.maxCost 2.00 on the CostLimitReached "
        "event, which Part 2 contradicts: section 1.5 'Clarification for optional fields in "
        "TransactionEventRequest' lists transactionInfo.transactionLimits among the fields that 'should only "
        "be sent once and should not be repeated in every TransactionEventRequest', and its entry says "
        "'(E16.FR.02, E16.FR.03, E16.FR.10, C17.FR.03, C18.FR.06) When CSMS or Charging Station provide a "
        "limit in time, energy, SoC or cost, then this must be included once in the transactionInfo "
        "element.' E16.FR.03 sends the limit once in the LimitSet confirmation and E16.FR.05 asks for the "
        "CostLimitReached event without it, which is what TC_E_101_CS step 9 also requires. Part 2 outranks "
        "Part 6, so step 10's transactionLimit line is a defect in the test case and the case asserts "
        "neither side of it. Every other line of step 10 is asserted.",
    ),
)
async def tc_e_108_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    model = ctx.cp.device_model
    model.set_value("TariffCostCtrlr", "Enabled", "true", instance="RunningCost")
    model.set_value("TariffCostCtrlr", "Interval", "1", instance="Cost")
    model.set_value("SampledDataCtrlr", "TxUpdatedInterval", "0")
    answer = await ctx.send(
        "SetDefaultTariff",
        {
            "evseId": 0,
            "tariff": {
                "tariffId": "Test System1",
                "currency": "EUR",
                "chargingTime": {
                    "prices": [{"priceMinute": 1.0}],
                    "taxRates": [{"type": "No Tax", "tax": 0.0}],
                },
                "idleTime": {
                    "prices": [{"priceMinute": 1.0}],
                    "taxRates": [{"type": "No Tax", "tax": 0.0}],
                },
            },
        },
    )
    ctx.check_equal(
        "TC_E_108: the default tariff is accepted",
        answer.get("status"),
        "Accepted",
        fr="Part 6 TC_E_108_CS, step 2 tool validation (SetDefaultTariffResponse status must be "
        "Accepted)",
    )
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    transaction = ctx.cp.transaction
    if transaction is None:
        raise CaseAborted("no running transaction to limit")
    # The running-cost report is the station's own periodic message; a 2.5 s window read the list
    # before the first one had arrived whenever the run was busy. Collect in slices until the
    # report with no transactionLimit is in, with a bound generous against the interval.
    waited = 0.0
    while waited < 15.0:
        await ctx.collect(["TransactionEvent"], 1.0)
        waited += 1.0
        if any(
            payload.get("triggerReason") == "RunningCost"
            and "transactionLimit" not in (payload.get("transactionInfo") or {})
            for payload in ctx.payloads("TransactionEvent")
        ):
            break
    running = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "RunningCost" and "transactionLimit" not in (payload.get("transactionInfo") or {})
    ]
    ctx.check(
        "TC_E_108: the running cost is reported without a limit",
        bool(running)
        and ((running[0].get("costDetails") or {}).get("totalCost") or {}).get("typeOfCost") == "NormalCost"
        and ((running[0].get("costDetails") or {}).get("totalCost") or {}).get("currency") == "EUR",
        f"running={running[:1]}",
        fr="Part 6 TC_E_108_CS, step 4 tool validation (triggerReason RunningCost with no "
        "transactionLimit, costDetails currency EUR and typeOfCost NormalCost)",
    )
    ctx.cp.set_transaction_limit(0.10)
    # The station reports the limit on its next TransactionEvent; wait for that event.
    await ctx.wait_until(
        lambda: any(
            payload.get("triggerReason") == "LimitSet"
            for payload in ctx.payloads("TransactionEvent")
        ),
        timeout=10.0,
    )
    limits = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "LimitSet"
    ]
    ctx.check(
        "TC_E_108: the cost limit is reported on the transaction",
        bool(limits)
        and limits[-1].get("eventType") == "Updated"
        and "maxEnergy" not in ((limits[-1].get("transactionInfo") or {}).get("transactionLimit") or {})
        and "maxTime" not in ((limits[-1].get("transactionInfo") or {}).get("transactionLimit") or {})
        and abs(float(((limits[-1].get("transactionInfo") or {}).get("transactionLimit") or {}).get("maxCost") or 0) - 0.10)
        <= 0.01,
        f"limit events={limits}",
        fr="Part 6 TC_E_108_CS, step 6 tool validation (triggerReason LimitSet with maxCost 2.00 in "
        "the document; this case sets 0.10 so the limit is reached inside the run)",
    )
    await ctx.collect(["TransactionEvent"], 12.0)
    running_events = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "RunningCost"
    ]
    totals = [
        float((((payload.get("costDetails") or {}).get("totalCost") or {}).get("total") or {}).get("exclTax") or 0)
        for payload in running_events
    ]
    below = [
        payload
        for payload in running_events
        if 0.0
        < float(
            (((payload.get("costDetails") or {}).get("totalCost") or {}).get("total") or {}).get("exclTax") or 0
        )
        < 0.10
    ]
    ctx.check(
        "TC_E_108: the running cost stays below the limit until it is reached",
        bool(below)
        and ((below[0].get("costDetails") or {}).get("totalCost") or {}).get("currency") == "EUR"
        and ((below[0].get("costDetails") or {}).get("totalCost") or {}).get("typeOfCost") == "NormalCost",
        f"running totals={totals}",
        fr="Part 6 TC_E_108_CS, step 8 tool validation (a RunningCost event whose total exclTax and "
        "inclTax are below the limit, with currency EUR and typeOfCost NormalCost)",
    )
    reached = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "CostLimitReached"
    ]
    ctx.check(
        "TC_E_108: the session reports the cost limit being reached",
        bool(reached) and (reached[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE",
        f"reached={reached}",
        fr="Part 6 TC_E_108_CS, the tool validation that follows step 8 (a TransactionEventRequest "
        "with triggerReason CostLimitReached and chargingState SuspendedEVSE)",
    )
    check_station_payloads(ctx, "tc_e_108_cs_21")


@case21(
    id="TC_E_102_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CSMS and CS both specify limits",
    purpose=(
        "The CSMS puts a limit on the session and a lower one is entered at the station: the station reports the "
        "lower limit, and refuses to report one above what the CSMS set."
    ),
    requirements="E16.FR.02, E16.FR.03, E16.FR.04, E16.FR.05, E16.FR.06, E16.FR.08",
    preconditions="State is Authorized, EVConnectedPreSession",
    assertions=(
        "the limit the CSMS set is reported on the transaction",
        "a lower limit entered at the station is reported",
        "a limit above the CSMS limit is not reported",
    ),
    fault=FaultSpec(
        name="limit_above_csms_limit_accepted_21",
        description="Reports a limit higher than the one the CSMS set.",
        expected_case="TC_E_102_CS",
        expected_check="TC_E_102: a limit above the CSMS limit is not reported",
        station_switch="limit_above_csms_limit_accepted",
    ),
)
async def tc_e_102_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.set_default(
        "TransactionEvent", {"transactionLimit": {"maxEnergy": 20000, "maxTime": 3600}}
    )
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    await ctx.settle(0.6)

    def reported() -> list[dict]:
        return [
            payload.get("transactionInfo", {}).get("transactionLimit") or {}
            for payload in ctx.payloads("TransactionEvent")
            if payload.get("triggerReason") == "LimitSet"
        ]

    ctx.check(
        "TC_E_102: the limit the CSMS set is reported on the transaction",
        any(
            abs(float(limit.get("maxEnergy") or 0) - 20000) <= 0.01 and abs(float(limit.get("maxTime") or 0) - 3600) <= 0.01
            for limit in reported()
        ),
        f"limits={reported()}",
        fr="Part 6 TC_E_102_CS, step 3 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying maxEnergy 20000 and maxTime 3600, maxCost omitted)",
    )
    ctx.cp.set_transaction_limit(max_energy=10000)
    await ctx.settle(0.6)
    ctx.check(
        "TC_E_102: a lower limit entered at the station is reported",
        any(
            abs(float(limit.get("maxEnergy") or 0) - 10000) <= 0.01 and abs(float(limit.get("maxTime") or 0) - 3600) <= 0.01
            for limit in reported()
        ),
        f"limits={reported()}",
        fr="Part 6 TC_E_102_CS, step 9 tool validation (a LimitSet event carrying maxEnergy 10000 "
        "with the CSMS maxTime 3600)",
    )
    ctx.cp.set_transaction_limit(max_energy=40000)
    await ctx.settle(0.6)
    ctx.check(
        "TC_E_102: a limit above the CSMS limit is not reported",
        all(float(limit.get("maxEnergy") or 0) <= 20000 for limit in reported()),
        f"limits={reported()}",
        fr="Part 6 TC_E_102_CS, step 11 tool validation (if a LimitSet event is sent, its maxEnergy "
        "must be 20000: a limit above the CSMS's is not reported)",
    )
    check_station_payloads(ctx, "tc_e_102_cs_21")


@case21(
    id="TC_E_104_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CSMS calculates costs and specifies limit",
    purpose=(
        "The CSMS answers the transaction events with the running cost and sets a cost limit: the station reports "
        "the limit, keeps charging below it, and suspends the session when the reported cost passes it."
    ),
    requirements="E16.FR.02, E16.FR.05, E16.FR.06, E16.FR.07, E16.FR.08, E16.FR.11",
    preconditions="no local cost calculation, the CSMS reports the cost in its transaction event responses",
    assertions=(
        "the cost limit the CSMS set is reported on the transaction",
        "the session keeps going while the reported cost is below the limit",
        "the session reports the cost limit being reached",
    ),
    fault=FaultSpec(
        name="reported_cost_not_counted_21",
        description="Ignores the running cost the CSMS reports when deciding whether the limit is reached.",
        expected_case="TC_E_104_CS",
        expected_check="TC_E_104: the session reports the cost limit being reached",
        station_switch="cost_limit_ignored",
    ),
)
async def tc_e_104_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.cp.device_model.set_value("TariffCostCtrlr", "Enabled", "false", instance="Cost")
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxCost": 99.13}})
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    await ctx.settle(0.6)
    limit_events = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
    ]
    limits = [payload.get("transactionInfo", {}).get("transactionLimit") or {} for payload in limit_events]
    ctx.check(
        "TC_E_104: the cost limit the CSMS set is reported on the transaction",
        any(
            abs(float(limit.get("maxCost") or 0) - 99.13) <= 0.01
            and "maxEnergy" not in limit
            and "maxTime" not in limit
            and event.get("eventType") == "Updated"
            for limit, event in zip(limits, limit_events)
        ),
        f"limits={limits}",
        fr="Part 6 TC_E_104_CS, step 3 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying maxCost 99.13, maxEnergy and maxTime omitted)",
    )
    ctx.csms.set_default("TransactionEvent", {"totalCost": 50.34})
    await ctx.cp.suspend_evse()
    await ctx.settle(0.5)
    updates = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") not in ("LimitSet", "Started")
    ]
    ctx.check(
        "TC_E_104: the session keeps going while the reported cost is below the limit",
        not [payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "CostLimitReached"]
        and bool(updates)
        and updates[-1].get("eventType") == "Updated"
        and "transactionLimit" not in (updates[-1].get("transactionInfo") or {}),
        f"events={[payload.get('triggerReason') for payload in ctx.payloads('TransactionEvent')]}",
        fr="Part 6 TC_E_104_CS, step 5 tool validation (an Updated TransactionEventRequest whose "
        "transactionInfo carries no transactionLimit while the cost stays below the limit)",
    )
    await ctx.cp.resume_evse()
    await ctx.settle(0.3)
    ctx.csms.set_default("TransactionEvent", {"totalCost": 120.34})
    await ctx.cp.suspend_evse()
    await ctx.settle(0.6)
    reached = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "CostLimitReached"
    ]
    ctx.check(
        "TC_E_104: the session reports the cost limit being reached",
        bool(reached)
        and (reached[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        and "transactionLimit" not in (reached[-1].get("transactionInfo") or {}),
        f"reached={reached}",
        fr="Part 6 TC_E_104_CS, step 7 tool validation (triggerReason CostLimitReached, no "
        "transactionLimit, chargingState SuspendedEVSE)",
    )
    check_station_payloads(ctx, "tc_e_104_cs_21")


@case21(
    id="TC_E_103_CS",
    block="E",
    title="Transactions with fixed cost, energy or time - CS calculates costs and CSMS specifies limit",
    purpose=(
        "The station prices the session itself while the CSMS sets a cost limit: it reports the limit, reports the "
        "running cost, and suspends the session when its own cost reaches the limit."
    ),
    requirements="E16.FR.02, E16.FR.05, E16.FR.06, E16.FR.08, E16.FR.11",
    preconditions="local cost calculation with RunningCost, the CSMS sets a cost limit",
    assertions=(
        "the cost limit the CSMS set is reported on the transaction",
        "the running cost is reported below the limit",
        "the session reports the cost limit being reached",
        "the final report carries the cost of the session",
    ),
    fault=FaultSpec(
        name="local_cost_limit_from_csms_ignored_21",
        description="Prices the session itself and ignores the cost limit the CSMS set.",
        expected_case="TC_E_103_CS",
        expected_check="TC_E_103: the session reports the cost limit being reached",
        station_switch="cost_limit_ignored",
    ),
    timeout=180.0,
    notes=(
        "The errata of 2026-02, 6.2.31, corrected the final event's triggerReason from EnergyLimitReached to "
        "CostLimitReached, so the case asserts what the corrected document says. The same errata moved "
        "transactionLimit.maxCost 120.00 into the reusable state's first TransactionEventResponse and out of the "
        "later step. The document's 120.00 limit at 1.00 per second would need two minutes, so the case uses a "
        "limit of a few cents and keeps the same rule."
    ),
)
async def tc_e_103_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    model = ctx.cp.device_model
    model.set_value("TariffCostCtrlr", "Enabled", "true", instance="RunningCost")
    model.set_value("TariffCostCtrlr", "Interval", "1", instance="Cost")
    model.set_value("SampledDataCtrlr", "TxUpdatedInterval", "0")
    await ctx.send(
        "SetDefaultTariff",
        {
            "evseId": 0,
            "tariff": {
                "tariffId": "Tariff1",
                "currency": "EUR",
                "chargingTime": {
                    "prices": [{"priceMinute": 1.0}],
                    "taxRates": [{"type": "MyTax1", "tax": 0.0}],
                },
                "idleTime": {
                    "prices": [{"priceMinute": 1.0}],
                    "taxRates": [{"type": "MyTax2", "tax": 0.0}],
                },
            },
        },
    )
    ctx.csms.override_next("TransactionEvent", {"transactionLimit": {"maxCost": 0.20}})
    await common.ev_connected_pre_session(ctx)
    await common.energy_transfer_started(ctx)
    await ctx.settle(0.6)
    limit_events = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "LimitSet"
    ]
    limits = [payload.get("transactionInfo", {}).get("transactionLimit") or {} for payload in limit_events]
    ctx.check(
        "TC_E_103: the cost limit the CSMS set is reported on the transaction",
        any(
            abs(float(limit.get("maxCost") or 0) - 0.20) <= 0.01
            and "maxEnergy" not in limit
            and "maxTime" not in limit
            and event.get("eventType") == "Updated"
            for limit, event in zip(limits, limit_events)
        ),
        f"limits={limits}",
        fr="Part 6 TC_E_103_CS, step 4 tool validation (an Updated TransactionEventRequest with "
        "triggerReason LimitSet carrying maxCost 0.20, maxEnergy and maxTime omitted)",
    )
    # The tariff prices a minute, so reaching a 0.20 limit takes about twelve seconds of charging.
    # A single twelve-second window read the session before the station had got there whenever the
    # run was busy: the full suite at concurrency 8 reported no CostLimitReached at all, and the two
    # checks below failed on a case that passes alone. The case now collects until the event it is
    # waiting for arrives, with a bound that is still generous against the twelve seconds.
    waited = 0.0
    while waited < 40.0:
        await ctx.collect(["TransactionEvent"], 1.0)
        waited += 1.0
        if any(
            payload.get("triggerReason") == "CostLimitReached"
            for payload in ctx.payloads("TransactionEvent")
        ):
            break
    running_events = [
        payload
        for payload in ctx.payloads("TransactionEvent")
        if payload.get("triggerReason") == "RunningCost"
    ]
    totals = [
        float((((payload.get("costDetails") or {}).get("totalCost") or {}).get("total") or {}).get("exclTax") or 0)
        for payload in running_events
    ]
    ctx.check(
        "TC_E_103: the running cost is reported below the limit",
        any(0.0 < value < 0.20 for value in totals)
        and bool(running_events)
        and all("transactionLimit" not in (event.get("transactionInfo") or {}) for event in running_events)
        and running_events[-1].get("eventType") == "Updated",
        f"running totals={totals}",
        fr="Part 6 TC_E_103_CS, step 6 tool validation (an Updated TransactionEventRequest whose "
        "transactionInfo carries no transactionLimit while the cost is below the limit)",
    )
    reached = [
        payload for payload in ctx.payloads("TransactionEvent") if payload.get("triggerReason") == "CostLimitReached"
    ]
    ctx.check(
        "TC_E_103: the session reports the cost limit being reached",
        bool(reached)
        and (reached[-1].get("transactionInfo") or {}).get("chargingState") == "SuspendedEVSE"
        and "transactionLimit" not in (reached[-1].get("transactionInfo") or {})
        and reached[-1].get("eventType") == "Updated",
        f"reached={reached}",
        fr="Part 6 TC_E_103_CS, step 8 tool validation (triggerReason CostLimitReached with no "
        "transactionLimit and chargingState SuspendedEVSE)",
    )
    final_cost = ((reached[-1].get("costDetails") or {}).get("totalCost") or {}) if reached else {}
    ctx.check(
        "TC_E_103: the final report carries the cost of the session",
        bool(reached)
        and final_cost.get("currency") == "EUR"
        and final_cost.get("typeOfCost") == "NormalCost"
        and (final_cost.get("total") or {}).get("exclTax") is not None
        and (final_cost.get("total") or {}).get("inclTax") is not None
        and [rate.get("type") for rate in ((final_cost.get("chargingTime") or {}).get("taxRates") or [])] == ["MyTax1"]
        and [rate.get("type") for rate in ((final_cost.get("idleTime") or {}).get("taxRates") or [])] == ["MyTax2"],
        f"cost details={reached[-1].get('costDetails') if reached else None}",
        fr="Part 6 TC_E_103_CS, step 8 tool validation (costDetails.totalCost.currency EUR and "
        "costDetails.totalCost.typeOfCost NormalCost)",
    )
    check_station_payloads(ctx, "tc_e_103_cs_21")


@case21(
    id="TC_F_100_CS",
    block="F",
    title="Trigger message - CustomTrigger",
    purpose=(
        "The station reports the custom triggers it serves, serves the one the CSMS asks for, and refuses a custom "
        "trigger it never reported."
    ),
    requirements="F06.FR.04, F06.FR.10, F06.FR.18, F06.FR.19",
    preconditions="the station reports at least one custom trigger",
    assertions=(
        "the station reports the custom triggers it serves",
        "a custom trigger it reported is served",
        "a custom trigger it never reported is refused",
    ),
    fault=FaultSpec(
        name="custom_trigger_unknown_accepted_21",
        description="Accepts a custom trigger it never reported.",
        expected_case="TC_F_100_CS",
        expected_check="TC_F_100: a custom trigger it never reported is refused",
        station_switch="custom_trigger_unknown_accepted",
    ),
)
async def tc_f_100_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    answer = await ctx.send(
        "GetVariables",
        {
            "getVariableData": [
                {"component": {"name": "CustomizationCtrlr"}, "variable": {"name": "CustomTriggers"}}
            ]
        },
    )
    result = (answer.get("getVariableResult") or [{}])[0]
    offered = str(result.get("attributeValue") or "")
    ctx.check(
        "TC_F_100: the station reports the custom triggers it serves",
        (result.get("component") or {}).get("name") == "CustomizationCtrlr"
        and (result.get("variable") or {}).get("name") == "CustomTriggers"
        and bool(offered.strip()),
        f"result={result}",
        fr="Part 6 TC_F_100_CS, step 2 tool validation (getVariableResult[0] names "
        "CustomizationCtrlr.CustomTriggers with its attributeValue not omitted)",
    )
    first = offered.split(",")[0].strip()
    served = await ctx.send(
        "TriggerMessage", {"requestedMessage": "CustomTrigger", "customTrigger": first}
    )
    ctx.check_equal(
        "TC_F_100: a custom trigger it reported is served",
        served.get("status"),
        "Accepted",
        fr="Part 6 TC_F_100_CS, step 4 tool validation (TriggerMessageResponse status must be "
        "Accepted for a custom trigger the station reported)",
    )
    await ctx.settle(0.4)
    unknown = await ctx.send(
        "TriggerMessage", {"requestedMessage": "CustomTrigger", "customTrigger": "not-a-trigger-9f3a"}
    )
    ctx.check_equal(
        "TC_F_100: a custom trigger it never reported is refused",
        unknown.get("status"),
        "NotImplemented",
        fr="Part 6 TC_F_100_CS, step 6 tool validation (the station refuses a custom trigger it "
        "never reported)",
    )
    check_station_payloads(ctx, "tc_f_100_cs_21")


async def _display_held(ctx: CaseContext) -> dict[int, dict]:
    """What the station says it holds, read the way this run can read it.

    The suite's own station keeps its display memory in an attribute; a station reached over
    the wire is asked with GetDisplayMessages and answers with NotifyDisplayMessages. The
    o_display block already reads it both ways for this reason, so the read lives there
    rather than a second copy here.
    """
    return await _o_display._held(ctx)


@case21(
    id="TC_O_101_CS",
    block="O",
    title="Set Display Message - Language preference of the EV Driver",
    purpose=(
        "The driver's language comes with the authorization, and a message that carries a translation is shown in "
        "that language rather than the default one."
    ),
    requirements="C01.FR.08, O01.FR.08, O01.FR.09",
    preconditions="the CSMS answers the authorization with the driver's language",
    assertions=(
        "the station takes the driver's language from the authorization",
        "the message is shown in the driver's language",
    ),
    fault=FaultSpec(
        name="display_language_preference_ignored_21",
        description="Shows the default message text although the driver's language is known and translated.",
        expected_case="TC_O_101_CS",
        expected_check="TC_O_101: the message is shown in the driver's language",
        station_switch="display_language_preference_ignored",
    ),
    notes=(
        "The document checks the display by visual inspection. The case checks the station's own display state "
        "instead, which is the same fact without a human looking at a screen."
    ),
)
async def tc_o_101_cs_21(ctx: CaseContext) -> None:
    await common.booted(ctx)
    ctx.csms.set_default(
        "Authorize", {"idTokenInfo": {"status": "Accepted", "language1": "de"}}
    )
    await ctx.cp.present_token(ctx.cp.cfg.valid_id_token)
    await ctx.settle(0.3)
    if not hasattr(ctx.cp, "driver_language"):
        ctx.skip(
            "the driver's language is state the station keeps to itself: a real station would "
            "have to report the language it took from the authorization - a GetVariables read "
            "or an event carrying it - before this case can check that it took it"
        )
    ctx.check_equal(
        "TC_O_101: the station takes the driver's language from the authorization",
        ctx.cp.driver_language.get(ctx.cp._key()),
        "de",
        fr="Part 6 TC_O_101_CS, step 1 tool validation (the AuthorizeRequest names the configured "
        "idToken, whose language is the driver's)",
    )
    answer = await ctx.send(
        "SetDisplayMessage",
        {
            "message": {
                "id": 101,
                "priority": "InFront",
                "message": {"language": "en", "format": "ASCII", "content": "DefaultContent"},
                "messageExtra": [{"language": "de", "format": "ASCII", "content": "ContentInCustomerLanguage1"}],
            }
        },
    )
    ctx.check_equal(
        "TC_O_101: the message is accepted",
        answer.get("status"),
        "Accepted",
        fr="Part 6 TC_O_101_CS, step 4 (the SetDisplayMessageResponse accepts the message)",
    )
    held = await _display_held(ctx)
    stored = held.get(101) or {}
    carried = stored.get("message") or {}
    content = (carried[0] if isinstance(carried, list) else carried).get("content")
    ctx.check_equal(
        "TC_O_101: the message is shown in the driver's language",
        content,
        "ContentInCustomerLanguage1",
        fr="Part 6 TC_O_101_CS, step 4 tool validation (the message content in the driver's language, "
        "ContentInCustomerLanguage1, is what the display shows)",
    )
    check_station_payloads(ctx, "tc_o_101_cs_21")
