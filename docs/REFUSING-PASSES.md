# The cases that pass against a station that refuses every CSMS request

A paid report has to account for every green line. This page accounts for the 102 cases of the 2.1
list that pass when the station refuses every request the CSMS sends it, and it answers the question
a reader would otherwise have to take on trust: does each of them still catch the defect it exists
to catch?

Measured 1 January 2027 against the reference station in this repository with every CSMS request
refused with `NotSupported`, 539 cases from `runner21.register_all()`, 5 s per-case cap, concurrency
4. The sweep's whole result was 122 error, 279 fail, 102 pass, 35 skip, 1 station_lost.

## The method

A case that passes on a refusing station proves nothing by itself: the question is whether it would
still pass with its own defect present. So each of the 102 was run again, refusal still in place,
with each fault the catalogue declares for it planted on the station - 170 faults over the 102. A
case that goes red with its fault planted is doing its job and the refusal is irrelevant to it. A
case that stays green with its fault planted measures nothing, whatever its body appears to assert.

Three cases stayed green on every fault. All three assert a refusal themselves, so the refusal
instrument answers their question for them and hides the fault; they were run a third time with the
fault planted and no refusal at all.

## The result

- **99 of the 102 go red with their own fault planted**, with the refusal still on.
- **The other 3** - `TC_I_103_CS`, `TC_I_112_CS`, `TC_K_15_CS` - pass every fault while the refusal
  is on, because each one asserts that the station REFUSES a request. Run without the refusal they
  fail on exactly the check the catalogue names for them: `TC_I_103: the tariff is refused with a
  call error`, `TC_I_112: the clear is refused with a call error`, `K15: the call is answered with a
  CALLERROR NotSupported`.
- **So 102 of 102 catch their declared fault.** None of the 102 measures nothing.
- Of the 166 runs that went red, **142 failed on the check the fault declares**. The 24 that did not
  are below, and they are not false passes - they went red - but the fault did not land where the
  catalogue says it would.

## The 24 that went red without naming the declared check

- **22 are errors, all on the offline faults** (`offline_status_not_reported`,
  `offline_events_not_queued`, `offline_transaction_not_queued`, `offline_stop_not_queued`,
  `offline_group_stop_not_queued`, `offline_event_lost`, `offline_unknown_id_starts_charging`, and the
  stop-trigger faults on TC_E_06/07/08/15). The case raises instead of failing a check, because the
  station's replay path meets a CSMS that refuses its queued messages. Four of them - `TC_B_51_CS`,
  `TC_E_40_CS`, `TC_E_43_CS`, `TC_N_22_CS` - were re-run with the fault and no refusal and each one
  failed cleanly on its declared check. So the error is the refusal stacking on the fault, not the
  case failing to catch it. It is the same escape class as the four `GetTransactionStatus` cases.
- **2 are fails on a different check**: `TC_C_08_CS` with `cache_ignored` fails on "the second
  presentation starts the charge without another Authorize", and `TC_C_12_CS` with
  `csms_accepted_ignored` fails on "energy transfer is started", where the catalogue expects a
  different check to be the one that catches them. The case catches the defect; the catalogue's
  `expected_check` is the wrong line for these two.

## Per case

| Case | Faults planted | Caught | Note |
| --- | --- | --- | --- |

| `TC_A_01_CS` | 1 | 1 of 1 |  |
| `TC_A_04_CS` | 1 | 1 of 1 |  |
| `TC_A_05_CS` | 1 | 1 of 1 |  |
| `TC_A_06_CS` | 1 | 1 of 1 |  |
| `TC_A_07_CS` | 1 | 1 of 1 |  |
| `TC_B_01_CS` | 1 | 1 of 1 |  |
| `TC_B_03_CS` | 1 | 1 of 1 |  |
| `TC_B_51_CS` | 1 | 1 of 1 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_B_52_CS` | 1 | 1 of 1 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_B_57_CS` | 1 | 1 of 1 |  |
| `TC_C_08_CS` | 2 | 2 of 2 | caught on a different check than the catalogue names |
| `TC_C_103_CS` | 1 | 1 of 1 |  |
| `TC_C_105_CS` | 1 | 1 of 1 |  |
| `TC_C_106_CS` | 1 | 1 of 1 |  |
| `TC_C_107_CS` | 1 | 1 of 1 |  |
| `TC_C_108_CS` | 1 | 1 of 1 |  |
| `TC_C_110_CS` | 1 | 1 of 1 |  |
| `TC_C_112_CS` | 1 | 1 of 1 |  |
| `TC_C_113_CS` | 1 | 1 of 1 |  |
| `TC_C_127_CS` | 1 | 1 of 1 |  |
| `TC_C_128_CS` | 1 | 1 of 1 |  |
| `TC_C_129_CS` | 1 | 1 of 1 |  |
| `TC_C_12_CS` | 2 | 2 of 2 | caught on a different check than the catalogue names |
| `TC_C_130_CS` | 1 | 1 of 1 |  |
| `TC_C_13_CS` | 2 | 2 of 2 |  |
| `TC_C_14_CS` | 2 | 2 of 2 |  |
| `TC_C_16_CS` | 2 | 2 of 2 |  |
| `TC_C_17_CS` | 2 | 2 of 2 |  |
| `TC_C_18_CS` | 2 | 2 of 2 |  |
| `TC_C_21_CS` | 2 | 2 of 2 |  |
| `TC_C_26_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_C_31_CS` | 2 | 2 of 2 |  |
| `TC_C_33_CS` | 2 | 2 of 2 |  |
| `TC_C_34_CS` | 2 | 2 of 2 |  |
| `TC_C_36_CS` | 2 | 2 of 2 |  |
| `TC_C_39_CS` | 2 | 2 of 2 |  |
| `TC_C_40_CS` | 2 | 2 of 2 |  |
| `TC_C_41_CS` | 2 | 2 of 2 |  |
| `TC_C_42_CS` | 2 | 2 of 2 |  |
| `TC_C_44_CS` | 2 | 2 of 2 |  |
| `TC_C_45_CS` | 2 | 2 of 2 |  |
| `TC_C_46_CS` | 2 | 2 of 2 |  |
| `TC_C_47_CS` | 2 | 2 of 2 |  |
| `TC_C_48_CS` | 2 | 2 of 2 |  |
| `TC_C_49_CS` | 2 | 2 of 2 |  |
| `TC_C_56_CS` | 2 | 2 of 2 |  |
| `TC_C_57_CS` | 2 | 2 of 2 |  |
| `TC_E_01_CS` | 2 | 2 of 2 |  |
| `TC_E_02_CS` | 2 | 2 of 2 |  |
| `TC_E_03_CS` | 2 | 2 of 2 |  |
| `TC_E_04_CS` | 2 | 2 of 2 |  |
| `TC_E_06_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_E_07_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_E_08_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_E_09_CS` | 2 | 2 of 2 |  |
| `TC_E_102_CS` | 1 | 1 of 1 |  |
| `TC_E_104_CS` | 1 | 1 of 1 |  |
| `TC_E_10_CS` | 2 | 2 of 2 |  |
| `TC_E_112_CS` | 2 | 2 of 2 |  |
| `TC_E_113_CS` | 1 | 1 of 1 |  |
| `TC_E_114_CS` | 1 | 1 of 1 |  |
| `TC_E_115_CS` | 1 | 1 of 1 |  |
| `TC_E_116_CS` | 1 | 1 of 1 |  |
| `TC_E_11_CS` | 2 | 2 of 2 |  |
| `TC_E_12_CS` | 2 | 2 of 2 |  |
| `TC_E_14_CS` | 2 | 2 of 2 |  |
| `TC_E_15_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_E_16_CS` | 2 | 2 of 2 |  |
| `TC_E_17_CS` | 2 | 2 of 2 |  |
| `TC_E_19_CS` | 2 | 2 of 2 |  |
| `TC_E_20_CS` | 2 | 2 of 2 |  |
| `TC_E_22_CS` | 2 | 2 of 2 |  |
| `TC_E_24_CS` | 2 | 2 of 2 |  |
| `TC_E_25_CS` | 2 | 2 of 2 |  |
| `TC_E_26_CS` | 2 | 2 of 2 |  |
| `TC_E_27_CS` | 2 | 2 of 2 |  |
| `TC_E_37_CS` | 2 | 2 of 2 |  |
| `TC_E_38_CS` | 2 | 2 of 2 |  |
| `TC_E_40_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_E_43_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_E_44_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_E_45_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_E_52_CS` | 2 | 2 of 2 |  |
| `TC_E_54_CS` | 2 | 2 of 2 |  |
| `TC_G_01_CS` | 2 | 2 of 2 |  |
| `TC_G_02_CS` | 2 | 2 of 2 |  |
| `TC_G_20_CS` | 2 | 2 of 2 |  |
| `TC_I_02_CS` | 2 | 2 of 2 |  |
| `TC_I_07_CS` | 2 | 2 of 2 |  |
| `TC_I_103_CS` | 1 | 0 of 1 | asserts a refusal; caught without the refusal |
| `TC_I_112_CS` | 1 | 0 of 1 | asserts a refusal; caught without the refusal |
| `TC_J_04_CS` | 2 | 2 of 2 |  |
| `TC_J_06_CS` | 2 | 2 of 2 |  |
| `TC_J_08_CS` | 2 | 2 of 2 |  |
| `TC_J_11_CS` | 2 | 2 of 2 |  |
| `TC_K_15_CS` | 2 | 0 of 2 | asserts a refusal; caught without the refusal |
| `TC_N_22_CS` | 2 | 2 of 2 | error with the fault planted (offline replay meets a refusing CSMS) |
| `TC_N_23_CS` | 2 | 2 of 2 |  |
| `TC_Q_100_CS` | 1 | 1 of 1 |  |
| `TC_Q_102_CS` | 1 | 1 of 1 |  |
| `TC_Q_103_CS` | 1 | 1 of 1 |  |
| `TC_Q_130_CS` | 1 | 1 of 1 |  |

## What this does and does not establish

It establishes that none of the 102 is an empty green line: each one fails when the defect it exists
to catch is put in front of it. That is the claim the page makes.

It does not establish that the 102 assert anything about a station's answers to CSMS requests - they
mostly cannot, since 100 of them send no CSMS request of their own. It also does not clear the 24
runs above: the 22 errors are our error path, not the station's, and the 2 mislabelled faults mean
the catalogue and the case disagree about which check catches the defect.
