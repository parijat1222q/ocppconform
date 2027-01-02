# Five minutes to a real failure

By the end of this page you will have run one case that passes, run the same case
against a station that gets it wrong and seen the assertion that catches it, and run a
whole document into a report you can open. It takes about five minutes, and about
forty-five seconds of that is the whole-document run.

You need Python 3.10 or newer. Nothing else: the suite carries its own WebSocket
transport, message layer and schema validator.

## 1. Install it (about a minute)

```bash
pip install https://github.com/parijat1222q/ocppconform/releases/download/v2.0.0/ocppconform-2.0.0-py3-none-any.whl
ocppconform --version
```

```
ocppconform 2.0.0 (OCPP 2.0.1, 2.1, 1.6; default 2.0.1)
```

If that release is not published yet, install from the tag instead, which builds the
same code:

```bash
pip install "ocppconform @ git+https://github.com/parijat1222q/ocppconform@v2.0.0"
```

## 2. Run one case (a few seconds)

```bash
ocppconform run --case TC_A_01_CS --concurrency 1 --out reports/clean
```

```
configuration: defaults only (no configuration file found) | station CP001 | concurrency 1 | case timeout 60s
RUN   TC_A_01_CS   budget 60s  Basic Authentication - Valid username/password combination
PASS  TC_A_01_CS   17/17 checks  Basic Authentication - Valid username/password combination

mode: simulated (mock CSMS + in-process reference charge point (CP001))
1/1 cases passed, 16/16 assertions held (<duration> s)
Red by obligation: 0 on mandatory cases, 0 on conditional cases, 0 on cases in no Part 5 profile.
report: reports/clean/suite.json
report: reports/clean/suite.md
report: reports/clean/suite.html
report: reports/clean/runs/<run>/invocation.json
```

That is seventeen checks of one behaviour under the default Part 6 Edition 4, sixteen under
Edition 3: Edition 4 adds one validation to this case. The extra checks beyond the behaviour are
the message types the case sends checked against the 2.0.1 schema: the charge point connects with the identity in
the URL as its HTTP Basic username and the right password, and the mock CSMS accepts
it. Nothing was plugged in, because the suite brings its own reference charge point
for this.

## 3. Run the same case against a station that gets it wrong

A green run only means something if a wrong station would fail it. Every case in the
suite therefore declares one plausible way a station could get it wrong, and
`ocppconform faults` lists them. This is the fault declared for `TC_A_01_CS`:

```
basic_auth_wrong_username    -> TC_A_01_CS   Connects with an HTTP Basic username that is not the charging station identity in the URL.
```

Run the case with that fault injected:

```bash
ocppconform run --case TC_A_01_CS --fault basic_auth_wrong_username --concurrency 1 --out reports/fault
```

```
configuration: defaults only (no configuration file found) | station CP001 | concurrency 1 | case timeout 60s
RUN   TC_A_01_CS   budget 60s  Basic Authentication - Valid username/password combination
FAIL  TC_A_01_CS   16/17 checks  Basic Authentication - Valid username/password combination
        failed: Authorization username equals the identity in the URL - expected 'CP001', got 'CP-NOT-THE-IDENTITY'

mode: simulated (mock CSMS + in-process reference charge point (CP001))
0/1 cases passed, 15/16 assertions held (<duration> s)
faults: basic_auth_wrong_username
Red by obligation: 1 on mandatory cases (1 failed), 0 on conditional cases, 0 on cases in no Part 5 profile.
report: reports/fault/suite.json
report: reports/fault/suite.md
report: reports/fault/suite.html
report: reports/fault/runs/<run>/invocation.json
```

That is the whole point of the suite in one line: the failing assertion names the
field, the value it expected and the value it saw. Open `reports/fault/suite.html` and
the same case shows the frames in both directions, so you can see the message that
carried the wrong username rather than guess at it.

The command exits 1 on a failure, which is what makes it usable as a gate.

## 4. Run a whole document (about 45 seconds)

```bash
ocppconform ci --part6-edition 4 --concurrency 8 --out reports/ci --quiet
```

```
ocppconform 2.0.0 - 422 cases, 422 passed, 0 failed, 0 errors, 0 skipped, 8902/8902 assertions, 66.1s
junit: reports/ci/junit.xml
json:  reports/ci/suite.json
profiles: 163/163 mandatory cases passed

result: green
```

422 cases is the charge-point side of OCPP 2.0.1 Part 6, Edition 4: the 230 cases of
the 2023 list plus the 192 that Edition 4 adds. The Edition 4 list names 423 cases and
the suite runs 422, because `TC_N_63_CS` needs a field only 2.1 defines and runs in the
2.1 list instead. `TC_B_08_CS` is in the suite's 2.0.1 registry but not in the Edition 4
list - Edition 4 no longer lists it - so it is not one of the 422 either. The 2.1 and 1.6 documents are one flag away:

```bash
ocppconform ci --protocol 2.1 --concurrency 8 --out reports/21
ocppconform ci --protocol 1.6 --concurrency 8 --out reports/16
```

`ci` exits 0 when the run is green, 1 when a case failed or errored, 2 when a
`--baseline` comparison finds a regression, and 3 when `--require-coverage` finds
charge-point cases of the document that the suite does not implement. Those four are
the whole contract a pipeline needs.

`--fail-on-mandatory-red` moves the bar for exit 1 from "any red case" to "a red case
Part 5 makes mandatory for the charging station". A red conditional case is printed and
does not fail the job, and the `result:` line says so rather than printing green over a
report with a failed case in it.

## 5. What you have on disk

| Path | What it is |
| --- | --- |
| `reports/ci/suite.json` | every case, its assertions, the values they saw, its frames and its Part 5 flag |
| `reports/ci/junit.xml` | the same run as JUnit, which every CI service renders |
| `reports/clean/suite.html`, `reports/fault/suite.html` | a readable report per case, from the two `run` steps |

`run` writes JSON, Markdown and HTML; `ci` writes the JSON and the JUnit XML that a
pipeline consumes.

Pass `--sign-key key.hex` and the run also writes `suite.sig.json`, an Ed25519 signature
over the report files, so a reader can check that the report is the one the run produced
and that nobody has edited it:

```bash
ocppconform run --case TC_A_01_CS --concurrency 1 --out reports/clean --sign-key mykey.hex
ocppconform verify reports/clean
```

`--firmware-image cp-firmware.bin` records the firmware the run installed: its SHA-256, its
size, and the `FirmwareVersion` the station reported after the install. A certificate prints
the hash of the image that was under test, and the CSMS never holds those bytes - it tells the
station where to fetch firmware - so the hash can only come from the image the laboratory
handed the station. Without the flag the report says the hash is unknown rather than putting a
placeholder where a hash goes.

When a whole product family needs covering, one tested member can carry the rest:

```bash
ocppconform declare --family family.json --report reports/clean --sign-key mykey.hex
ocppconform verify reports/clean
```

That writes `suite-declaration.json` and `suite-declaration.md`: the representative product
that was tested, every member and whether it was tested, what produced it, and what it cannot
say. It refuses to be built on a red run, on a capability declaration the run did not use, on
a representative that is not a member, or on a signature over an unsigned report.
[The declaration page](PRODUCT-FAMILY.md) has the whole of it.

The signature proves one thing: those files came from that run and are unchanged. It does
not prove the station conforms, it is not a certification, and it does not say who signed
it unless you compare the key fingerprint with a key you already hold. `verify` prints the
same thing when it passes, so a green report cannot be read as more than it is.

The report also carries the six performance parameters of OCA's Test Procedure
(section 8), measured from the frames the run already recorded: triggered function
time, response time, the Authorize response, the asynchronous reporting time, and the
start and end of a transaction requested remotely. A laboratory fixes the network and
prints these on a certificate, and a vendor cannot see its own numbers before paying
for a run; these are the same six definitions measured on the machine that ran the
suite, and the report says so beside every number. A parameter with no matching
messages in the run is reported as not measured rather than as zero.

## Where to go next

- **Put it in a pipeline.** [`ocppconform ci` in one step](GITHUB-ACTION.md) is a
  GitHub Action that runs it, keeps the reports and fails the job on a red case.
- **Point it at your own station.** `ocppconform csms` starts the mock CSMS on its
  own and `ocppconform run --external ws://…` drives a station that dials in. Cases
  that need a physical action are skipped with the action named, rather than failed.
- **Say what your product claims.** `ocppconform pics init` writes a capability
  declaration and the certification profiles it is tested against, and a run scoped to it
  reports by case id exactly what the claim leaves untested. A case Part 5 makes mandatory
  in Core always runs, whatever the capability flags say.
- **See what is covered.** [2.0.1](COVERAGE.md), [2.1](COVERAGE-21.md) and
  [1.6](COVERAGE-16.md) are counted case for case against their documents.
