# The cases that pass against a station that refuses every CSMS request

A paid report has to account for every green line. This page accounts for the 102 cases of the 2.1
list that pass when the station refuses every request the CSMS sends it, and it answers the question
a reader would otherwise have to take on trust: does each of them still catch the defect it exists
to catch?

Measured 1 January 2027 against the reference station in this repository with every CSMS request
refused with `NotSupported`, all 580 cases from `runner21.register_all()`. The sweep's whole result
was 131 error, 305 fail, 108 pass, 35 skip, 1 station_lost. Every one of the 131 errors is the
sweep's own 5 s cap - 111 with the bare sentence and 20 that now name the budget the case declared -
so they are cut-off cases, not verdicts, and the page does not count them as anything else.

Of those 580 cases, 131 were cut off by the cap and 449 produced a verdict: 305 fail, 108 pass, 35
skip and 1 station_lost. The 108 below are read out of that 449, not out of the 580.

The same instrument against a station that answers NOTHING (`MODE=inert`: it boots and then ignores
every request and sends nothing) reports 580 cases: 0 pass, 0 skip, 397 fail, 168 error (all the
same 5 s cap), 15 station_lost. So 412 of the 580 produced a verdict and 168 were cut off: of the
verdicts, not one is a pass. A case that goes green on a station that does nothing has not tested a
device at all, and none of the 580 does.

## The method

A case that passes on a refusing station proves nothing by itself: the question is whether it would
still pass with its own defect present. So each of the 102 was run again, refusal still in place,
with every fault the 2.1 catalogue declares for it planted on the station: 109 faults over the 108
cases, 40 s per-case cap so an offline case can reach its checks. A case that goes red with its
fault planted is doing its job and the refusal is irrelevant to it. A case that stays green with its
fault planted measures nothing, whatever its body appears to assert.

Three cases stay green on every fault. All three assert a refusal themselves, so the refusal
instrument answers their question for them and hides the fault; they were run a third time with the
fault planted and no refusal at all.

## The result

- **105 of the 108 go red with their own fault planted**, with the refusal still on.
- **All 100 red runs failed on the check the fault declares.** Not one went red for an incidental
  reason.
- **The other 3** - `TC_I_103_CS`, `TC_I_112_CS`, `TC_K_15_CS` - pass every fault while the refusal
  is on, because each asserts that the station REFUSES a request. Run without the refusal they fail
  on exactly the check the catalogue names: `TC_I_103: the tariff is refused with a call error`,
  `TC_I_112: the clear is refused with a call error`, `K15: the call is answered with a CALLERROR
  NotSupported`.
- **So 108 of 108 catch their declared fault.** None of them measures nothing, and the 108 green
  lines in the refusing sweep are not false passes.

## A trap in measuring this

The first pass of this measurement was wrong twice, and both mistakes are easy to repeat.

- It selected a case's faults by case id alone. A 2.0.1 case and its 2.1 twin share the id, and the
  catalogue stamps each fault with the protocol it belongs to, so 67 of the 170 runs planted a 2.0.1
  fault against a 2.1 case. The case still caught the defect - a fault is a station behaviour - but
  it failed on its own declared check rather than the 2.0.1 fault's, which reads as a mislabelled
  catalogue entry when the fault was simply the wrong document's.
- It used the sweep's 5 s per-case cap. The offline cases need longer than that to reach their
  checks, so 22 of them were recorded as errors - the cap, not the case. At 40 s all 22 fail on
  their declared check.

Select the fault by protocol, and give a case long enough to make its verdict.

## Per case

| Case | 2.1 faults planted | Caught | Note |
| --- | --- | --- | --- |
| `TC_J_01_CS` | 1 | 1 of 1 | |
| `TC_J_02_CS` | 1 | 1 of 1 | |
| `TC_J_03_CS` | 1 | 1 of 1 | |
| `TC_J_07_CS` | 1 | 1 of 1 | |
| `TC_J_09_CS` | 1 | 1 of 1 | |
| `TC_J_10_CS` | 1 | 1 of 1 | |

| `TC_A_01_CS` | 1 | 1 of 1 |  |
| `TC_A_04_CS` | 1 | 1 of 1 |  |
| `TC_A_05_CS` | 1 | 1 of 1 |  |
| `TC_A_06_CS` | 1 | 1 of 1 |  |
| `TC_A_07_CS` | 1 | 1 of 1 |  |
| `TC_B_01_CS` | 1 | 1 of 1 |  |
| `TC_B_03_CS` | 1 | 1 of 1 |  |
| `TC_B_51_CS` | 1 | 1 of 1 |  |
| `TC_B_52_CS` | 1 | 1 of 1 |  |
| `TC_B_57_CS` | 1 | 1 of 1 |  |
| `TC_C_08_CS` | 1 | 1 of 1 |  |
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
| `TC_C_12_CS` | 1 | 1 of 1 |  |
| `TC_C_130_CS` | 1 | 1 of 1 |  |
| `TC_C_13_CS` | 1 | 1 of 1 |  |
| `TC_C_14_CS` | 1 | 1 of 1 |  |
| `TC_C_16_CS` | 1 | 1 of 1 |  |
| `TC_C_17_CS` | 1 | 1 of 1 |  |
| `TC_C_18_CS` | 1 | 1 of 1 |  |
| `TC_C_21_CS` | 1 | 1 of 1 |  |
| `TC_C_26_CS` | 1 | 1 of 1 |  |
| `TC_C_31_CS` | 1 | 1 of 1 |  |
| `TC_C_33_CS` | 1 | 1 of 1 |  |
| `TC_C_34_CS` | 1 | 1 of 1 |  |
| `TC_C_36_CS` | 1 | 1 of 1 |  |
| `TC_C_39_CS` | 1 | 1 of 1 |  |
| `TC_C_40_CS` | 1 | 1 of 1 |  |
| `TC_C_41_CS` | 1 | 1 of 1 |  |
| `TC_C_42_CS` | 1 | 1 of 1 |  |
| `TC_C_44_CS` | 1 | 1 of 1 |  |
| `TC_C_45_CS` | 1 | 1 of 1 |  |
| `TC_C_46_CS` | 1 | 1 of 1 |  |
| `TC_C_47_CS` | 1 | 1 of 1 |  |
| `TC_C_48_CS` | 1 | 1 of 1 |  |
| `TC_C_49_CS` | 1 | 1 of 1 |  |
| `TC_C_56_CS` | 1 | 1 of 1 |  |
| `TC_C_57_CS` | 1 | 1 of 1 |  |
| `TC_E_01_CS` | 1 | 1 of 1 |  |
| `TC_E_02_CS` | 1 | 1 of 1 |  |
| `TC_E_03_CS` | 1 | 1 of 1 |  |
| `TC_E_04_CS` | 1 | 1 of 1 |  |
| `TC_E_06_CS` | 1 | 1 of 1 |  |
| `TC_E_07_CS` | 1 | 1 of 1 |  |
| `TC_E_08_CS` | 1 | 1 of 1 |  |
| `TC_E_09_CS` | 1 | 1 of 1 |  |
| `TC_E_102_CS` | 1 | 1 of 1 |  |
| `TC_E_104_CS` | 1 | 1 of 1 |  |
| `TC_E_10_CS` | 1 | 1 of 1 |  |
| `TC_E_112_CS` | 2 | 2 of 2 |  |
| `TC_E_113_CS` | 1 | 1 of 1 |  |
| `TC_E_114_CS` | 1 | 1 of 1 |  |
| `TC_E_115_CS` | 1 | 1 of 1 |  |
| `TC_E_116_CS` | 1 | 1 of 1 |  |
| `TC_E_11_CS` | 1 | 1 of 1 |  |
| `TC_E_12_CS` | 1 | 1 of 1 |  |
| `TC_E_14_CS` | 1 | 1 of 1 |  |
| `TC_E_15_CS` | 1 | 1 of 1 |  |
| `TC_E_16_CS` | 1 | 1 of 1 |  |
| `TC_E_17_CS` | 1 | 1 of 1 |  |
| `TC_E_19_CS` | 1 | 1 of 1 |  |
| `TC_E_20_CS` | 1 | 1 of 1 |  |
| `TC_E_22_CS` | 1 | 1 of 1 |  |
| `TC_E_24_CS` | 1 | 1 of 1 |  |
| `TC_E_25_CS` | 1 | 1 of 1 |  |
| `TC_E_26_CS` | 1 | 1 of 1 |  |
| `TC_E_27_CS` | 1 | 1 of 1 |  |
| `TC_E_37_CS` | 1 | 1 of 1 |  |
| `TC_E_38_CS` | 1 | 1 of 1 |  |
| `TC_E_40_CS` | 1 | 1 of 1 |  |
| `TC_E_43_CS` | 1 | 1 of 1 |  |
| `TC_E_44_CS` | 1 | 1 of 1 |  |
| `TC_E_45_CS` | 1 | 1 of 1 |  |
| `TC_E_52_CS` | 1 | 1 of 1 |  |
| `TC_E_54_CS` | 1 | 1 of 1 |  |
| `TC_G_01_CS` | 1 | 1 of 1 |  |
| `TC_G_02_CS` | 1 | 1 of 1 |  |
| `TC_G_20_CS` | 1 | 1 of 1 |  |
| `TC_I_02_CS` | 1 | 1 of 1 |  |
| `TC_I_07_CS` | 1 | 1 of 1 |  |
| `TC_I_103_CS` | 1 | 0 of 1 | asserts a refusal; caught without the refusal |
| `TC_I_112_CS` | 1 | 0 of 1 | asserts a refusal; caught without the refusal |
| `TC_J_04_CS` | 1 | 1 of 1 |  |
| `TC_J_06_CS` | 1 | 1 of 1 |  |
| `TC_J_08_CS` | 1 | 1 of 1 |  |
| `TC_J_11_CS` | 1 | 1 of 1 |  |
| `TC_K_15_CS` | 1 | 0 of 1 | asserts a refusal; caught without the refusal |
| `TC_N_22_CS` | 1 | 1 of 1 |  |
| `TC_N_23_CS` | 1 | 1 of 1 |  |
| `TC_Q_100_CS` | 1 | 1 of 1 |  |
| `TC_Q_102_CS` | 1 | 1 of 1 |  |
| `TC_Q_103_CS` | 1 | 1 of 1 |  |
| `TC_Q_130_CS` | 1 | 1 of 1 |  |

## What this does and does not establish

It establishes that none of the 108 is an empty green line: each one fails when the defect it exists
to catch is put in front of it, and fails on the check it says it measures.

It does not establish that the 108 assert anything about a station's answers to CSMS requests - they
mostly cannot, since 100 of them send no CSMS request of their own. What it shows is that their
verdicts are real verdicts about the behaviour they name.
