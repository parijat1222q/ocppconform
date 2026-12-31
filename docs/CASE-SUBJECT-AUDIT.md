# Does a case test the case it is named after?

A suite can pass a station on a case whose checks never looked at what that case is about. It
happened here: `TC_036_CS` asserted a queued `StopTransaction` - which is `TC_038_CS`'s subject, and
which that case already made - while the document's `TC_036_CS` is about the meter values sampled
while the link is down. A station that queued no meter values at all passed it, and the report said
`TC_036_CS` passed. The case now tests its own subject; the audit below is how it was found and how
the rest of the tree was checked for the same shape.

## The method

Two ways, because the trees are shaped differently.

**By source, for 1.6.** Each case's body, with its own check names and citations stripped out - those
are prose about the case and would otherwise make every case look like it touches its subject - is
searched for the message names its document case is about. A case with no overlap is a suspect. 107
cases, 101 touch a message their document case names, 6 suspects, all six read by hand.

**By measurement, for 2.1.** The source method does not transfer: a 2.1 case body is usually a thin
wrapper over shared helpers, so it names no message at all and 362 of 580 came out "suspect" when
they were nothing of the kind. What the run records does answer the question: every case's frames
carry the messages it actually caused. 577 of 580 cases were run and compared on that basis (the
three that did not finish in the sweep are named below). 538 touch a message their document case
names.

## What it found

- `TC_036_CS` (1.6) asserted another case's subject and never looked at its own. Fixed.
- `TC_059_CS` (1.6) verified a stored profile by reading the station's own list where its document
  case asks the station with `GetCompositeSchedule`. The verdict was probably right and the evidence
  was weaker than the case's own method. Fixed.
- `TC_I_112_CS` (2.1) wears the id of a document case about changing a transaction tariff while
  asserting that `ClearTariffs` is refused. The document has two Clear Tariffs cases, `TC_I_110_CS`
  and `TC_I_111_CS`, and neither is a not-supported variant. Open: either the case is an additional
  check of ours and has to be labelled as one wherever its verdict is read, or it belongs under
  another id.
- Twelve 2.1 suspects are legitimate: the document's section lists the messages of the full
  scenario and the case asserts a refusal or an absence, so those messages are exactly the ones that
  must not appear.

## The limits of this audit, stated with the numbers

- **23 of the 577 measured 2.1 cases have a document section that names no message at all.** No
  audit of this kind can check them, and they are not evidence of a defect either way.
- **Frames are per case.** A state established before the case - the reusable `Booted` - is outside
  the case's own window, so a case that legitimately inherits it looks like one that never touched
  its subject. That is why the list is read by hand and nothing is auto-fixed.
- **Not measured:** `TC_C_121_CS`, `TC_I_116_CS` and `TC_R_105_CS`, the three 2.1 cases too slow to
  finish inside the sweep's chunks.
- The method finds a case that touches *nothing* its document case names. It cannot tell whether the
  check that reads those messages asserts the right thing about them.
