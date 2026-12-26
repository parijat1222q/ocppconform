# Reporting a run against a certification profile

A lab reports a station against a **certification profile**: a list of features and, for each one,
the cases that test it, in the order the certification documents give. `ocppconform` reports by
case id by default. This page describes the option that produces the lab-shaped report instead.

## What it does

```bash
ocppconform run --protocol 2.1 \
  --profile-file /path/to/core.json \
  --answers-file /path/to/answers.json
```

The run behaves exactly as it would without the flags. It writes one more file beside the others,
`<name>-profile.md`, which lists every feature in the profile's order, the verdict for each case
that tests it, and a case-order index at the end for an engineer who wants the cases sorted.

## The profile file is data, and it is yours

The suite does not ship a profile. A profile is derived from the OCA certification documents, which
are published under a licence that forbids distributing derivatives, and this package is
Apache-2.0. So the suite reads a profile from a path you give it and never carries one.

The shape it reads:

```json
{
  "profile": "Core",
  "source": "where this came from",
  "features": [
    {"name": "Booting a Charging Station", "cases": ["TC_B_01_CS", "TC_B_02_CS"]}
  ],
  "options": [
    {"id": "C-09.1", "feature": "Start transaction - EVConnected", "level": "Optional",
     "cases": ["TC_E_09_CS"]}
  ],
  "groups": [
    {"group": "Transactions", "options": [{"id": "C-12.1", "feature": "...", "cases": []}]}
  ]
}
```

`features`, `options` and `groups` may appear in any combination. A case that appears in no entry
is not in the report; the report says how many cases the profile names, so the difference is
visible rather than silent.

## Not applicable is a verdict of its own

A station is not required to pass every case. The certification documents ask the manufacturer a
set of questions (AQ-n) and a hardware feature set (HFS-n); the answers decide which cases apply.
`--answers-file` carries those answers:

```json
{"answers": {"AQ-4": "yes", "AQ-7": "no"}}
```

A case whose profile entry declares an applicability rule

```json
{"name": "Security Profile 1", "cases": ["TC_A_20_CS"],
 "applicability": {"question": "AQ-1", "when": ["no"]}}
```

is reported as `N/A` with the question and answer that made it so. `when` lists the answers that
make the case **not** applicable, so a case that applies when the station can do something is gated
on the opposite answer. AQ-1 asks "Can the last CSMSRootCertificate be removed?" and TC_A_20_CS
applies when it can, so the rule above is right and `["yes"]` would hide a case that should run.

An entry may also key its rules by case id, when only some of its cases depend on a question:

```json
{"name": "Security Profile 1", "cases": ["TC_A_01_CS", "TC_A_20_CS"],
 "applicability": {"TC_A_20_CS": {"question": "AQ-1", "when": ["no"]}}}
``` It is never reported as a pass,
and a case whose question has no answer is reported exactly as it ran, so a missing answer cannot
turn into a silent exemption.

## What the report does not claim

It is not a certification. It reports what this suite observed, in the order a lab would read it.
Where the profile says a feature has no case in this suite, the report says so in that feature's
own row rather than leaving it out.
