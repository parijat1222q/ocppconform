# Coverage: what external mode can test

External mode runs the suite against a charge point that is already connected, so the suite
is a CSMS and nothing more. A case that reads the station's own state cannot run there:
`ExternalChargePoint` raises `StationInternal`, which is an `ActionUnavailable`, and the
runner turns that into a skip. A skip is not a failure, so a run against a real station can
be green over cases that never ran.

The hole is a handful of shared reads, not 158 separate cases: most rows below are one
of a few helpers that every case in a block goes through, and the substitute that answers the
helper answers them all at once.

What each row is worth is decided per read, not per case: `wire` means a message proves the same
assertion, `partly` means the case asserts something no message reports, `rig` means the case
needs a physical action. `scripts/external_coverage.py` prints the split; `docs/BENCH.md` turns
the rig rows into the list of actions a bench has to be able to perform, so a manufacturer can
read what a charger needs rather than a count.

The number to read is per edition, because the two editions do not register the same cases: an
Edition 4 (2.1) external run does not run 179 of its 578 cases, and a 2.0.1 run
does not run 115 of its 423.

Each is the same rule counted against the cases that edition registers: 158 cases stop
at the station's inside, counted at 4 calls deep from the case body, and a further
21 stop themselves with a reason of their own before they read anything - a
fault the suite injects, a precondition it cannot set up - and they are deliberately not rows
here: the station's privacy is not what stops them, and counting the two together is what makes
a coverage number unreadable. The two buckets are 179 unique case ids across both
editions; 64 of those exist only in 2.1 and 0 only in 2.0.1, so the per-edition
counts do not add up to the union.

The "partly" rows, by the read that makes them partly - a table no message reports, or the
suite's own state rather than the station's:

| Read | Cases | Why a substitute cannot prove it |
| --- | --- | --- |
| `auth` | 20 | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not |
| `driver_display` | 15 | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire |
| `faults` | 10 | partly: the fault set is the suite's own injection state, not something a CSMS reads |
| `charging_profiles` | 6 | partly: 2.0.1 has no GetChargingProfiles, and the SetChargingProfile calls the run sent prove what the station was told, not what it kept |
| `reservations` | 5 | partly: the run's own reservations are known; the station's table is not |
| `display_state` | 3 | partly: same as driver_display |
| `evs` | 3 | not on the wire: the station's own EV state |
| `certificate_statuses` | 2 | not on the wire: the station's certificate status |
| `check_certificate_status` | 2 | not on the wire: the station's certificate status |
| `group_tokens` | 2 | partly: the station's own token-to-group map, which no message reports; the local list the run sent is what the station was told, not what it kept |
| `roots` | 2 | partly: GetInstalledCertificateIds returns the serial and issuer hashes of the installed roots, not the certificates, and the driver has no live view of the store to answer a synchronous read |
| `outbox` | 1 | not on the wire: the station's offline queue |
| `reserved` | 1 | partly: the run's own reservations are known; the station's table is not |

| Group | Cases |
| --- | --- |
| 1. Wire-derived substitute available | 1 |
| 2. Partly visible - a decision per case | 78 |
| 3. Rig action only - an omission, not a limitation | 79 |

A case that cannot run against a real station is a limitation, not a defect. The cases below
are not asserting the wrong thing; they are asserting something a CSMS cannot see or do. The
fix for each is the substitute named in its row, never a weaker assertion.

The groups move as the wire substitutes land, and that is not a regression: a case that
moves from wire-and-rig to rig-only has had one of its two obstacles removed and is closer to
running, not further. Read the groups as what still stands between a case and a real station,
not as a score.

The largest remaining item needs no vendor cooperation. `transaction` is read by 0 cases and
is answerable from the `TransactionEvent` frames the run already records - the same shape as
`auth_status`, a wire substitute for something the CSMS already sees, not a rig dependency.

## What this table cannot see

The rule is static: it follows names, not branches. A case that reads the station's own
memory through a helper which asks the wire instead - `_held` in the display block, which
returns `ctx.cp.display_messages` on the suite's own station and
`ctx.cp.reported_display_messages()` on a real one - still carries the name
`display_messages`, so it is still listed here as a case that stops. It does not stop. The
five display cases whose rows say so run against a real station, and the table keeps them
because the derivation cannot tell a routed read from a direct one; treat a row as a
question to check, not a verdict.

## What a CSMS cannot see

These cases assert something no OCPP message reports, so they are limitations rather than gaps.
GetDisplayMessages reports what the station stores - each message with its priority and its
state - and not which message won, nor what the driver is looking at. A row here is not an
invitation to write a weaker assertion; the answer is a rig that can report the display, or
nothing.

| Case | Why it cannot run | The line that decides it |
| --- | --- | --- |
| TC_O_13_CS | the display is a local output: the case waits for a message to appear at its start time | `ctx.cp.driver_display.get("message") == "Starts later"` |
| TC_O_22_CS | GetDisplayMessages reports what is stored, not which message won the priority | `ctx.check_equal("O22: the display shows the newer one", ctx.cp.driver_display.get("message"), "second in front")` |
| TC_O_24_CS | GetDisplayMessages reports what is stored, not which message won the priority | `ctx.check_equal("O24: the display shows the newer one", ctx.cp.driver_display.get("message"), "second always front")` |
| TC_O_27_CS | the display is a local output: the case waits for a transaction message to appear | `ctx.cp.driver_display.get("message") == "transaction starts later"` |
| TC_O_30_CS | GetDisplayMessages reports what is stored, not which transaction message won | `ctx.check_equal("O30: the display shows the newer one", ctx.cp.driver_display.get("message"), "second for the tx")` |
| TC_O_32_CS | GetDisplayMessages reports what is stored, not which transaction message won | `ctx.check_equal("O32: the display shows the newer one", ctx.cp.driver_display.get("message"), "second front for the tx")` |
| TC_O_36_CS | the case asserts what is rendered in the Charging state, which no message reports | `ctx.check_equal("O36: the message is on the display while the station is charging", ctx.cp.driver_display.get("message"), "charging only")` |
| TC_O_37_CS | the case asserts what is rendered in the Idle state, which no message reports | `ctx.check_equal("O37: the message is on the display while the station is idle", ctx.cp.driver_display.get("message"), "idle only")` |
| TC_O_38_CS | the case asserts what is rendered in the Unavailable state, which no message reports | `ctx.cp.driver_display.get("message") != "out of service"` |
| TC_O_39_CS | the case asserts the visible set in the Faulted state, and needs set_station_state from a rig first | `shown = [message.get("id") for message in ctx.cp.visible_display_messages()]` |

## The rule

Universe: every case registered in either edition (`all_cases()` and `all_cases21()`), counted
once per case id. For each case the script reads `case.run`, collects every `ctx.cp.<name>` it
touches, and follows the call graph into every function it calls that this package defines,
four calls deep - so a read inside a shared helper counts, because the case skips on it just
the same. Names `ExternalChargePoint` does not define are the ones that stop the case. Names
starting with an underscore are listed as station-internal by the driver (`_key` and
`_tx_update`), so those cases stop with a named skip like any other internal read instead of
raising an `AttributeError` that reads like the suite falling over.

The count is static: it does not subtract cases skipped earlier for a physical action or an
edition gate, so it is an upper bound on skips and a lower bound on reads.

## Keeping this current

Re-derive with `python3 scripts/external_coverage.py --check`, which fails when this page and
the code disagree, or `--write`, which regenerates it. The two curated columns - the substitute
and the group - are keyed by attribute in the script, with a per-case override where the same
attribute is answerable one way in one case and not in another, so a new case gets the
attribute's judgement without anybody filling a blank by hand.

| Case | Title | Block | Reads | Substitute | Group | Branch |
| --- | --- | --- | --- | --- | --- | --- |
| TC_A_112_CS | Update Charging Station Certificate by request of CSMS - Success - V2G Certificate -20 | A | `installed` | rig: GetInstalledCertificateIds has no ChargingStationCertificate type, so which station certificate is installed cannot be read from the CSMS side | 3 |  |
| TC_A_11_CS | Update Charging Station Certificate by request of CSMS - Success | A | `installed` | rig: GetInstalledCertificateIds has no ChargingStationCertificate type, so which station certificate is installed cannot be read from the CSMS side | 3 |  |
| TC_A_12_CS | Update Charging Station Certificate by request of CSMS - Success - V2G Certificate | A | `installed` | rig: GetInstalledCertificateIds has no ChargingStationCertificate type, so which station certificate is installed cannot be read from the CSMS side | 3 |  |
| TC_A_15_CS | Update Charging Station Certificate by request of CSMS - SignCertificateRequest Rejected | A | `installed` | rig: GetInstalledCertificateIds has no ChargingStationCertificate type, so which station certificate is installed cannot be read from the CSMS side | 3 |  |
| TC_A_FR25_CS | Update Charging Station Certificate by request of CSMS - renewed certificate discarded | A | `installed`, `own_certificate` | rig: GetInstalledCertificateIds has no ChargingStationCertificate type, so which station certificate is installed cannot be read from the CSMS side; rig: the certificate the station itself presents, which no message reports | 3 |  |
| TC_B_100_CS | Set new NetworkConnectionProfile - Identity and password | B | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_B_104_CS | Reset ImmediateAndResume - Without ongoing transaction | B | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_B_107_CS | Set new NetworkConnectionProfile - Add and remove slot from NetworkConfigurationPriority | B | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_B_109_CS | Set new NetworkConnectionProfile - identity set through SecurityCtrlr clears the slot | B | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_B_14_CS | Get Base Report - SummaryInventory | B | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_B_15_CS | Get Base Report - Not Supported base report | B | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_B_25_CS | Reset EVSE - Without ongoing transaction | B | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_B_47_CS | Migrate to new ConnectionProfile - Fallback after NetworkProfileConnectionAttempts - New CSMS Root | B | `roots` | partly: GetInstalledCertificateIds returns the serial and issuer hashes of the installed roots, not the certificates, and the driver has no live view of the store to answer a synchronous read | 2 |  |
| TC_B_50_CS | Migrate to new ConnectionProfile - Success - New CSMS Root - New CSMS | B | `roots` | partly: GetInstalledCertificateIds returns the serial and issuer hashes of the installed roots, not the certificates, and the driver has no live view of the store to answer a synchronous read | 2 |  |
| TC_C_105_CS | Payment terminal - authorization rejected | C | `payments`, `present_payment_token` | rig action `external.py` does not mirror | 3 |  |
| TC_C_106_CS | Payment terminal - authorization starts a transaction | C | `present_payment_token` | rig action `external.py` does not mirror | 3 |  |
| TC_C_107_CS | Payment terminal - authorization starts a transaction | C | `present_payment_token` | rig action `external.py` does not mirror | 3 |  |
| TC_C_108_CS | Payment terminal - VAT number validation | C | `validate_vat_number`, `vat_results` | rig action `external.py` does not mirror | 3 |  |
| TC_C_109_CS | Payment terminal - no EV connects within the timeout | C | `payments`, `present_payment_token` | rig action `external.py` does not mirror | 3 |  |
| TC_C_110_CS | Payment terminal - driver stops before the EV is connected | C | `cancel_payment`, `payments`, `present_payment_token` | rig action `external.py` does not mirror | 3 |  |
| TC_C_111_CS | Integrated Payment Terminal - Cancelation prior to transaction - stopped by EV driver | C | `cancel_payment`, `payments`, `present_payment_token` | rig action `external.py` does not mirror | 3 |  |
| TC_C_112_CS | Payment terminal - no EV connects after the CSMS authorized the payment | C | `payments`, `present_payment_token` | rig action `external.py` does not mirror | 3 |  |
| TC_C_113_CS | Payment terminal - authorization cancelled after the transaction started | C | `payments`, `present_payment_token` | rig action `external.py` does not mirror | 3 |  |
| TC_C_114_CS | Settlement at end of transaction - settled by CS, receipt by CS | C | `present_payment_token` | rig action `external.py` does not mirror | 3 | external |
| TC_C_115_CS | Settlement at end of transaction - settled by CSMS | C | `present_payment_token` | rig action `external.py` does not mirror | 3 | external |
| TC_C_116_CS | Settlement at end of transaction - settled by CS, receipt by CSMS | C | `present_payment_token` | rig action `external.py` does not mirror | 3 | external |
| TC_C_119_CS | Settlement - is rejected or fails - Failed | C | `present_payment_token` | rig action `external.py` does not mirror | 3 | external |
| TC_C_120_CS | Settlement - is rejected or fails - Rejected | C | `present_payment_token` | rig action `external.py` does not mirror | 3 | external |
| TC_C_121_CS | Incremental authorization - increasing enabled | C | `present_payment_token` | rig action `external.py` does not mirror | 3 | external |
| TC_C_122_CS | Incremental authorization - increasing disabled | C | `present_payment_token` | rig action `external.py` does not mirror | 3 | external |
| TC_C_127_CS | Ad hoc payment - QR code without parameters | C | `present_qr_payment` | rig action `external.py` does not mirror | 3 |  |
| TC_C_128_CS | Ad hoc payment - QR code with a maximum time | C | `present_qr_payment` | rig action `external.py` does not mirror | 3 |  |
| TC_C_129_CS | Ad hoc payment - QR code with a maximum cost | C | `present_qr_payment` | rig action `external.py` does not mirror | 3 |  |
| TC_C_130_CS | Ad hoc payment - QR code with a maximum energy | C | `present_qr_payment` | rig action `external.py` does not mirror | 3 |  |
| TC_C_14_CS | Authorization through authorization cache - GroupID equal to MasterPassGroupId | C | `group_tokens` | partly: the station's own token-to-group map, which no message reports; the local list the run sent is what the station was told, not what it kept | 2 | external |
| TC_C_21_CS | Offline authorization through local authorization list - Accepted | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_22_CS | Offline authorization through local authorization list - Invalid | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_23_CS | Offline authorization through local authorization list - Blocked | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_24_CS | Offline authorization through local authorization list - Expired | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_25_CS | Offline authorization through local authorization list - Local Authorization List > Authorization Cache | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_27_CS | Online authorization through local authorization list - Accepted | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_28_CS | Online authorization through local authorization list - Invalid | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_29_CS | Online authorization through local authorization list - Blocked | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_30_CS | Online authorization through local authorization list - Expired | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_31_CS | Online authorization through local authorization list - Invalid & Accepted | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_33_CS | Store Authorization Data in the Authorization Cache - Update on AuthorizeResponse | C | `stop_local` | rig: a stop at the station itself - the same idToken presented again, or a stop button | 3 |  |
| TC_C_34_CS | Store Authorization Data in the Authorization Cache - Update on TransactionResponse | C | `stop_local` | rig: a stop at the station itself - the same idToken presented again, or a stop button | 3 | external |
| TC_C_40_CS | Authorization by GroupId - Success with Local Authorization List | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_43_CS | Authorization by GroupId - Invalid status with Local Authorization List | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_C_45_CS | Authorization by GroupId - Master pass - Not able to start transaction | C | `group_tokens` | partly: the station's own token-to-group map, which no message reports; the local list the run sent is what the station was told, not what it kept | 2 |  |
| TC_C_46_CS | Store Authorization Data in the Authorization Cache - AuthCacheLifeTime | C | `auth`, `stop_local` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not; rig: a stop at the station itself - the same idToken presented again, or a stop button | 2 |  |
| TC_C_47_CS | Stop Transaction with a Master Pass - All transactions | C | `master_pass_stop` | rig action `external.py` does not mirror | 3 |  |
| TC_C_48_CS | Stop Transaction with a Master Pass - Specific transaction | C | `master_pass_stop` | rig action `external.py` does not mirror | 3 |  |
| TC_C_49_CS | Stop Transaction with a Master Pass - Without UI | C | `master_pass_stop` | rig action `external.py` does not mirror | 3 |  |
| TC_C_50_CS | Authorization using Contract Certificates 15118 - Online - Local contract certificate validation - Accepted | C | `install_contract_certificate`, `present_contract_certificate` | rig action `external.py` does not mirror | 3 | external |
| TC_C_51_CS | Authorization using Contract Certificates 15118 - Online - Local contract certificate validation - Rejected | C | `present_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_C_52_CS | Authorization using Contract Certificates 15118 - Online - Central contract certificate validation - Accepted | C | `installed`, `present_contract_certificate` | rig: GetInstalledCertificateIds has no ChargingStationCertificate type, so which station certificate is installed cannot be read from the CSMS side; rig action `external.py` does not mirror | 3 | external |
| TC_C_53_CS | Authorization using Contract Certificates 15118 - Online - Central contract validation fails | C | `present_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_C_54_CS | Authorization using Contract Certificates 15118 - Offline - ContractValidationOffline is true | C | `auth`, `present_contract_certificate` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not; rig action `external.py` does not mirror | 2 |  |
| TC_C_55_CS | Authorization using Contract Certificates 15118 - Offline - ContractValidationOffline is false | C | `auth`, `present_contract_certificate` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not; rig action `external.py` does not mirror | 2 |  |
| TC_C_58_CS | Online authorization through local authorization list - LocalAuthListDisablePostAuthorize | C | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_D_01_CS | Send Local Authorization List - Full | D | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_D_02_CS | Send Local Authorization List - Differential Update | D | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_D_03_CS | Send Local Authorization List - Differential Remove | D | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_D_04_CS | Send Local Authorization List - Full with empty list | D | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_D_05_CS | Send Local Authorization List - Differential with empty list | D | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_D_06_CS | Send Local Authorization List - VersionMismatch | D | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_D_07_CS | Send Local Authorization List - Persistent over reboot | D | `auth` | partly: AuthCtrlr settings are readable with GetVariables; the cache contents are not | 2 |  |
| TC_E_01_CS | Start transaction options - PowerPathClosed | E | `close_power_path` | rig action `external.py` does not mirror | 3 |  |
| TC_E_101_CS | Transactions with fixed cost, energy or time - CSMS calculates costs and CS specifies limit | E | `set_transaction_limit` | rig action `external.py` does not mirror | 3 | external |
| TC_E_102_CS | Transactions with fixed cost, energy or time - CSMS and CS both specify limits | E | `set_transaction_limit` | rig action `external.py` does not mirror | 3 | external |
| TC_E_108_CS | Transactions with fixed cost, energy or time - CS calculates costs and specifies limit | E | `set_transaction_limit` | rig action `external.py` does not mirror | 3 | external |
| TC_E_112_CS | Resuming transaction after interruption - TxAllowEnergyTransferResumption is false | E | `power_loss` | rig action `external.py` does not mirror | 3 | external |
| TC_E_113_CS | Resuming transaction after interruption - TxAllowEnergyTransferResumption is true | E | `power_loss` | rig action `external.py` does not mirror | 3 | external |
| TC_E_114_CS | Resuming transaction after interruption - Powerloss - TxResumptionTimeout absent | E | `power_loss` | rig action `external.py` does not mirror | 3 | external |
| TC_E_115_CS | Resuming transaction after interruption - Powerloss - TxResumptionTimeout = 0 | E | `power_loss` | rig action `external.py` does not mirror | 3 | external |
| TC_E_116_CS | Resuming transaction after interruption - Powerloss - TxResumptionTimeout expired | E | `power_loss` | rig action `external.py` does not mirror | 3 | external |
| TC_E_11_CS | Start transaction options - DataSigned | E | `sign_data` | rig action `external.py` does not mirror | 3 |  |
| TC_E_39_CS | Stop transaction options - Deauthorized - timeout | E | `tx_start_points` | rig action `external.py` does not mirror | 3 |  |
| TC_E_46_CS | End of charging process 15118 | E | `ev_session_stop`, `present_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_G_20_CS | Connector status Notification - Lock Failure | G | `connector_lock_failure` | rig action `external.py` does not mirror | 3 |  |
| TC_H_03_CS | Reserve a specific EVSE - Occupied - EVSE Reserved | H | `reservations` | partly: the run's own reservations are known; the station's table is not | 2 |  |
| TC_H_09_CS | Reserve an unspecified EVSE - Occupied - EVSE Reserved | H | `reserved` | partly: the run's own reservations are known; the station's table is not | 2 |  |
| TC_H_13_CS | Reserve an unspecified EVSE - Rejected | H | `reservations` | partly: the run's own reservations are known; the station's table is not | 2 |  |
| TC_H_17_CS | Cancel reservation of an EVSE - Success | H | `reservations` | partly: the run's own reservations are known; the station's table is not | 2 |  |
| TC_H_19_CS | Reserve a specific EVSE - Use a reserved EVSE with GroupId | H | `reservations` | partly: the run's own reservations are known; the station's table is not | 2 | external |
| TC_H_22_CS | Reserve a specific EVSE - Configured to Reject | H | `reservations` | partly: the run's own reservations are known; the station's table is not | 2 |  |
| TC_I_01_CS | Show EV Driver running total cost during charging - costUpdatedRequest | I | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_I_02_CS | Show EV Driver Final Total Cost After Charging | I | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_I_07_CS | Show EV Driver running total cost during charging - transactionEventResponse | I | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_I_106_CS | Tariff - structure validation and persistence | I | `evs` | not on the wire: the station's own EV state | 2 |  |
| TC_I_108_CS | Receive Driver Tariff - CS cannot process tariff - Deauthorize | I | `_key`, `evs` | `_key` is private on the station, so the case stops with a named skip: it indexes the station's own transaction state by a key a CSMS never sees; not on the wire: the station's own EV state | 2 |  |
| TC_K_02_CS | Set Charging Profile - TxProfile without ongoing transaction on the EVSE | K | `charging_profiles` | partly: 2.0.1 has no GetChargingProfiles, and the SetChargingProfile calls the run sent prove what the station was told, not what it kept | 2 |  |
| TC_K_04_CS | Replace charging profile - With chargingProfileId | K | `charging_profiles` | partly: 2.0.1 has no GetChargingProfiles, and the SetChargingProfile calls the run sent prove what the station was told, not what it kept | 2 |  |
| TC_K_06_CS | Clear Charging Profile - With stackLevel/purpose combination | K | `charging_profiles` | partly: 2.0.1 has no GetChargingProfiles, and the SetChargingProfile calls the run sent prove what the station was told, not what it kept | 2 |  |
| TC_K_102_CS | Set Charging Profile - limitAtSoc | K | `set_ev_soc` | rig action `external.py` does not mirror | 3 | external |
| TC_K_114_CS | Charging with load leveling based on High Level Communication - EV initiated renegotiation | K | `notify_ev_charging_needs` | rig action `external.py` does not mirror | 3 | external |
| TC_K_115_CS | Charging with load leveling based on High Level Communication - DynamicControl | K | `notify_ev_charging_needs` | rig action `external.py` does not mirror | 3 | external |
| TC_K_116_CS | Charging with load leveling based on High Level Communication - EV renegotiation | K | `notify_ev_charging_needs` | rig action `external.py` does not mirror | 3 | external |
| TC_K_119_CS | Priority Charging - Requesting priority charging locally | K | `driver_display`, `request_priority_charging` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire; rig action `external.py` does not mirror | 2 | external |
| TC_K_11_CS | Set Charging Profile - Unable to set TxProfile on all EVSE at once | K | `charging_profiles` | partly: 2.0.1 has no GetChargingProfiles, and the SetChargingProfile calls the run sent prove what the station was told, not what it kept | 2 | external |
| TC_K_124_CS | EMS Control - External Charging Limit in report | K | `apply_external_limit` | rig action `external.py` does not mirror | 3 |  |
| TC_K_125_CS | EMS Control - Dynamic charging profiles in report | K | `charging_profiles`, `faults` | partly: 2.0.1 has no GetChargingProfiles, and the SetChargingProfile calls the run sent prove what the station was told, not what it kept; partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_K_135_CS | Set Charging Profile - Unsupported feature - EvseSleep | K | `_tx_update`, `evse_sleep` | `_tx_update` is private on the station, so the case stops with a named skip: it drives the station's own transaction state machine, which no message can do; rig action `external.py` does not mirror | 2 | external |
| TC_K_14_CS | Set Charging Profile - Unexisting EVSEid | K | `evs` | not on the wire: the station's own EV state | 2 |  |
| TC_K_19_CS | Set Charging Profile - ChargingProfileKind is Recurring | K | `charging_profiles` | partly: 2.0.1 has no GetChargingProfiles, and the SetChargingProfile calls the run sent prove what the station was told, not what it kept | 2 |  |
| TC_K_47_CS | Get Composite Schedule - Unknown EVSEId | K | `evs` | not on the wire: the station's own EV state | 2 |  |
| TC_K_52_CS | EMS Control - Set / Update External Charging Limit - ChargingStationExternalConstraints in report | K | `install_external_constraint` | rig action `external.py` does not mirror | 3 |  |
| TC_K_53_CS | Charging with load leveling based on High Level Communication - Success | K | `notify_ev_charging_needs`, `present_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_K_54_CS | Charging with load leveling based on High Level Communication - No SASchedule (rejected) | K | `notify_ev_charging_needs`, `present_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_K_56_CS | Charging with load leveling based on High Level Communication - Offline | K | `notify_ev_charging_needs`, `present_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_K_57_CS | Renegotiating a Charging Schedule - Initiated by EV | K | `notify_ev_charging_needs`, `present_contract_certificate` | rig action `external.py` does not mirror | 3 | external |
| TC_K_58_CS | Renegotiating a Charging Schedule - Initiated by CSMS | K | `present_contract_certificate` | rig action `external.py` does not mirror | 3 | external |
| TC_M_100_CS | Certificate Installation EV - ISO 15118-20 | M | `request_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_M_24_CS | Get Charging Station Certificate status - Success | M | `certificate_statuses`, `check_certificate_status` | not on the wire: the station's certificate status | 2 |  |
| TC_M_25_CS | Get Charging Station Certificate status - Rejected | M | `certificate_statuses`, `check_certificate_status` | not on the wire: the station's certificate status | 2 |  |
| TC_M_26_CS | Certificate Installation EV - ISO15118-2 - Success | M | `present_contract_certificate`, `request_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_M_27_CS | Certificate Installation EV - Failed | M | `present_contract_certificate`, `request_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_M_28_CS | Certificate Update EV - Success | M | `present_contract_certificate`, `request_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_M_29_CS | Certificate Update EV - Failed | M | `present_contract_certificate`, `request_contract_certificate` | rig action `external.py` does not mirror | 3 |  |
| TC_N_21_CS | Alert Event - Caused by hardwired trigger | N | `set_evse_power` | rig action `external.py` does not mirror | 3 | external |
| TC_N_23_CS | Offline Notification - OfflineMonitoringEventQueuingSeverity set higher than severityLevel of the monitor | N | `outbox` | not on the wire: the station's offline queue | 2 | external |
| TC_N_26_CS | Retrieve Log Information - Diagnostics Log - Upload failed | N | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_N_36_CS | Retrieve Log Information - Second Request | N | `faults` | partly: the fault set is the suite's own injection state, not something a CSMS reads | 2 |  |
| TC_N_41_CS | Set Variable Monitoring - Return to FactoryDefault | N | `monitors` | GetMonitoringReport | 1 |  |
| TC_N_52_CS | Set Variable Monitoring - Removing a VariableMonitor | N | `set_evse_power` | rig action `external.py` does not mirror | 3 | external |
| TC_N_63_CS | Clear Customer Information - Clear and report - customerCertificate | N | `contract_certificate_hash_data`, `install_contract_certificate` | not on the wire: the contract certificate the station holds; rig action `external.py` does not mirror | 2 |  |
| TC_O_06_CS | Set Display Message - Specific transaction - Success | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_O_101_CS | Set Display Message - Language preference of the EV Driver | O | `_key`, `driver_language` | `_key` is private on the station, so the case stops with a named skip: it indexes the station's own transaction state by a key a CSMS never sees; not on the wire: the language the station shows | 2 | external |
| TC_O_13_CS | Set Display Message - Display message at StartTime | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 |  |
| TC_O_14_CS | Set Display Message - Remove message after EndTime | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_O_22_CS | Set Display Message - Multiple In front priority | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 |  |
| TC_O_24_CS | Set Display Message - Second Alwaysfront priority | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 |  |
| TC_O_27_CS | Set Display Message - Specific transaction - Display message at StartTime | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_O_28_CS | Set Display Message - Specific transaction - Remove message after EndTime | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_O_30_CS | Set Display Message - Specific transaction - Multiple In front priority | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_O_32_CS | Set Display Message - Specific transaction - Second Alwaysfront priority | O | `driver_display` | partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_O_36_CS | Set Display Message - State Charging | O | `display_state`, `driver_display` | partly: same as driver_display; partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_O_37_CS | Set Display Message - State Idle | O | `display_state`, `driver_display` | partly: same as driver_display; partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 | external |
| TC_O_38_CS | Set Display Message - State Unavailable | O | `display_state`, `driver_display` | partly: same as driver_display; partly: messages the CSMS set can be mirrored; text the station shows on its own is not on the wire | 2 |  |
| TC_O_39_CS | Set Display Message - State Faulted | O | `set_station_state`, `visible_display_messages` | rig action `external.py` does not mirror; partly: same as driver_display | 2 |  |
| TC_Q_101_CS | V2X Authorisation - ISO15118-20 - processing charging needs | Q | `notify_ev_charging_needs` | rig action `external.py` does not mirror | 3 | external |
| TC_Q_102_CS | V2X Authorisation - ISO15118-20 - charging only before starting V2X | Q | `notify_ev_charging_needs` | rig action `external.py` does not mirror | 3 | external |
| TC_Q_103_CS | V2X Authorisation - ISO15118-20 - charging needs rejected | Q | `faults`, `notify_ev_charging_needs` | partly: the fault set is the suite's own injection state, not something a CSMS reads; rig action `external.py` does not mirror | 2 | external |
| TC_Q_104_CS | V2X Authorisation - ISO15118-20 - scheduled control | Q | `notify_ev_charging_needs` | rig action `external.py` does not mirror | 3 | external |
| TC_Q_107_CS | V2X Authorisation - ISO15118-20 - charging only before starting V2X | Q | `notify_ev_charging_needs` | rig action `external.py` does not mirror | 3 | external |
| TC_Q_110_CS | Central V2X control with dynamic CSMS setpoint - pull | Q | `pull_dynamic_schedule_update` | rig action `external.py` does not mirror | 3 | external |
| TC_Q_111_CS | External V2X control - with a charging profile from CSMS - setpoint | Q | `set_external_setpoint` | rig action `external.py` does not mirror | 3 |  |
| TC_Q_112_CS | External V2X control - with a charging profile from CSMS - limit | Q | `set_external_limits` | rig action `external.py` does not mirror | 3 |  |
| TC_Q_113_CS | External V2X control - with a charging profile from CSMS - duration expired | Q | `set_external_limits` | rig action `external.py` does not mirror | 3 |  |
| TC_Q_114_CS | External V2X control - with a charging profile from an External System - dynamic external limits | Q | `apply_single_external_limit` | rig action `external.py` does not mirror | 3 |  |
| TC_Q_115_CS | External V2X control - with a charging profile from an External System - dynamic setpoint | Q | `apply_single_external_limit` | rig action `external.py` does not mirror | 3 |  |
| TC_Q_116_CS | External V2X control - with a charging profile from an External System - scheduled limits | Q | `apply_external_limit_schedule` | rig action `external.py` does not mirror | 3 |  |
| TC_Q_125_CS | EVSE sleep - supported | Q | `_tx_update`, `evse_sleep`, `notify_ev_charging_needs` | `_tx_update` is private on the station, so the case stops with a named skip: it drives the station's own transaction state machine, which no message can do; rig action `external.py` does not mirror | 2 | external |
| TC_Q_126_CS | EVSE sleep - not supported | Q | `_tx_update`, `evse_sleep`, `notify_ev_charging_needs` | `_tx_update` is private on the station, so the case stops with a named skip: it drives the station's own transaction state machine, which no message can do; rig action `external.py` does not mirror | 2 | external |
| TC_Q_127_CS | Set Charging Profile - Idle period values | Q | `notify_ev_charging_needs` | rig action `external.py` does not mirror | 3 | external |
| TC_R_105_CS | Configure DER control - Superseding active DER control | R | `der_controls` | rig action `external.py` does not mirror | 3 |  |
| TC_S_105_CS | Battery Swap - Charging - Battery Swap Charging | S | `charge_battery` | rig action `external.py` does not mirror | 3 | external |
