# Your charger, on a bench, and a report you can act on

This page is for someone with a charge point on a bench and no lab booking yet. It takes you
from `pip install` to a report about your own charger. Every command here was run as written
against the suite's own reference station in external mode, on 2026-12-29; the notes at the end
say what went wrong when it was first written down.

## 1. Install

```bash
pip install ocppconform
ocppconform --version
```

Nothing else is needed: no account, no OCTT, no agent on the charger.

## 2. Know what external mode can and cannot prove, before you start

The suite plays the CSMS. Your charger dials in to it, and the suite sends the messages a CSMS
sends and reads the messages your charger answers.

- **It proves 420 of the 578 OCPP 2.1 cases.** Those are the cases whose whole assertion is
  something a CSMS can see on the wire.
- **91 cases need a bench that can do something physical** - plug a cable, cut power, present an
  ISO 15118 contract certificate, tap a card at the payment terminal, drive an external energy
  management system. `docs/BENCH.md` lists all sixteen actions and the cases behind each one.
  Those cases **skip**, with the action named, and a skip is never a pass.
- **67 cases assert something no OCPP message reports** - what the authorisation cache holds,
  what the display shows, what the station stored. They skip for good, and
  `docs/EXTERNAL-COVERAGE.md` gives the reason for each one.
- **It is not a conformance certificate.** It is the published cases, run against your charger,
  with the frames, before you pay for a lab.

A green run means "nothing the suite could see was wrong". Read the skips: they tell you which
part of your charger was never looked at.

## 3. Point your charger at the suite

Your charger needs a WebSocket URL to dial, and it must dial **the suite**, not the other way
round. Start the suite's listener first:

```bash
ocppconform run --external ws://0.0.0.0:9123/CP001 --wait 120 --protocol 2.1
```

- `0.0.0.0` so a charger on your LAN can reach it; use `127.0.0.1` if the station runs on the
  same machine.
- `9123` is any free port; pick one your network allows.
- `CP001` is the identity path. Your charger must dial the same path, or the suite sees a
  station it did not expect.
- `--wait 120` is how long it waits for the first connection.

Then configure the charger: CSMS URL `ws://<your-laptop-ip>:9123/CP001`, OCPP 2.1 (or 2.0.1 with
`--protocol 2.0.1`), security profile 1 for a plain `ws://` bench, identity `CP001`.

The suite prints `connected` when the charger arrives. If nothing arrives in `--wait` seconds it
exits and says so, rather than hanging.

**Try it without a charger first.** The suite ships its own station, so you can rehearse the
whole flow on one machine:

```bash
# terminal 1 - the suite listens and waits for a station
ocppconform run --external ws://127.0.0.1:9123/CP001 --wait 60 --protocol 2.1 --case TC_B_06_CS

# terminal 2 - a station dials in
ocppconform cp --url ws://127.0.0.1:9123/CP001 --protocol 2.1 --hold 60
```

That is the exact pair of commands used to check this page: one case passed with 11 of 11
assertions, and one skipped for a power cycle it cannot perform, which is what a skip should
look like.

## 4. Run the cases

```bash
ocppconform run --external ws://0.0.0.0:9123/CP001 --wait 120 --protocol 2.1 --out reports/my-charger
```

`--out` is where the report and the frames go. A run against a real station is slower than a
simulated one: some cases wait for the station's own timers.

If you only want the cases your product claims to support, scope the run to your PICS:

```bash
ocppconform run --external ws://0.0.0.0:9123/CP001 --pics OCPP-2.1-PICS-CS.xlsx
```

## 5. Read the result

Two numbers, and they mean different things:

- **passed** - the charger did what the case asserts, and the suite saw it on the wire.
- **skipped** - the suite did not look. The reason is in the report, and it is either a physical
  action your bench cannot do, or state no message reports. A skip is not a pass, and a run that
  is all green and half skipped has proved half of what it looks like.

Then ask for the report a person can act on:

```bash
ocppconform report --run reports/my-charger --out reports/my-charger/report.md
```

For each failure it gives you four things: the requirement line and the document edition it
comes from, what your charger actually sent, what the document asks for instead, and where to
look in the station. Nothing else - no score, no percentage.

## When something goes wrong

- **`another run is already running in this container`** - a previous run was killed and left
  `/tmp/ocppconform-run.lock`. Check whether the pid in that file is alive (`ps -p <pid>`); if it
  is not, delete the file. The suite takes the lock because it binds fixed ports, and two runs
  collide on them.
- **`address already in use`** - the port is taken, usually by a run you killed. Pick another
  port, or find the listener (`ss -ltnp | grep 9123`) and stop it.
- **The charger connects and immediately drops** - the identity path or the subprotocol does not
  match. `--protocol 2.1` must match what the charger is configured for, and the URL path must be
  the charger's identity.
- **Everything skips** - the charger connected but the suite could not see it: check the run log
  for a boot rejection, and check that the charger's security profile matches a plain `ws://`
  bench (profile 1).

## What was wrong when this page was first written

Three things, all fixed here rather than worked around:

1. The first version started `ocppconform csms` and then the station. That is not the external
   flow: `run --external` starts the listener itself, and a separate `csms` holds the same fixed
   ports and refuses the run. The commands above are the flow that works.
2. Nothing warned that a killed run leaves a lock file that refuses the next run by naming a pid
   that no longer exists. It is in the troubleshooting list because it cost ten minutes here.
3. The rehearsal pair was missing. Without a station of its own, a reader cannot tell a broken
   setup from a broken charger, so the `ocppconform cp` rehearsal is now step 3's last part.
