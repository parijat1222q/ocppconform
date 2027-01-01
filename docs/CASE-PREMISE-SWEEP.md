# The premise sweep

What this is: a pass over every case's declared prerequisite, asking one question - does the case
establish that premise, read it from the device, or neither? A table's Prerequisite is either
established or the case judges the device on a premise it does not meet, and the same unchecked
premise produces a **false pass** on one block and a **false fail** on another depending on whether
the case's assertions happen to hold. Both were found here.

Two rules came out of it and are now enforced by tests rather than by memory:

- A case may only dereference what it has verified exists. The verification produces the skip or the
  failure, never an exception.
- An instrument that half-bites produces a number that looks like a finding. Verify that the change
  reached the thing being measured before trusting any result from it.

## How the counts were produced, and what they are not

Every case was run on its own against a station patched in two ways, in each of the three case
trees (2.0.1, 2.1, 1.6):

- **refusing**: the station answers every inbound CSMS request with CALLERROR NotSupported. It still
  drives its own behaviour, so this measures false fails and error paths.
- **inert**: the station boots and then sends nothing and answers nothing. This measures false
  passes.

Both instruments were checked to bite before their numbers were used: a case that asserts on a
message the station sends fails under the inert station, and a case that needs an answer fails under
the refusing one.

**These are per-case outcomes under a muting instrument, not what a run against a real device
produces.** A real run stops when the device goes away and reports the remainder as `not_run`, so a
dead device costs one detection rather than a quarter of a tree of budget timeouts. The counts below
are how the families were found, not a forecast of a run.

| tree | cases | refusing: pass / fail / error | inert: pass / fail / error |
| --- | --- | --- | --- |
| 2.0.1 | 423 | 94 / 249 / 80 | **0** / 281 / 142 |
| 2.1 | 580 | 108 / 282 / 157 | **0** / 336 / 244 |
| 1.6 | 107 | 25 / 0 / 82 | 5 / 0 / 102 |

Two things to read from that table. No case in either 2.x tree passes on a station that does
nothing - the suite does not hand out green ticks. And 1.6 does not fail cases, it raises them:
every one of its 82 and 102 errors is a case that cannot report a verdict at all.

## The shapes, and what was done about each

**An unchecked premise that produced a false FAIL (N block, 31 cases).** Every N-block case declares
"the station implements device model monitoring" and none read it. A station without monitoring
failed seven checks in TC_N_01_CS - a report telling a maker their device is non-conformant on a
requirement its table says does not reach it. The block now reads the capability and skips with the
device's own answer.

This paragraph also said "a test fails if a case declares the premise without reading it. It caught
N_17 immediately". That was false when it was written and stayed false until 17c6672: there was no
such test, and two cases went on declaring the premise without reading it - `TC_N_38_CS`, through
the shared 2.0.1 body, and `TC_N_17_CS`, in its own 2.1-only body. Both judged a station that does
not implement monitoring. They now read it, and `tests/test_case_premise_read.py` is the test this
paragraph claimed: it runs every case in both trees that declares the premise against a station
whose device model has no `MonitoringCtrlr` and requires a skip carrying the device-prerequisite
marker, then against the reference station and requires a verdict. The lesson is the one this
document is about, applied to the document: a claim that a guard exists is worth nothing until the
guard has been run.

**An unchecked premise that produced a false PASS (TC_K_38_CS, both trees).** The table's
prerequisite is a station that does *not* support smart charging. The case never established it, and
the suite's own station does support it, so it stored the very profile the case says must be ignored
while all four assertions held. It now configures that premise in simulated mode and reads it on a
device, skipping when the station supports smart charging.

**A case continuing after its premise failed (30 reads, 12 files).** Cases read `ctx.cp.transaction`
and took a field off it; with no transaction that raised AttributeError - our code failing rather
than the case reporting. All reads go through `common.running_transaction`, and a test walks the
three trees and refuses a direct read.

**Our own protocol violation (5 cases).** Five N-block cases carried the id of a monitor the station
had refused to install into the next request, so the suite sent ClearVariableMonitoring and
SetVariableMonitoring with id null - a message the schema refuses. A conformant station rejecting us
for our own fault appeared as an error in the run.

**A device that does not meet a table's premise was filed as our bug (report).** A skip whose
prerequisite the device does not satisfy fell through to the report's harness-error class, so a
station that supports smart charging would have been told the tool broke. It has its own class now,
with the station's own answer verbatim.

**The K block's refusal (fixed).** Twelve cases in each of 2.0.1 and 2.1 stopped on a bare
`RuntimeError` when the station refused the profile the case installs, which the runner filed as our
own code failing. They now stop as a fail with the station's own answer in the verdict - "the
station refused the profile this case installs (SetChargingProfile answered 'NotSupported')" - which
is what the table says the case is about. Measured with every CSMS request refused: all twelve fail
with that reason, and all twelve still pass normally (0.03 s to 1.1 s).

**A station that goes away (run).** The cases the run never reached were recorded as errors. They now
carry `not_run`, the reason names the last case that produced a verdict and the last message the
station sent, and a pre-cert report over such a run is INCONCLUSIVE.

**Every capability premise is read (66 case ids, seven families).** The six families the sweep
found, plus the tariff family, now read the capability their table is written for and skip with the
device's own answer when the device does not publish it: monitoring (31 ids in each tree),
`ReservationCtrlr.Available` (10), `ReservationNonEvseSpecific` (5), the local authorization list
(7), `TariffCostCtrlr.Enabled[Tariff]` (5, 2.1 only), `SupportsFeature[RandomizedDelay]` (4, 2.1
only) and `SupportsFeature[DynamicProfiles]` (4, 2.1 only). Measured on the head that carries the
work, Edition 4, concurrency 4, both directions: 53 of 53 case bodies in the 2.0.1 tree and 66 of 66
in the 2.1 tree skip with the device-prerequisite marker on a station whose device model does not
publish the capability, and every one of them passes on the reference station with no skip at all.
`tests/test_case_premise_read.py` walks all seven families in both trees on every run, so a case
added tomorrow without the read fails there rather than in a report.

The reader itself was the last defect in this class. `require_capability` read a response with no
`getVariableResult` as "the station does not support this", and a station answers `GetVariables`
with a result - `UnknownComponent` included. A CALLERROR is not an answer about the feature, it says
the question was refused, and under load our own station refused it with `SecurityError` because it
was not registered. That became a device fact behind a green skip. Both readers now go through one
`_ask_variable`, which retries once while the station comes back to registered and otherwise skips
with `premise could not be checked`, which the pre-cert report gives its own class and never mixes
with a device prerequisite. Two unit tests plant the refusal.

## Still open

- A CALLERROR that escapes a case through `ctx.csms.call` rather than `ctx.send`. The 2.1 conversion
  is finished: 88 of the 90 direct calls go through `ctx.send`, and the two that remain are the
  i_tariff cases whose own assertion is the raised CALLERROR. In the refusing sweep that took the
  class from 55 cases to 4, and those four asked through the shared 2.0.1 body
  (`cases/e_transactions.py`) and now do too. The 1.6 tree's errors are not converted.
- 128 of 423 2.0.1 cases declare no precondition at all. That is a gap to look at, not a finding.
- Prerequisites that are not a station capability - the cached token cases, a preconfigured monitor
  - are still read as unconditional. The local authorization list cases are not in this list any
  more: they read `LocalAuthListCtrlr.Available`. A premise that cannot be read at all is a separate
  class now (`premise could not be checked`), so the report no longer has to choose between calling
  a refused question a device defect and saying nothing.
- Classifier misses, kept in the arithmetic so the classifier's error rate stays visible: TC_B_19_CS
  already reads its premise, and the I block observes the display in process and skips with an
  accurate reason on a device.

## A trap when measuring the instrument class

An origin rule that judges an exception by the frame it came from cannot see a mock. Patching
`cases16.schema_checks.check_payloads` itself with `mock.patch(..., side_effect=...)` makes the
exception come out of `unittest.mock`'s frame, so the instrument module is not on the stack at all
and the run stays exactly as it was - twelve cases, twelve errors, and a measurement that says the
change did nothing. Patch something *inside* the checker instead (`cases16.schema_checks._validate`,
`cases21._schema_checks._violations`), so the real checker's own frame is on the stack the way it
is in a run. The first 1.6 measurement was wasted on this, and it is the same class as every other
false number here: an instrument that did not bite.

## The static lower bound

A separate static scan for unguarded indexing into a call result flagged 77 of 423 2.0.1 cases and
131 sites, dominated by `results` (44 sites) - the getVariableResult reads whose failure path is a
station answering with an empty list. That number is a **lower bound by construction**: indexes
inside loops over the same name and subscripts on attributes are outside the rule, and the first
version of the scan missed the very bug it was written for. A future smaller number is not an
improvement.
