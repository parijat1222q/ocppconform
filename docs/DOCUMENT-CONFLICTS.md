# Where the documents disagree with the schema, or with each other

Every case where a 2.1 document says something the schema forbids, or where two places in the
documents say different things, and how the case resolves it. One row per conflict, with the
evidence a reader needs to check it without our help: the document and its page, the schema file
and the printing it came from, and the value that is in one and not the other.

This is the record that the suite was built by reading the documents rather than by copying a
neighbouring case. It is not printed in the report.

| Case | The document says | The schema or the other place says | What the case does |
| --- | --- | --- | --- |
| TC_C_17_CS | Errata 2026-11, section 6.2.12, page 130: step 5 is `triggerReason SuspendedEVSE` with `transactionInfo.chargingState SuspendedEVSE` | 2.1 Part 3 `TransactionEventRequest.json`, from the 2025-12-03 download (`OCPP-2.1_part3_JSON_schemas.zip`): `TriggerReasonEnumType` has 29 values and `SuspendedEVSE` is not one of them. It is a `transactionInfo.chargingState` value | Asserts `chargingState SuspendedEVSE`, which is what the step is about and what the schema allows; the station sends `triggerReason ChargingStateChanged`. Enforcing the errata's literal value failed the case on its own schema check |
| TC_K_135_CS | Part 6, Edition 2 (2025-12-03), TC_K_135_CS step 2, pages 592-595: `status` must be `Rejected` with `statusInfo.reasonCode` `InvalidSchedule` | Same edition, TC_Q_126_CS step 2, for the same unsupported `evseSleep`: `status` must be `Accepted`. Part 2 of the same edition, Q10 error handling row 7: a station that does not support `evseSleep` ignores it | Follows Q_126 and Part 2 (Accepted, `evseSleep` reported false): Part 2 section 2.1.2 gives requirements precedence over text, and Q10's row is the requirement |
| TC_B_24_CS | Errata 2026-11, section 6.2.4, page 63: `ReservationCtrlr.ReservationEnabled` is set to true | Part 2 of the same edition, section 2.9.1: the section is headed `ReservationEnabled` but the variable table row is `componentName ReservationCtrlr`, `variableName Enabled`. There is no variable called `ReservationEnabled` | Sets `ReservationCtrlr.Enabled`, the row, not the heading |

## How to read a row

A document-vs-schema conflict is resolved in favour of the schema only where the schema is what a
station validates itself against, and the resolution is recorded in the case's own notes. A
document-vs-document conflict is resolved by the precedence rule the specification itself states
(Part 2 section 2.1.2 for the 2.1 edition), and the case says which side it follows and why.

Neither resolution is ever "whatever our station already does". If a later printing removes the
conflict, the test that asserts it is gone fails, and the case picks up the check.
