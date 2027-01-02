"""OCPP 2.1 mandatory Core cases that the 2.0.1 Edition 4 list already carries.

Every case here has the same use case id, the same requirement list and the same tool
validations in both documents, so each 2.1 case runs the 2.0.1 body. A fault name is per
case, so each 2.1 case owns one whose station switch is the 2.0.1 switch: the two cases are
the same defect seen from each document.
"""

from __future__ import annotations

from dataclasses import replace

from ..case import CaseContext
from ..case import CASES as _CASES
from ..faults import FaultSpec
from ..cases import (
    e_transactions as e_transactions,
    f_remote_control as f_remote_control,
    g_availability as g_availability,
    j_meter_values as j_meter_values,
    l_firmware as l_firmware,
    m_certificates as m_certificates,
    n_diagnostics as n_diagnostics,
    p_data_transfer as p_data_transfer,
)
from . import case21
from ._schema_checks import check_station_payloads


def _two_connectors_one_evse(config):
    """An EVSE with two connectors, which is what the G_11 post-scenario validation is about."""
    return replace(config, connectors=((1, 1), (1, 2)))

#: The 2.0.1 case each 2.1 case here runs; its configure belongs to the case, not the body.
_TWINS = {case.id: case for case in _CASES}


@case21(
    id='TC_E_41_CS',
    title='Retry sending transaction message when failed - Max retry count reached',
    block='E',
    purpose='An unanswered TransactionEvent is retried MessageAttemptsTransactionEvent times, then dropped.',
    requirements="E13.FR.01, E13.FR.02, E13.FR.03, E13.FR.04",
    preconditions='State is Authorized, EVConnectedPreSession',
    assertions=(
        'the station sends the message 3 time(s)',
    ),
    fault=FaultSpec(
        name='no_transaction_retry_21',
        description='Sends a TransactionEvent only once.',
        expected_case='TC_E_41_CS',
        expected_check='the station sends the message 3 time(s)',
        station_switch='no_transaction_retry',
    ),
)
async def tc_e_41_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_41_cs(ctx)
    check_station_payloads(ctx, "tc_e_41_cs_21")

@case21(
    id='TC_E_42_CS',
    title='Retry sending transaction message when failed - Success before the max retry count',
    block='E',
    purpose='A TransactionEvent answered on the second attempt is not retried further.',
    requirements="E13.FR.01, E13.FR.02, E13.FR.03",
    preconditions='State is Authorized, EVConnectedPreSession',
    assertions=(
        'the station stops after 2 transmission(s)',
    ),
    fault=FaultSpec(
        name='retry_ignores_success_21',
        description='Keeps retrying a TransactionEvent that was already answered.',
        expected_case='TC_E_42_CS',
        expected_check='the station stops after 2 transmission(s)',
        station_switch='retry_ignores_success',
    ),
)
async def tc_e_42_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_42_cs(ctx)
    check_station_payloads(ctx, "tc_e_42_cs_21")

@case21(
    id='TC_E_50_CS',
    title='Retry sending transaction message when failed - Max retry count reached - CallError',
    block='E',
    purpose='A TransactionEvent answered with a CallError is retried, then dropped.',
    requirements="E13.FR.01, E13.FR.02, E13.FR.03, E13.FR.04",
    preconditions='State is Authorized, EVConnectedPreSession',
    assertions=(
        'the station sends the message 3 time(s)',
    ),
    fault=FaultSpec(
        name='no_transaction_retry_on_call_error_21',
        description='Gives up on a CallError without retrying.',
        expected_case='TC_E_50_CS',
        expected_check='the station sends the message 3 time(s)',
        station_switch='no_transaction_retry_on_call_error',
    ),
)
async def tc_e_50_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_50_cs(ctx)
    check_station_payloads(ctx, "tc_e_50_cs_21")

@case21(
    id='TC_E_51_CS',
    title='Retry sending transaction message when failed - Success before the max retry count - CallError',
    block='E',
    purpose='A TransactionEvent answered with a CallError once, then accepted, is not retried further.',
    requirements="E13.FR.01, E13.FR.02, E13.FR.03",
    preconditions='State is Authorized, EVConnectedPreSession',
    assertions=(
        'the station stops after 2 transmission(s)',
    ),
    fault=FaultSpec(
        name='call_error_retry_ignores_success_21',
        description='Keeps retrying after the message was accepted.',
        expected_case='TC_E_51_CS',
        expected_check='the station stops after 2 transmission(s)',
        station_switch='call_error_retry_ignores_success',
    ),
)
async def tc_e_51_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_51_cs(ctx)
    check_station_payloads(ctx, "tc_e_51_cs_21")

@case21(
    id='TC_E_40_CS',
    title='Offline Behaviour - Connection loss during transaction',
    block='E',
    purpose='Events produced during a connection loss are queued, then sent with offline true and their meter values.',
    requirements="E11.FR.01, E11.FR.02, E11.FR.06",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'every flushed TransactionEventRequest is marked offline',
        'the flushed events carry meterValues',
    ),
    fault=FaultSpec(
        name='offline_events_not_queued_21',
        description='Drops the events produced while the connection was down.',
        expected_case='TC_E_40_CS',
        expected_check='every event in the flushed batch is marked offline',
        station_switch='offline_events_not_queued',
    ),
    configure=_TWINS['TC_E_40_CS'].configure,
)
async def tc_e_40_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_40_cs(ctx)
    check_station_payloads(ctx, "tc_e_40_cs_21")

@case21(
    id='TC_E_28_CS',
    title='Check Transaction status - TransactionId unknown',
    block='E',
    purpose='An unknown transactionId reports no ongoing transaction and no queued messages.',
    requirements="E14.FR.01",
    assertions=(
        'GetTransactionStatusResponse ongoingIndicator is false',
        'messagesInQueue is false',
    ),
    fault=FaultSpec(
        name='unknown_transaction_reported_ongoing_21',
        description='Reports an unknown transaction as ongoing.',
        expected_case='TC_E_28_CS',
        expected_check='ongoingIndicator is false',
        station_switch='unknown_transaction_reported_ongoing',
    ),
)
async def tc_e_28_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_28_cs(ctx)
    check_station_payloads(ctx, "tc_e_28_cs_21")

@case21(
    id='TC_E_29_CS',
    title='Check Transaction status - Ongoing - with message in queue',
    block='E',
    purpose='An ongoing transaction with queued meter values reports both flags true, then flushes them.',
    requirements="E14.FR.02, E14.FR.04",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'ongoingIndicator is true',
        'messagesInQueue is true',
        'the flushed events are marked offline and carry meterValues',
    ),
    fault=FaultSpec(
        name='queue_not_reported_21',
        description='Reports messagesInQueue false while the queue is not empty.',
        expected_case='TC_E_29_CS',
        expected_check='messagesInQueue is true',
        station_switch='queue_not_reported',
    ),
    configure=_TWINS['TC_E_29_CS'].configure,
)
async def tc_e_29_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_29_cs(ctx)
    check_station_payloads(ctx, "tc_e_29_cs_21")

@case21(
    id='TC_E_30_CS',
    title='Check Transaction status - Ongoing - without message in queue',
    block='E',
    purpose='An ongoing transaction reports ongoingIndicator true and no queued messages.',
    requirements="E14.FR.02, E14.FR.05",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'ongoingIndicator is true',
        'messagesInQueue is false',
    ),
    fault=FaultSpec(
        name='ongoing_not_reported_21',
        description='Reports an ongoing transaction as not ongoing.',
        expected_case='TC_E_30_CS',
        expected_check='ongoingIndicator is true',
        station_switch='ongoing_not_reported',
    ),
)
async def tc_e_30_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_30_cs(ctx)
    check_station_payloads(ctx, "tc_e_30_cs_21")

@case21(
    id='TC_E_32_CS',
    title='Check Transaction status - Ended - without message in queue',
    block='E',
    purpose='An ended transaction reports ongoingIndicator false and no queued messages.',
    requirements="E14.FR.03, E14.FR.05",
    preconditions='State is EnergyTransferStarted, ParkingBayUnoccupied',
    assertions=(
        'ongoingIndicator is false',
        'messagesInQueue is false',
    ),
    fault=FaultSpec(
        name='ended_reported_ongoing_21',
        description='Reports an ended transaction as ongoing.',
        expected_case='TC_E_32_CS',
        expected_check='ongoingIndicator is false',
        station_switch='ended_reported_ongoing',
    ),
)
async def tc_e_32_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_32_cs(ctx)
    check_station_payloads(ctx, "tc_e_32_cs_21")

@case21(
    id='TC_E_33_CS',
    title='Check Transaction status - Without transactionId - with message in queue',
    block='E',
    purpose='Without a transactionId a non-empty queue reports messagesInQueue true and no ongoingIndicator.',
    requirements="E14.FR.06, E14.FR.07",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'ongoingIndicator is omitted',
        'messagesInQueue is true',
    ),
    fault=FaultSpec(
        name='no_transaction_id_queue_not_reported_21',
        description='Reports messagesInQueue false while the queue is not empty.',
        expected_case='TC_E_33_CS',
        expected_check='messagesInQueue is true',
        station_switch='no_transaction_id_queue_not_reported',
    ),
    configure=_TWINS['TC_E_33_CS'].configure,
)
async def tc_e_33_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_33_cs(ctx)
    check_station_payloads(ctx, "tc_e_33_cs_21")

@case21(
    id='TC_E_34_CS',
    title='Check Transaction status - Without transactionId - without message in queue',
    block='E',
    purpose='Without a transactionId the ongoingIndicator is omitted and messagesInQueue is false.',
    requirements="E14.FR.06, E14.FR.08",
    assertions=(
        'ongoingIndicator is omitted',
        'messagesInQueue is false',
    ),
    fault=FaultSpec(
        name='no_transaction_id_reports_ongoing_21',
        description='Sends an ongoingIndicator when no transactionId was given.',
        expected_case='TC_E_34_CS',
        expected_check='ongoingIndicator is omitted',
        station_switch='no_transaction_id_reports_ongoing',
    ),
)
async def tc_e_34_cs_21(ctx: CaseContext) -> None:
    await e_transactions.tc_e_34_cs(ctx)
    check_station_payloads(ctx, "tc_e_34_cs_21")

@case21(
    id='TC_F_08_CS',
    title='Remote stop transaction - Success',
    block='F',
    purpose='A RequestStopTransaction ends the session with stoppedReason Remote.',
    requirements="F03.FR.02, F03.FR.03, F03.FR.07, F03.FR.09",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'RequestStopTransactionResponse status is Accepted',
        'the Ended event has triggerReason RemoteStop and stoppedReason Remote',
    ),
    fault=FaultSpec(
        name='remote_stop_keeps_running_21',
        description='Leaves the session running after a remote stop.',
        expected_case='TC_F_08_CS',
        expected_check='triggerReason is RemoteStop',
        station_switch='remote_stop_keeps_running',
    ),
)
async def tc_f_08_cs_21(ctx: CaseContext) -> None:
    await f_remote_control.tc_f_08_cs(ctx)
    check_station_payloads(ctx, "tc_f_08_cs_21")

@case21(
    id='TC_F_09_CS',
    title='Remote stop transaction - Rejected',
    block='F',
    purpose='A stop for an unknown transaction is rejected.',
    requirements="F03.FR.08",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'RequestStopTransactionResponse status is Rejected',
    ),
    fault=FaultSpec(
        name='unknown_remote_stop_accepted_21',
        description='Accepts a remote stop for a transaction it does not know.',
        expected_case='TC_F_09_CS',
        expected_check='RequestStopTransactionResponse status is Rejected',
        station_switch='unknown_remote_stop_accepted',
    ),
)
async def tc_f_09_cs_21(ctx: CaseContext) -> None:
    await f_remote_control.tc_f_09_cs(ctx)
    check_station_payloads(ctx, "tc_f_09_cs_21")

@case21(
    id='TC_F_20_CS',
    title='Trigger message - Heartbeat',
    block='F',
    purpose='A TriggerMessage for Heartbeat produces a HeartbeatRequest.',
    requirements="F06.FR.04, F06.FR.05, F06.FR.10",
    assertions=(
        'TriggerMessageResponse status is Accepted',
        'a HeartbeatRequest is sent',
    ),
    fault=FaultSpec(
        name='trigger_heartbeat_ignored_21',
        description='Answers the trigger but sends no HeartbeatRequest.',
        expected_case='TC_F_20_CS',
        expected_check='a HeartbeatRequest is sent',
        station_switch='trigger_heartbeat_ignored',
    ),
)
async def tc_f_20_cs_21(ctx: CaseContext) -> None:
    await f_remote_control.tc_f_20_cs(ctx)
    check_station_payloads(ctx, "tc_f_20_cs_21")

@case21(
    id='TC_G_01_CS',
    title='Connector status Notification - Available to Occupied',
    block='G',
    purpose='Plugging in reports the connector Occupied.',
    requirements="G01.FR.01, N07.FR.19",
    assertions=(
        'StatusNotificationRequest reports Occupied',
        'NotifyEventRequest reports AvailabilityState Occupied',
    ),
    fault=FaultSpec(
        name='occupied_not_reported_21',
        description='Keeps reporting Available after the cable is plugged in.',
        expected_case='TC_G_01_CS',
        expected_check='StatusNotificationRequest reports Occupied',
        station_switch='occupied_not_reported',
    ),
)
async def tc_g_01_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_01_cs(ctx)
    check_station_payloads(ctx, "tc_g_01_cs_21")

@case21(
    id='TC_G_02_CS',
    title='Connector status Notification - Occupied to Available',
    block='G',
    purpose='Unplugging reports the connector Available again.',
    requirements="G01.FR.01, N07.FR.19",
    preconditions='State is EVConnectedPreSession',
    assertions=(
        'StatusNotificationRequest reports Available',
        'NotifyEventRequest reports AvailabilityState Available',
    ),
    fault=FaultSpec(
        name='available_not_reported_21',
        description='Keeps reporting Occupied after the cable is removed.',
        expected_case='TC_G_02_CS',
        expected_check='StatusNotificationRequest reports Available',
        station_switch='available_not_reported',
    ),
)
async def tc_g_02_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_02_cs(ctx)
    check_station_payloads(ctx, "tc_g_02_cs_21")

@case21(
    id='TC_G_03_CS',
    title='Change Availability EVSE - Operative to inoperative',
    block='G',
    purpose='Making an EVSE inoperative reports every connector of that EVSE Unavailable.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.04, G03.FR.06",
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'every connector of that EVSE ends Unavailable',
    ),
    fault=FaultSpec(
        name='evse_inoperative_not_reported_21',
        description='Leaves the connectors of the EVSE Available.',
        expected_case='TC_G_03_CS',
        expected_check='every connector of that EVSE ends Unavailable',
        station_switch='evse_inoperative_not_reported',
    ),
    configure=_TWINS['TC_G_03_CS'].configure,
)
async def tc_g_03_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_03_cs(ctx)
    check_station_payloads(ctx, "tc_g_03_cs_21")

@case21(
    id='TC_G_09_CS',
    title='Change Availability EVSE - Operative to operative',
    block='G',
    purpose='An EVSE that is already operative is answered Accepted without a status change.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.03, G03.FR.04",
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'no connector is reported Unavailable',
    ),
    fault=FaultSpec(
        name='operative_to_operative_reports_unavailable_21',
        description='Reports a connector Unavailable although nothing changed.',
        expected_case='TC_G_09_CS',
        expected_check='no connector is reported Unavailable',
        station_switch='operative_to_operative_reports_unavailable',
    ),
)
async def tc_g_09_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_09_cs(ctx)
    check_station_payloads(ctx, "tc_g_09_cs_21")

@case21(
    id='TC_G_04_CS',
    title='Change Availability EVSE - Inoperative to operative',
    block='G',
    purpose='Making an EVSE operative again reports its connectors Available.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.04, G03.FR.07",
    preconditions='Unavailable for EVSE 1',
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'every connector of that EVSE reports Available',
    ),
    fault=FaultSpec(
        name='evse_operative_not_reported_21',
        description='Leaves the connectors Unavailable.',
        expected_case='TC_G_04_CS',
        expected_check='every connector of that EVSE reports Available',
        station_switch='evse_operative_not_reported',
    ),
    configure=_TWINS['TC_G_04_CS'].configure,
)
async def tc_g_04_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_04_cs(ctx)
    check_station_payloads(ctx, "tc_g_04_cs_21")

@case21(
    id='TC_G_10_CS',
    title='Change Availability EVSE - Inoperative to inoperative',
    block='G',
    purpose='An EVSE that is already inoperative stays Unavailable and is answered Accepted.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.03, G03.FR.04",
    preconditions='State is Unavailable for EVSE 1',
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'the connectors stay Unavailable',
    ),
    fault=FaultSpec(
        name='inoperative_to_inoperative_reports_available_21',
        description='Reports a connector Available although it stays inoperative.',
        expected_case='TC_G_10_CS',
        expected_check='the connectors stay Unavailable',
        station_switch='inoperative_to_inoperative_reports_available',
    ),
)
async def tc_g_10_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_10_cs(ctx)
    check_station_payloads(ctx, "tc_g_10_cs_21")

@case21(
    id='TC_G_11_CS',
    title='Change Availability EVSE - With ongoing transaction',
    block='G',
    purpose='Making a busy EVSE inoperative is Scheduled, then applied once the transaction ends.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.04, G03.FR.05",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'ChangeAvailabilityResponse status is Scheduled',
        'the connector is reported Unavailable once the transaction has ended',
        'a status has been reported for every connector of the configured EVSE',
    ),
    configure=_two_connectors_one_evse,
    fault=FaultSpec(
        name='scheduled_evse_never_applied_21',
        description='Answers Scheduled but never reports the connector Unavailable.',
        expected_case='TC_G_11_CS',
        expected_check='the connector is reported Unavailable once the transaction has ended',
        station_switch='scheduled_evse_never_applied',
    ),
)
async def tc_g_11_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_11_cs(ctx)
    check_station_payloads(ctx, "tc_g_11_cs_21")
    # Errata 2026-11 section 6.2.24 (page 354) adds one post-scenario validation to this
    # case: a message reporting a connector's state has been received for ALL connectors of
    # the configured EVSE. It also marks the early report for connectors not in use optional,
    # which is why nothing here requires a status for connector 2 before the transaction
    # ends - a station that sends it and one that waits are both conformant.
    reported = {(status[0], status[1]) for status in g_availability._statuses(ctx) if status[0] == 1}
    ctx.check(
        "G11: a status has been reported for every connector of the configured EVSE",
        reported >= {(1, 1), (1, 2)},
        f"connectors reported={sorted(reported)}",
        fr="Part 6 (2.1) TC_G_11_CS, post scenario validation: all connectors of the configured EVSE",
    )

@case21(
    id='TC_G_18_CS',
    title='Change Availability EVSE - state persists across reboot',
    block='G',
    purpose='An EVSE made inoperative is still Unavailable after a reboot.',
    requirements="G01.FR.01, G03.FR.08",
    preconditions='state is Unavailable',
    assertions=(
        'the connectors report Unavailable again after the reboot',
    ),
    fault=FaultSpec(
        name='evse_unavailable_lost_on_reboot_21',
        description='Forgets the inoperative EVSE across a reboot.',
        expected_case='TC_G_18_CS',
        expected_check='the connectors report Unavailable again after the reboot',
        station_switch='evse_unavailable_lost_on_reboot',
    ),
    configure=_TWINS['TC_G_18_CS'].configure,
)
async def tc_g_18_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_18_cs(ctx)
    check_station_payloads(ctx, "tc_g_18_cs_21")

@case21(
    id='TC_G_05_CS',
    title='Change Availability Charging Station - Operative to inoperative',
    block='G',
    purpose='Making the whole station inoperative reports every connector Unavailable.',
    requirements="G04.FR.01, G04.FR.02, G04.FR.03, G04.FR.05, G04.FR.07",
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'every connector ends Unavailable',
    ),
    fault=FaultSpec(
        name='station_inoperative_not_reported_21',
        description='Leaves connectors Available after the station was made inoperative.',
        expected_case='TC_G_05_CS',
        expected_check='every connector ends Unavailable',
        station_switch='station_inoperative_not_reported',
    ),
    configure=_TWINS['TC_G_05_CS'].configure,
)
async def tc_g_05_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_05_cs(ctx)
    check_station_payloads(ctx, "tc_g_05_cs_21")

@case21(
    id='TC_G_12_CS',
    title='Change Availability Charging Station - Operative to operative',
    block='G',
    purpose='An operative station answered Operative stays Available.',
    requirements="G04.FR.01, G04.FR.02, G04.FR.03, G04.FR.04, G04.FR.05",
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'no connector is reported Unavailable',
    ),
    fault=FaultSpec(
        name='station_operative_to_operative_unavailable_21',
        description='Reports a connector Unavailable although nothing changed.',
        expected_case='TC_G_12_CS',
        expected_check='no connector is reported Unavailable',
        station_switch='station_operative_to_operative_unavailable',
    ),
)
async def tc_g_12_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_12_cs(ctx)
    check_station_payloads(ctx, "tc_g_12_cs_21")

@case21(
    id='TC_G_06_CS',
    title='Change Availability Charging Station - Inoperative to operative',
    block='G',
    purpose='Making the station operative again reports every connector Available.',
    requirements="G04.FR.01, G04.FR.02, G04.FR.03, G04.FR.05, G04.FR.08",
    preconditions='State is Unavailable',
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'every connector reports Available',
    ),
    fault=FaultSpec(
        name='station_operative_not_reported_21',
        description='Leaves connectors Unavailable after the station was made operative.',
        expected_case='TC_G_06_CS',
        expected_check='every connector reports Available',
        station_switch='station_operative_not_reported',
    ),
    configure=_TWINS['TC_G_06_CS'].configure,
)
async def tc_g_06_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_06_cs(ctx)
    check_station_payloads(ctx, "tc_g_06_cs_21")

@case21(
    id='TC_G_13_CS',
    title='Change Availability Charging Station - Inoperative to inoperative',
    block='G',
    purpose='A station that is already inoperative stays Unavailable and is answered Accepted.',
    requirements="G04.FR.01, G04.FR.02, G04.FR.03, G04.FR.04, G04.FR.05",
    preconditions='State is Unavailable',
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'the connectors stay Unavailable',
    ),
    fault=FaultSpec(
        name='station_inoperative_to_inoperative_available_21',
        description='Reports a connector Available although it stays inoperative.',
        expected_case='TC_G_13_CS',
        expected_check='the connectors stay Unavailable',
        station_switch='station_inoperative_to_inoperative_available',
    ),
)
async def tc_g_13_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_13_cs(ctx)
    check_station_payloads(ctx, "tc_g_13_cs_21")

@case21(
    id='TC_G_21_CS',
    title='Change Availability Charging Station - state persists across reboot',
    block='G',
    purpose='A station made inoperative is still Unavailable after a reboot.',
    requirements="G04.FR.09",
    preconditions='State is Unavailable',
    assertions=(
        'the connectors report Unavailable again after the reboot',
    ),
    fault=FaultSpec(
        name='station_unavailable_lost_on_reboot_21',
        description='Forgets the inoperative station across a reboot.',
        expected_case='TC_G_21_CS',
        expected_check='the connectors report Unavailable again after the reboot',
        station_switch='station_unavailable_lost_on_reboot',
    ),
    configure=_TWINS['TC_G_21_CS'].configure,
)
async def tc_g_21_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_21_cs(ctx)
    check_station_payloads(ctx, "tc_g_21_cs_21")

@case21(
    id='TC_G_14_CS',
    title='Change Availability Charging Station - With ongoing transaction',
    block='G',
    purpose='Making the whole station inoperative while busy is Scheduled, then applied.',
    requirements="G04.FR.01, G04.FR.02, G04.FR.03, G04.FR.05, G04.FR.06",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'ChangeAvailabilityResponse status is Scheduled',
        'the connector is reported Unavailable once the transaction has ended',
    ),
    fault=FaultSpec(
        name='scheduled_station_never_applied_21',
        description='Answers Scheduled but never reports the connectors Unavailable.',
        expected_case='TC_G_14_CS',
        expected_check='the connector is reported Unavailable once the transaction has ended',
        station_switch='scheduled_station_never_applied',
    ),
)
async def tc_g_14_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_14_cs(ctx)
    check_station_payloads(ctx, "tc_g_14_cs_21")

@case21(
    id='TC_G_07_CS',
    title='Change Availability Connector - Operative to inoperative',
    block='G',
    purpose='Making one connector inoperative reports that connector Unavailable.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.04, G03.FR.06",
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'that connector reports Unavailable',
    ),
    fault=FaultSpec(
        name='connector_inoperative_not_reported_21',
        description='Leaves the connector Available.',
        expected_case='TC_G_07_CS',
        expected_check='that connector reports Unavailable',
        station_switch='connector_inoperative_not_reported',
    ),
    configure=_TWINS['TC_G_07_CS'].configure,
)
async def tc_g_07_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_07_cs(ctx)
    check_station_payloads(ctx, "tc_g_07_cs_21")

@case21(
    id='TC_G_15_CS',
    title='Change Availability Connector - Operative to operative',
    block='G',
    purpose='An operative connector answered Operative stays Available.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.03, G03.FR.04",
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'no connector is reported Unavailable',
    ),
    fault=FaultSpec(
        name='connector_operative_to_operative_unavailable_21',
        description='Reports the connector Unavailable although nothing changed.',
        expected_case='TC_G_15_CS',
        expected_check='no connector is reported Unavailable',
        station_switch='connector_operative_to_operative_unavailable',
    ),
)
async def tc_g_15_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_15_cs(ctx)
    check_station_payloads(ctx, "tc_g_15_cs_21")

@case21(
    id='TC_G_08_CS',
    title='Change Availability Connector - Inoperative to operative',
    block='G',
    purpose='Making one connector operative again reports it Available.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.04, G03.FR.07",
    preconditions='Unavailable for connector 1',
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'that connector reports Available',
    ),
    fault=FaultSpec(
        name='connector_operative_not_reported_21',
        description='Leaves the connector Unavailable.',
        expected_case='TC_G_08_CS',
        expected_check='that connector reports Available',
        station_switch='connector_operative_not_reported',
    ),
    configure=_TWINS['TC_G_08_CS'].configure,
)
async def tc_g_08_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_08_cs(ctx)
    check_station_payloads(ctx, "tc_g_08_cs_21")

@case21(
    id='TC_G_16_CS',
    title='Change Availability Connector - Inoperative to inoperative',
    block='G',
    purpose='An inoperative connector stays Unavailable and is answered Accepted.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.03, G03.FR.04",
    preconditions='State is Unavailable',
    assertions=(
        'ChangeAvailabilityResponse status is Accepted',
        'the connector stays Unavailable',
    ),
    fault=FaultSpec(
        name='connector_inoperative_to_inoperative_available_21',
        description='Reports the connector Available although it stays inoperative.',
        expected_case='TC_G_16_CS',
        expected_check='the connector stays Unavailable',
        station_switch='connector_inoperative_to_inoperative_available',
    ),
)
async def tc_g_16_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_16_cs(ctx)
    check_station_payloads(ctx, "tc_g_16_cs_21")

@case21(
    id='TC_G_17_CS',
    title='Change Availability Connector - With ongoing transaction',
    block='G',
    purpose='Making a busy connector inoperative is Scheduled, then applied to that connector.',
    requirements="G03.FR.01, G03.FR.02, G03.FR.04, G03.FR.05",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'ChangeAvailabilityResponse status is Scheduled',
        'that connector is reported Unavailable once the transaction has ended',
    ),
    notes=(
        'Errata 2026-11 section 6.2.26 (page 363) removed the post-scenario validation and the '
        'step 7 validations for the other connectors of the same EVSE: a connector-level change '
        'does not report Unavailable for its neighbours, and this case must not ask for it.'
    ),
    fault=FaultSpec(
        name='scheduled_connector_never_applied_21',
        description='Answers Scheduled but never reports the connector Unavailable.',
        expected_case='TC_G_17_CS',
        expected_check='G17: the connector is reported Unavailable once the transaction has ended',
        station_switch='scheduled_connector_never_applied',
    ),
)
async def tc_g_17_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_17_cs(ctx)
    check_station_payloads(ctx, "tc_g_17_cs_21")

@case21(
    id='TC_G_19_CS',
    title='Change Availability Connector - state persists across reboot',
    block='G',
    purpose='A connector made inoperative is still Unavailable after a reboot.',
    requirements="G03.FR.08",
    preconditions='state is Unavailable',
    assertions=(
        'the connectors report Unavailable again after the reboot',
        'the boot sends a StartupOfTheDevice or ResetOrReboot security event',
    ),
    fault=FaultSpec(
        name='connector_unavailable_lost_on_reboot_21',
        description='Forgets the inoperative connector across a reboot.',
        expected_case='TC_G_19_CS',
        expected_check='the connectors report Unavailable again after the reboot',
        station_switch='connector_unavailable_lost_on_reboot',
    ),
)
async def tc_g_19_cs_21(ctx: CaseContext) -> None:
    await g_availability.tc_g_19_cs(ctx)
    check_station_payloads(ctx, "tc_g_19_cs_21")

@case21(
    id='TC_J_01_CS',
    title='Clock-aligned Meter Values - No transaction ongoing',
    block='J',
    purpose='With no transaction the station still sends clock-aligned meter values and FiscalMetering events.',
    requirements="J01.FR.01, J01.FR.02, J01.FR.03, J01.FR.06, J01.FR.07, J01.FR.08, J01.FR.14, J01.FR.15",
    assertions=(
        'a MeterValuesRequest carries context Sample.Clock',
        'a NotifyEventRequest reports component FiscalMetering with trigger Periodic',
    ),
    fault=FaultSpec(
        name='no_clock_aligned_meter_values_21',
        description='Sends no clock-aligned meter values when no transaction runs.',
        expected_case='TC_J_01_CS',
        expected_check='a MeterValuesRequest carries context Sample.Clock',
        station_switch='no_clock_aligned_meter_values',
    ),
    configure=_TWINS['TC_J_01_CS'].configure,
)
async def tc_j_01_cs_21(ctx: CaseContext) -> None:
    await j_meter_values.tc_j_01_cs(ctx)
    check_station_payloads(ctx, "tc_j_01_cs_21")

@case21(
    id='TC_J_02_CS',
    title='Clock-aligned Meter Values - Transaction ongoing',
    block='J',
    purpose='Clock-aligned meter values keep arriving during a transaction.',
    requirements="J01.FR.01, J01.FR.02, J01.FR.03, J01.FR.06, J01.FR.07, J01.FR.08, J01.FR.14, J01.FR.15",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'a MeterValuesRequest or a MeterValueClock transaction event carries context Sample.Clock during the transaction',
    ),
    fault=FaultSpec(
        name='clock_aligned_wrong_context_21',
        description='Sends clock-aligned values with the wrong context.',
        expected_case='TC_J_02_CS',
        expected_check='a MeterValuesRequest or a MeterValueClock transaction event carries context Sample.Clock during the transaction',
        station_switch='clock_aligned_wrong_context',
    ),
    configure=_TWINS['TC_J_02_CS'].configure,
)
async def tc_j_02_cs_21(ctx: CaseContext) -> None:
    await j_meter_values.tc_j_02_cs(ctx)
    check_station_payloads(ctx, "tc_j_02_cs_21")

@case21(
    id='TC_J_03_CS',
    title='Clock-aligned Meter Values - EventType Ended',
    block='J',
    purpose='The Ended event carries clock-aligned meter values.',
    requirements="E06.FR.11, E06.FR.17, E07.FR.08, E07.FR.13, E08.FR.09, E09.FR.05, E10.FR.04, E12.FR.07, J01.FR.01, J01.FR.02, J01.FR.03, J01.FR.06, J01.FR.07, J01.FR.08, J01.FR.14, J01.FR.15",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'the Ended event carries meterValue',
        'its sampled values have context Sample.Clock',
    ),
    fault=FaultSpec(
        name='ended_event_without_aligned_values_21',
        description='Ends the transaction without clock-aligned meter values.',
        expected_case='TC_J_03_CS',
        expected_check='the Ended event carries meterValue',
        station_switch='ended_event_without_aligned_values',
    ),
    configure=_TWINS['TC_J_03_CS'].configure,
)
async def tc_j_03_cs_21(ctx: CaseContext) -> None:
    await j_meter_values.tc_j_03_cs(ctx)
    check_station_payloads(ctx, "tc_j_03_cs_21")

@case21(
    id='TC_J_07_CS',
    title='Sampled Meter Values - EventType Started - EVSE known',
    block='J',
    purpose='The Started event carries the Transaction.Begin meter values.',
    requirements="E01.FR.09, E02.FR.09, E03.FR.07, E04.FR.05, E05.FR.05, J02.FR.01, J02.FR.02, J02.FR.03, J02.FR.04, J02.FR.10",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'the Started event carries meterValue',
        'its sampled values have context Transaction.Begin',
    ),
    fault=FaultSpec(
        name='started_without_begin_values_21',
        description='Starts the transaction without Transaction.Begin meter values.',
        expected_case='TC_J_07_CS',
        expected_check='the Started event carries meterValue',
        station_switch='started_without_begin_values',
    ),
    configure=_TWINS['TC_J_07_CS'].configure,
)
async def tc_j_07_cs_21(ctx: CaseContext) -> None:
    await j_meter_values.tc_j_07_cs(ctx)
    check_station_payloads(ctx, "tc_j_07_cs_21")

@case21(
    id='TC_J_09_CS',
    title='Sampled Meter Values - EventType Updated',
    block='J',
    purpose='Periodic meter values arrive on the transaction with triggerReason MeterValuePeriodic.',
    requirements="E02.FR.10, E02.FR.11, E03.FR.08, E03.FR.09, E04.FR.06, E04.FR.09, E11.FR.03, E11.FR.06, E12.FR.03, E12.FR.06, J02.FR.01, J02.FR.02, J02.FR.03, J02.FR.04, J02.FR.10, J02.FR.11, J02.FR.14",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'an Updated event has triggerReason MeterValuePeriodic',
        'its sampled values have context Sample.Periodic',
    ),
    fault=FaultSpec(
        name='periodic_values_wrong_trigger_21',
        description='Reports periodic meter values with the wrong triggerReason.',
        expected_case='TC_J_09_CS',
        expected_check='an Updated event has triggerReason MeterValuePeriodic',
        station_switch='periodic_values_wrong_trigger',
    ),
    configure=_TWINS['TC_J_09_CS'].configure,
)
async def tc_j_09_cs_21(ctx: CaseContext) -> None:
    await j_meter_values.tc_j_09_cs(ctx)
    check_station_payloads(ctx, "tc_j_09_cs_21")

@case21(
    id='TC_J_10_CS',
    title='Sampled Meter Values - EventType Ended',
    block='J',
    purpose='The Ended event carries Transaction.End meter values.',
    requirements="E06.FR.11, E07.FR.08, E08.FR.09, E09.FR.05, E10.FR.04, E12.FR.07, J02.FR.01, J02.FR.02, J02.FR.03, J02.FR.04, J02.FR.10",
    preconditions='State is EnergyTransferStarted',
    assertions=(
        'the Ended event carries meterValue',
        'one sampled value has context Transaction.End',
    ),
    fault=FaultSpec(
        name='ended_without_sampled_values_21',
        description='Ends the transaction without Transaction.End meter values.',
        expected_case='TC_J_10_CS',
        expected_check='one sampled value has context Transaction.End',
        station_switch='ended_without_sampled_values',
    ),
    configure=_TWINS['TC_J_10_CS'].configure,
)
async def tc_j_10_cs_21(ctx: CaseContext) -> None:
    await j_meter_values.tc_j_10_cs(ctx)
    check_station_payloads(ctx, "tc_j_10_cs_21")

@case21(
    id='TC_L_01_CS',
    title='Secure Firmware Update - Installation successful',
    block='L',
    purpose='A firmware update downloads, verifies, installs, reboots and reports the new firmware.',
    requirements="L01.FR.01, L01.FR.04, L01.FR.05, L01.FR.09, L01.FR.10, L01.FR.12, L01.FR.13, L01.FR.15, L01.FR.20, L01.FR.21, L01.FR.23",
    assertions=(
        'the status notifications run Downloading, Downloaded, SignatureVerified, Installing, InstallRebooting',
        'the reboot reports reason FirmwareUpdate',
        'a SecurityEventNotification type FirmwareUpdated is sent',
        'the connectors report Available again',
    ),
    fault=FaultSpec(
        name='firmware_stops_after_download_21',
        description='Never installs the firmware it downloaded.',
        expected_case='TC_L_01_CS',
        expected_check='the firmware status notifications follow',
        station_switch='firmware_stops_after_download',
    ),
)
async def tc_l_01_cs_21(ctx: CaseContext) -> None:
    await l_firmware.tc_l_01_cs(ctx)
    check_station_payloads(ctx, "tc_l_01_cs_21")

@case21(
    id='TC_L_02_CS',
    title='Secure Firmware Update - InstallScheduled',
    block='L',
    purpose='The station may schedule the installation: InstallScheduled then Installing.',
    requirements="L01.FR.01, L01.FR.04, L01.FR.05, L01.FR.09, L01.FR.10, L01.FR.12, L01.FR.15, L01.FR.16, L01.FR.20, L01.FR.21, L01.FR.23",
    assertions=(
        'the status notifications include InstallScheduled before Installing',
    ),
    fault=FaultSpec(
        name='firmware_skips_install_scheduled_21',
        description='Installs without reporting InstallScheduled.',
        expected_case='TC_L_02_CS',
        expected_check="L02: the firmware status notifications follow ['Downloading', 'Downloaded', 'SignatureVerified', 'InstallScheduled', 'Installing', 'InstallRebooting']",
        station_switch='firmware_skips_install_scheduled',
    ),
    configure=_TWINS['TC_L_02_CS'].configure,
)
async def tc_l_02_cs_21(ctx: CaseContext) -> None:
    await l_firmware.tc_l_02_cs(ctx)
    check_station_payloads(ctx, "tc_l_02_cs_21")

@case21(
    id='TC_L_03_CS',
    title='Secure Firmware Update - DownloadScheduled',
    block='L',
    purpose='The station may schedule the download: DownloadScheduled then Downloading.',
    requirements="L01.FR.01, L01.FR.04, L01.FR.05, L01.FR.09, L01.FR.10, L01.FR.12, L01.FR.13, L01.FR.15, L01.FR.20, L01.FR.21, L01.FR.23",
    assertions=(
        'the status notifications include DownloadScheduled before Downloading',
    ),
    fault=FaultSpec(
        name='firmware_skips_download_scheduled_21',
        description='Downloads without reporting DownloadScheduled.',
        expected_case='TC_L_03_CS',
        expected_check="L03: the firmware status notifications follow ['DownloadScheduled', 'Downloading', 'Downloaded', 'SignatureVerified', 'Installing', 'InstallRebooting']",
        station_switch='firmware_skips_download_scheduled',
    ),
)
async def tc_l_03_cs_21(ctx: CaseContext) -> None:
    await l_firmware.tc_l_03_cs(ctx)
    check_station_payloads(ctx, "tc_l_03_cs_21")

@case21(
    id='TC_L_05_CS',
    title='Secure Firmware Update - InvalidCertificate',
    block='L',
    purpose='A firmware signing certificate the station does not trust is refused.',
    requirements="L01.FR.01, L01.FR.02, L01.FR.10, L01.FR.20, L01.FR.21, L01.FR.22",
    assertions=(
        'UpdateFirmwareResponse status is InvalidCertificate or RevokedCertificate',
    ),
    fault=FaultSpec(
        name='firmware_accepts_bad_certificate_21',
        description='Accepts a firmware update whose signing certificate is not trusted.',
        expected_case='TC_L_05_CS',
        expected_check='UpdateFirmwareResponse status is InvalidCertificate or RevokedCertificate',
        station_switch='firmware_accepts_bad_certificate',
    ),
)
async def tc_l_05_cs_21(ctx: CaseContext) -> None:
    await l_firmware.tc_l_05_cs(ctx)
    check_station_payloads(ctx, "tc_l_05_cs_21")

@case21(
    id='TC_L_06_CS',
    title='Secure Firmware Update - InvalidSignature',
    block='L',
    purpose='A firmware image whose signature does not verify is not installed.',
    requirements="L01.FR.01, L01.FR.03, L01.FR.04, L01.FR.10, L01.FR.20",
    assertions=(
        'the status notifications report InvalidSignature after Downloaded',
        'a SecurityEventNotification type InvalidFirmwareSignature is sent',
    ),
    fault=FaultSpec(
        name='firmware_installs_invalid_signature_21',
        description='Installs firmware whose signature does not verify.',
        expected_case='TC_L_06_CS',
        expected_check="L06: the firmware status notifications follow ['Downloading', 'Downloaded', 'InvalidSignature']",
        station_switch='firmware_installs_invalid_signature',
    ),
)
async def tc_l_06_cs_21(ctx: CaseContext) -> None:
    await l_firmware.tc_l_06_cs(ctx)
    check_station_payloads(ctx, "tc_l_06_cs_21")

@case21(
    id='TC_L_07_CS',
    title='Secure Firmware Update - DownloadFailed',
    block='L',
    purpose='A download that fails is reported and nothing is installed.',
    requirements="L01.FR.01, L01.FR.10, L01.FR.20",
    assertions=(
        'the status notifications report DownloadFailed',
        'no Installing status follows',
    ),
    fault=FaultSpec(
        name='firmware_hides_download_failure_21',
        description='Reports Downloaded although the download failed.',
        expected_case='TC_L_07_CS',
        expected_check="L07: the firmware status notifications follow ['Downloading', 'DownloadFailed']",
        station_switch='firmware_hides_download_failure',
    ),
)
async def tc_l_07_cs_21(ctx: CaseContext) -> None:
    # Errata 2026-11 section 6.2.36 (page 610) rewrites what the CSMS offers: the location is
    # mutated to "does_not_exist_download" + <configured location> + "_does_not_exist", and
    # both timestamps are two hours in the past, so the request cannot be mistaken for a real
    # download. The 2.0.1 body offers the configured location unchanged, which is why this
    # case runs its own request rather than delegating to it.
    from datetime import datetime, timedelta, timezone

    await l_firmware.common.booted(ctx)
    l_firmware._force(ctx, "firmware_download_failed")
    two_hours_ago = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    request = {
        "requestId": 1,
        "firmware": {
            "location": "does_not_exist_download" + ctx.cp.cfg.firmware_location + "_does_not_exist",
            "retrieveDateTime": two_hours_ago,
            "installDateTime": two_hours_ago,
            "signingCertificate": ctx.cp.cfg.firmware_signing_certificate,
            "signature": "c2lnbmF0dXJl",
        },
    }
    response = await ctx.send("UpdateFirmware", request)
    if not await l_firmware._refused(ctx, response, "L07"):
        expected = ["Downloading", "DownloadFailed"]
        await l_firmware.common.wait_until(
            lambda: l_firmware._has_in_order(l_firmware._statuses(ctx), expected),
            l_firmware.FIRMWARE_DEADLINE,
        )
        statuses = l_firmware._statuses(ctx)
        ctx.check(
            f"L07: the firmware status notifications follow {expected}",
            l_firmware._has_in_order(statuses, expected),
            f"statuses={statuses}",
            fr="Part 6 (2.1) TC_L_07_CS, the station reports Downloading then DownloadFailed",
        )
        ctx.check(
            "no Installing status follows",
            "Installing" not in statuses,
            f"statuses={statuses}",
            fr="Part 6 (2.1) TC_L_07_CS, no Installing status follows",
        )
    check_station_payloads(ctx, "tc_l_07_cs_21")

@case21(
    id='TC_L_08_CS',
    title='Secure Firmware Update - InstallVerificationFailed or InstallationFailed',
    block='L',
    purpose='The scheduled download path still ends in a full install.',
    requirements="L01.FR.01, L01.FR.10, L01.FR.12, L01.FR.20",
    assertions=(
        'the status notifications end with InstallVerificationFailed or InstallationFailed',
        'the connector reports Unavailable before the install and Available before the failure',
    ),
    fault=FaultSpec(
        name='firmware_hides_verification_failure_21',
        description='Reports Installed although the firmware failed verification.',
        expected_case='TC_L_08_CS',
        expected_check="L08: the firmware status notifications follow ['Downloading', 'Downloaded', 'SignatureVerified', 'Installing', 'InstallVerificationFailed']",
        station_switch='firmware_hides_verification_failure',
    ),
)
async def tc_l_08_cs_21(ctx: CaseContext) -> None:
    # Table 196 of Part 6 Edition 2 (2025-12-03), step by step: step 2 UpdateFirmwareResponse
    # Accepted, step 3 Downloading, step 5 Downloaded, step 7 SignatureVerified, step 9 the
    # connector Unavailable, step 12 Installing, step 14 the connector Available again, step 16
    # InstallVerificationFailed or InstallationFailed. Edition 2 has no DownloadScheduled and no
    # InstallRebooting here; those are the 2.0.1 Edition 3 Table 196 sequence at its steps 3 and
    # 13, which is what this case used to assert by delegating to the 2.0.1 body.
    await l_firmware.common.booted(ctx)
    l_firmware._force(ctx, "firmware_install_verification_failed")
    if not await l_firmware._run(
        ctx,
        ["Downloading", "Downloaded", "SignatureVerified", "Installing", "InstallVerificationFailed"],
        label="L08",
    ):
        return
    connector = [f.payload.get("connectorStatus") for f in ctx.cp_calls("StatusNotification")]
    ctx.check(
        "L08: the connector reports Unavailable before the install",
        "Unavailable" in connector,
        f"statuses={connector}",
        fr="Part 6 TC_L_08_CS, step 9 tool validation (StatusNotificationRequest connectorStatus Unavailable)",
    )
    last_unavailable = max((index for index, value in enumerate(connector) if value == "Unavailable"), default=-1)
    ctx.check(
        "L08: the connector reports Available again before the failure",
        last_unavailable >= 0 and "Available" in connector[last_unavailable + 1 :],
        f"statuses={connector}",
        fr="Part 6 TC_L_08_CS, step 14 tool validation (StatusNotificationRequest connectorStatus Available)",
    )
    statuses = l_firmware._statuses(ctx)
    ctx.check(
        "L08: the status notifications end with InstallVerificationFailed or InstallationFailed",
        bool(statuses) and statuses[-1] in ("InstallVerificationFailed", "InstallationFailed"),
        f"statuses={statuses}",
        fr="Part 6 TC_L_08_CS, step 16 tool validation (InstallVerificationFailed or InstallationFailed)",
    )
    check_station_payloads(ctx, "tc_l_08_cs_21")

@case21(
    id='TC_L_18_CS',
    title='Secure Firmware Update - Missing firmware signing certificate and signature',
    block='L',
    purpose='An update without a signing certificate and signature is refused.',
    requirements="",
    assertions=(
        'UpdateFirmwareResponse status is Rejected or InvalidCertificate',
    ),
    fault=FaultSpec(
        name='firmware_accepts_missing_signature_21',
        description='Accepts an update with no signing certificate and no signature.',
        expected_case='TC_L_18_CS',
        expected_check='UpdateFirmwareResponse status is Rejected or InvalidCertificate',
        station_switch='firmware_accepts_missing_signature',
    ),
)
async def tc_l_18_cs_21(ctx: CaseContext) -> None:
    await l_firmware.tc_l_18_cs(ctx)
    check_station_payloads(ctx, "tc_l_18_cs_21")

@case21(
    id='TC_M_12_CS',
    title='Retrieve certificates from Charging Station - CSMSRootCertificate',
    block='M',
    purpose='The station lists the CSMS root it was configured with.',
    requirements="M03.FR.01, M03.FR.03, M03.FR.04",
    assertions=(
        'GetInstalledCertificateIdsResponse status is Accepted',
        'the chain contains a CSMSRootCertificate entry',
    ),
    fault=FaultSpec(
        name='csms_root_not_listed_21',
        description='Lists no CSMS root although one is configured.',
        expected_case='TC_M_12_CS',
        expected_check='the chain contains a CSMSRootCertificate entry',
        station_switch='csms_root_not_listed',
    ),
)
async def tc_m_12_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_12_cs(ctx)
    check_station_payloads(ctx, "tc_m_12_cs_21")

@case21(
    id='TC_M_13_CS',
    title='Retrieve certificates from Charging Station - ManufacturerRootCertificate',
    block='M',
    purpose='An installed manufacturer root is listed on request.',
    requirements="M03.FR.01, M03.FR.03, M03.FR.04",
    assertions=(
        'GetInstalledCertificateIdsResponse status is Accepted',
        'the chain contains a ManufacturerRootCertificate entry',
    ),
    fault=FaultSpec(
        name='manufacturer_root_not_listed_21',
        description='Lists no manufacturer root although one is installed.',
        expected_case='TC_M_13_CS',
        expected_check='the chain contains a ManufacturerRootCertificate entry',
        station_switch='manufacturer_root_not_listed',
    ),
)
async def tc_m_13_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_13_cs(ctx)
    check_station_payloads(ctx, "tc_m_13_cs_21")

@case21(
    id='TC_M_17_CS',
    title='Retrieve certificates from Charging Station - CSMSRootCertificate & ManufacturerRootCertificate',
    block='M',
    purpose='Both root types can be listed, one request per type.',
    requirements="M03.FR.01, M03.FR.03, M03.FR.04",
    assertions=(
        'the CSMS root request returns a CSMSRootCertificate',
        'the manufacturer request returns a ManufacturerRootCertificate',
    ),
    fault=FaultSpec(
        name='both_roots_not_listed_21',
        description='Answers only one of the two certificate types.',
        expected_case='TC_M_17_CS',
        expected_check='the manufacturer request returns a ManufacturerRootCertificate',
        station_switch='both_roots_not_listed',
    ),
)
async def tc_m_17_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_17_cs(ctx)
    check_station_payloads(ctx, "tc_m_17_cs_21")

@case21(
    id='TC_M_18_CS',
    title='Retrieve certificates from Charging Station - All certificateTypes',
    block='M',
    purpose='A request without a certificateType returns every stored certificate type.',
    requirements="M03.FR.01, M03.FR.03, M03.FR.04",
    assertions=(
        'the chain contains both a CSMSRootCertificate and a ManufacturerRootCertificate entry',
    ),
    fault=FaultSpec(
        name='all_types_incomplete_21',
        description='Returns only one certificate type when all were asked for.',
        expected_case='TC_M_18_CS',
        expected_check='the chain contains both a CSMSRootCertificate and a ManufacturerRootCertificate entry',
        station_switch='all_types_incomplete',
    ),
)
async def tc_m_18_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_18_cs(ctx)
    check_station_payloads(ctx, "tc_m_18_cs_21")

@case21(
    id='TC_M_19_CS',
    title='Retrieve certificates from Charging Station - No matching certificate found',
    block='M',
    purpose='A certificate type with nothing installed is answered NotFound without a chain.',
    requirements="M03.FR.01, M03.FR.02",
    assertions=(
        'GetInstalledCertificateIdsResponse status is NotFound',
        'certificateHashDataChain is omitted',
    ),
    fault=FaultSpec(
        name='not_found_with_empty_chain_21',
        description='Answers Accepted with an empty chain instead of NotFound.',
        expected_case='TC_M_19_CS',
        expected_check='GetInstalledCertificateIdsResponse status is NotFound',
        station_switch='not_found_with_empty_chain',
    ),
)
async def tc_m_19_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_19_cs(ctx)
    check_station_payloads(ctx, "tc_m_19_cs_21")

@case21(
    id='TC_M_20_CS',
    title='Delete a certificate from a Charging Station - Success',
    block='M',
    purpose='An installed certificate can be deleted by its hash data.',
    requirements="M04.FR.01, M04.FR.02",
    assertions=(
        'DeleteCertificateResponse status is Accepted',
        'the certificate is no longer listed',
    ),
    fault=FaultSpec(
        name='delete_certificate_not_removed_21',
        description='Answers Accepted but keeps the certificate.',
        expected_case='TC_M_20_CS',
        expected_check='the certificate is no longer listed',
        station_switch='delete_certificate_not_removed',
    ),
)
async def tc_m_20_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_20_cs(ctx)
    check_station_payloads(ctx, "tc_m_20_cs_21")

@case21(
    id='TC_M_22_CS',
    title='Delete a certificate from a Charging Station - No matching certificate found',
    block='M',
    purpose='Deleting a certificate the station does not have is answered NotFound.',
    requirements="M04.FR.01, M04.FR.04",
    assertions=(
        'DeleteCertificateResponse status is NotFound',
    ),
    fault=FaultSpec(
        name='delete_unknown_certificate_accepted_21',
        description='Accepts a delete for a certificate it does not have.',
        expected_case='TC_M_22_CS',
        expected_check='DeleteCertificateResponse status is NotFound',
        station_switch='delete_unknown_certificate_accepted',
    ),
)
async def tc_m_22_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_22_cs(ctx)
    check_station_payloads(ctx, "tc_m_22_cs_21")

@case21(
    id='TC_M_01_CS',
    title='Install CA certificate - CSMSRootCertificate',
    block='M',
    purpose='A CSMS root certificate is installed and then listed as a CSMS root.',
    requirements="M05.FR.01, M05.FR.02",
    assertions=(
        'InstallCertificateResponse status is Accepted',
        'GetInstalledCertificateIds lists it as CSMSRootCertificate',
    ),
    fault=FaultSpec(
        name='install_csms_root_not_stored_21',
        description='Accepts a CSMS root but does not store it.',
        expected_case='TC_M_01_CS',
        expected_check='GetInstalledCertificateIds lists it as CSMSRootCertificate',
        station_switch='install_csms_root_not_stored',
    ),
)
async def tc_m_01_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_01_cs(ctx)
    check_station_payloads(ctx, "tc_m_01_cs_21")

@case21(
    id='TC_M_02_CS',
    title='Install CA certificate - ManufacturerRootCertificate',
    block='M',
    purpose='A manufacturer root certificate is installed and listed as such.',
    requirements="M05.FR.01, M05.FR.02",
    assertions=(
        'InstallCertificateResponse status is Accepted',
        'GetInstalledCertificateIds lists it as ManufacturerRootCertificate',
    ),
    fault=FaultSpec(
        name='install_manufacturer_root_not_stored_21',
        description='Accepts a manufacturer root but does not store it.',
        expected_case='TC_M_02_CS',
        expected_check='GetInstalledCertificateIds lists it as ManufacturerRootCertificate',
        station_switch='install_manufacturer_root_not_stored',
    ),
)
async def tc_m_02_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_02_cs(ctx)
    check_station_payloads(ctx, "tc_m_02_cs_21")

@case21(
    id='TC_M_07_CS',
    title='Install CA certificate - Rejected - Certificate invalid',
    block='M',
    purpose='A certificate that does not parse is refused and not stored.',
    requirements="M05.FR.01, M05.FR.07",
    assertions=(
        'InstallCertificateResponse status is Rejected',
        'GetInstalledCertificateIds does not list it',
    ),
    fault=FaultSpec(
        name='install_invalid_certificate_accepted_21',
        description='Accepts a certificate that does not parse.',
        expected_case='TC_M_07_CS',
        expected_check='InstallCertificateResponse status is Rejected',
        station_switch='install_invalid_certificate_accepted',
    ),
)
async def tc_m_07_cs_21(ctx: CaseContext) -> None:
    await m_certificates.tc_m_07_cs(ctx)
    check_station_payloads(ctx, "tc_m_07_cs_21")

@case21(
    id='TC_N_25_CS',
    title='Retrieve Log Information - Diagnostics Log - Success',
    block='N',
    purpose='A diagnostics log upload reports Uploading then Uploaded with the request id.',
    requirements="N01.FR.01, N01.FR.02, N01.FR.04, N01.FR.07, N01.FR.08, N01.FR.09, N01.FR.13",
    assertions=(
        'GetLogResponse status is Accepted with a filename',
        'LogStatusNotification reports Uploading then Uploaded for that requestId',
    ),
    fault=FaultSpec(
        name='log_upload_never_reports_21',
        description='Accepts the log request but never reports the upload.',
        expected_case='TC_N_25_CS',
        expected_check='LogStatusNotification reports Uploading then Uploaded for that requestId',
        station_switch='log_upload_never_reports',
    ),
)
async def tc_n_25_cs_21(ctx: CaseContext) -> None:
    await n_diagnostics.tc_n_25_cs(ctx)
    check_station_payloads(ctx, "tc_n_25_cs_21")

@case21(
    id='TC_N_26_CS',
    title='Retrieve Log Information - Diagnostics Log - Upload failed',
    block='N',
    purpose='A failed upload is reported with one of the failure statuses.',
    requirements="N01.FR.01, N01.FR.02, N01.FR.04, N01.FR.07, N01.FR.08, N01.FR.10, N01.FR.13",
    assertions=(
        'LogStatusNotification reports Uploading',
        'then UploadFailure, BadMessage, NotSupportedOperation or PermissionDenied',
    ),
    fault=FaultSpec(
        name='log_upload_failure_hidden_21',
        description='Reports Uploaded although the upload failed.',
        expected_case='TC_N_26_CS',
        expected_check='then UploadFailure, BadMessage, NotSupportedOperation or PermissionDenied',
        station_switch='log_upload_failure_hidden',
    ),
)
async def tc_n_26_cs_21(ctx: CaseContext) -> None:
    await n_diagnostics.tc_n_26_cs(ctx)
    check_station_payloads(ctx, "tc_n_26_cs_21")

@case21(
    id='TC_N_35_CS',
    title='Retrieve Log Information - Security Log - Success',
    block='N',
    purpose='A security log upload reports Uploading then Uploaded.',
    requirements="N01.FR.01, N01.FR.02, N01.FR.03, N01.FR.07, N01.FR.08, N01.FR.09, N01.FR.13",
    assertions=(
        'GetLogResponse status is Accepted',
        'LogStatusNotification reports Uploading then Uploaded for that requestId',
    ),
    fault=FaultSpec(
        name='security_log_upload_never_reports_21',
        description='Never reports the security log upload.',
        expected_case='TC_N_35_CS',
        expected_check='LogStatusNotification reports Uploading then Uploaded for that requestId',
        station_switch='security_log_upload_never_reports',
    ),
)
async def tc_n_35_cs_21(ctx: CaseContext) -> None:
    await n_diagnostics.tc_n_35_cs(ctx)
    check_station_payloads(ctx, "tc_n_35_cs_21")

@case21(
    id='TC_N_32_CS',
    title='Clear Customer Information - Clear and no report',
    block='N',
    purpose='Clearing without report sends no notification. The request sets clear true, so on a station that stores customer records this deletes them, and nothing in the suite puts them back.',
    requirements="N10.FR.01, N10.FR.06",
    preconditions='A transaction has taken place',
    assertions=(
        'ClearCustomerInformationResponse status is Accepted',
        'no NotifyCustomerInformationRequest is sent',
    ),
    fault=FaultSpec(
        name='clear_without_report_notifies_21',
        description='Reports data although report was false.',
        expected_case='TC_N_32_CS',
        expected_check='no NotifyCustomerInformationRequest is sent',
        station_switch='clear_without_report_notifies',
    ),
)
async def tc_n_32_cs_21(ctx: CaseContext) -> None:
    await n_diagnostics.tc_n_32_cs(ctx)
    check_station_payloads(ctx, "tc_n_32_cs_21")

@case21(
    id='TC_P_01_CS',
    title='Data Transfer to the Charging Station - Unknown VendorId / Unknown MessageId',
    block='P',
    purpose='A vendor the station does not implement is refused with one of the Unknown/Rejected statuses.',
    requirements="P01.FR.05, P01.FR.06",
    assertions=(
        'DataTransferResponse status is UnknownVendorId, UnknownMessageId or Rejected',
    ),
    fault=FaultSpec(
        name='unknown_vendor_data_transfer_accepted_21',
        description='Accepts a DataTransfer for a vendor it does not implement.',
        expected_case='TC_P_01_CS',
        expected_check='DataTransferResponse status is UnknownVendorId, UnknownMessageId or Rejected',
        station_switch='unknown_vendor_data_transfer_accepted',
    ),
)
async def tc_p_01_cs_21(ctx: CaseContext) -> None:
    await p_data_transfer.tc_p_01_cs(ctx)
    check_station_payloads(ctx, "tc_p_01_cs_21")

@case21(
    id='TC_P_03_CS',
    title='CustomData - Receive custom data',
    block='P',
    purpose='A value written with SetVariables can be read back with GetVariables.',
    requirements="",
    assertions=(
        'SetVariablesResponse reports Accepted for OfflineThreshold',
        'GetVariablesResponse returns 200 for OfflineThreshold',
    ),
    fault=FaultSpec(
        name='custom_data_not_stored_21',
        description='Accepts SetVariables but does not store the value.',
        expected_case='TC_P_03_CS',
        expected_check='GetVariablesResponse returns 200 for OfflineThreshold',
        station_switch='custom_data_not_stored',
    ),
)
async def tc_p_03_cs_21(ctx: CaseContext) -> None:
    await p_data_transfer.tc_p_03_cs(ctx)
    check_station_payloads(ctx, "tc_p_03_cs_21")
