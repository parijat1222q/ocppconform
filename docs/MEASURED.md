# How this suite is measured

A conformance suite is a detector. It says "your charger did the wrong thing" and it says
"nothing I could see was wrong". Both of those can be wrong, and a suite that does not measure
how often is asking for trust it has not earned. This page is the measurement: what is checked,
what controls exist, and the numbers that come out.

It follows the method an evaluation harness for a model would use, because the discipline is the
same one: turn a goal into pass/fail rules, give every rule a negative control, and record rates
instead of asserting quality. Where the analogy breaks, this page says so.

## 1. Every requirement gets a deterministic rule

A case is code that drives the station and asserts on the messages it answers. There is no model
in the loop and no judgement call at run time: a check compares a field to a value, or counts
messages in a window. That is deliberate - a conformance verdict has to be reproducible by a
manufacturer on their own bench, and "the model thought it looked fine" is not.

Each check carries the requirement line it rests on, so a failure names the document and the
edition rather than our case id. `ocppconform report` prints those lines.

**Where the rule is weaker than the requirement**, the case says so in the case: a check whose
requirement is not publicly available is labelled as reconstructed, and a value shortened for run
time is stated in the citation rather than quoted against the document.

## 2. Every rule has a negative control

Every case carries an injected fault: a station switch that breaks exactly the behaviour the case
asserts. The fault matrix runs each fault and requires the case to go red. A check that cannot
fail is not a check, and this is the only way to know.

The absence checks got the same treatment, one layer in. An absence read - "the station does not
send X" - passes trivially if the case stops looking too early, so each conversion was proved with
a *late* deviation: a station that sends X after the old read point. If the converted check passes
that, the conversion is wrong. `scripts/absence_audit.py` enforces the shape, and its ledger of
known exceptions is empty:

```
0 absence checks still read after a fixed ctx.settle()
0 opaque absence checks (negation names a variable or a helper)
```

The last one to fall was TC_C_122_CS, whose check reads a 70-second window. It was documented as
unproven for a day; the fix was to make the station raise the transaction limit eleven seconds
after the case's read, and then the three runs are: plain passes, converted check fails on the
fault, the old instant read passes on the same fault. That last run is the false pass, reproduced
rather than argued.

## 3. Measure the rate, do not assert it

`scripts/measure.py` measures both numbers:

```bash
python3 scripts/measure.py --sample 20      # a seeded sample, so it repeats
python3 scripts/measure.py --case TC_B_06_CS
```

**Detection.** Each sampled case runs plain (it must pass) and again with its fault (it must
fail), and a fault counts only when the case fails on the check that fault targets, which is the
rule `ocppconform fault-matrix` applies. A red exit code alone cannot tell detection from a crash,
a timeout, or the runner refusing a case it does not list. Measured on 2026-12-29, two independent
samples of ten 2.1 cases: 20 of 20 passed plain, 20 of 20 faults caught on their own check. The
full 578-case matrix runs nightly in CI (`slow 2.1 sweep`), because running it here would take
longer than any single session.

The first version of this script counted a red exit code as a catch, and that was wrong twice
over. It counted a runner refusal as detection: a 2.0.1 case that belongs to the Part 6 Edition 4
list is refused under the default Edition 3 run, so three of a ten-case 2.0.1 sample scored as
"caught" without a case being run. And it sampled the whole 2.0.1 registry while running one
edition's list, which is how those refusals got in. Both are fixed: the sample is taken from the
target edition's list, the runner is given that edition, a refusal is reported as a refusal, and a
fault with no expected check in the catalogue stops the measurement instead of scoring a miss. A
2.0.1 sample is also a slow measurement - some cases run for a minute - so the per-edition numbers
here are small and named: 3 of 3 caught, Part 6 Edition 3; 2 of 2, Edition 4.

**False findings.** Every finding the suite has raised against a real implementation is recorded
in `interop/*.findings.json`, and every one the project later withdrew is named there with the
commit that fixed it. Measured now: 19 findings raised against EVerest over the project's life, 7
withdrawn as our own error.

**37% of everything this suite has told a manufacturer about their charger was our mistake, not
theirs.** That is the number to hold it to. It is not a small number, and it is the honest one:
each withdrawal is a case that demanded more than its document does, or the opposite of it, and
each has a commit behind it. A suite that reported a false-positive rate of zero would be
reporting a measurement it never took.

## 4. What does not transfer from a model-eval harness

- **No judge to calibrate.** An LLM eval separates deterministic checks from model judges and
  measures the judges' agreement with people. There is no judge here: every check is code against
  a message, so the only calibration that applies is the negative control in section 2.
- **No synthetic-to-real gap to model.** A model eval worries that its test set does not resemble
  production. Here the test set is the published case list and the "production" is a charger on a
  bench, so the equivalent question is coverage, not resemblance: 420 of the 578 2.1 cases can be
  proven from the CSMS side, 91 need a bench, and 67 assert what no message reports. Those
  numbers are in the README and the reason for each case is in `docs/EXTERNAL-COVERAGE.md`.
- **Cost is not tokens, it is wall time.** The expensive cases are the ones that wait for a real
  timer: seven 2.1 cases need a minute or more each, which is why they run in CI's nightly sweep
  rather than on every push.

## 5. What "production reliability" means here

A detector that flakes is a detector nobody reads. Two real flakes were found and fixed at their
cause, not by retrying:

- **TC_B_51_CS** read its StatusNotification and NotifyEvent after a fixed 0.8-second settle, so
  under CPU load the delta arrived after the sleep. It now waits for both frames up to the same
  5-second bound.
- **TC_G_17_CS** read the *last* StatusNotification and required it to say Available. The document
  asks for the frame the disconnect causes - the first one - and the case's own next assertion
  covers the frame behind it. Under load a conformant station went red. Fixed at the cause; 16
  consecutive concurrency-8 runs of that block green afterwards.

`scripts/flake.py` measures a flake rate under optional CPU load, and reports it rather than
gating on it, because a measurement is not a verdict.

## 6. The two numbers, side by side, in one sentence

Against its own reference station the suite is green on all 1,108 cases it holds across three
editions and every injected fault is caught; against one real implementation it raised 19 findings
and 7 of them were its own error. Both numbers belong in front of anyone deciding whether to trust
a run, and neither of them is a conformance claim.


## Two cases dominate a 2.1 run's wall clock

Two settlement cases charge in real time, because the tariff they install is priced per minute
and the document's thresholds arrive after real charging:

| Case | Real time | Its own budget | Why |
| --- | --- | --- | --- |
| `TC_C_121_CS` | about 115 s | 240 s | the three incremental-authorization thresholds arrive at about 48, 78 and 102 s of charging at 8.00/min plus 25% tax |
| `TC_C_122_CS` | about 75 s | 200 s | the session reaches the authorized 10.00 after about a minute |

Neither is a stall: each waits out its own charging window and passes. A run that caps cases with
`--case-timeout` below those budgets ends them as `error`, and the message now says so - "the case
declares a budget of 240s and this run capped it at 60s" - rather than leaving a reader to read it
as a station that stopped answering.
