# What this charger does not do yet: EVerest 2026.10.1 (libocpp, OCPPmulti module, security profile 2, identity CP001)

Source: interop run 52196905566 on 420e070, 2026-12-28, the widened 57-case list; run 52184148872 on 45be4b2, run 52166242040 on 7ce6dd7 and run 52134499752 on 2108e22 before it.

This is a pre-certification report. It is not an OCA test-lab result and it is not a
conformance claim: the suite reproduces the published test cases and says what it saw.
Each section below names the requirement line, what the charger did, what the document
asks for instead, and where to look. The evidence is the charger's own messages.

13 finding(s), and 31 case(s) that skipped for a reason the interop file already accounts for.

| Case | Requirement it breaks | What the charger did |
| --- | --- | --- |
| TC_A_04_CS | Part 6 Edition 2 (2025-12-03) TC_A_04_CS step 9: 'The Charging Station notifies the CSMS… | the station reports every connector Available by StatusNotificationRequest and sends no N… |
| TC_A_11_CS | Part 6 Edition 2 TC_A_11_CS: a TriggerMessage for SignChargingStationCertificate is accep… | TriggerMessageResponse.status is Rejected and no SignCertificateRequest reaches the CSMS |
| TC_A_14_CS | Part 6 Edition 2 TC_A_14_CS: the same trigger is accepted, the CSMS answers CertificateSi… | TriggerMessageResponse.status is Rejected and no SignCertificateRequest reaches the CSMS |
| TC_A_20_CS | Part 2 B09.FR.06: 'A Charging Station SHALL support at least two configuration slots for… | NetworkConfigurationPriority is '1', so the station declares one slot and rejects a profi… |
| TC_B_16_CS | Part 6 Edition 2 TC_B_16_CS step 3 and its tool validations: the NotifyReportRequest that… | run 52088724877: the report carried every component and variable in the device model - Al… |
| TC_B_20_CS | Part 6 Edition 2 TC_B_20_CS, step 5 tool validations: after an accepted Reset the station… | run 52101007363: 2 StatusNotification(s) Available with 0 NotifyEvent delta(s) for step 5… |
| TC_B_23_CS | Part 6 Edition 2 TC_B_23_CS: after an accepted Reset the station boots with reason Remote… | run 52101007363: BootNotification reason 'PowerUp' after a Reset, and the connector made… |
| TC_B_54_CS | Part 6 Edition 2 TC_B_54_CS, requirements B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.11, B08… | the case's check "every instance of the variable is reported" fails: the station leaves i… |
| TC_B_56_CS | Part 6 Edition 2 TC_B_56_CS, requirements B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.11, B08… | the case's check "the variable is reported for every EVSE" fails: the station reports som… |
| TC_N_01_CS | Part 6 Edition 2 TC_N_01_CS: the station has implemented device model monitoring and repo… | SetVariableMonitoring is answered Rejected for EVSE.Power and ChargingStation.Availabilit… |
| TC_O_01_CS | Part 6 Edition 2 TC_O_01_CS: SetDisplayMessage is accepted, GetDisplayMessages is accepte… | the station sends no response to SetDisplayMessage or GetDisplayMessages at all |
| TC_B_100_CS | Part 6 Edition 2 TC_B_100_CS, requirements B09.FR.01, B09.FR.08, B09.FR.09, B09.FR.11, B0… | SetNetworkProfileResponse.status is not Accepted - the station answers Rejected, which th… |
| TC_B_104_CS | Part 6 Edition 2 TC_B_104_CS, requirement B13.FR.02: with no transaction running, an Imme… | ResetResponse.status is not Accepted, and the station does not boot with reason RemoteRes… |

## 1. TC_A_04_CS - TLS - server-side certificate - Valid certificate

**The requirement.** Part 6 Edition 2 (2025-12-03) TC_A_04_CS step 9: 'The Charging Station notifies the CSMS about the current state of all connectors', whose tool validations name StatusNotificationRequest connectorStatus Available AND NotifyEventRequest with eventData[0].trigger Delta, actualValue 'Available', component.name 'Connector', variable.name 'AvailabilityState'

**What the charger did.** the station reports every connector Available by StatusNotificationRequest and sends no NotifyEventRequest at all

**What the document asks for.** a NotifyEventRequest with eventData[0].trigger Delta, actualValue 'Available', component.name 'Connector' and variable.name 'AvailabilityState', sent alongside the StatusNotificationRequest

**Where to look.** the station sends the StatusNotification but no NotifyEvent, so the connector's AvailabilityState change never reaches the event stream - check that AvailabilityState is monitored and that the NotifyEvent path is enabled for it.

## 2. TC_A_11_CS - Update Charging Station Certificate by request of CSMS - Success

**The requirement.** Part 6 Edition 2 TC_A_11_CS: a TriggerMessage for SignChargingStationCertificate is accepted and followed by a SignCertificateRequest carrying a PEM CSR

**What the charger did.** TriggerMessageResponse.status is Rejected and no SignCertificateRequest reaches the CSMS

**What the document asks for.** TriggerMessageResponse.status Accepted, followed by a SignCertificateRequest carrying a PEM CSR

**Where to look.** accept the SignChargingStationCertificate trigger and answer it with a SignCertificateRequest - if the station cannot sign its own certificate, say NotImplemented with a reason rather than Rejected, which reads as a refusal of a message it should support.

## 3. TC_A_14_CS - Update Charging Station Certificate by request of CSMS - Invalid certificate

**The requirement.** Part 6 Edition 2 TC_A_14_CS: the same trigger is accepted, the CSMS answers CertificateSigned Rejected for an invalid certificate, and the station reports SecurityEventNotification InvalidChargingStationCertificate

**What the charger did.** TriggerMessageResponse.status is Rejected and no SignCertificateRequest reaches the CSMS

**What the document asks for.** the same trigger accepted and the CSR sent; then, when the CSMS answers CertificateSigned with Rejected, a SecurityEventNotification of type InvalidChargingStationCertificate

**Where to look.** the trigger path is the same gap as TC_A_11_CS; after it, handle a rejected CertificateSigned by raising the security event instead of dropping it.

## 4. TC_A_20_CS - Upgrade Charging Station Security Profile - No valid CSMSRootCertificate installed

**The requirement.** Part 2 B09.FR.06: 'A Charging Station SHALL support at least two configuration slots for network connection profiles', together with B09.FR.05, which makes it reject a profile for a slot that is not in NetworkConfigurationPriority.valuesList

**What the charger did.** NetworkConfigurationPriority is '1', so the station declares one slot and rejects a profile for any other, which leaves the case no second slot it may write

**What the document asks for.** NetworkConfigurationPriority naming at least two slots, so a second network connection profile can be written and read back

**Where to look.** the station advertises one slot (NetworkConfigurationPriority '1'). B09.FR.06 asks for at least two; declaring them is what this case and TC_B_100_CS both need.

## 5. TC_B_16_CS - Get Custom Report - with component criteria

**The requirement.** Part 6 Edition 2 TC_B_16_CS step 3 and its tool validations: the NotifyReportRequest that answers componentCriteria { Enabled } carries reportData for the components whose Enabled variable is true, with variable.name 'Enabled' and variableAttribute.value 'true'

**What the charger did.** run 52088724877: the report carried every component and variable in the device model - AlignedDataCtrlr.Available, InternalCtrlr.ChargeBoxSerialNumber, OCPPmulti.Mode and about three hundred more - instead of the Enabled entries the criterion selects

**What the document asks for.** a reportData list carrying only the components whose Enabled variable is true, each with variable.name 'Enabled' and variableAttribute.value 'true'

**Where to look.** the report returns the whole device model instead of applying componentCriteria - filter the report by the criteria the request carries.

## 6. TC_B_20_CS - Reset Charging Station - Without ongoing transaction - OnIdle

**The requirement.** Part 6 Edition 2 TC_B_20_CS, step 5 tool validations: after an accepted Reset the station notifies the CSMS about the current state of all connectors with a StatusNotificationRequest connectorStatus Available AND a NotifyEventRequest with eventData[0].trigger Delta, actualValue 'Available', component.name 'Connector', variable.name 'AvailabilityState'

**What the charger did.** run 52101007363: 2 StatusNotification(s) Available with 0 NotifyEvent delta(s) for step 5, where the step requires the NotifyEventRequest as well - the same gap TC_A_04_CS records at boot. The BootNotification reason is not part of this case: its tool validations are step 2 and step 5, and only TC_B_22_CS, TC_B_23_CS and TC_B_24_CS name reason RemoteReset

**What the document asks for.** a NotifyEventRequest with eventData[0].trigger Delta and actualValue 'Available' for each connector, alongside the StatusNotificationRequest

**Where to look.** the station reports connector state by StatusNotification alone after the reset. Emit the AvailabilityState delta with trigger Delta when the connector comes back, as it does at boot in TC_A_04_CS.

## 7. TC_B_23_CS - Reset Charging Station - Unavailable persists reset

**The requirement.** Part 6 Edition 2 TC_B_23_CS: after an accepted Reset the station boots with reason RemoteReset, and the connector that was made Unavailable before the reset is still reported Unavailable afterwards

**What the charger did.** run 52101007363: BootNotification reason 'PowerUp' after a Reset, and the connector made Unavailable before the reset is reported Available after it - the station forgets the Unavailable state across a reboot, which is the deviation this case is written for

**What the document asks for.** boot reason RemoteReset, and the connector that was Unavailable before the reset still reported Unavailable afterwards

**Where to look.** two gaps in one: the boot reason, and the loss of connector availability across a reboot. Persist the connector's availability state, or re-apply it on boot.

## 8. TC_B_54_CS - Get Custom Report - with component/variable, but no instance

**The requirement.** Part 6 Edition 2 TC_B_54_CS, requirements B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.11, B08.FR.12, B08.FR.14: a GetReport whose component/variable names no instance reports every instance of that variable

**What the charger did.** the case's check "every instance of the variable is reported" fails: the station leaves instances out

**What the document asks for.** a reportData list covering every instance of the variable when the request names no instance

**Where to look.** when the request names no instance, enumerate all instances of the variable rather than returning one of them.

## 9. TC_B_56_CS - Get Custom Report - with component/variable, but no evseId

**The requirement.** Part 6 Edition 2 TC_B_56_CS, requirements B08.FR.01, B08.FR.03, B08.FR.04, B08.FR.11, B08.FR.12, B08.FR.14: a GetReport whose component/variable names no evseId reports the variable for every EVSE

**What the charger did.** the case's check "the variable is reported for every EVSE" fails: the station reports some EVSEs only

**What the document asks for.** the variable reported for every EVSE when the request names no evseId

**Where to look.** the report covers some EVSEs only - enumerate every EVSE in the device model when the request does not narrow it.

## 10. TC_N_01_CS - Get Monitoring Report - with monitoringCriteria

**The requirement.** Part 6 Edition 2 TC_N_01_CS: the station has implemented device model monitoring and reports its monitors filtered by the criteria the CSMS asks for

**What the charger did.** SetVariableMonitoring is answered Rejected for EVSE.Power and ChargingStation.AvailabilityState, and UnknownVariable for EVSE.Energy, so the station holds no monitor this case can report

**What the document asks for.** SetVariableMonitoring accepted for a monitorable variable, and GetMonitoringReport reporting the monitor it installed

**Where to look.** monitoring is not implemented for the variables the case tries: EVSE.Power is Rejected, ChargingStation.AvailabilityState is Rejected and EVSE.Energy is UnknownVariable. Implementing one monitorable variable and reporting it is what this case needs, and what the N block rests on.

## 11. TC_O_01_CS - Set Display Message - Success

**The requirement.** Part 6 Edition 2 TC_O_01_CS: SetDisplayMessage is accepted, GetDisplayMessages is accepted, and NotifyDisplayMessages carries the message with its priority and content

**What the charger did.** the station sends no response to SetDisplayMessage or GetDisplayMessages at all

**What the document asks for.** SetDisplayMessageResponse Accepted, GetDisplayMessagesResponse Accepted, and a NotifyDisplayMessagesRequest carrying the message with its priority and content

**Where to look.** the station answers neither message. Silence fails a CSMS that waits; implement the display message handler, and where a message is genuinely unsupported answer with a status the document defines.

## 12. TC_B_100_CS - see the case

**The requirement.** Part 6 Edition 2 TC_B_100_CS, requirements B09.FR.01, B09.FR.08, B09.FR.09, B09.FR.11, B09.FR.12: a network connection profile written to a configured slot is accepted, and that slot then reports the URL, identity and security profile it was given

**What the charger did.** SetNetworkProfileResponse.status is not Accepted - the station answers Rejected, which the same run records in TC_B_45_CS, B_46, B_47 and B_49: it declares one network configuration slot (NetworkConfigurationPriority '1') and takes no profile for any other. The case then skipped for its own reason, that it reads the station's own 'faults' which a CSMS cannot see, but the check it failed before skipping is the station's own answer and is the same defect TC_A_20_CS records against B09.FR.06

**What the document asks for.** SetNetworkProfileResponse.status Accepted for a configured slot, with that slot then reporting the URL, identity and security profile it was given

**Where to look.** the same root cause as TC_A_20_CS: one declared slot. The station rejects a profile for a slot it does not advertise, which is correct behaviour against its own configuration - the configuration is the gap.

## 13. TC_B_104_CS - see the case

**The requirement.** Part 6 Edition 2 TC_B_104_CS, requirement B13.FR.02: with no transaction running, an ImmediateAndResume reset is a plain reboot - ResetResponse.status is Accepted and the station boots with reason RemoteReset

**What the charger did.** ResetResponse.status is not Accepted, and the station does not boot with reason RemoteReset; the boot reason it does report is 'PowerUp', which is the deviation TC_B_20_CS and TC_B_23_CS record for a reset in the same run. The case then skipped for its own reason, that it reads the station's own 'faults' which a CSMS cannot see, but both checks it made before skipping failed

**What the document asks for.** ResetResponse.status Accepted for ImmediateAndResume with no transaction running, and a boot with reason RemoteReset

**Where to look.** accept ImmediateAndResume when nothing is running (it is a plain reboot then), and report RemoteReset on the way back up - the boot reason gap is the same one TC_B_20_CS and TC_B_23_CS record.

---

Generated by `ocppconform report` from the run's own evidence. A case that skipped for a
physical action is not a failure: the skip names the action, and `docs/BENCH.md` lists
what a bench has to be able to do for those cases to run.
