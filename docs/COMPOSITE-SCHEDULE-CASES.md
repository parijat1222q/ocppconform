# Composite-schedule cases: what each one asserts, and why it cannot flap

**The thing that was read was not the thing that is measured.** Three defects in this suite came
from the same mistake in different clothes: a scan that matched a purpose and a stack level as
strings and so classified two composite cases as single-profile; a citation that named a message
step while the check claimed a requirement; a case classified as a latent flapper from its table
and a summary instead of from its own assertion bodies. Every classification below was taken from
the case body, with the assertion it actually makes.

## The class

A case is in this class when it reads a `GetCompositeSchedule` response and asserts something
about *when* the reported periods start. Those cases can be wrong in a way that depends on how
long the run took to reach them, because the composite is reported in its own time base while the
profiles it combines started earlier. A case that only asserts a limit, and never an offset, is
not in the class: a second of drift does not move which limit is in force.

Thirty-two functions across the three case trees read a composite. Four assert offsets.

## The four, and their treatments

### TC_K_41_CS (2.0.1 Edition 4) - fixed 2026-12-31

Installs a max profile of 10 A, a TxDefaultProfile of 6/10/8/15/8 over 300 s and a TxProfile of
8/11/16/6/12 over 260 s, then asserts the limit in force at each of the table's offsets, which it
writes with a single unknown x: "(50 - x) limit 10", "(200 - x) limit 6", "(240 - x) limit 10",
"(260 - x) limit 8", "(300 - x) limit 10".

It was red on a dispatch run and green on a push run of the same commit. The cause was in the
case: each of the three profiles took its own `now()` as `startSchedule`, so the three schedules
did not share the single x the table assumes, and under load the installs drifted seconds apart.
The case now computes one start instant, writes it into all three schedules, measures x from its
own clock and that instant, and samples each span at its midpoint moved back by x. The narrowest
span is 20 s, so every sample is at least 10 s from a boundary; the only error in x is the round
trip between the case's clock and the station's. x is never read from the station's response or
from the composite being asserted: an expectation taken from the thing under test passes anything.

The fault `composite_uses_highest_limit` still fails this case on the check it names, with the
periods printed.

### TC_F_19_CS (2.0.1 Edition 4) - fixed 2026-12-31

A different class: a status sequence, not an offset. It triggers a firmware status notification
while a download is running and asserted that the *last* status in the window was still
`Downloading`. Under load the station answered `Downloading` and then advanced to `Downloaded` and
`SignatureVerified` before the case read, so a conformant station went red. The table asks for the
answer to the trigger, so the check now looks for `Downloading` among what the trigger produced.
It still fails a station that answers `Idle` instead, and a station that never sends it.

### TC_K_40_CS (2.0.1 Edition 4) - already correct, unchanged

Two profiles of the same purpose at different stack levels, both written with a start 45 s in the
past. It derives the shift from the `scheduleStart` the station reports against the start it
itself wrote, and compares against the table's offsets moved by that shift. That is the same
discipline as K_41, and it is why K_40 did not flap while K_41 did.

### TC_K_103_CS (2.1) - range-based, safe, unchanged

Installs a schedule starting two hours in the future and compares the reported start against the
expected instant with a 60 s tolerance. No period boundary is within reach of the run, so elapsed
time cannot move the assertion.

### TC_K_106_CS (2.1) - range-based by the table, not a broken case

Installs a Recurring Daily profile with `randomizedDelay` 5760 s, `duration` 86400 s,
`startSchedule` at the current date/time, and periods at 0 (6 A), 1 (0 A) and 28800 (6 A), then
reads a composite of 134400 s. The assertions are: the first period starts at 0 with 6 A, the
second period starts somewhere in [1, 1 + randomizedDelay + 5], and the third somewhere in
[28800, 28800 + randomizedDelay + 5].

Those windows are the table's own, and 5761 s is three orders of magnitude wider than the second
or two a run can lose. Measured on 2026-12-31: six consecutive runs under six busy CPU loops, all
green, with the second period at 1425 s and the third at 30224 s.

An earlier note in this project called K_106 a latent flapper because it "asserts a boundary at
startPeriod 1". That was read from the table and a summary rather than from the assertions, and it
was wrong. The distinction that matters for a reader: **K_106 is not a broken case; its table sets
a precondition the tool cannot always meet**, since a station whose randomized delay is near zero
on a loaded machine can put that boundary behind the composite's start. The table permits that
delay, so it is the station's choice, not a case defect. No change is made for it.

## What would make a case in this class flaky again

- two schedules in one case taking their own start instants;
- an expectation read from the station's response instead of from the document;
- a sampled offset that can contain a boundary;
- a tolerance tuned until green rather than derived from the document's own units.

The Edition 4 gate is what catches the result: it names the case, and since 2026-12-31 it also
emits that name as a GitHub annotation and a job-summary line, so a red job is diagnosable from
the run page without the log.
