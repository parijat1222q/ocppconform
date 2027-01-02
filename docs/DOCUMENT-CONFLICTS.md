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

## Part 6 cites requirement ids Part 2 does not contain

Part 6 Edition 4's own Requirement(s) lines name six requirement ids that the Edition 4 Part 2
Specification does not contain. They are absent from that specification, its Appendices v1.5, the
OCPP-J specification and the 2026-11 errata, and each sits in a gap in its own section's numbering.
The case records keep the ids exactly as the case document gives them and say in
`requirements_source` that Part 6 is where they come from, so no reader is told Part 2 says
something it does not. The 2023-06-30 printing of Part 6 names three of the same six.

| Requirement id | Part 6 names it at | Part 2 of the same edition has | Cases that cite it |
| --- | --- | --- | --- |
| A02.FR.09 | TC_A_11_CS, page 15 | A02 requirements 1-8 and 10-21, then 28-29: no 9 | TC_A_11_CS |
| E06.FR.17 | TC_J_03_CS, page 317 | E06 requirements 1-4 and 6-16: no 17 | TC_J_03_CS, TC_J_10_CS |
| E07.FR.03 | TC_B_41_CS page 65, TC_B_22_CS page 59, TC_B_27_CS page 69 | E07 requirements 1-2 and 4-12: no 3 | TC_B_21_CS, TC_B_22_CS, TC_B_26_CS, TC_B_27_CS, TC_B_41_CS |
| E07.FR.13 | TC_J_03_CS, page 317 | E07 requirements 1-2 and 4-12: no 13 | TC_J_03_CS, TC_J_10_CS |
| H01.FR.13 | TC_H_04_CS page 283, TC_H_10_CS page 290 | H01 requirements 1-7, 9, 11-12, 14-20, 23-24: no 13 | TC_H_04_CS, TC_H_10_CS |
| M01.FR.02 | TC_M_27_CS, page 452 | M01 has requirement 1 only: no 2 | TC_M_27_CS |

## Part 6 names no requirement at all

Four charge-point cases have no requirement id to cite, because the case document's own
Requirement(s) line names none. The field holds nothing for them and each record carries a note
saying so, with the document and page, rather than a sentence standing where an id belongs.

| Case | Part 6 Edition 4 page | Its Requirement(s) line |
| --- | --- | --- |
| TC_C_53_CS | 155 | N/a |
| TC_K_03_CS | 329 | N/a |
| TC_N_21_CS | 484 | blank |
| TC_N_43_CS | 515 | N/a |
