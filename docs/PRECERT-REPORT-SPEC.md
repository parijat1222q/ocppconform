# Pre-certification readiness report: the spec

> **What this document encodes.** The shape of the report a charger maker gets before booking an
> OCA laboratory, decided with Parijat Biswas on 2026-12-31 and built against a real run rather
> than a fixture. It is the contract for `ocppconform precert`: ten sections, always all ten, a
> verdict no better than the evidence, and only a run against a third-party device able to pass.
> Where it cites an OCA document it gives the section and the edition, never the OCA's words:
> the public repository carries requirement ids and locators, not quoted specification text.

For ocppconform, the OCPP charge-point conformance suite (repo `parijat1222q/ocppconform`,
read at commit `42dee0f`). Audience: a charge-point maker in India deciding whether to book an
OCA laboratory run. Written 2026-12-31. Nothing here is built yet.

**What this document is.** A readiness report, not a test report. An OCA laboratory's Test
Report is issued by a designated lab, signed by the vendor and the lab, and is what the OCA
turns into a certificate (Certification Procedure v3.7.0 §8.1.1, §8.2.1). This suite can
produce the evidence that a maker would bring to that lab and the defect list they would fix
first. It cannot produce the lab's report, and the document must say so on page 1 in the
lab's own terms.

The spec below is ordered so that a reader who stops after section 2 knows whether the station
passed, on what document, on what firmware, and how to check that nothing was edited.

---

## 1. Sections, in order

Ten sections, always in this order, always all ten. A section with nothing in it says
"nothing" and why, rather than disappearing: an absent section reads as an omission, and the
point of the document is that a reader can tell what was and was not measured.

| # | Section | Answers |
| --- | --- | --- |
| S1 | Verdict and scope | Did it pass, on what, and what does this not mean |
| S2 | Run manifest | Which tool, which documents, which station, which firmware, when, and can it be checked |
| S3 | Result by certification profile | The Pass / Not Tested cell a certificate carries |
| S4 | Case table | Every case, its status, its document anchor |
| S5 | Defects | What the station did wrong, against which requirement, with the page |
| S6 | Not tested | What the run did not establish, and why |
| S7 | Fault matrix | Evidence the suite can fail, not only pass |
| S8 | Performance parameters | Measured values, labelled as not certificate values |
| S9 | What a laboratory adds | The honest gap list |
| S10 | Reproduction | Commands, artifacts, hashes |

---

## S1. Verdict and scope

| Field | Type | Rule |
| --- | --- | --- |
| `verdict` | enum: `PASS` / `FAIL` / `INCONCLUSIVE` / `NOT RUN` | `PASS` only when all of: zero fail, zero error, zero skip among the cases the declaration selects, fault matrix green, firmware version identical at first and last boot, run continuous (S2), and every performance parameter the PICS declares measured (S8). Any fail or error is `FAIL`. Any skip, inconclusive case or unmeasured selected case, a station lost mid-run, or a declared performance parameter the run did not measure is `INCONCLUSIVE`, and the reason names the parameter. All cases skipped is `NOT RUN`. |
| `counts` | object | `total`, `run`, `passed`, `failed`, `errors`, `skipped`, `inconclusive` |
| `assertions` | object | `held`, `total` |
| `red_by_obligation` | object | mandatory / conditional / not-in-Part-5, each with failed, errors, skipped, left_out |
| `red_cases` | object | `named` (the first 20 case ids that did not pass), `more`, `total`. A maker reads page one and needs to know which cases are red, not only how many, and the rest are pointed at S5 |
| `documents_tested_against` | string | Protocol, Part 6 edition and date, errata version, Part 5 profile edition, each on one line; an unknown keeps its reason in the line |
| `not_a_certificate` | string, fixed text | One paragraph, in the same words in JSON, Markdown and HTML, stating: no OCA laboratory ran this, no OCA signature, no certificate follows, the certificate is issued by OCA from a laboratory Test Report. |
| `why_not_certifiable` | list of strings | The S9 gap list, repeated here as one line each, so a reader who reads only page 1 still sees them |
| `next_step` | string | one or two sentences saying what to do with this result, printed directly under the verdict: fix the defects in S5 and re-run, and what a self-test means for that next step |
| `sources` | list | every document this report rests on, by printing: protocol, part, printing date, page count, case count, and whether a copy is held. A printing is named by its date and size because two printings of the 2.0.1 Part 6 are both called Edition 3 somewhere; a row that says NOT HELD carries the sentence that the numbers taken from it are unverified |

The verdict word is deliberately not "certified" or "conformant". `INCONCLUSIVE` exists because
the OCA procedure has three outcomes, not two: a case is PASS, FAIL or INCONC (2.0.1 Test
Procedure v3.2.1 §7.5, step 5; 1.6 v2.4.1 the same). The suite's `skip` maps to INCONC and must
be shown under that name, with the suite's own reason text kept beside it.

A performance parameter the PICS declares and the run did not measure is `INCONCLUSIVE` for the same
reason a skipped case is: it was selected and not measured. Measuring every declared parameter is the
acceptance criterion the procedure states for the performance section, so a report that printed PASS
while S8 said a declared parameter went unmeasured would contradict itself on the page a buyer reads
first. The reason line names the parameter, and the verdict does not move for a measurement that came
in above a declared value: that is a different fact, and it is not a failed case.

## S2. Run manifest

This is the section a buyer, a lab or a tender reads to decide whether the rest is worth
reading. Every field is either a fact the run recorded or `unknown` with the reason.

**Tool**

| Field | Source today |
| --- | --- |
| `name`, `version` | `suite.json` → `suite.name`, `suite.version` |
| `commit` (git sha of the suite build) | not in `suite.json`; only in the product-family declaration (`declaration.py:_commit()`) |
| `wheel_sha256` | new |
| `python`, `platform` | `run.python`, `run.platform` |

**Documents**

| Field | Source today |
| --- | --- |
| `protocol` | `suite.ocpp_version` |
| `part6_document`, `part6_edition` | `suite.part6_document`, `suite.part6_edition` |
| `part6_errata` | new (Edition 4 carries Errata 2026-11 as a separate PDF in the same download) |
| `part5_profiles_edition` | new |
| `schemas_version` | partial: `suite.ocpp_version` implies the bundled schema set; the set itself is not versioned in the report |
| `pics_name`, `pics_sha256`, `pics_selected`, `pics_not_selected` | `declaration.path`, `declaration.sha256`, plus counts from the import |

**Station under test**

| Field | Source today |
| --- | --- |
| `make`, `model`, `serial` | not in `suite.json`; present in the `BootNotification` frames (`chargingStation.model`, `.vendorName`, `.serialNumber`) |
| `firmware_version_at_first_boot` | derivable from frames (`firmware()` reads the last BootNotification only) |
| `firmware_version_at_last_boot` | same; needs to be a separate field to prove it did not change |
| `firmware_image_sha256` | `firmware.image.sha256`, when `--firmware-image` was given |
| `connection_mode` | `run.mode` (`simulated` / `external`) |
| `action_api` | partial: `run.target`; whether a rig answered, and which actions it refused, is in the case skips |
| `security_profile_used` | new |
| `connectors` | derivable from `StatusNotification` frames; not a manifest field |

Two of these are not optional for a pre-cert report. The OCA procedure requires the firmware
version to come from `BootNotification` and to stay visible as unchanged for the whole test
period, so that the laboratory can see at any point which firmware is under test
(2.0.1 Test Procedure v3.2.1 §6.1.2; the wording is the OCA's and is not reproduced here). A
report that shows the version at the end only cannot show that.

**Time and continuity**

| Field | Source today |
| --- | --- |
| `started_at`, `finished_at`, `duration_s` | `run.*`, UTC |
| `single_continuous_run` | new. True only when the process ran start to finish without a restart, no case was resumed, and no harness error forced a re-run |
| `config_snapshot_start_sha256`, `config_snapshot_end_sha256` | new. A `GetVariables` sweep of the device model at the start and at the end, hashed. Equal hashes are the evidence that the configuration did not change |
| `interruptions` | new. Count, with the case id each happened at |

The OCA requires exactly this for a Vendor Declaration of Conformance: one automated run that
does not fail, no interruptions (which would leave room for a software update mid-run), and no
change to the configuration of the device under test (Certification Procedure v3.7.0 §9.4; 1.6
Test Procedure v2.4.1 §8.3; the wording is the OCA's and is not reproduced here). A pre-cert
report that cannot state those three facts is not a rehearsal of the real thing.

**Run parameters**

| Field | Source today |
| --- | --- |
| `case_timeout_s`, `concurrency`, `shuffle_seed` | `run.*` |
| `case_packs` | `run.case_packs` (so a report can never read as the whole case set when part came from outside the repo) |
| `faults_enabled` | `run.faults` |
| `skipped_by_declaration` | `not_run` |

**Integrity**

| Field | Source today |
| --- | --- |
| `signature.algorithm`, `.public_key`, `.fingerprint` | `suite.sig.json` → `key.*` (Ed25519) |
| `signature.files` | `suite.sig.json` → `files` (name → sha256 for `json`, `md`, `html`) |
| `signature.proves` / `.does_not_prove` | `suite.sig.json` already carries both sentences; keep them verbatim |
| `verify_command` | `ocppconform verify <dir>` |

The existing signed record already refuses to imitate the OCA's Vendor Declaration of
Conformance, and says a signature is integrity and provenance, not authority. That framing
carries into this report unchanged.

## S3. Result by certification profile

One row per certification profile in Part 5, in the document's order, with the verdict cell
shaped like the one on a real certificate.

| Field | Notes |
| --- | --- |
| `profile` | Core, Advanced Security, and the 2.1 profiles as Part 5 names them |
| `selected` | cases the PICS selection owes for this profile |
| `run`, `passed`, `failed`, `errors`, `skipped` | counts |
| `cell` | `Pass` / `Fail` / `Not Tested`, the three words a certificate's summary uses |
| `left_out_by_declaration` | mandatory cases the declaration did not claim, which are untested rather than passed |

The suite already computes `by_obligation` and `profiles`, and `--profile-file` renders a
feature-ordered report. What is missing is the mapping from Part 5's profile names and option
ids (C-01, C-09.1, C-40.1 and so on) to those rows. Part 5 is in the free Edition 4 download, so
the mapping can be built from a document the suite may cite, not from memory.

The real certificate shows why this section matters: the summary table is per profile with
"Pass" or "Not Tested", and the optional-features appendix then lists every C-xx option twice,
once as "Tested During Certification" and once as "Supported According to Vendor" (certificate
OCA.0201.0027.CS, pages 2 to 6). A maker reading only a pass count cannot tell which features
the lab actually exercised.

## S4. Case table

| Column | Source today |
| --- | --- |
| `case` | `cases[].id` |
| `block`, `title` | `cases[].block`, `.title` |
| `status` | `cases[].status` |
| `checks` | `n/m` from `cases[].checks` |
| `duration_ms` | `cases[].duration_s` |
| `part5_flag` | `cases[].part5` (M / C / not in Part 5) |
| `document_anchor` | `cases[].part6` today, see the edition problem below |
| `skip_reason` | `cases[].error` or the skip note |
| `fault` | `cases[].fault`, the injected fault this case owns |

**The edition problem, concretely.** Case-level `part6` strings in the 2.0.1 case modules read
`"Part 6 (2023-06-30) Table 16, TC_B_01_CS"` (`cases/b_provisioning.py:86`). That is Edition 3
numbering. Edition 4 (2025-12-03) does not use table numbers at all: the string "Table 16" does
not occur anywhere in the 914 pages of the Edition 4 Part 6 PDF, and its footers carry page
numbers instead (`28/914` for TC_B_01_CS). So an Edition 4 run today prints a case-level anchor
that points into a document the run did not test against. The run header is correct
(`suite.part6_document` is edition-aware), the per-case anchor is not.

Fix: an anchor table per edition, `{case_id: {edition, page, section, use_case_ids,
requirement_ids}}`, generated once from each PDF and shipped as data, with the edition taken
from the run. That is mechanical work, not judgement, and it is a precondition for S5.

## S5. Defects: the core of the document

One record per failed check, not per failed case. A case with three failing checks is three
defects, because a firmware engineer fixes three things.

| Field | Type | Source today |
| --- | --- | --- |
| `defect_id` | `D-001` | new |
| `case` | string | `cases[].id` |
| `check` | string | `cases[].failures[].check` |
| `requirement_id` | string, e.g. `B01.FR.01` | the `fr` field on the check, which today holds a prose sentence rather than a parseable id |
| `requirement_text` | string | new; from Part 2 (2.0.1) or Part 2 (2.1), quoted, with edition and page |
| `case_anchor` | string | new per edition; Part 6 case id, page, block |
| `document_asks` | string | the case's post-scenario validation or the check's assertion, quoted |
| `observed` | string | `cases[].failures[].detail` |
| `expected` | string | the assertion text from `cases[].assertions` |
| `last_cp_message` | object: `{action, unique_id, ts}` | `failures[].last_charge_point_message` carries the action only; the frame has the rest |
| `trace` | pointer | `cases[].frames`, filtered to the case |
| `area` | string | `manufacturer.py` `BLOCK_ADVICE[block]`, already written as guidance rather than diagnosis |
| `ordinal` | `D1`, `D2` ... | the position in the section, so a maker can say "D3" to a colleague. One record per failing check and observed value, carrying `cases` and `case_count`, so the number of records is the number of fixes |
| `severity` | enum: `blocks_certification` / `risk` / `cosmetic` | new. `blocks_certification` for a mandatory case, `risk` for conditional, and the document says which rule was applied |
| `obligation` | string | the Part 5 marking the run recorded (`M`, `C`, or not in a Part 5 profile), which is what the section is ordered by |
| `block` | string | the case's Part 6 block, the second key of that order |
| `status` | enum: `new` / `known` / `accepted` | new, from `ocppconform compare` against a baseline |
| `first_seen` | `{run_id, date, suite_version}` | new, from the baseline comparison the `ci --baseline` path already computes |

The rule for `requirement_text` is that it is quoted from the specification, never paraphrased. Where the requirement is not publicly available, the record says `reconstructed` and does not
quote: `docs/MEASURED.md` already sets that policy for checks whose requirement text the suite
cannot lawfully carry.

**Order.** The records are in the document's own order: a case with a mandatory Part 5 obligation
first, then a case whose obligation is conditional, then by block and case id. The section says so in
its own words. It is not a severity ranking, and the report does not tell a maker which defect to fix
first: that is a claim about their device and their certification path, and the document does not
make it.

## S6. Not tested

Each case the run did not measure, in one of its classes, because the classes have different
consequences for the maker. Three of them say why a case did not judge the device, and they must
never collapse into one another: the device does not publish the capability the table is written
for, the run could not read the premise, or the case needed a rig or an EV that was not there.

| Class | Meaning | Who acts |
| --- | --- | --- |
| `physical_action_unavailable` | the case needs a plug, a card, a cold boot or a bay, and no rig answered | the maker, by building a rig |
| `device_prerequisite_not_met` | the case read its premise and the device's answer is not the one the table is written for, so the requirement does not reach it | nobody, unless the declaration is wrong; the station's answer is recorded |
| `premise_unchecked` | the premise could not be read at all - the station refused the question rather than answering it | the suite or the run: repeat it. Never a finding about the device |
| `edition_debt` | the case's assertion for the tested edition is not written, so it is skipped rather than passed | the suite |
| `excluded_by_pics` | the declaration does not claim the capability | nobody; it is out of scope by the maker's own declaration |
| `timeout` | the case hit its budget | whoever owns the station or the harness, named |
| `station_lost` | the station went away and did not come back | the maker |
| `harness_error` | the suite could not set up the case | the suite |
| `instrument_failed` | an instrument of the suite failed, so nothing was measured | the suite |
| `not_run` | the run stopped before reaching the case | whoever stopped it, named by the run |
| `inconclusive` | the station refused a request the case needs and no declaration says whether it should have supported it, so the case measured neither a pass nor a failure | the maker, by making the station answer the request, or by declaring the capability absent |
| `not_implemented` | object: `cases` (ids the edition asks for that the suite has no case for), `edition`, `sentence`. Not a skip class: it is about the suite against the document, and it is never counted as measured |

**Cases the document asks for that this suite has no case for.** A case in the edition's own list
with nothing behind it is not a class of skip and is not counted as measured anywhere: it would be
missing from every run of that edition until someone writes it. S6 names them, by id, in a sentence
of its own (`not_implemented`), and the run's counts do not include them, because a count that added
them would claim the suite covers the edition when it does not. On a run of a protocol this audit does
not cover, the sentence says it was not checked rather than printing an empty list.

Header line: "N of M selected cases were not measured. A case that did not run is untested, not
passed." The suite already refuses to report a pass over a station that died
(`_STATION_LOST` in `runner.py`), which is the same principle applied earlier in the pipeline.

## S7. Fault matrix

A conformance suite that cannot fail is worthless as evidence. Every case owns an injected
fault, and the matrix runs each one and requires the owning case to go red on the owning check.

| Field | Source today |
| --- | --- |
| `fault`, `description` | `fault-matrix.json` |
| `case`, `check` | the matrix's own fields; `expected_case` and `expected_check` are accepted too, because both spellings exist in matrices written before the fields were named, and a table that reads only one printed None in both columns |
| `caught`, `miss_kind` | yes/no, and the matrix's own reason when a fault was missed |
| `provenance` | the matrix's `commit` and `run_id`, beside the file's own `file.name`, `file.sha256` and `file.bytes`; a matrix from another commit is refused and not counted |
| `summary` | "N of N faults were caught by the case that owns them", or the refusal when there is no matrix to count |

Today this is a separate artifact (`fault-matrix.json`, `.md`, `.html`). It belongs in the same
report as an appendix with its own manifest block, because the reader of a green report needs to
know the suite was capable of red on that day and at that commit.

## S8. Performance parameters

The six parameters of the 2.0.1 Test Procedure §8.2.1, measured from the run's own frames, with
the count and spread, never a single number:

| Column | Source today |
| --- | --- |
| `parameter` | `performance.parameters[].name` |
| `samples`, `median_ms`, `p95_ms`, `max_ms` | `performance.parameters[]` |
| `declared_in_pics` | the workbook's performance sheet, read through the same reader as the run's PICS import; a JSON file is accepted as a fixture and the report says it is one |
| `measured_vs_declared` | the measured maximum against the declared value, or the reason they cannot be compared; a parameter the PICS declares and the run never measured is listed as such |

Three sentences belong beside the table, and the report must carry them in the same words in
every format: a laboratory fixes the network and reports what the station does under those
conditions; these were measured on this machine over this connection; the OCA includes
performance parameters in the Test Report to inform buyers, and they are not pass/fail
criteria, the only acceptance criterion being that all PICS parameters are measured
(2.0.1 Test Procedure v3.2.1 §8.1.2, §8.1.3). The measured connection technology must be
stated, because the procedure says only one is measured and the report must say which.

## S9. What a laboratory adds

The section that keeps the document honest. It is a list, and every item says why the suite
cannot produce it.

- **The laboratory.** Its name, location and OCA designation. The OCA appoints the labs
  (DEKRA, DNV, KSGA, KTC, KTL as listed in Certification Procedure v3.7.0 §7.6) and a lab is
  the only body that can sign a Test Report.
- **The test report reference and the test location.** A real one reads "Test Report Reference:
  04442.RC002, Test Location: Campbell, CA, Test laboratory: DEKRA Certification, Inc".
- **A photograph of the device.** Required in the Test Report for a charging station (§8.1.1).
- **The physical actions a person performed.** Plugging, card presentation, power cycling, bay
  entry. A rig can imitate some of them; a lab tester does them and the report says which were
  done by hand.
- **The OCTT configuration as the lab imported it.** The Test Report includes the tool
  configuration used, and the OCTT's own PICS import selects the cases. This suite's PICS import
  is a compatible reading, not the same artefact.
- **INCONC adjudication.** The lab decides what an inconclusive case means. The suite can only
  record that it did not measure something.
- **The OCA log review, the certificate and the Vendor Declaration of Conformance.** The VDoC is
  generated and digitally signed by the OCTT, and the OCA states plainly that no independent
  check has been made that the product on the report is the product tested.
- **The firmware hash taken during TC_L_01_CS.** The procedure takes it from that case. This
  suite hashes the image it was handed, and says so.
- **Product family authority.** A lab assesses which products are family members and OCA retains
  final authority. The suite's declaration is a rehearsal of that document, and is named to avoid
  any chance of being read as one.

## S10. Reproduction

- The exact command line, including `--pics`, `--part6-edition`, `--external`, `--actions`,
  `--firmware-image`, `--sign-key`.
- The artifact list with sha256: `suite.json`, `suite.md`, `suite.html`, `junit.xml`,
  `suite.sig.json`, `fault-matrix.*`, and every `runs/<id>/invocation.json`.
- The inputs the run was given, which are not written into the run directory: the PICS workbook
  (name and sha256) and the firmware image (name, sha256, size), each with the sentence that says
  the bytes are not in the run directory, and a line for each one the run did not carry.
- `ocppconform verify <dir>`, and what a failure of that command means (the files changed after
  signing, or the key does not match).
- How to re-run against a baseline: `ocppconform compare baseline.json current.json`, so a
  maker can see whether a firmware change fixed a defect or broke something else.

---

## 2. Worked example, with real references

A run of ocppconform 1.2.1, OCPP 2.0.1, Part 6 Edition 4, external mode, against a station whose
`BootNotification` omits `vendorName`.

**S2 manifest excerpt**

| Field | Value |
| --- | --- |
| tool | ocppconform 1.2.1, commit `42dee0f`, Python 3.11.9, Linux |
| documents | OCPP 2.0.1, Part 6 Edition 4 (2025-12-03) + Errata 2026-11; Part 5 Edition 4 |
| station | model `AC22-7`, vendor `unknown`, serial `SN0001`, firmwareVersion `1.4.2` at first and last boot |
| firmware image | `ac22-7-1.4.2.bin`, SHA-256 `…` (or `unknown`, with the reason) |
| mode | external, action API answered cold boot and plug in/out; parking bay refused (501) |
| continuity | single run, 0 interruptions, config snapshot unchanged |
| signature | Ed25519, fingerprint `…`, covers `suite.json`, `suite.md`, `suite.html` |

**S4 case row**

| Case | Block | Status | Checks | Part 5 | Document anchor |
| --- | --- | --- | --- | --- | --- |
| TC_B_01_CS | B | FAIL | 5/6 | M (Core) | Part 6 Ed 4, TC_B_01_CS, p. 28/914 |

**S5 defect record**

```
D-001  TC_B_01_CS  blocks_certification  status: new
check             chargingStation.model and vendorName are present
requirement       B01.FR.01
requirement text  "The Charging Station SHALL send BootNotificationRequest to the CSMS with
                   information about its configuration."
                  Part 2 Specification, Edition 4, Table 30 (B01 - Requirements), p. 46/491
case anchor       Part 6 Edition 4, TC_B_01_CS, block B, p. 28/914
                  main step: "Execute Reusable State Booted"
                  post scenario validation: "A message to report the state of a connector has
                  been received for all connectors."
observed          chargingStation={'model': 'AC22-7', 'serialNumber': 'SN0001'}; vendorName absent
last CP message   BootNotification, uniqueId 3, 12:04:11Z
trace             cases[TC_B_01_CS].frames[0..7]
area              device model and configuration handling
```

The check, its name and its citation already exist in the code
(`cases/b_provisioning.py`, `ctx.check(... fr="Part 6 (2.0.1) TC_B_01_CS, B01.FR.01: the station
provides general information about itself on startup")`). What the report adds is the quoted
requirement with its page, the case's page in the edition actually tested, and a stable defect
id. That is the whole difference between "case 17 failed" and something a firmware engineer can
open a specification at.

---

## 3. Generate today versus new work

| Section | Today, from what the suite already writes | New work |
| --- | --- | --- |
| S1 verdict | verdict, counts, assertions, `by_obligation` all in `suite.json`; the Markdown already prints red by obligation and refuses a pass over a lost station | the PASS/FAIL/INCONC mapping; the three continuity gates in the PASS rule |
| S2 manifest, tool | version, python, platform, target, mode, faults, timeout, concurrency, seed, packs | git commit in `suite.json` (the code exists in `declaration.py`); wheel hash |
| S2 manifest, documents | `part6_document`, `part6_edition`, PICS name and sha256 | errata version, Part 5 edition, schema set version |
| S2 manifest, station | firmware image hash, reported firmwareVersion (last boot only); connectors from the station's own StatusNotification frames; make, model and serial from its BootNotification frames, with a change during the run shown | first-boot version, security profile, rig capability list |
| S2 manifest, continuity | start, finish, duration | single-run flag, config snapshots and their hashes, interruption count |
| S3 profiles | `by_obligation`, `profiles`, `coverage`, `--profile-file`; the optional-feature appendix for both held editions (2.0.1 Part 5 FINAL 2023-06-30: 76 options; 2.1 Part 5 Edition 2: 96), each picked by the protocol under test, with the 2.0.1 mapping carrying the feature column and the ids its conditions name as separate counts | Part 5 profile rows with a Pass/Not Tested cell; the C-xx optional-feature matrix |
| S4 case table | complete today | per-edition document anchors (the Edition 3 table numbers are wrong under Edition 4) |
| S5 defects | `failures[]` with check, detail, last CP message; `manufacturer.py` builds requirement/observed/expected/advice | parseable requirement id; quoted requirement text with page; case page per edition; defect ids; severity rule; first-seen from baseline |
| S6 not tested | skips with reasons; `not_run` from the declaration | the six-class taxonomy and the "N of M not measured" line |
| S7 fault matrix | complete today (`fault-matrix.json/.md/.html`) | fold it into the same report with its own manifest |
| S8 performance | six parameters measured from frames; declared values read from the PICS workbook's performance sheet (or a fixture, which the report names as one) with the comparison and the not-measured list | the connection statement |
| S9 lab-only | cannot be produced, by design | nothing; this section is the deliverable |
| S10 reproduction | commands, the Ed25519 signed record, the artifact hash list, and the inputs the run was given (PICS workbook, firmware image name and hash) with a line for each the run did not carry | nothing further |

Roughly: S4, S6, S7, S8, S10 are assembly of what exists. S2's continuity block, S3's profile
mapping and S5's citation chain are real work, and S5's anchor table is the item to do first
because S4 depends on it.

---

## 4. What a tender actually accepts

The Utrecht programme of requirements for charging in municipal car parks (TN443534, v1.20,
definitief, 26 February 2024, published on TenderNed) requires that at the end of the placement
period every charging installation works to "minimaal OCPP 2.0.1 (met certificaat)", that is, at
least OCPP 2.0.1 with a certificate. It also requires a Factory Acceptance Test with reporting
and a Site Acceptance Test, repeated until the result is sufficient, and separately requires
certificates for ISO 15118.2 and later ISO 15118-20 within stated windows after those
certification programmes open.

Two things follow for this product. A maker selling into a European tender is asked for the
certificate, not for a conformance log, so the report is a pre-lab instrument and must not look
like a certificate. And the FAT/SAT language is where a pre-cert report does have a place: a FAT
is a maker's own evidence that the unit meets a specification, and a reproducible run with a
signed manifest is closer to a FAT artifact than to a certificate.

---

## 5. Sources

All fetched 2026-12-31 from public URLs, no account, no membership, no payment.

1. OCA Certification Procedure v3.7.0, 2026-12-14 (CC BY-ND 4.0). §7.7 pass criteria, §8.1.1
   Test Report contents, §8.1.2 detailed test results, §8.2.1 certificate contents, §9.3 product
   family, §9.4 Vendor Declaration of Conformance, §9.5 re-certification.
   https://openchargealliance.org/wp-content/uploads/2026/12/01.-Certification-Procedure-v370.pdf
2. OCA OCPP 2.0.1 Test Procedure & Test Plans v3.2.1, 2026-07-09 (CC BY-ND 4.0). §6.1.2 firmware
   version from BootNotification, §6.1.3 required manual-action API, §7.5 PASS/FAIL/INCONC,
   §8.1.3 performance acceptance, §8.2.1 parameter list.
   https://openchargealliance.org/wp-content/uploads/2026/07/02.-Test-Procedure-Test-Plans_OCPP2.0.1_v3.2.1_final.pdf
3. OCA OCPP 1.6 Test Procedure & Test Plans v2.4.1 (CC BY-ND 4.0). Test report includes the
   OCTT configuration and the firmware hash taken during TC_044_1_CS; VDoC conditions in §8.3.
   https://openchargealliance.org/wp-content/uploads/2026/07/02.-Test-Procedure-Test-Plans_OCPP16_v2.4.1_final.pdf
4. Certificate OCA.0201.0027.CS (ChargePoint Express Plus Power Link, DEKRA Certification Inc,
   test report 04442.RC002, 4 June 2024), including the Abstract of the Test Report, the
   per-profile Pass/Not Tested summary, the Hardware Feature Set and the optional-features
   tables. This is the closest public picture of what a lab's report contains.
   https://openchargealliance.org/wp-content/uploads/2024/06/Certificate_OCA.0201.0027.CS_ChargePoint-1.pdf
5. OCPP 2.0.1 Edition 4 all files (free zip, 2025-12-03, with Errata 2026-11 dated 2026-12-09).
   Part 6 Test Cases PDF and Part 2 Specification used for the worked example.
   https://openchargealliance.org/wp-content/uploads/2026/12/OCPP-2.0.1_all_files.zip
6. OCPP 1.6 documentation zip (OCPP 1.6 edition 2, OCPP-J 1.6 specification, OCPP-S 1.6, JSON and
   SOAP schemas, errata sheets).
   https://openchargealliance.org/wp-content/uploads/2025/04/OCPP_1.6_documentation.zip
7. OCPP 1.6 OCTT Test Case Document, 2026-02.
   https://openchargealliance.org/wp-content/uploads/2026/03/CompliancyTestTool-TestCaseDocument.pdf
8. Gemeente Utrecht, Programma van Eisen "Laadvoorzieningen in gemeentelijke parkeergarages en
   parkeerterreinen", kenmerk TN443534, versie 1.20, 26-02-2024, via TenderNed.
   https://www.tenderned.nl/papi/tenderned-rs-tns/v2/publicaties/339327/documenten/10699446/content
9. Tecell ChargeBench: product page and the charger-testing page with a sample report.
   https://tecell.in/chargebench/ and https://chargebench.tecell.in/charger-testing
10. open-ocpp-tck (CSMS side, Gherkin scenarios over a pinned simulator, driver files per CSMS).
    https://github.com/juherr/open-ocpp-tck
11. tzi-OCTT (CSMS side, pytest).
    https://github.com/tzi-app/tzi-OCTT
12. DNV: OCA-designated protocol test laboratory, Singapore; service listing on Veracity.
    https://www.dnv.com/energy/services/laboratories-test-facilities/technology-centre-west-singapore/power-grid-protocol-testing/
    and https://store.veracity.com/protocol-conformance-testing-service-for-ocpp-1-6-and-ocpp-2-0-1-standard
13. TUV Rheinland EVSE certification page: a report covering "standard references, test methods,
    measurement results and a technical assessment".
    https://tuv.com/us-en/technology-electronics/industries-t-e/automotive-electric-mobility/electric-vehicle-charging-equipment-evse-and-testing-of-electric-vehicle-charging-stations
14. DEKRA OCPP certification page: the report is signed by customer and DEKRA, then sent to OCA.
    https://www.dekra.nl/en/ocpp-certification/

Not verified, and not relied on: whether the OCA PICS workbook itself is downloadable without an
account (the suite imports the xlsx; I did not fetch it); the contents of any actual lab Test
Report beyond the abstract published with a certificate; the wire format of the OCA action API,
which the procedure says is distributed separately on application.

---

## 6. Document availability

**OCPP 2.0.1 Part 6 Edition 4 (2025-12-03): free and legitimate.** The OCA's downloads page
links it through a hashed download URL that redirects straight to a public file, with no login,
no form and no membership:
`https://openchargealliance.org/wp-content/uploads/2026/12/OCPP-2.0.1_all_files.zip`
(10,381,513 bytes). The zip contains `OCPP-2.0.1_edition4_part6-testcases.pdf` together with
Parts 0, 1, 2, 2 appendices, 4, 5, the JSON schemas and the 2026-11 errata. The document carries
its own licence line: copyright Open Charge Alliance, made available under Creative Commons
Attribution-NoDerivatives 4.0 International. That means it may be read, cited and redistributed
unchanged with attribution, but not modified or republished as a derivative. Quoting a
requirement with its page is fine; shipping an edited copy is not. The same terms cover the
Certification Procedure, the Test Procedures and the 1.6 documents I opened.

**OCPP 1.6J specification: free and legitimate.** `OCPP_1.6_documentation.zip` (924,666 bytes)
contains `ocpp-j-1.6-specification.pdf`, the OCPP-J 1.6 specification, plus OCPP 1.6 edition 2,
the OCPP-S specification, the JSON and SOAP schemas and the errata sheets, under the same
CC BY-ND terms. The 1.6 OCTT Test Case Document (2026-02) is also publicly linked and returns
200 without an account.

**What is not free.** The OCA action API for the OCTT is "distributed separately when applying
for certification" (2.0.1 Test Procedure v3.2.1 §6.1.3), so the suite's action API is an
equivalent of its semantics, as `docs/ACTION-API.md` already says. The OCTT tool itself and the
OCA log review are part of the certification service.

Nothing in this research was fetched from a source requiring membership or payment.
