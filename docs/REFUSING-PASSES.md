# The cases that pass against a station that refuses every CSMS request

A paid report has to account for every green line. This page accounts for the 102 cases of the 2.1
list that pass when the station refuses every request the CSMS sends it, so that a reader does not
have to assume the number is fine.

Measured 1 January 2027 against the reference station in this repository with every CSMS request
refused with `NotSupported` (`/tmp/tree21.py`, MODE=refuse), 539 cases registered by
`runner21.register_all()`, 5 s per-case cap, concurrency 4. The sweep's whole result was 122 error,
279 fail, 102 pass, 35 skip, 1 station_lost.

## What the refusal actually cuts

The instrument replaces the station's handler for every CSMS-initiated request. It does not stop the
station booting, sending its own messages, charging, or answering anything it initiates itself. So a
case can only be affected by this refusal if its body asks the CSMS to send a request.

Of the 102:

- **100 send no CSMS request of their own.** Their body contains no `ctx.send` and no
  `ctx.csms.call`, so the refusal has no lever on them: what they observe is what the station sent
  on its own. That is a fact about the code, not a judgement.
- **2 are the i_tariff cases whose assertion is the refusal itself**: `TC_I_103_CS` and
  `TC_I_112_CS` assert that the station answers `SetDefaultTariff` and `ClearTariffs` with a
  CALLERROR. They pass here because they got exactly the outcome they test, and they are the two
  entries the direct-call ratchet keeps on purpose.

## They are not empty verdicts

None of the 102 passes with zero checks. The 102 make 1698 checks between them, 10 to 25 per case,
every one of them ok. So the pass is not a case that asserted nothing; the question each one has to
answer is whether its assertions can be true of a station that never accepted a CSMS request.

## The groups, by what each case touches

| Cases | File | Ids |
| --- | --- | --- |

| 55 | `shared_core_conditional.py` | TC_C_14_CS TC_C_26_CS TC_C_33_CS TC_C_34_CS TC_C_36_CS TC_C_39_CS TC_C_41_CS TC_C_42_CS TC_C_44_CS TC_C_45_CS TC_C_46_CS TC_C_47_CS TC_C_48_CS TC_C_49_CS TC_C_56_CS TC_C_57_CS TC_E_01_CS TC_E_02_CS TC_E_03_CS TC_E_04_CS TC_E_06_CS TC_E_07_CS TC_E_08_CS TC_E_09_CS TC_E_10_CS TC_E_11_CS TC_E_12_CS TC_E_14_CS TC_E_15_CS TC_E_16_CS TC_E_17_CS TC_E_19_CS TC_E_20_CS TC_E_22_CS TC_E_24_CS TC_E_25_CS TC_E_26_CS TC_E_27_CS TC_E_37_CS TC_E_38_CS TC_E_43_CS TC_E_44_CS TC_E_45_CS TC_E_52_CS TC_E_54_CS TC_G_20_CS TC_I_02_CS TC_I_07_CS TC_J_04_CS TC_J_06_CS TC_J_08_CS TC_J_11_CS TC_K_15_CS TC_N_22_CS TC_N_23_CS |
| 21 | `c_authorization.py` | TC_C_08_CS TC_C_103_CS TC_C_105_CS TC_C_106_CS TC_C_107_CS TC_C_108_CS TC_C_110_CS TC_C_112_CS TC_C_113_CS TC_C_127_CS TC_C_128_CS TC_C_129_CS TC_C_12_CS TC_C_130_CS TC_C_13_CS TC_C_16_CS TC_C_17_CS TC_C_18_CS TC_C_21_CS TC_C_31_CS TC_C_40_CS |
| 7 | `c_settlement.py` | TC_E_102_CS TC_E_104_CS TC_E_112_CS TC_E_113_CS TC_E_114_CS TC_E_115_CS TC_E_116_CS |
| 5 | `b_provisioning.py` | TC_B_01_CS TC_B_03_CS TC_B_51_CS TC_B_52_CS TC_B_57_CS |
| 5 | `a_security.py` | TC_A_01_CS TC_A_04_CS TC_A_05_CS TC_A_06_CS TC_A_07_CS |
| 3 | `shared_core_mandatory.py` | TC_E_40_CS TC_G_01_CS TC_G_02_CS |
| 2 | `i_tariff.py` | TC_I_103_CS TC_I_112_CS |
| 2 | `q_bpt.py` | TC_Q_102_CS TC_Q_103_CS |
| 2 | `q_v2x.py` | TC_Q_100_CS TC_Q_130_CS |

## What is still to be judged, case by case

The structural part above is settled. The part that needs reading, not counting, is whether each
case's own assertions are about traffic the station sent (unaffected by the refusal) or about an
answer to a request (which the refusal should have broken). Those two are told apart by the case
body, not by the check count, and the work is to read the 55 `shared_core_conditional` cases and the
21 `c_authorization` cases against that question and mark any that reads as a false pass. Until that
reading is done this page claims only what was measured: 102 pass, 100 of them make no CSMS request
of their own, 2 assert the refusal, 1698 checks all ok, and the per-case judgement is open.
