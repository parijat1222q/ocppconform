"""The pre-certification readiness report: ten sections, always all ten.

This module implements /downloads/PRECERT-REPORT-SPEC-4d49fa3f.md. It reads a finished
run directory and writes a readiness report. It is not a laboratory Test Report and the
document says so on page one: an OCA laboratory issues that, and the OCA issues the
certificate from it.

Two rules hold everywhere below:

* every section is present, and a section with nothing in it says why it is empty;
* the verdict is never better than the evidence. A run that cannot show the three
  continuity facts the OCA procedure requires (one continuous run, an unchanged firmware
  version from first to last boot, an unchanged configuration) cannot be called PASS,
  however green its cases are.
"""

from __future__ import annotations

import datetime as _dt
import shlex
import hashlib
import json
import re
from pathlib import Path

from . import anchors
from .runner import status_meaning

SPEC = "PRECERT-REPORT-SPEC"

NOT_A_CERTIFICATE = (
    "No OCA laboratory ran this. There is no OCA signature on it and no certificate "
    "follows from it. An OCPP certificate is issued by the Open Charge Alliance from a "
    "Test Report produced and signed by a designated test laboratory; this document is a "
    "readiness report produced by a test tool, and it can only tell you what that tool "
    "measured and what it could not."
)

PERFORMANCE_SENTENCES = (
    "A laboratory fixes the network conditions and reports what the station does under "
    "them; these values were measured on the machine and the connection named in S2.",
    "The OCA includes performance parameters in the Test Report to inform buyers, and they "
    "are not pass/fail criteria; the only acceptance criterion is that every parameter "
    "declared in the PICS is measured.",
    "Only one connection technology is measured and this report names the one that was.",
)

PERFORMANCE_DECLARED_NOTE = (
    "A declared value is what the vendor wrote in its PICS, not a limit OCA imposes: a measurement "
    "above a declared value is not a failed case. The one acceptance criterion the procedure states "
    "for this section is that every parameter declared in the PICS is measured, and the table above "
    "is where a reader can check that."
)

PERFORMANCE_FIXTURE_NOTE = (
    "Fixture-backed: the declared values in this table were read from a test fixture, not from a "
    "vendor's PICS workbook. They show that the comparison works and they are not any product's "
    "declaration."
)

PERFORMANCE_NO_DECLARATION = (
    "no PICS workbook was given to this report and the run carried none, so there is nothing "
    "declared to compare against"
)

PERFORMANCE_NOT_MEASURED = (
    "declared and not measured: the PICS declares this parameter and this run recorded no sample "
    "for it"
)

LAB_GAPS = (
    ("The laboratory", "Its name, location and OCA designation. Only an OCA-appointed "
     "laboratory can sign a Test Report, so no tool can produce this line."),
    ("The test report reference and the test location", "A laboratory assigns these; this "
     "suite has no laboratory and therefore no reference."),
    ("A photograph of the device", "Required in the Test Report for a charging station; a "
     "test tool cannot take it."),
    ("The physical actions a person performed", "Plugging, card presentation, power "
     "cycling and bay entry. A rig imitates some of them; the report can only say which "
     "actions a rig answered."),
    ("The OCTT configuration as the laboratory imported it", "The laboratory's own tool "
     "configuration is part of its Test Report. This suite's PICS import is a compatible "
     "reading of the same workbook, not that artefact."),
    ("INCONC adjudication", "A laboratory decides what an inconclusive case means. This "
     "report can only record that something was not measured and why."),
    ("The OCA log review, the certificate and the Vendor Declaration of Conformance",
     "The OCA reviews the laboratory's logs and issues the certificate; the declaration of "
     "conformance is generated and signed by the laboratory's tool."),
    ("The firmware hash taken during the firmware test case", "The procedure takes the hash "
     "during that case in the laboratory. This suite hashes the image it was handed, when "
     "it was handed one, and says so in S2."),
    ("Product family authority", "A laboratory assesses which products are family members "
     "and the OCA retains final authority; this suite's declaration is a rehearsal of that "
     "document."),
)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _load(run_dir: Path) -> dict:
    suite = run_dir / "suite.json"
    if not suite.is_file():
        raise FileNotFoundError(f"no suite.json in {run_dir}")
    return json.loads(suite.read_text(encoding="utf-8"))


def _invocation(run_dir: Path) -> dict:
    for path in sorted((run_dir / "runs").glob("*/invocation.json")):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return {}


def _counts(suite: dict) -> dict:
    summary = suite.get("summary") or {}
    return {
        "total": summary.get("total", 0),
        "run": summary.get("ran", 0),
        "passed": summary.get("passed", 0),
        "failed": summary.get("failed", 0),
        "errors": summary.get("errors", 0),
        "skipped": summary.get("skipped", 0),
        # Cases the run never reached because the station went away. Not errors and not skips:
        # the device was never asked, so nothing about it was measured.
        "not_run": summary.get("not_run", 0),
        # The station stopped responding during a case: a finding about the device, not our error.
        "station_lost": summary.get("station_lost", 0),
        # One of the suite's own instruments failed while a case ran: the case measured nothing
        # about the device, and the fix is ours.
        "instrument_failed": summary.get("instrument_failed", 0),
        # The station refused a request the case needs and no declaration says whether it should
        # have supported it. It is neither a skip (nothing says the feature is absent) nor a
        # failure, and a report that leaves it out of the counts calls a run with six unmeasured
        # cases a PASS.
        "inconclusive": summary.get("inconclusive", 0),
    }


def _continuity(suite: dict) -> list[dict]:
    """The three gates the OCA procedure asks for, each held, failed or unknown."""
    run = suite.get("run") or {}
    firmware = suite.get("firmware") or {}

    first = run.get("firmware_version_at_first_boot")
    last = run.get("firmware_version_at_last_boot")
    if first is None or last is None:
        firmware_gate = {
            "state": "unknown",
            "detail": "the run did not record the firmware version at both the first and "
                      "the last boot; the version at the end alone cannot show that it "
                      "never changed (2.0.1 Test Procedure v3.2.1 6.1.2)",
        }
    elif first == last:
        firmware_gate = {"state": "held", "detail": f"{first} at first and last boot"}
    else:
        firmware_gate = {
            "state": "failed",
            "detail": f"{first} at first boot, {last} at last boot: the station changed "
                      "firmware during the run",
        }

    continuous = run.get("single_continuous_run")
    interruptions = run.get("interruptions")
    if continuous is None:
        continuous_gate = {
            "state": "unknown",
            "detail": "the run did not record whether it ran start to finish in one "
                      "process without a resumed or repeated case",
        }
    elif continuous:
        continuous_gate = {
            "state": "held",
            "detail": f"one continuous run, {interruptions if interruptions is not None else 'unknown'} interruptions",
        }
    else:
        continuous_gate = {
            "state": "failed",
            "detail": f"the run was not continuous ({interruptions if interruptions is not None else 'unknown'} interruptions)",
        }

    start_hash = run.get("config_snapshot_start_sha256")
    end_hash = run.get("config_snapshot_end_sha256")
    unreadable = run.get("config_snapshot_unreadable") or []
    if not start_hash or not end_hash:
        counts = run.get("config_snapshot_counts") or {}
        taken = (
            f" (the first snapshot was taken {counts['after_boot_s']}s after the station was up, "
            f"and it answered {counts.get('start') or 0} variable(s))"
            if counts.get("after_boot_s") is not None
            else ""
        )
        refused = (
            f"; variables it refused: {', '.join(unreadable[:5])}"
            if unreadable
            else ""
        )
        config_gate = {
            "state": "unknown",
            "detail": (run.get("config_snapshot_note")
            or "no device-model snapshot was taken at the start and the end of the run, so "
               "this report cannot show that the configuration was unchanged") + taken + refused,
        }
    elif (run.get("config_snapshot_counts") or {}).get("start") != (run.get("config_snapshot_counts") or {}).get("end"):
        counts = run.get("config_snapshot_counts") or {}
        config_gate = {
            "state": "unknown",
            "detail": (
                "the station answered "
                f"{counts.get('start')} variable(s) at the start of the run and {counts.get('end')} at "
                "the end, so the two snapshots do not cover the same set and cannot be compared; "
                f"{counts.get('failed_chunks_start', 0)} chunk(s) failed at the start and "
                f"{counts.get('failed_chunks_end', 0)} at the end"
            ),
        }
    elif start_hash == end_hash:
        config_gate = {
            "state": "held",
            "detail": f"configuration hash {start_hash[:16]} unchanged over the readable set"
            + (
                f"; {len(unreadable)} variable(s) the station did not answer are named in S2, and "
                "a variable a station need not support does not bear on this gate"
                if unreadable
                else ""
            ),
        }
    else:
        changed = run.get("config_snapshot_changed") or []
        config_gate = {
            "state": "failed",
            "detail": (
                f"configuration changed during the run: {start_hash[:16]} -> {end_hash[:16]}"
                + ("; changed: " + "; ".join(changed[:5]) if changed else "")
            ),
        }

    return [
        {"gate": "firmware version identical at first and last boot", **firmware_gate},
        {"gate": "one continuous run, no interruptions", **continuous_gate},
        {"gate": "configuration unchanged from start to end", **config_gate},
    ]


def _red_cases(suite: dict, cap: int = 20) -> dict:
    """The cases that did not pass, named on page one.

    A maker reads S1 first, and a count tells them how many are red but not which. The names belong
    there, capped, with the rest pointed at S5: a report that makes a reader page through 580 case
    rows to find out what failed has not told them anything yet.
    """
    red = [
        str(case.get("id"))
        for case in suite.get("cases") or []
        if case.get("status") in ("fail", "error", "station_lost", "instrument_failed")
    ]
    return {"named": red[:cap], "more": max(0, len(red) - cap), "total": len(red)}


def _next_step(verdict: str, mode: str, defects: int) -> str:
    """What to do with this result, in one or two sentences, on page one.

    A verdict with no next step leaves a maker to guess, and the guess a maker makes is the wrong one:
    that a red sandbox run is a finding about the station, or that a green one is a certificate.
    """
    if verdict == "FAIL":
        lead = (
            f"Fix the {defects} defect(s) in S5 and run the same command again; each one names the "
            "check, what the station did and what the document asks for."
        )
    elif verdict == "PASS":
        lead = "Nothing failed in this run, so there is nothing to fix from it."
    elif verdict == "NOT RUN":
        lead = (
            "No case ran, so this says nothing about the station yet: get the run to start against "
            "the device, then read S5."
        )
    else:
        lead = (
            "This run does not settle the question. S6 says what was not measured and why; repeat "
            "the run before reading anything else as a result."
        )
    if str(mode).startswith("simulated"):
        return (
            lead
            + " This was a self-test against the suite's own reference station, so it is not a "
            "finding about your charging station: when it is green here, run it in external mode "
            "against the station, and only then book a laboratory."
        )
    return (
        lead
        + " When the run is green against the station, book an OCA-designated laboratory: only a "
        "laboratory can issue the Test Report a certificate rests on."
    )


def _verdict(suite: dict, counts: dict, gates: list[dict], performance: dict | None = None) -> tuple[str, str]:
    states = {gate["state"] for gate in gates}
    if counts["total"] == 0 or (counts["run"] == 0 and counts["skipped"] == counts["total"]):
        return "NOT RUN", "no case ran"
    if counts["failed"] or counts["errors"]:
        # A real failure stays a failure: an instrument that also broke does not erase what the
        # run did measure, it only says how much of the rest to distrust.
        reason = f"{counts['failed']} case(s) failed and {counts['errors']} errored"
        if counts.get("instrument_failed"):
            reason += (
                f"; {counts['instrument_failed']} more measured nothing because the suite's own "
                "instrument failed"
            )
        return "FAIL", reason
    if counts.get("instrument_failed"):
        failures = suite.get("instrument_failures") or []
        first = failures[0] if failures else {}
        named = f"{first.get('instrument')} while {first.get('action')}"
        if len(failures) > 1:
            # One instrument and how many more, never a three-item sample that reads as the list.
            named += f", and the same in {len(failures) - 1} more case(s)"
        return (
            "INCONCLUSIVE",
            f"{counts['instrument_failed']} case(s) measured nothing because the suite's own "
            f"instrument failed ({named}), so the run cannot be read as a statement about the "
            "device until it is repeated",
        )
    if "failed" in states:
        named = "; ".join(g["gate"] for g in gates if g["state"] == "failed")
        return "INCONCLUSIVE", f"the run was green but broke a continuity requirement: {named}"
    if counts.get("station_lost"):
        return (
            "INCONCLUSIVE",
            f"the station stopped responding during a case and {counts['station_lost']} case(s) ended "
            f"with no verdict; {counts.get('not_run', 0)} more were never run",
        )
    if counts.get("not_run"):
        return (
            "INCONCLUSIVE",
            f"the station stopped answering and {counts['not_run']} case(s) were never run",
        )
    if counts.get("inconclusive"):
        return (
            "INCONCLUSIVE",
            f"{counts['inconclusive']} selected case(s) were inconclusive: the station refused a "
            "request the case needs and the run carried no declaration saying whether it should "
            "support it, so those cases measured neither a pass nor a failure",
        )
    if counts["skipped"]:
        return "INCONCLUSIVE", f"{counts['skipped']} selected case(s) were not measured"
    declared_not_measured = ((performance or {}).get("declared") or {}).get("not_measured") or []
    if declared_not_measured:
        # Measuring every parameter the PICS declares is the one acceptance criterion the procedure
        # states for the performance section, so a parameter the run never measured is an unmeasured
        # selected thing - INCONCLUSIVE, and the reason names it rather than leaving the reader to
        # find S8 and work out why a green run is not a PASS.
        listed = ", ".join(declared_not_measured)
        count = len(declared_not_measured)
        return (
            "INCONCLUSIVE",
            f"{count} performance parameter(s) declared in the PICS were not measured ({listed}), "
            "and measuring every declared parameter is the acceptance criterion the procedure "
            "states for the performance section",
        )
    if "unknown" in states:
        return "INCONCLUSIVE", "the run cannot show all three continuity facts the OCA procedure requires"
    return "PASS", "every selected case ran and passed, and all three continuity gates held"


_EDITION_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_ERRATA_DATE = re.compile(r"(\d{4}-\d{2})")


def _mixed_basis(manifest: dict, options: dict) -> str | None:
    """One sentence when two sections of the report rest on different editions of Part 5.

    A label under a table is not enough: a reader who skims must not come away thinking the whole
    report rests on one edition. The dates are the only comparable thing two edition names share, so
    the sentence is made only when both name one and they differ; a report that cannot tell says
    nothing rather than claiming a difference it has not measured.
    """
    if options.get("empty"):
        return None
    documents = manifest.get("documents") or {}
    profiles = _EDITION_DATE.search(str(documents.get("part5_profiles_edition") or ""))
    listed = _EDITION_DATE.search(str(options.get("source") or ""))
    if not profiles or not listed or profiles.group(1) == listed.group(1):
        return None
    return (
        f"This report rests on two editions of Part 5. The profile rows in S3 rest on the "
        f"{profiles.group(1)} edition, and the option ids in S3's appendix were read from the "
        f"{listed.group(1)} edition. A run under a mixed basis is not a clean read of either: each "
        "section is worth what the edition it names is worth."
    )


def _documents_tested_against(manifest: dict) -> str:
    """One line for page one: the protocol, the Part 6 edition, the errata and the Part 5 edition.

    The field carried the Part 6 document alone, while the spec asks for all four and a maker needs
    the errata version most of all: it is what changes the case list between two runs of the same
    edition. An unknown says so with its reason instead of being dropped from the line.
    """
    documents = manifest.get("documents") or {}

    def said(key: str) -> str:
        value = documents.get(key)
        if value is None:
            return "unknown"
        if isinstance(value, dict):
            reason = value.get("reason")
            return f"unknown ({reason})" if reason else "unknown"
        return str(value)

    parts = [
        f"protocol {said('protocol')}",
        f"Part 6: {said('part6_document')}",
        f"errata: {_errata_basis(documents)}",
        f"Part 5 profiles: {said('part5_profiles_edition')}",
    ]
    return "; ".join(parts)


def _errata_basis(documents: dict) -> str:
    """What the report can say about the errata when the run itself recorded none.

    The errata is what moves a case list between two runs of one edition, so "unknown" alone is a
    hole. The run record is still the authority on what the run used: when it says nothing, the line
    says so and then names the printing the suite's cases are reconciled against, read from
    document_sources.json, so a reader knows both facts and which is which.
    """
    value = documents.get("part6_errata")
    if isinstance(value, str) and value.strip():
        return value
    protocol = documents.get("protocol")
    try:
        entries = json.loads(_SOURCES.read_text(encoding="utf-8")).get("documents") or []
    except (OSError, ValueError):
        entries = []
    for entry in entries:
        if str(entry.get("protocol")) == str(protocol) and str(entry.get("part")) == "Errata":
            pages = entry.get("pages")
            held = "held" if entry.get("held") else "not held"
            pages_text = f", {pages} pages" if pages else ""
            return (
                "unknown (the run did not record an errata version); the suite's cases are reconciled against "
                f"Errata {entry.get('printing')}{pages_text}, {held}"
            )
    reason = value.get("reason") if isinstance(value, dict) else None
    return f"unknown ({reason})" if reason else "unknown"


def _station_identity(suite: dict) -> dict:
    """Make, model and serial from the station's own BootNotification frames.

    S2 said these were not recorded as manifest fields while the frames that carry them were in the
    run. The last boot is the one that answers, because a station that changed its identity mid-run
    is a fact the report should show rather than smooth over; when two boots disagree the line says
    so. 1.6 puts the fields at the top level, 2.0.1 and 2.1 nest them under `chargingStation`.
    """
    seen: list[dict] = []
    for case in suite.get("cases") or []:
        for frame in case.get("frames") or []:
            if frame.get("action") != "BootNotification":
                continue
            payload = frame.get("payload") or {}
            station = payload.get("chargingStation") or payload
            identity = {
                "make": station.get("vendorName"),
                "model": station.get("model"),
                "serial": station.get("serialNumber"),
            }
            if any(identity.values()):
                seen.append(identity)
    if not seen:
        reason = "no BootNotification frame in this run carried a station identity"
        return {"make": {"value": "unknown", "reason": reason}, "model": {"value": "unknown", "reason": reason},
                "serial": {"value": "unknown", "reason": reason}}
    last = seen[-1]
    different = {
        key
        for key in ("make", "model", "serial")
        if len({str(one.get(key)) for one in seen}) > 1
    }
    out = {}
    for key in ("make", "model", "serial"):
        value = last.get(key)
        if not value:
            out[key] = {"value": "unknown", "reason": f"the station's BootNotification frames did not carry a {key}"}
        elif key in different:
            values = sorted({str(one.get(key)) for one in seen})
            out[key] = {
                "value": value,
                "reason": "the station reported more than one value during this run: "
                          + ", ".join(values)
                          + "; this is the last boot's",
            }
        else:
            out[key] = value
    return out


def _connectors(suite: dict) -> str:
    """The connectors the run saw, from the station's own StatusNotification frames.

    A maker reading S2 wants to know which connectors were covered, and the station says which in
    its own frames. A run with no such frame says so rather than printing an empty list, because an
    empty list reads as a station with no connectors.
    """
    seen: set[tuple] = set()
    for case in suite.get("cases") or []:
        for frame in case.get("frames") or []:
            if frame.get("action") != "StatusNotification":
                continue
            payload = frame.get("payload") or {}
            evse = payload.get("evseId")
            connector = payload.get("connectorId")
            if connector is None and evse is None:
                continue
            seen.add((evse, connector))
    if not seen:
        return "unknown (no StatusNotification frame in this run named a connector)"
    if all(evse is None for evse, _ in seen):
        numbers = sorted({int(connector) for _, connector in seen if connector is not None})
        return f"{', '.join(str(one) for one in numbers)} (connector ids from StatusNotification frames)"
    pairs = sorted(
        (
            int(evse) if evse is not None else 0,
            int(connector) if connector is not None else 0,
        )
        for evse, connector in seen
    )
    return (
        "evse/connector "
        + ", ".join(f"{evse}/{connector}" for evse, connector in pairs)
        + " (from StatusNotification frames)"
    )


def _pics_facts(suite: dict) -> dict:
    """What the PICS workbook says about itself, and which of its sections are not VALID yet."""
    declaration = suite.get("declaration") or {}
    path = declaration.get("path")
    if not path:
        return {}
    try:
        from . import pics_form

        sheets = pics_form.read_workbook(path)
        facts = pics_form.identity(sheets)
        verdicts = pics_form.section_verdicts(sheets)
    except Exception:
        return {}
    facts["verdict"] = pics_form.approval(sheets) if hasattr(pics_form, "approval") else None
    facts["not_valid"] = sorted(name for name, verdict in verdicts.items() if verdict != "VALID")
    facts["valid"] = sorted(name for name, verdict in verdicts.items() if verdict == "VALID")
    return facts


def _manifest(suite: dict, run_dir: Path) -> dict:
    run = suite.get("run") or {}
    suite_meta = suite.get("suite") or {}
    firmware = suite.get("firmware") or {}
    declaration = suite.get("declaration") or {}
    profiles = suite.get("profiles") or {}
    invocation = _invocation(run_dir)
    station = run.get("station") or {}
    identity = _station_identity(suite)

    def unknown(reason: str) -> dict:
        return {"value": "unknown", "reason": reason}

    tool = {
        "name": suite_meta.get("name", "unknown"),
        "version": suite_meta.get("version", "unknown"),
        "commit": run.get("tool_commit") or unknown(
            "the run did not record the suite's git commit; only the product-family "
            "declaration carries one today"),
        "wheel_sha256": run.get("wheel_sha256")
        or unknown(run.get("wheel_source") or "no wheel hash was recorded for this run"),
        "python": run.get("python", "unknown"),
        "platform": run.get("platform", "unknown"),
    }
    pics_facts = _pics_facts(suite)
    documents = {
        "protocol": suite_meta.get("ocpp_version", "unknown"),
        "part6_document": suite_meta.get("part6_document", "unknown"),
        "part6_edition": suite_meta.get("part6_edition") or unknown(
            "the edition is carried inside part6_document, not as its own field"),
        "part6_errata": run.get("part6_errata") or unknown("the run did not record an errata version"),
        "part5_profiles_edition": profiles.get("document", "unknown"),
        "schemas_version": run.get("schemas_version") or unknown(
            "the bundled schema set is implied by the protocol, and is not versioned in the run"),
        "pics_name": declaration.get("path") or unknown("no PICS workbook was given to this run"),
        "pics_sha256": declaration.get("sha256") or unknown("no PICS workbook was given to this run"),
        "pics_selected": declaration.get("selected", "unknown"),        "pics_not_selected": declaration.get("not_selected", "unknown"),
        "pics_version": pics_facts.get("version")
        or unknown("the workbook this run carried does not state its own version"),
        "pics_statement_date": pics_facts.get("date")
        or unknown("the workbook this run carried does not state a date"),
        "pics_form_verdict": pics_facts.get("verdict")
        or unknown("the workbook this run carried does not state the form's own verdict"),
        "pics_sections_not_valid": ", ".join(pics_facts.get("not_valid") or [])
        or unknown("no sheet of the workbook this run carried marks itself not valid"),
    }
    station_block = {
        "make": station.get("vendor_name") or identity["make"],
        "model": station.get("model") or identity["model"],
        "serial": station.get("serial_number") or identity["serial"],
        "firmware_version_at_first_boot": run.get("firmware_version_at_first_boot") or unknown(
            "not recorded separately from the last boot"),
        "firmware_version_at_last_boot": run.get("firmware_version_at_last_boot")
        or firmware.get("reported_version_after_install") or unknown("the station reported no version"),
        "firmware_image_sha256": (firmware.get("image") or {}).get("sha256") or unknown(
            "no firmware image was given to this run"),
        "connection_mode": run.get("mode", "unknown"),
        "action_api": run.get("target", "unknown"),
        "security_profile_used": run.get("security_profile") or unknown(
            "the run did not record which security profile the connection used"),
        "connectors": station.get("connectors") or _connectors(suite),
    }
    time_block = {
        "started_at": run.get("started_at", "unknown"),
        "finished_at": run.get("finished_at", "unknown"),
        "duration_s": run.get("duration_s", "unknown"),
        "single_continuous_run": run.get("single_continuous_run", "unknown"),
        # A run that took no snapshot has no hash, and "None" in a report reads as a value. The
        # run records why it could not, and that reason is what the report prints.
        "config_snapshot_start_sha256": run.get("config_snapshot_start_sha256")
        or unknown(
            run.get("config_snapshot_note")
            or "this run took no configuration snapshot at its start"
        ),
        "config_snapshot_end_sha256": run.get("config_snapshot_end_sha256")
        or unknown(
            run.get("config_snapshot_note") or "this run took no configuration snapshot at its end"
        ),
        "config_snapshot_unreadable": run.get("config_snapshot_unreadable") or [],
        "interruptions": run.get("interruptions", "unknown"),
    }
    parameters = {
        "case_timeout_s": run.get("case_timeout_s", "unknown"),
        "concurrency": run.get("concurrency", "unknown"),
        "shuffle_seed": "not set" if run.get("shuffle_seed") is None else run.get("shuffle_seed"),
        "case_packs": run.get("case_packs", []),
        "faults_enabled": run.get("faults", []),
        "skipped_by_declaration": len(suite.get("not_run") or []),
        "argv": invocation.get("argv") or unknown("the run directory holds no invocation.json argv"),
    }
    signature: dict = {}
    sig_path = run_dir / "suite.sig.json"
    if sig_path.is_file():
        try:
            sig = json.loads(sig_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sig = {}
        key = sig.get("key") or {}
        signature = {
            "algorithm": key.get("algorithm", "unknown"),
            "public_key": key.get("public_key", "unknown"),
            "fingerprint": key.get("fingerprint", "unknown"),
            "files": sig.get("files") or "none",
            "proves": sig.get("proves") or "not stated",
            "does_not_prove": sig.get("does_not_prove") or "not stated",
        }
    else:
        signature = {
            "algorithm": unknown("the run was not signed"),
            "public_key": unknown("the run was not signed"),
            "fingerprint": unknown("the run was not signed"),
            "files": "none",
            "proves": "not stated",
            "does_not_prove": "not stated",
        }
    return {
        "tool": tool,
        "documents": documents,
        "station": station_block,
        "time": time_block,
        "parameters": parameters,
        "integrity": {**signature, "verify_command": "ocppconform verify <dir>"},
    }


#: The Part 5 optional-feature ids and the cases that exercise each. Ids only; see the file itself.
_SOURCES = Path(__file__).with_name("document_sources.json")


def _document_sources(protocol: str, edition, part5_printing: str | None) -> list[dict]:
    """Every printing of every document this report rests on, with whether a copy is held.

    A document named without its printing is a claim the reader cannot check: the 2.0.1 Part 6 has
    three printings and two of them are called Edition 3 somewhere in this repository. Each row names
    the printing by date and page count, and says HELD or NOT HELD, so a reader knows at a glance
    which of the numbers below rest on a document this suite actually has.
    """
    try:
        entries = json.loads(_SOURCES.read_text(encoding="utf-8")).get("documents") or []
    except (OSError, ValueError):
        return []
    wanted = []
    for entry in entries:
        if str(entry.get("protocol")) != str(protocol):
            continue
        if str(entry.get("part")) == "Part 6":
            # The Part 6 printing the run reports against, and the one the run filters on when it is
            # a different printing of the same edition. A printing of another edition is not named by
            # this report and is not listed.
            if entry.get("held") or str(entry.get("edition")) == str(edition):
                wanted.append(entry)
        elif str(entry.get("part")) == "Part 5":
            # Both Part 5 printings are named by the report: the option list's and the profile
            # matrix's, held or not.
            wanted.append(entry)
    return wanted


_OPTIONS = Path(__file__).with_name("part5_options.json")
_OPTIONS_201 = Path(__file__).with_name("part5_options_201.json")
_OPTION_CACHE: dict = {}


def _option_rows(suite: dict) -> dict:
    """S3's optional-feature appendix: every Part 5 option id, and what the run did with its cases.

    The certificate lists each option twice, once as tested during certification and once as
    supported according to the vendor. The first is measurable from the run: an option is tested
    when every case that exercises it ran and passed, failed when one failed, and not tested when
    none of them ran. The second comes from the maker's PICS declaration, which a run may not carry;
    without one the column says so rather than guessing.

    The option's own description is the document's text and is not in this repository: the row
    carries the id a reader looks up in Part 5.
    """
    held = _option_table(str((suite.get("suite") or {}).get("ocpp_version") or ""))
    protocol = str((suite.get("suite") or {}).get("ocpp_version") or "")
    if held and protocol and str(held.get("protocol") or "") != protocol:
        # The option list is per document. Printing the 2.1 options over a 2.0.1 run would be a
        # table about a different document than the one the run tested.
        return {
            "rows": [],
            "empty": (
                f"the optional-feature list this suite holds is for {held.get('protocol')}, and this "
                f"run tested {protocol}, so this report cannot say which options the run exercised"
            ),
        }
    if not held:
        return {
            "rows": [],
            "empty": (
                f"no optional-feature list is held for protocol "
                f"{str((suite.get('suite') or {}).get('ocpp_version') or 'unknown')}, so this report "
                "cannot say which options the run exercised"
            ),
        }
    by_case = {case.get("id"): case.get("status") for case in suite.get("cases") or []}
    # The 2.0.1 edition ties most cases to a feature inside the condition text rather than in the
    # feature column, so the two sources are carried separately: the column is the document's own
    # field, the condition is this suite's reading of its words, and they do not weigh the same.
    from_column = held.get("from_column") or None
    declarations_state, declarations = _declaration_state(suite)
    mismatch = _pics_printing_mismatch(suite)
    comparison = ""
    if mismatch:
        parts = []
        if mismatch["spec_differs"]:
            parts.append(f"the {mismatch['declared_spec']} printing")
        if mismatch["errata_differs"]:
            parts.append(f"{mismatch['declared_errata']}")
        comparison = (
            " (the workbook declares " + " and ".join(parts) + "; this run used "
            + (mismatch["run_spec"] if mismatch["spec_differs"] else mismatch["run_errata"])
            + ", so this column is a comparison against a different printing)"
        )
    rows = []
    for option, cases in (held.get("options") or {}).items():
        column_cases = len((from_column or {}).get(option) or []) if from_column is not None else None
        if declarations is None:
            vendor = _vendor_column(None, state=declarations_state)
        else:
            vendor = _vendor_column(declarations.get(option, _NO_ROW))
        if not cases:
            rows.append({"option": option, "cases": 0, "column_cases": column_cases,
                         "tested": "no case exercises it", "vendor": vendor})
            continue
        statuses = [by_case.get(one) for one in cases]
        ran = [one for one in statuses if one is not None]
        passed = [one for one in ran if one == "pass"]
        # A skip is not a failure and it is not a test either: the case ran and did not judge the
        # device on that option. Only a case that judged and lost makes an option failed.
        if not ran:
            tested = "not in this run: none of its cases were carried"
        elif any(one == "fail" for one in ran):
            bad = sorted({str(one) for one in ran if one != "pass"})
            tested = f"failed: its cases ended {', '.join(bad)}"
        elif not passed:
            tested = "not tested: its cases were skipped"
        elif len(passed) < len(cases):
            tested = f"partly tested: {len(passed)} of {len(cases)} cases passed"
        else:
            tested = "tested"
        rows.append({"option": option, "cases": len(cases), "column_cases": column_cases,
                     "tested": tested, "vendor": vendor + comparison})
    edition_cases = None
    if protocol.startswith("2.0.1"):
        try:
            from . import caselist

            edition = (suite.get("suite") or {}).get("part6_edition") or (suite.get("run") or {}).get("part6_edition") or 3
            edition_cases = len(caselist.documented(int(edition)))
        except Exception:  # a list that cannot be read leaves the line out rather than guessing
            edition_cases = None
    return {"rows": rows, "empty": None, "source": held.get("source") or "",
            "pics_lag": _pics_lag(suite),
            "declaration_read": declarations is not None,
            "declaration_state": declarations_state,
            "printing_mismatch": mismatch,
            "case_rows": _pics_case_rows(suite),
            "sections_not_valid": _pics_facts(suite).get("not_valid") or [],
            "split": from_column is not None, "edition_cases": edition_cases}


_NO_ROW = object()


def _vendor_column(declared, *, state: str = "filled") -> str:
    """What the vendor declared for this option: yes, no, or nothing at all.

    Four states, kept apart because they are four different facts. A maker reading the column
    needs to know whether the workbook says the feature is there, says it is not, leaves the
    question blank, or is not a declaration at all. Collapsing the last two into "no" would turn
    a blank into a claim, and a template's defaults into the vendor's own words.
    """
    if state == "absent":
        return "unknown: this run carried no PICS declaration to read it from"
    if state == "unreadable":
        return "unknown: the PICS workbook this run carried could not be read"
    if state == "unfilled":
        return "nothing: the workbook is not a filled-in declaration"
    if declared is _NO_ROW:
        return "no row for this option in the workbook"
    if declared is True:
        return "yes"
    if declared is False:
        return "no"
    return "not answered in the workbook"


def _pics_printing_mismatch(suite: dict) -> dict | None:
    """Whether the workbook was written against a different printing than the run used.

    A maker with an older PICS is normal, and the answer is to show him the mismatch, not to
    refuse his workbook. The vendor column is a comparison, so it has to say which printing it is
    comparing against.
    """
    facts = _pics_facts(suite)
    if not facts:
        return None
    run = suite.get("run") or {}
    suite_meta = suite.get("suite") or {}
    run_spec = _EDITION_DATE.search(str(suite_meta.get("part6_document") or ""))
    run_errata = _ERRATA_DATE.search(str(run.get("part6_errata") or ""))
    declared_spec = _EDITION_DATE.search(str(facts.get("spec") or ""))
    declared_errata = _ERRATA_DATE.search(str(facts.get("errata") or ""))
    spec_differs = bool(declared_spec and run_spec and declared_spec.group(0) != run_spec.group(0))
    errata_differs = bool(declared_errata and run_errata and declared_errata.group(0) != run_errata.group(0))
    if not (spec_differs or errata_differs):
        return None
    return {
        "declared_spec": declared_spec.group(0) if declared_spec else str(facts.get("spec") or "unknown"),
        "run_spec": run_spec.group(0) if run_spec else "unknown",
        "declared_errata": declared_errata.group(0) if declared_errata else str(facts.get("errata") or "unknown"),
        "run_errata": run_errata.group(0) if run_errata else "unknown",
        "spec_differs": spec_differs,
        "errata_differs": errata_differs,
    }


def _declaration_state(suite: dict) -> tuple[str, dict | None]:
    """Whether this run carried a declaration, and what it answered.

    A workbook the form itself marks INVALID is a template: its answers are defaults, so the run
    carries no declaration even though it carries a workbook.
    """
    declaration = suite.get("declaration") or {}
    path = declaration.get("path")
    if not path:
        return "absent", None
    try:
        from . import pics_form

        sheets = pics_form.read_workbook(path)
        answers = pics_form.declaration(sheets)
        verdict = pics_form.approval(sheets)
    except Exception:
        return "unreadable", None
    if verdict != "VALID":
        return "unfilled", None
    return "filled", answers


def _pics_case_ids(suite: dict) -> set[str] | None:
    """The case ids the PICS workbook's testcase sheet carries."""
    declaration = suite.get("declaration") or {}
    path = declaration.get("path")
    if not path:
        return None
    try:
        from . import pics_form

        sheets = pics_form.read_workbook(path)
    except Exception:
        return None
    for name, rows in sheets.items():
        if "testcase" not in name.lower():
            continue
        ids = {row[0].strip() for row in rows if row and row[0].strip().startswith("TC_")}
        if ids:
            return ids
    return None


def _pics_case_rows(suite: dict) -> dict | None:
    """How many rows the workbook's case list has, and which ids it repeats.

    The list is per profile, not per case: a case that belongs to two profiles has a row under
    each. A reader who counts rows and compares them with the edition's case list gets a higher
    number, and he should learn why from us rather than suspect the count.
    """
    declaration = suite.get("declaration") or {}
    path = declaration.get("path")
    if not path:
        return None
    try:
        from . import pics_form

        sheets = pics_form.read_workbook(path)
    except Exception:
        return None
    for name, rows in sheets.items():
        if "testcase" not in name.lower():
            continue
        header = next((row for row in rows if row and str(row[0]).strip() == "Testcase"), None)
        if header is None:
            continue
        profile_column = next(
            (index for index, cell in enumerate(header) if "profile" in str(cell).lower()), 1
        )
        ids: list[str] = []
        profiles: dict[str, list[str]] = {}
        for row in rows:
            if not row or not str(row[0]).strip().startswith("TC_"):
                continue
            case = str(row[0]).strip()
            ids.append(case)
            profile = str(row[profile_column]).strip() if len(row) > profile_column else ""
            if profile:
                profiles.setdefault(case, []).append(profile)
        repeated = {case: ps for case, ps in profiles.items() if ids.count(case) > 1}
        if not ids:
            return None
        named = sorted({p for ps in repeated.values() for p in ps})
        return {"rows": len(ids), "distinct": len(set(ids)), "repeated": sorted(repeated),
                "profiles": named}
    return None


def _pics_lag(suite: dict) -> dict | None:
    """Cases the suite registers and the PICS workbook has no row for.

    The workbook is published against a case list of its own and lags it. That is the workbook
    trailing the document, not a gap in what the run measured, so the report says which cases and
    why instead of leaving a maker to read "unknown" as a problem of his own.
    """
    declared_ids = _pics_case_ids(suite)
    if declared_ids is None:
        return None
    edition = (suite.get("suite") or {}).get("part6_edition") or (suite.get("run") or {}).get("part6_edition")
    try:
        from . import caselist

        registered = caselist.registered()
        documented = caselist.documented(int(edition)) if edition else set()
    except Exception:
        return None
    missing = sorted(registered - declared_ids)
    if not missing:
        return None
    return {"count": len(missing), "ids": missing, "edition": int(edition) if edition else None,
            "registered": len(registered),
            "in_edition": sorted(set(missing) & documented),
            "not_in_edition": sorted(set(missing) - documented)}


def _option_table(protocol: str = "") -> dict:
    """The option list held for a protocol, or the 2.1 one when no protocol is asked for.

    The list is per document. Each edition is a separate file because the ids and the cases differ:
    2.0.1 Part 5 (FINAL, 2023-06-30) lists 76 options for a charging station, 2.1 Part 5 Edition 2
    lists 96, and printing one edition's ids over a run of the other is a table about the wrong
    document.
    """
    global _OPTION_CACHE
    wanted = str(protocol or "")
    if wanted.startswith("2.0.1"):
        path, cache_key = _OPTIONS_201, "201"
    else:
        path, cache_key = _OPTIONS, "21"
    if cache_key not in _OPTION_CACHE:
        try:
            _OPTION_CACHE[cache_key] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _OPTION_CACHE[cache_key] = {}
    return _OPTION_CACHE[cache_key]


def _profiles(suite: dict) -> dict:
    """S3: one row per certification profile, counted from the cases this run carries.

    Not from the per-profile block the run records: that block is the suite's implementation
    view - how many mandatory cases exist and how many the suite implements - so reading
    selected/run/failed out of it produced a table of zeros and "unknown" names over a run that
    had selected twelve cases. A profile table that says nothing ran is the worst kind of wrong,
    because a reader takes it as the answer.
    """
    rows: dict[str, dict] = {}
    for case in suite.get("cases") or []:
        part5 = case.get("part5")
        if isinstance(part5, str):
            # An older report records only the flag. The case still counts: a profile table that
            # drops it is the zero-row table this function exists to replace.
            part5 = {"requirement": part5, "profiles": []}
        part5 = part5 or {}
        entries = part5.get("profiles") or []
        if not entries and part5.get("profile"):
            entries = [{"profile": part5["profile"], "requirement": part5.get("requirement")}]
        if not entries:
            if not part5:
                continue
            # A Part 5 obligation with no profile named: keep the word unknown and count the case.
            entries = [{"profile": "unknown", "requirement": part5.get("requirement")}]
        status = case.get("status") or ""
        for entry in entries:
            name = entry.get("profile") or "unknown"
            row = rows.setdefault(name, {
                "profile": name,
                # The case ids this row counts, so a test can hold the rows to the case table
                # instead of trusting the arithmetic.
                "cases": [],
                "selected": 0,
                "run": 0,
                "passed": 0,
                "failed": 0,
                "errors": 0,
                "skipped": 0,
                "instrument_failed": 0,
                "not_run": 0,
                "left_out_by_declaration": None,
            })
            row["cases"].append(case.get("id"))
            row["selected"] += 1
            row["run"] += 1
            try:
                row[status_meaning(status).counter] += 1
            except ValueError:
                # A status the table does not know is already a defect the run would have
                # refused to record; it is not counted here and the totals test catches it.
                pass
    left_out = len(suite.get("not_run") or [])
    for row in rows.values():
        row["left_out_by_declaration"] = 0 if left_out == 0 else None
        if row["failed"] or row["errors"]:
            row["cell"] = "Fail"
        elif row["passed"] == 0:
            row["cell"] = "Not Tested"
        else:
            row["cell"] = "Pass"
    if not rows:
        return {"rows": [], "empty": "the run recorded no case with a Part 5 profile row"}
    kept, unprofiled = [], []
    for name in sorted(rows):
        row = rows[name]
        if str(row.get("profile") or "").strip().lower() in ("", "unknown"):
            # A case that belongs to no Part 5 profile is not a profile. Printed as a row with a Cell
            # it reads as something a maker has to certify, so it is named in a sentence instead.
            unprofiled.extend(row.get("cases") or [])
            continue
        kept.append(row)
    return {"rows": kept, "unprofiled": sorted(set(unprofiled)), "empty": None}


def _anchor_text(case: dict, protocol: str, edition) -> str:
    """Where the edition this run tested prints the case, or a plain statement that it does not.

    The case's own `part6` string was written from the edition its metadata came from. Under
    another edition that string is a wrong locator: TC_K_38_CS cites Table 189 and the held
    Edition 3 prints its case at Table 285, page 350, while Edition 4 numbers no tables at all and
    prints it at page 371. A report that repeats the case's own string sends a firmware engineer to
    a row that does not say what the report claims. The anchor table knows every edition, so the
    report prints the tested one, and names the case's own number beside it when they disagree.
    """
    if protocol in ("2.0.1", "2.1"):
        number = None
        if edition not in (None, ""):
            try:
                number = int(edition)
            except (TypeError, ValueError):
                number = None
        described = anchors.describe(protocol, number, case.get("id") or "")
        if described:
            cited = anchors.table_disagreement(
                protocol, number, case.get("id") or "", case.get("part6")
            )
            if cited:
                described += f" (the case cites Table {cited[0]})"
            return described
    return case.get("part6") or "no anchor recorded"


def _boundary_text(boundary) -> str:
    """What a case started from, in the words a reader needs: fresh, restored, or restored badly.

    A boundary nobody can see is the same as no boundary when someone later wonders why a case
    passed on a station that had been used all morning.
    """
    if not isinstance(boundary, dict):
        return "not recorded"
    mode = str(boundary.get("mode") or "")
    failures = boundary.get("restore_failures") or []
    if mode == "fresh reference station":
        return "fresh station"
    if mode == "restored station":
        if failures:
            return f"restored, {len(failures)} step(s) did not go back"
        return "restored station"
    return mode or "not recorded"


def _case_rows(suite: dict) -> list[dict]:
    protocol = str((suite.get("suite") or {}).get("ocpp_version") or "")
    edition = (suite.get("suite") or {}).get("part6_edition") or (suite.get("run") or {}).get("part6_edition")
    rows = []
    for case in suite.get("cases") or []:
        checks = case.get("checks")
        failed = case.get("failed_checks") or 0
        total_checks = checks if isinstance(checks, int) else None
        rows.append({
            "case": case.get("id"),
            "block": case.get("block"),
            "title": case.get("title"),
            "status": case.get("status"),
            "checks": f"{(total_checks or 0) - failed}/{total_checks}" if total_checks else "n/a",
            "duration_ms": round((case.get("duration_s") or 0) * 1000),
            "part5_flag": _part5_flag(case) or "not in Part 5",
            "document_anchor": _anchor_text(case, protocol, edition),
            "skip_reason": case.get("error") or "",
            "fault": case.get("fault") or "",
            "note": case.get("notes") or "",
            "boundary": _boundary_text(case.get("boundary")),
        })
    return rows


def defect_id(case_id: str, check: str) -> str:
    """A defect's identity: the case and the check that failed, and nothing else.

    Not a counter: D-001 in one run is a different defect in the next, so two reports cannot be
    compared and "new" means nothing. The id is a digest of the two facts a defect is, so the same
    failure carries the same id in every run and a reader can track it across a year of reports. A
    check that is renamed is a new id and the baseline will show one defect closed and one opened,
    which is the honest reading of a rename rather than a silent identity change.
    """
    digest = hashlib.sha256(f"{case_id}\x00{check}".encode("utf-8")).hexdigest()
    return f"D-{digest[:12]}"


def read_baseline(path) -> dict:
    """The stored first-seen record, or an empty one. A baseline that will not parse is an error."""
    if not path:
        return {}
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return dict(payload.get("defects") or {})


def write_baseline(path, defects: list[dict], *, generated_at: str) -> None:
    """Record every defect this run saw, keeping the earliest first_seen for each id."""
    path = Path(path)
    known = read_baseline(path) if path.exists() else {}
    for defect in defects:
        entry = known.get(defect["defect_id"]) or {}
        known[defect["defect_id"]] = {
            "case": defect["case"],
            "check": defect["check"],
            "first_seen": entry.get("first_seen") or defect["first_seen"],
            "last_seen": generated_at,
            "requirement": defect["requirement_id"],
        }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"about": "Defects this suite has seen, by id, with the first run that saw each.",
                    "defects": dict(sorted(known.items()))}, indent=1) + "\n",
        encoding="utf-8",
    )


def _page_of(case: dict, protocol: str, edition) -> str:
    """The page the tested edition prints the case on, or a plain statement that it prints none."""
    number = None
    if edition not in (None, ""):
        try:
            number = int(edition)
        except (TypeError, ValueError):
            number = None
    entry = anchors.entry(protocol, number, case.get("id") or "") if protocol in ("2.0.1", "2.1") else None
    if not entry:
        return "the tested edition prints no row for this case"
    page = entry.get("page")
    return f"page {page}" if page is not None else "the row prints no page"


def _cited_ids(text: str) -> list[str]:
    """The requirement ids a citation names, in one spelling, in order."""
    return sorted({f"{block}.FR.{number}" for block, number in anchors.REQUIREMENT_ID.findall(text or "")})


def _citation_chain(case: dict, protocol: str, edition, citation: str) -> dict:
    """What the check cites, what the tested edition's row for the case names, and whether they meet.

    A defect a manufacturer can act on names a requirement the document actually prints for that
    case. Three ways it can fail to: the check cites a step instead of an id, it cites an id the
    document's row for the case does not name, or the case's row names nothing at all. Each is
    reported as itself, because they need different fixes - a citation to write, a citation to
    correct, or a document that gives the case no requirement to cite.
    """
    cited = _cited_ids(citation)
    number = None
    if edition not in (None, ""):
        try:
            number = int(edition)
        except (TypeError, ValueError):
            number = None
    row = anchors.requirements(protocol, number, case.get("id") or "") if protocol in ("2.0.1", "2.1") else None
    named = sorted({anchors.normalise_id(one) for one in row}) if row is not None else None
    if row is None:
        state = "no_document_row"
    elif not named:
        state = "the_document_names_no_requirement"
    elif not cited:
        state = "cites_no_requirement"
    elif set(cited) - set(named):
        state = "cites_a_requirement_the_document_does_not_name"
    else:
        state = "agrees"
    return {
        "cited": cited,
        "document_row": named,
        "unnamed_by_check": sorted(set(named or []) - set(cited)),
        "state": state,
    }


def _defects(suite: dict, baseline: dict | None = None) -> dict:
    baseline = baseline or {}
    seen_at = str((suite.get("run") or {}).get("started_at") or "")
    protocol = str((suite.get("suite") or {}).get("ocpp_version") or "")
    edition = (suite.get("suite") or {}).get("part6_edition") or (suite.get("run") or {}).get("part6_edition")
    defects = []
    for case in suite.get("cases") or []:
        # A failures entry does not always carry the check's citation; the checks list does, and
        # the name is the join. Without this a check that cites a requirement reads as citing none.
        # `checks` is a count on a case that recorded no per-check detail, and a list when it did.
        recorded = case.get("checks")
        citations = (
            {one.get("name"): one.get("fr") or "" for one in recorded if isinstance(one, dict)}
            if isinstance(recorded, list)
            else {}
        )
        for failure in case.get("failures") or []:
            check = failure.get("check") or failure.get("label") or "unknown check"
            citation = failure.get("fr") or citations.get(check) or ""
            requirement_id = _requirement_id(case, citation)
            chain = _citation_chain(case, protocol, edition, citation)
            known = baseline.get(defect_id(str(case.get("id")), check)) or {}
            defects.append({
                "defect_id": defect_id(str(case.get("id")), check),
                "case": case.get("id"),
                "check": check,
                "requirement_id": requirement_id,
                "requirement_text": (
                    "not quoted: the requirement text is the OCA's copyrighted specification "
                    "and this suite does not carry it; the id above is the requirement the "
                    "case is written against"
                ),
                "case_anchor": _anchor_text(
                    dict(case, part6=failure.get("part6") or case.get("part6")),
                    str((suite.get("suite") or {}).get("ocpp_version") or ""),
                    (suite.get("suite") or {}).get("part6_edition")
                    or (suite.get("run") or {}).get("part6_edition"),
                ),
                "page": _page_of(case, protocol, edition),
                "citation_chain": chain,
                "citation_state": chain["state"],
                "document_requirements": chain["document_row"],
                "document_asks": (failure.get("assertion") or "; ".join(case.get("assertions") or []))[:500],
                "observed": failure.get("detail") or failure.get("message") or "",
                "expected": "; ".join(case.get("assertions") or []),
                "last_cp_message": failure.get("last_charge_point_message") or "unknown",
                "trace": f"{case.get('id')}: frames in suite.json",
                "area": _area(case.get("block")),
                "severity": _severity(case),
                "obligation": _part5_flag(case) or "not in Part 5",
                "block": case.get("block") or "",
                "status": "known" if known else "new",
                "first_seen": known.get("first_seen") or seen_at or "unknown: the run recorded no start time",
                "first_seen_known": bool(known.get("first_seen")),
                "citation": citation,
            })
    # The document's own order, not ours: a mandatory case first, then a case whose Part 5
    # obligation is conditional, then by block and case id. Ordering by an invented severity would
    # be a claim about someone's device and their certification path, which this report does not make.
    defects.sort(
        key=lambda one: (
            0 if one.get("obligation") == "M" else 1,
            str(one.get("block") or ""),
            str(one.get("case") or ""),
            str(one.get("check") or ""),
        )
    )
    # One defect per failing check and observed value. Two cases that fail the same check the same way
    # are one thing to fix, and a report that lists them twice makes a maker count fixes that are not
    # there. The id stays the first case's id, so a baseline keeps tracking it across runs.
    grouped: dict[tuple, dict] = {}
    for one in defects:
        key = (str(one.get("check") or ""), str(one.get("observed") or ""))
        first = grouped.get(key)
        if first is not None:
            first["cases"].append(one.get("case"))
            first["case_count"] = len(first["cases"])
            continue
        one["cases"] = [one.get("case")]
        one["case_count"] = 1
        grouped[key] = one
    merged = list(grouped.values())
    for index, one in enumerate(merged, start=1):
        one["ordinal"] = f"D{index}"
    return {"defects": merged}


_CITATION_SENTENCES = {
    "agrees": "the check cites a requirement the document's row for this case names",
    "cites_no_requirement": (
        "the check cites a Part 6 step rather than a requirement id, so the requirement above is the "
        "one the case is written against, not one the check names"
    ),
    "cites_a_requirement_the_document_does_not_name": (
        "the check cites a requirement the document's row for this case does not name"
    ),
    "the_document_names_no_requirement": (
        "the document's row for this case names no requirement, so there is nothing for a check to cite"
    ),
    "no_document_row": "the tested edition has no row for this case in the anchor table",
}


def _citation_sentence(defect: dict) -> str:
    """The citation facts as a sentence, and nothing at all where there is nothing to say.

    The gate's own words - cites_no_requirement, the check does not cite, an empty citation line -
    are ours. A maker reading a defect gets the fact in a sentence, and no line is printed when the
    check carries no citation, because an empty field is a gap he has to interpret.
    """
    parts = [_CITATION_SENTENCES.get(defect.get("citation_state"), "the citation could not be read")]
    unnamed = (defect.get("citation_chain") or {}).get("unnamed_by_check") or []
    if unnamed:
        parts.append("the check does not cite: " + ", ".join(unnamed))
    note = defect.get("citation_note")
    if note:
        parts.append(note)
    return "citation: " + "; ".join(parts)


def _annotate_citations(defects: list[dict], document: str) -> None:
    """Say when a check's own citation is anchored to an older edition than the report's.

    An Edition 4 report printed "Part 6 (2023-06-30) TC_A_01_CS" inside a defect: the check carries
    the anchor it was written with, and repeating it under another edition presents the old anchor as
    the new edition's. The page and requirement ids in the record come from the tested edition; the
    citation is named as what it is and left alone, because a page number invented to match would be
    worse than an honest mismatch.
    """
    own = _EDITION_DATE.search(str(document or ""))
    for defect in defects:
        text = str(defect.get("citation") or "").strip()
        if not text:
            defect["citation_note"] = None
            continue
        cited = _EDITION_DATE.search(text)
        if own and cited and cited.group(1) != own.group(1):
            defect["citation_note"] = (
                f"the check's own citation is anchored to the {cited.group(1)} edition and is not the "
                f"tested edition's anchor; the page and requirement ids in this record come from the "
                f"{own.group(1)} edition. Its own anchor, as written, is from the {cited.group(1)} "
                f"edition and is not the locator above: {text}"
            )
        else:
            defect["citation_note"] = text


def _requirement_id(case: dict, citation: str) -> str:
    """The requirement a failed check is written against, or an explicit case-level note."""
    import re

    match = re.search(r"\b([A-Z]\d{2}\.FR\.\d{1,3})\b", citation)
    if match:
        return match.group(1)
    named = case.get("requirements") or ""
    if named:
        clause = f"{named.split(',')[0].strip()} (case-level: the check cites a Part 6 step, not a requirement id)"
        source = case.get("requirements_source") or ""
        if source:
            # The id is the case's own, and it is not Part 2's: the reader sees which document
            # carries it on the same line, not in a field further down.
            clause += f"; {source.split(':')[0].strip()} is cited from {source.split(':', 1)[1].split(';')[0].strip()}"
        return clause
    note = case.get("requirements_note") or ""
    if note:
        return f"none: {note}"
    return "unknown: neither the check nor the case names a requirement"


def _row_text(row) -> str:
    if row is None:
        return "the tested edition has no row for this case"
    if not row:
        return "the row names no requirement"
    return ", ".join(row)


def _part5_flag(case: dict) -> str:
    """The Part 5 obligation flag, which the run records as M, C or a per-profile dict."""
    part5 = case.get("part5")
    if isinstance(part5, dict):
        requirement = str(part5.get("requirement") or "").strip().upper()
        return requirement[:1] if requirement else ""
    return str(part5 or "").strip().upper()[:1]


def _severity(case: dict) -> str:
    flag = _part5_flag(case)
    if flag == "M":
        return "blocks_certification"
    if flag == "C":
        return "risk"
    return "risk (the case is not in a Part 5 profile; the rule applied is that any untested obligation is at least a risk)"


def _area(block: str | None) -> str:
    try:
        from .manufacturer import BLOCK_ADVICE
    except Exception:  # noqa: BLE001
        return "unknown"
    return BLOCK_ADVICE.get(block or "", "unknown")


def _bench_actions() -> dict[str, str]:
    """case id -> the bench action it needs.

    Carried in the package rather than read from the repository: a report produced from an
    installed package has no docs/ beside it, and the first version of this silently returned
    nothing there - every skip lost the action a maker has to build, and only the CI suite job
    saw it. tests/test_precert.py keeps this mapping and docs/BENCH.md in step.
    """
    from .bench_actions import BENCH_ACTIONS

    return dict(BENCH_ACTIONS)


def _not_tested(suite: dict) -> dict:
    classes: dict[str, list[dict]] = {
        "physical_action_unavailable": [],
        "device_prerequisite_not_met": [],
        "premise_unchecked": [],
        "edition_debt": [],
        "excluded_by_pics": [],
        "timeout": [],
        "station_lost": [],
        "instrument_failed": [],
        "not_run": [],
        "harness_error": [],
        # The station refused a request the case needs and no declaration says whether it
        # should support it. Its own class, because it is neither a skip (nothing says the
        # feature is absent) nor a failure (nothing says it was owed), and folding it into
        # either would be the rounding this state exists to prevent.
        "inconclusive": [],
    }
    not_run = {(entry.get("case") if isinstance(entry, dict) else entry) for entry in suite.get("not_run") or []}
    for case in suite.get("cases") or []:
        if case.get("status") == "not_run":
            # The run stopped before this case: abandoned instruments, or a station that went
            # away. Not a skip, and not counted anywhere else in this section until now.
            classes["not_run"].append({
                "case": case.get("id"),
                "reason": case.get("error") or "the run never reached this case",
                "bench_action": None,
            })
            continue
        if case.get("status") == "station_lost":
            # The station went away during this case: it measured nothing, and a report that
            # leaves it out of this table claims it was measured.
            classes["station_lost"].append({
                "case": case.get("id"),
                "reason": case.get("error") or "the station stopped answering during this case",
                "bench_action": _bench_actions().get(case.get("id")),
            })
            continue
        if case.get("status") == "inconclusive":
            classes["inconclusive"].append({
                "case": case.get("id"),
                "reason": case.get("error") or "the station refused a request the case needs",
                "bench_action": _bench_actions().get(case.get("id")),
            })
            continue
        if case.get("status") == "instrument_failed":
            # Not a skip: nothing about this case was measured, and the reason is our instrument.
            instrument = case.get("instrument") or {}
            classes["instrument_failed"].append({
                "case": case.get("id"),
                "reason": case.get("error") or "an instrument of the suite failed",
                "instrument": instrument.get("instrument"),
                "action": instrument.get("action"),
                "bench_action": None,
            })
            continue
        if case.get("status") != "skip":
            continue
        reason = (case.get("error") or case.get("notes") or "").lower()
        case_id = case.get("id")
        if case_id in not_run:
            bucket = "excluded_by_pics"
        elif reason.startswith("premise could not be checked"):
            # The question the case's prerequisite rests on was refused, so nothing about the
            # device was measured. It is our run that failed, not the station.
            bucket = "premise_unchecked"
        elif reason.startswith("device prerequisite not met"):
            # The table is written for a station this one is not. That is a fact about the device
            # and belongs in the report as one, not as a harness error and not as a pass.
            bucket = "device_prerequisite_not_met"
        elif "timeout" in reason or "timed out" in reason:
            bucket = "timeout"
        elif "lost" in reason or "did not come back" in reason:
            bucket = "station_lost"
        elif "edition" in reason:
            bucket = "edition_debt"
        elif case.get("needs_physical_action"):
            bucket = "physical_action_unavailable"
        else:
            bucket = "harness_error"
        classes[bucket].append({
            "case": case_id,
            "reason": case.get("error") or "no reason recorded",
            "bench_action": _bench_actions().get(case_id),
        })
    total = sum(len(v) for v in classes.values())
    counts = _counts(suite)
    selected = counts["total"] - len(not_run)
    actions: dict[str, int] = {}
    for entries in classes.values():
        for entry in entries:
            if entry.get("bench_action"):
                actions[entry["bench_action"]] = actions.get(entry["bench_action"], 0) + 1
    action_api = ((suite.get("run") or {}).get("action_api")) or None
    return {
        "header": f"{total} of {selected} selected cases were not measured. A case that did not run is untested, not passed.",
        "classes": classes,
        "bench_actions": actions,
        "action_api": action_api,
        "not_implemented": _not_implemented(suite),
    }


def _not_implemented(suite: dict) -> dict:
    """The cases the edition asks for that this suite has no case for, named.

    A document case with nothing behind it is not a skip in this run and cannot be counted as one:
    it would be missing from every run of that edition for as long as nobody writes it. Left out of
    the report, it is a hole a maker pays a laboratory to find.
    """
    meta = suite.get("suite") or {}
    run = suite.get("run") or {}
    protocol = str(meta.get("ocpp_version") or "")
    if not protocol.startswith("2.0.1"):
        return {
            "cases": [],
            "sentence": (
                f"not checked: this audit reads the 2.0.1 document lists, and this run tested {protocol}"
            ),
        }
    edition = meta.get("part6_edition") or run.get("part6_edition") or 3
    try:
        from . import caselist

        result = caselist.edition_audit(int(edition))
    except Exception as exc:  # a list that cannot be read is a fact to report, not a crash
        return {"cases": [], "sentence": f"not checked: the case lists could not be read ({exc})"}
    cases = result["documented_not_registered"]
    if not cases:
        return {
            "cases": [],
            "sentence": (
                f"none: the edition {edition} list asks for no case this suite has nothing for"
            ),
        }
    one = len(cases) == 1
    return {
        "cases": cases,
        "edition": int(edition),
        "sentence": (
            f"The edition {edition} list asks for {len(cases)} "
            + ("case" if one else "cases")
            + " this suite has no case for: "
            + ", ".join(cases)
            + ("." if one else ".")
            + (" It is not a skip in this run and is not counted as measured anywhere; no run of "
               "this edition can report on it until it is written."
               if one else
               " They are not skips in this run and are not counted as measured anywhere; no run of "
               "this edition can report on them until they are written.")
        ),
    }


MATRIX_IS_ABOUT_THE_SUITE = (
    "The fault matrix is run against the suite's own reference station with faults injected into "
    "its code, one switch per fault. It measures whether these cases can detect a broken station. "
    "It is evidence about the suite, not about the device under test."
)


def _fault_matrix(run_dir: Path, given: Path | None, run_commit: str | None = None) -> dict:
    candidates = []
    if given is not None:
        candidates.append(given)
    candidates += [run_dir / "fault-matrix.json", run_dir.parent / "fault-matrix.json"]
    for path in candidates:
        if path.is_file():
            try:
                matrix = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            rows = matrix.get("faults") or matrix.get("rows") or []
            caught = [row for row in rows if row.get("caught")]
            matrix_commit = matrix.get("commit")
            provenance = {
                "commit": matrix_commit,
                "run_id": matrix.get("run_id"),
                "refused": None,
            }
            if matrix_commit and run_commit and matrix_commit != run_commit:
                # An appendix from another head proves nothing about the suite that produced this
                # report, so it is not attached at all.
                provenance["refused"] = (
                    f"not attached: the matrix was produced at commit {matrix_commit[:12]} and this "
                    f"run at {run_commit[:12]}, so it says nothing about the suite that produced "
                    "this report"
                )
                rows, caught = [], []
            elif not matrix_commit:
                provenance["refused"] = (
                    "attached, but the matrix file records no commit, so this report cannot show it "
                    "came from the same suite build"
                )
            return {
                "source": str(path),
                "file": {
                    "name": path.name,
                    "sha256": _sha256(path),
                    "bytes": path.stat().st_size,
                },
                "rows": rows,
                "caught": len(caught),
                "summary": f"{len(caught)} of {len(rows)} faults were caught by the case that owns them",
                "about": MATRIX_IS_ABOUT_THE_SUITE,
                "provenance": provenance,
                "empty": None if rows else "the fault matrix file holds no fault rows",
            }
    return {
        "source": None,
        "file": None,
        "rows": [],
        "caught": 0,
        "about": MATRIX_IS_ABOUT_THE_SUITE,
        "provenance": {"commit": None, "run_id": None, "refused": None},
        "summary": "no fault matrix",
        "empty": "this run did not carry a fault-matrix file: the matrix is a separate dispatch",
    }


def _statistic(value) -> str:
    """A measured statistic, or the words that say the run recorded none of it.

    A parameter with no sample has no median, and printing a Python None in that column put a word
    from the tool's own language where a number belongs, in a table a buyer reads.
    """
    return "not measured" if value is None else str(value)


def _parameter_key(name) -> str:
    """Two spellings of one parameter name, reduced to what they have in common.

    The run's names come from this suite's own measurement code and the PICS sheet's come from a
    form, so 'Boot time', 'Boot Time' and 'boot-time' are one parameter. Nothing else is folded:
    a name that differs by a word is a different parameter, and calling it the same one would put
    a declared value beside a measurement it does not belong to.
    """
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


def _declared_ms(value) -> float | None:
    """A declared value as milliseconds, or None when it is not a quantity in time.

    A PICS cell can hold '30 s', '500 ms', '30' or a word. Only the first three are comparable to a
    measurement in milliseconds; a word is reported as declared and not compared, because turning
    it into a number would be inventing one.
    """
    text = str(value).strip().lower()
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)\s*(ms|msec|s|sec|secs|second|seconds|m|min|mins|minute|minutes)?", text)
    if not match:
        return None
    number = float(match.group(1).replace(",", "."))
    unit = match.group(2) or "ms"
    if unit in ("s", "sec", "secs", "second", "seconds"):
        return number * 1000.0
    if unit in ("m", "min", "mins", "minute", "minutes"):
        return number * 60000.0
    return number


def _compare(measured_ms, declared) -> str:
    """What the measured value came to beside the declared one, and in which direction."""
    if measured_ms is None:
        return "no measurement to compare"
    limit = _declared_ms(declared)
    if limit is None:
        return (
            f"declared as {str(declared).strip()!r}, which is not a quantity in time, so there is "
            "nothing to compare a millisecond value against"
        )
    where = "within" if float(measured_ms) <= limit else "over"
    return f"measured and {where} the declared value: max {measured_ms} ms against declared {limit:g} ms"

def _performance_source(suite: dict, pics) -> str | None:
    """Which file S8 reads declared values from: the one named here, or the run's own workbook.

    A run that imported a PICS workbook recorded its path, so the report can compare against the
    same file the run was scoped by. A capability declaration in TOML is not a workbook and holds
    no performance sheet, so it is not used as one.
    """
    if pics:
        return str(pics)
    recorded = (suite.get("declaration") or {}).get("path")
    if recorded and Path(str(recorded)).suffix.lower() in (".xlsx", ".xlsm"):
        return str(recorded)
    return None


def _declared_performance(path) -> dict:
    """The declared performance values from a PICS workbook, or from a fixture that says so.

    A workbook is read through the same reader the run's own PICS import uses. A JSON file is read
    as a fixture and the report says it is one: a fixture proves the comparison works, and it must
    never read as a vendor's declaration.
    """
    block = {
        "kind": "none",
        "path": None,
        "name": None,
        "sha256": None,
        "sheet": None,
        "declared": {},
        "note": None,
    }
    if not path:
        block["note"] = PERFORMANCE_NO_DECLARATION
        return block
    target = Path(path)
    block["path"] = str(target)
    block["name"] = target.name
    if not target.is_file():
        block["note"] = f"{target} does not exist, so no declared value could be read from it"
        return block
    block["sha256"] = _sha256(target)
    if target.suffix.lower() in (".xlsx", ".xlsm"):
        from . import pics_form

        try:
            sheets = pics_form.read_workbook(target)
        except Exception as exc:  # a workbook that will not open is a fact to report, not a crash
            block["kind"] = "workbook"
            block["note"] = f"{target.name} could not be read as a workbook: {exc}"
            return block
        read = pics_form.performance(sheets)
        block["kind"] = "workbook"
        block["sheet"] = read["sheet"]
        block["declared"] = dict(read["declared"])
        block["note"] = read["why_not"]
        return block
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        block["note"] = (
            f"{target.name} is neither a PICS workbook nor valid JSON, so no declared value could "
            f"be read from it: {exc}"
        )
        return block
    declared = data.get("parameters") if isinstance(data, dict) else None
    if not isinstance(declared, dict):
        declared = data if isinstance(data, dict) else {}
    cleaned = {
        str(name): str(value)
        for name, value in declared.items()
        if isinstance(name, str) and value is not None and str(value).strip()
    }
    block["kind"] = "fixture"
    block["declared"] = cleaned
    if not cleaned:
        block["note"] = f"{target.name} declares no performance parameter"
    return block


def _performance(suite: dict, declaration: dict | None = None) -> dict:
    """S8: what the run measured, beside what the vendor declared, and what that comparison is not."""
    block = suite.get("performance") or {}
    parameters = block.get("parameters") or []
    source = declaration or _declared_performance(None)
    declared = source.get("declared") or {}
    by_key = {_parameter_key(name): (name, value) for name, value in declared.items()}
    rows = []
    matched: set[str] = set()
    declared_not_measured: list[str] = []
    for parameter in parameters:
        name = parameter.get("name") or parameter.get("parameter")
        key = _parameter_key(name)
        entry = by_key.get(key)
        samples = parameter.get("samples", parameter.get("count", 0)) or 0
        if entry is not None:
            matched.add(key)
            declared_text = entry[1]
            if samples:
                comparison = _compare(parameter.get("max_ms"), entry[1])
            else:
                # The run has a row for this parameter and no sample in it: the declared value is
                # still unmet, so it belongs in the list that says the run misses the criterion.
                comparison = PERFORMANCE_NOT_MEASURED
                declared_not_measured.append(name)
        elif declared:
            declared_text = "not declared in the PICS"
            comparison = "not declared: nothing to compare against"
        else:
            declared_text = "unknown: no PICS performance sheet was read"
            comparison = "unknown: nothing was declared to compare against"
        rows.append(
            {
                "parameter": name,
                "samples": samples,
                "median_ms": parameter.get("median_ms"),
                "p95_ms": parameter.get("p95_ms"),
                "max_ms": parameter.get("max_ms"),
                "declared_in_pics": declared_text,
                "measured_vs_declared": comparison,
            }
        )
    # A parameter the PICS declares and the run never measured is the one thing in this section
    # that the procedure turns into an acceptance criterion, so it gets a row of its own instead
    # of being dropped for having no measurement.
    for key, (name, value) in by_key.items():
        if key in matched:
            continue
        declared_not_measured.append(name)
        rows.append(
            {
                "parameter": name,
                "samples": 0,
                "median_ms": None,
                "p95_ms": None,
                "max_ms": None,
                "declared_in_pics": value,
                "measured_vs_declared": PERFORMANCE_NOT_MEASURED,
            }
        )
    return {
        "rows": rows,
        "caveat": block.get("caveat", ""),
        "measured_on": block.get("measured_on", "unknown"),
        "sentences": list(PERFORMANCE_SENTENCES),
        "empty": None if rows else "the run measured no performance parameter",
        "declared": {
            "kind": source.get("kind", "none"),
            "name": source.get("name"),
            "path": source.get("path"),
            "sha256": source.get("sha256"),
            "sheet": source.get("sheet"),
            "count": len(declared),
            "note": source.get("note"),
            "not_measured": declared_not_measured,
            "fixture_note": PERFORMANCE_FIXTURE_NOTE if source.get("kind") == "fixture" else None,
            "sentence": PERFORMANCE_DECLARED_NOTE,
        },
    }


def reproduction_command(argv) -> str:
    """The invocation as a line a reader can paste and run.

    The recorded argv starts with the interpreter's own path - the file Python was pointed at, not a
    command - so printing it produced "/path/to/__main__.py, run, --protocol, 2.0.1": a section
    called Reproduction whose command cannot be run. The path is replaced by the command it stands
    for, and every argument is quoted when it needs it.
    """
    if isinstance(argv, dict):
        # The manifest records an unrecorded command as {"value": "unknown", "reason": ...}, and a
        # dict in this position printed its own keys as if they were a command line.
        reason = str(argv.get("reason") or "the run recorded no command line")
        return f"unknown: {reason}"
    if not argv:
        return "unknown: the run recorded no command line"
    words = [str(one) for one in argv]
    head = words[0].rsplit("/", 1)[-1]
    if head in ("__main__.py", "cli.py") or head.startswith("ocppconform"):
        words = ["ocppconform"] + words[1:]
    elif len(words) > 2 and words[1] == "-m" and words[2].startswith("ocppconform"):
        words = ["ocppconform"] + words[3:]
    return " ".join(shlex.quote(one) for one in words)


def _reproduction_inputs(suite: dict) -> list[dict]:
    """The files the run was given, which are not in the run directory and still belong in S10.

    A reader repeating a run needs the PICS workbook and the firmware image as much as the command
    line, and neither is written into the run directory: the PICS is read where it lives, and the
    image's bytes go to the station. A run that carried neither says so for each, rather than
    leaving a reader to wonder whether the list is short or the run was.
    """
    inputs = []
    declaration = suite.get("declaration") or {}
    pics_path = declaration.get("path")
    if pics_path:
        inputs.append(
            {
                "name": Path(str(pics_path)).name,
                "sha256": declaration.get("sha256") or "unknown: the run recorded no hash for it",
                "bytes": None,
                "what": "the PICS workbook the run was scoped by; it is read where it lives and is not "
                        "copied into the run directory",
            }
        )
    else:
        inputs.append(
            {
                "name": None,
                "sha256": None,
                "bytes": None,
                "what": "nothing: this run recorded no PICS declaration, so no workbook was given to it",
            }
        )
    image = (suite.get("firmware") or {}).get("image") or None
    if image:
        inputs.append(
            {
                "name": image.get("name") or "unknown: the run recorded no image name",
                "sha256": image.get("sha256") or "unknown: the run recorded no hash for the image",
                "bytes": image.get("bytes"),
                "what": "the firmware image installed during the firmware case; the station was given "
                        "the bytes, so the run directory holds its name and hash and not the file",
            }
        )
    else:
        inputs.append(
            {
                "name": None,
                "sha256": None,
                "bytes": None,
                "what": "nothing: no firmware image was given to this run",
            }
        )
    return inputs


def _reproduction(run_dir: Path, manifest: dict, suite: dict) -> dict:
    artifacts = []
    names = ["suite.json", "suite.md", "suite.html", "junit.xml", "suite.sig.json", "fault-matrix.json"]
    # Every invocation record the run wrote, so the list covers what a reader needs to repeat the
    # run and not only its report files. They live under runs/<id>/ and are small.
    names += [str(one.relative_to(run_dir)) for one in sorted(run_dir.glob("runs/*/invocation.json"))]
    for name in names:
        path = run_dir / name
        if path.is_file():
            artifacts.append({"name": name, "sha256": _sha256(path), "bytes": path.stat().st_size})
    return {
        "argv": manifest["parameters"]["argv"],
        "command": reproduction_command(manifest["parameters"]["argv"]),
        "artifacts": artifacts,
        "inputs": _reproduction_inputs(suite),
        "verify_command": "ocppconform verify <dir>",
        "verify_means": "a failure means the files changed after signing, or the key that signed "
                        "them is not the key you hold",
        "compare_command": "ocppconform compare baseline.json current.json",
    }


def build(run_dir: str | Path, *, fault_matrix: str | Path | None = None, baseline=None, pics=None) -> dict:
    """Build the ten-section readiness report from a finished run directory."""
    run_dir = Path(run_dir)
    suite = _load(run_dir)
    counts = _counts(suite)
    gates = _continuity(suite)
    # S8 is built before the verdict because one fact in it is part of the verdict: a parameter the
    # PICS declares and the run never measured.
    performance = _performance(suite, _declared_performance(_performance_source(suite, pics)))
    verdict, why = _verdict(suite, counts, gates, performance)
    # The sentence a client reads when the station went away mid-run: which case, and what it cost.
    lost = [case for case in suite.get("cases") or [] if case.get("status") == "station_lost"]
    station_lost_sentence = ""
    if lost:
        first = lost[0]
        never = counts.get("not_run", 0)
        station_lost_sentence = (
            f"1 finding: the station stopped responding during {first.get('id')}"
            + (f"; the {never} cases after it did not run" if never else "")
            + ". Nothing after that point was measured."
        )
    # The sentence a client reads when the suite's own instrument failed: which instrument, what
    # it was doing, and which case it cost. It names the instrument because the reader's next
    # move is to fix or reinstall ours, not to open the station's logs.
    broken = [case for case in suite.get("cases") or [] if case.get("status") == "instrument_failed"]
    instrument_sentence = ""
    if broken:
        first = broken[0]
        detail = first.get("instrument") or {}
        never = counts.get("instrument_failed", len(broken))
        instrument_sentence = (
            f"{never} case(s) measured nothing because the suite's own instrument failed: "
            f"{detail.get('instrument', 'an instrument')} while "
            f"{detail.get('action', 'measuring')}. "
            "The run cannot be read as a statement about the device until it is repeated."
        )
    mode = (suite.get("run") or {}).get("mode") or "unknown"
    station = (suite.get("run") or {}).get("station") or {}
    vendor = str(station.get("vendor_name") or "").lower()
    model = str(station.get("model") or "").lower()
    is_reference = vendor in ("ocppconform", "referencecp") or "reference" in model
    if mode == "external" and is_reference:
        run_kind = "external_reference"
    elif mode == "external":
        run_kind = "external_device"
    elif mode == "simulated":
        run_kind = "simulated"
    else:
        run_kind = "unknown"
    # Only a run against a third-party device can carry a PASS that means anything about a
    # product. A run against the suite's own reference station, in either mode, exercises the
    # machinery and says nothing about any manufacturer's charging station, so it cannot pass.
    if run_kind == "external_reference" and verdict == "PASS":
        verdict = "INCONCLUSIVE"
        why = (
            "every case passed and all three continuity gates held, but the station that dialled "
            "in is the suite's own reference station, so a PASS here would read as evidence about "
            "a product and it is not one"
        )
    if mode == "simulated":
        mode_note = (
            "This run was made against the suite's own reference station, not against a product. "
            "It is a self-test of the suite: it says nothing about any manufacturer's charging "
            "station, and PASS is unreachable in this mode by design, because a simulated run has "
            "no single device whose firmware and configuration could be shown unchanged."
        )
    elif run_kind == "external_reference":
        mode_note = (
            "This run was made in external mode, but the station that dialled in identifies itself "
            f"as the suite's own reference station ({station.get('vendor_name')} "
            f"{station.get('model')} {station.get('serial_number')}). It proves the external path "
            "end to end and says nothing about any manufacturer's charging station, so it cannot "
            "report PASS."
        )
    elif run_kind == "external_device":
        mode_note = (
            "This run was made against one station held for the whole run in external mode, which "
            "is the only mode in which this document speaks about a device."
        )
    else:
        mode_note = f"This run recorded no mode, so what it tested cannot be stated."
    manifest = _manifest(suite, run_dir)
    s5 = _defects(suite, read_baseline(baseline))
    _annotate_citations(s5["defects"], manifest["documents"]["part6_document"])
    # S3's two halves are built before S1 because S1 has to say so when they rest on different
    # editions of Part 5: a reader who skims must not think the whole report is one edition.
    option_rows = _option_rows(suite)
    part5_printing = _EDITION_DATE.search(str(option_rows.get("source") or ""))
    sources = _document_sources(
        str((suite.get("suite") or {}).get("ocpp_version") or ""),
        (suite.get("suite") or {}).get("part6_edition") or (suite.get("run") or {}).get("part6_edition"),
        part5_printing.group(1) if part5_printing else None,
    )
    run_printing = _EDITION_DATE.search(str(manifest["documents"].get("part6_document") or ""))
    anchor_unheld = any(
        entry["part"] == "Part 6"
        and run_printing
        and str(entry.get("printing")) == run_printing.group(1)
        and not entry.get("held")
        for entry in sources
    )
    s5["anchor_unheld"] = anchor_unheld
    summary = suite.get("summary") or {}
    report = {
        "spec": SPEC,
        "generated_at": _now(),
        "run_dir": str(run_dir),
        "S1": {
            "verdict": verdict,
            "verdict_reason": why,
            "counts": counts,
            "assertions": {
                "held": (summary.get("checks", 0) or 0) - (summary.get("checks_failed", 0) or 0),
                "total": summary.get("checks", 0) or 0,
            },
            "red_by_obligation": suite.get("by_obligation") or {},
            "red_cases": _red_cases(suite),
            "documents_tested_against": _documents_tested_against(manifest),
            "sources": sources,
            "not_a_certificate": NOT_A_CERTIFICATE,
            "mode": mode,
            "next_step": _next_step(verdict, mode, len(s5["defects"])),
            "run_kind": run_kind,
            "mode_note": mode_note,
            "continuity_gates": gates,
            "why_not_certifiable": [f"{name}: {reason}" for name, reason in LAB_GAPS],
        },
        "S2": manifest,
        "S3": dict(_profiles(suite), options=option_rows),
        "S4": {"cases": _case_rows(suite)},
        "S5": s5,
        "station_lost_sentence": station_lost_sentence,
        "instrument_sentence": instrument_sentence,
        "S6": _not_tested(suite),
        "S7": _fault_matrix(
            run_dir, Path(fault_matrix) if fault_matrix else None, (suite.get("run") or {}).get("tool_commit")
        ),
        "S8": performance,
        "S9": {"gaps": [{"item": name, "why_the_suite_cannot": reason} for name, reason in LAB_GAPS]},
        "S10": _reproduction(run_dir, manifest, suite),
    }
    return report


def _cell(value) -> str:
    if isinstance(value, dict):
        return str(value.get("value") if value.get("value") is not None else value)
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value) if value else "none"
    return str(value)


def render_markdown(report: dict) -> str:
    s1 = report["S1"]
    s2 = report["S2"]
    lines: list[str] = []
    add = lines.append
    add("# Pre-certification readiness report")
    add("")
    add(f"Generated {report['generated_at']} from `{report['run_dir']}`.")
    add("")
    add("## S1. Verdict and scope")
    add("")
    add(f"**Verdict: {s1['verdict']}** - {s1['verdict_reason']}.")
    add("")
    if s1.get("next_step"):
        add(f"**What to do with this result.** {s1['next_step']}")
        add("")
    if s1.get("mode_note"):
        add(f"**What was tested.** {s1['mode_note']}")
        add("")
    add("| Count | Value |")
    add("| --- | --- |")
    for key, value in s1["counts"].items():
        add(f"| {key} | {value} |")
    add(f"| assertions held | {s1['assertions']['held']}/{s1['assertions']['total']} |")
    add("")
    add(
        "An assertion is one check inside one case: the assertions held row counts them, while the "
        "rows above count cases. S5 names every assertion that did not hold."
    )
    add("")
    add(f"Tested against: {s1['documents_tested_against']}")
    add("")
    sources = s1.get("sources") or []
    if sources:
        add("**The documents this report rests on**, by printing, with whether a copy is held:")
        add("")
        add("| Document | Printing | Pages | Cases | Held |")
        add("| --- | --- | --- | --- | --- |")
        for entry in sources:
            pages = entry.get("pages") if entry.get("pages") is not None else "unknown"
            add(
                f"| OCPP {entry['protocol']} {entry['part']} | {entry['printing']} | {pages} | "
                f"{entry['cases']} | {'HELD' if entry.get('held') else 'NOT HELD'} |"
            )
        add("")
        missing = [entry for entry in sources if not entry.get("held")]
        if missing:
            add(
                "Where a row says NOT HELD, the numbers this report takes from that printing are "
                "unverified: the case ids and page anchors were read when the printing was in hand "
                "and this suite cannot re-check them. Nothing is dropped for that, and nothing taken "
                "from an unheld printing is presented as verified."
            )
            add("")
    add("**Continuity gates** (a PASS needs all three held):")
    add("")
    add("| Gate | State | Evidence |")
    add("| --- | --- | --- |")
    for gate in s1["continuity_gates"]:
        add(f"| {gate['gate']} | {gate['state'].upper()} | {gate['detail']} |")
    add("")
    red = s1.get("red_cases") or {}
    if red.get("total"):
        listed = ", ".join(red["named"])
        if red["more"]:
            listed += f", and {red['more']} more"
        add(f"**Which cases:** {listed}. Every one is in S5 with its check, requirement and citation.")
        add("")
    add("**Red by obligation**")
    add("")
    obligations = s1["red_by_obligation"]
    if obligations:
        add("| Bucket | failed | errors | skipped | left out |")
        add("| --- | --- | --- | --- | --- |")
        for name in ("mandatory", "conditional", "not_in_part5"):
            bucket = obligations.get(name) or {}
            if not bucket:
                continue
            add(f"| {name} | {bucket.get('failed', 0)} | {bucket.get('errors', 0)} | "
                f"{bucket.get('skipped', 0)} | {bucket.get('left_out', 0)} |")
    else:
        add("Nothing: the run recorded no Part 5 obligation buckets.")
    add("")
    add(f"**Not a certificate.** {s1['not_a_certificate']}")
    add("")
    add("Why a laboratory is still needed, one line each:")
    add("")
    for line in s1["why_not_certifiable"]:
        add(f"- {line}")
    add("")
    add("## S2. Run manifest")
    add("")
    for block in ("tool", "documents", "station", "time", "parameters", "integrity"):
        add(f"**{block.capitalize()}**")
        add("")
        add("| Field | Value |")
        add("| --- | --- |")
        for key, value in s2[block].items():
            if key == "argv":
                # S10 prints the command line as a command a reader can paste. The comma-joined argv
                # here was the same fact in a form nobody can run.
                continue
            if isinstance(value, dict) and "value" in value:
                add(f"| {key} | {_cell(value)} ({value.get('reason', '')}) |")
            else:
                add(f"| {key} | {_cell(value)} |")
        add("")
    add("## S3. Result by certification profile")
    add("")
    if report["S3"]["empty"]:
        add(f"Nothing: {report['S3']['empty']}.")
    else:
        add("| Profile | Selected | Run | Passed | Failed | Errors | Skipped | Instrument failed | Not run | Cell | Left out by declaration |")
        add("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for row in report["S3"]["rows"]:
            left_out = row["left_out_by_declaration"]
            add(f"| {row['profile']} | {row['selected']} | {row['run']} | {row['passed']} | "
                f"{row['failed']} | {row['errors']} | {row['skipped']} | {row['instrument_failed']} | "
                f"{row['not_run']} | {row['cell']} | {'-' if left_out is None else left_out} |")
        add("")
        unprofiled = report["S3"].get("unprofiled") or []
        if unprofiled:
            add("")
            add(
                "Cases in this run that belong to no Part 5 certification profile, and so are not in "
                "the table above because they are not something a maker certifies: "
                + ", ".join(unprofiled)
                + "."
            )
        add("")
        add(
            "Selected and Run both count the cases this run carried for the profile; the columns "
            "after them say what happened to each one, so Selected always equals the sum of "
            "Passed, Failed, Errors, Skipped, Instrument failed and Not run. A case that was "
            "never measured is untested, not passed, and a declaration's left-outs are listed by "
            "id in S6."
        )
    options = report["S3"].get("options") or {"rows": [], "empty": "no optional-feature list is held"}
    add("")
    add("**Optional features.** Every Part 5 option id this suite maps to cases, and what this run did with them. The certificate lists each option twice; the second column is measurable from the run, the third is the maker's own declaration and is unknown when the run carried none, or carried a workbook the form itself does not accept as a declaration.")
    add("")
    if options.get("empty"):
        add(f"Nothing: {options['empty']}.")
    else:
        carried = report["S1"]["counts"].get("total") or 0
        edition_cases = options.get("edition_cases")
        if edition_cases:
            add(
                f"This run carried {carried} of the {edition_cases} case(s) the tested edition lists, "
                "so \"not in this run\" below means the case was not part of this run - not that the "
                "station failed it, and not that the option is unsupported."
            )
            add("")
        add("| Option | Cases that exercise it | Tested during certification | Supported according to vendor |")
        add("| --- | --- | --- | --- |")
        for row in options["rows"]:
            count = str(row["cases"])
            column_cases = row.get("column_cases")
            if column_cases is not None and column_cases != row["cases"]:
                if column_cases:
                    count = f"{row['cases']} ({column_cases} named in the feature column)"
                else:
                    count = f"{row['cases']} (none named in the feature column)"
            add(f"| {row['option']} | {count} | {row['tested']} | {row['vendor']} |")
        add("")
        lag = options.get("pics_lag")
        if lag:
            edition = lag.get("edition")
            add(
                f"The PICS workbook this run carried has no row for {lag['count']} of the "
                f"{lag['registered']} cases this suite registers. For {len(lag['in_edition'])} of them "
                f"the PICS 3.0.6 workbook has no row for this case: the workbook lags the Edition "
                f"{edition} case list ({', '.join(lag['in_edition'])})."
            )
            if lag["not_in_edition"]:
                add("")
                add(
                    f"The remaining {len(lag['not_in_edition'])} ({', '.join(lag['not_in_edition'])}) "
                    f"is registered but is not part of the Edition {edition} case list, so the "
                    "workbook is not what is behind its absence there."
                )
            add("")
        rows_info = options.get("case_rows")
        if rows_info and rows_info["rows"] != rows_info["distinct"]:
            add(
                f"The workbook's case list has {rows_info['rows']} rows carrying "
                f"{rows_info['distinct']} distinct ids: {len(rows_info['repeated'])} ids appear "
                "twice, because the list has a row per certification profile and a case that "
                "belongs to two of them ("
                + ", ".join(rows_info["profiles"])
                + ") gets a row under each. Counting rows gives a higher number than the case "
                "list; the distinct ids are what compare with it."
            )
            add("")
        mismatch = options.get("printing_mismatch")
        if mismatch:
            declared = []
            used = []
            if mismatch["spec_differs"]:
                declared.append(f"the {mismatch['declared_spec']} printing")
                used.append(f"the {mismatch['run_spec']} printing")
            if mismatch["errata_differs"]:
                declared.append(f"{mismatch['declared_errata']}")
                used.append(f"{mismatch['run_errata']}")
            add(
                "The workbook this run carried declares "
                + " and ".join(declared)
                + ", and this run used "
                + " and ".join(used)
                + ". The vendor column is therefore a comparison against a different printing, "
                "and a disagreement between the two is a disagreement about the printing, not "
                "necessarily about the station. The column is still worth reading: it is what the "
                "maker declared, and the mismatch is what he needs to see before a laboratory "
                "tells him."
            )
            add("")
        if options.get("declaration_state") == "unfilled":
            add(
                "The workbook this run carried is not a declaration: the form's own Statement of "
                "Approval reads INVALID, so its answers are the template's defaults and no "
                "vendor has said anything in it. That verdict is the form's, not this report's, "
                "and it is the one a laboratory would reach first. Every row above therefore "
                "records nothing, not a \"no\"."
            )
            add("")
            sections = options.get("sections_not_valid") or []
            if sections:
                add(
                    "The workbook's own per-sheet checks that do not read VALID: "
                    + ", ".join(sections)
                    + ". The form's instruction is that every tab with a check shows a green "
                    "VALID status before the workbook goes to a laboratory; these are the parts "
                    "still unanswered."
                )
                add("")
            else:
                add(
                    "The workbook carries no per-sheet VALID/INVALID check this report can read, "
                    "so which sections are unanswered is not visible from it."
                )
                add("")
        if options.get("split"):
            add(
                "Each count is the cases this suite maps to the option from two places in Part 5: "
                "the table's own feature column, which is the document's field, and the feature ids "
                "a case's condition names, which is this report's reading of the document's words. "
                "Where the two differ the row says how many came from the column."
            )
            add("")
        add(
            "The option's own description is the document's text and is not in this report: the id "
            "is what a reader looks up in Part 5, and the row says only what this run did."
        )
        if options.get("source"):
            add("")
            add(
                f"Option list read from: {options['source']}. The edition is named here because two "
                "editions of Part 5 do not carry the same ids, and a reader checking an id needs to "
                "know which one this report read."
            )

    add("")
    add("## S4. Case table")
    add("")
    cases = report["S4"]["cases"]
    if not cases:
        add("Nothing: the run recorded no case.")
    else:
        add("Rows are in the document's order, not the order the run executed them, so a case "
            "the run never reached appears where the document puts it.")
        add("")
        with_checks = any(str(row.get("checks")) not in ("", "n/a", "None") for row in cases)
        add(
            "The last column is what the case started from: a fresh reference station built for it, "
            "or, in external mode, a station put back between cases. Where a restore step did not "
            "go back, the case says so rather than inheriting it quietly."
        )
        add("")
        if with_checks:
            add("| Case | Block | Status | Checks | ms | Part 5 | Document anchor | Started from |")
            add("| --- | --- | --- | --- | --- | --- | --- | --- |")
        else:
            add("| Case | Block | Status | ms | Part 5 | Document anchor | Started from |")
            add("| --- | --- | --- | --- | --- | --- | --- |")
        for row in cases:
            if with_checks:
                add(f"| {row['case']} | {row['block']} | {row['status']} | {row['checks']} | "
                    f"{row['duration_ms']} | {row['part5_flag']} | {row['document_anchor']} | "
                    f"{row.get('boundary') or 'not recorded'} |")
            else:
                add(f"| {row['case']} | {row['block']} | {row['status']} | "
                    f"{row['duration_ms']} | {row['part5_flag']} | {row['document_anchor']} | "
                    f"{row.get('boundary') or 'not recorded'} |")
        unrestored = [row for row in cases if "did not go back" in str(row.get("boundary") or "")]
        if unrestored:
            add("")
            add(
                "**A station that did not go back.** The cases below started from a station where a "
                "restore step failed, so part of what they saw was left by the case before them."
            )
            add("")
            for row in unrestored:
                add(f"- {row['case']}: {row['boundary']}")
        noted = [row for row in cases if row.get("note")]
        if noted:
            add("")
            add("**Limitations the cases record themselves.** A green case below that carries a "
                "limitation is not evidence for the rule it names.")
            add("")
            for row in noted:
                add(f"- {row['case']}: {row['note']}")
    add("")
    add("## S5. Defects")
    add("")
    defects = report["S5"]["defects"]
    if defects:
        add(
            "Each record below is one thing to fix: one failing check and what the station did. Where "
            "two cases failed the same check the same way, they are one record and it names both, "
            "because the count of records is meant to be the count of fixes."
        )
        add("")
        add(
            "The requirement text is not quoted anywhere in this report: it is the OCA's copyrighted "
            "specification and this suite does not carry it. Each record names the requirement id the "
            "case is written against, which is what a reader looks up."
        )
        add("")
        if report["S5"].get("anchor_unheld"):
            add(
                "Every record below carries a page and a requirement id taken from a printing of the "
                "document this suite does not hold (see the sources block on page one). They are "
                "reported as they were read, and they are not verified against the document."
            )
            add("")
        add(
            "These are in the document's own order: a case with a mandatory Part 5 obligation first, "
            "then a case whose obligation is conditional, then by block and case id. That is the "
            "document's marking and not a ranking of severity - this report does not tell a maker "
            "which defect to fix first."
        )
        add("")
    if not defects:
        counts = report["S1"]["counts"]
        measured = counts.get("total", 0) - counts.get("skipped", 0) - counts.get("not_run", 0) - counts.get("instrument_failed", 0)
        if counts.get("instrument_failed") or counts.get("not_run"):
            # "Nothing" over a run that measured two cases of twelve is the sentence that made
            # an INCONCLUSIVE report read as if nothing had been found.
            add(
                f"Nothing: no check failed in the {measured} case(s) that were measured. "
                f"{counts.get('instrument_failed', 0)} case(s) measured nothing because an "
                f"instrument of the suite failed and {counts.get('not_run', 0)} were never run, so "
                "this is not a clean sheet about the device."
            )
        else:
            add("Nothing: no check failed in this run.")
    else:
        for defect in defects:
            cases = defect.get("cases") or [defect.get("case")]
            heading = (
                f"{defect.get('ordinal') or ''} {defect['defect_id']}".strip()
            )
            add(
                f"### {heading} - {defect['severity']} - status: {defect['status']}"
            )
            add("")
            add(f"- case{'s' if len(cases) > 1 else ''}: {', '.join(str(one) for one in cases)}")
            add(f"- check: {defect['check']}")
            add(f"- requirement: {defect['requirement_id']}")
            add(f"- case anchor: {defect['case_anchor']}")
            add(f"- page: {defect['page']}")
            add(f"- the document's Requirement(s) row for this case: {_row_text(defect['document_requirements'])}")
            add(f"- {_citation_sentence(defect)}")
            add(f"- what the document asks: {defect['document_asks']}")
            add(f"- observed: {defect['observed']}")
            add(f"- expected: {defect['expected']}")
            add(f"- last charge point message: {_cell(defect['last_cp_message'])}")
            add(f"- trace: {defect['trace']}")
            add(f"- area: {defect['area']}")
            add(
                f"- first seen: {defect['first_seen']}"
                + ("" if defect.get("first_seen_known") else " (in this run; no baseline carried it)")
            )
            add("")
    if report.get("station_lost_sentence"):
        add(f"**{report['station_lost_sentence']}**")
        add("")
    if report.get("instrument_sentence"):
        add(f"**{report['instrument_sentence']}**")
        add("")
    add("## S6. Not tested")
    add("")
    add(report["S6"]["header"])
    add("")
    not_implemented = report["S6"].get("not_implemented") or {}
    if not_implemented.get("sentence"):
        add(f"**Cases the document asks for that this suite has no case for.** {not_implemented['sentence']}")
        add("")
    if report["S6"].get("bench_actions"):
        add("Bench actions these cases needed, by action:")
        add("")
        for action, count in sorted(report["S6"]["bench_actions"].items()):
            add(f"- {action}: {count} case(s)")
        add("")
        if report["S6"].get("action_api"):
            add(
                "This run had an action API at "
                f"{report['S6']['action_api']}, so a case needing one of those actions ran where the "
                "rig answered it; the cases below skipped because it did not."
            )
        else:
            add("This run had no action API, so every case needing a bench action skipped.")
        add("")
    any_class = False
    for name, entries in report["S6"]["classes"].items():
        if not entries:
            continue
        any_class = True
        add(f"**{name}** ({len(entries)})")
        add("")
        for entry in entries:
            action = f" [needs: {entry['bench_action']}]" if entry.get("bench_action") else ""
            add(f"- {entry['case']}{action}: {entry['reason']}")
        if name == "instrument_failed":
            # A blank line, or the paragraph runs into the last list item and renders as part of it.
            add("")
            add(
                "These cases measured nothing because an instrument of the suite failed, not "
                "because the device did anything. Nothing here is a finding about the device; the "
                "run has to be repeated after the instrument is fixed."
            )
        if name == "premise_unchecked":
            # A blank line, or the paragraph runs into the last list item and renders as part of it.
            add("")
            add(
                "These cases asked the device for the capability their table is written for and the "
                "device refused the question, so nothing about the device was measured. The run has "
                "to be repeated; this is not a finding about the device."
            )
        if name == "device_prerequisite_not_met":
            # A blank line, or the paragraph runs into the last list item and renders as part of it.
            add("")
            add(
                "These cases are written for a device whose capability differs from this one's, so "
                "the table's requirement does not reach it. The station's own answer is recorded "
                "above: nothing here is a finding about the device, and nothing here is a pass."
            )
        if name == "physical_action_unavailable":
            # A blank line, or the paragraph runs into the last list item and renders as part of it.
            add("")
            add(
                "These cases needed a plug, a card, a bay or an EV, and no rig supplied it. The maker "
                "acts on them by building the bench action named beside each case; the station has "
                "not been tested on them, so they are neither a pass nor a finding."
            )
        add("")
    if not any_class:
        pass
        add("")
    add("## S7. Fault matrix")
    add("")
    matrix = report["S7"]
    add(f"**What this is.** {matrix['about']}")
    add("")
    if not (matrix.get("provenance") or {}).get("refused") and matrix.get("rows"):
        add(matrix["summary"] + (f" (from `{matrix['source']}`)" if matrix.get("source") else "") + ".")
    provenance = matrix.get("provenance") or {}
    if matrix.get("file"):
        add("")
        add(
            f"Matrix file: `{matrix['file']['name']}`, sha256 `{matrix['file']['sha256']}`, "
            f"{matrix['file']['bytes']} bytes."
        )

    if provenance.get("commit") or provenance.get("run_id"):
        add("")
        add(f"Produced at commit {str(provenance.get('commit'))[:12]}, run {provenance.get('run_id')}.")
    if provenance.get("refused"):
        add("")
        add(f"**{provenance['refused']}**")
    if matrix["empty"]:
        add("")
        add(
            "What this means for the reader: this report cannot show the suite was able to fail on "
            "the day it produced this run. Why it is missing: " + str(matrix["empty"]).rstrip(".") + "."
        )
    elif matrix["rows"]:
        add("")
        # The matrix file this suite writes names the two columns `case` and `check`; an older one
        # names them `expected_case` and `expected_check`. Reading one spelling printed None for
        # every fault in a real matrix, which is a table about nothing.
        add("| Fault | Expected case | Expected check | Caught |")
        add("| --- | --- | --- | --- |")
        for row in matrix["rows"][:500]:
            case = row.get("case") or row.get("expected_case")
            check = row.get("check") or row.get("expected_check")
            mark = "yes" if row.get("caught") else f"NO - {row.get('miss_kind') or 'not caught'}"
            add(f"| {row.get('fault')} | {case} | {check} | {mark} |")
        if len(matrix["rows"]) > 500:
            add("")
            add(f"{len(matrix['rows']) - 500} more fault(s) are in the matrix file and not listed here.")
    add("")
    add("## S8. Performance parameters")
    add("")
    performance = report["S8"]
    if performance["empty"]:
        add(f"Nothing: {performance['empty']}.")
    else:
        add("| Parameter | Samples | Median ms | p95 ms | Max ms | Declared in PICS | Measured vs declared |")
        add("| --- | --- | --- | --- | --- | --- | --- |")
        for row in performance["rows"]:
            add(f"| {row['parameter']} | {row['samples']} | {_statistic(row['median_ms'])} | "
                f"{_statistic(row['p95_ms'])} | {_statistic(row['max_ms'])} | "
                f"{row['declared_in_pics']} | {row['measured_vs_declared']} |")
    add("")
    declared = performance["declared"]
    kind = declared["kind"]
    if kind == "workbook":
        add(
            f"Declared values read from the PICS workbook `{declared['name']}`, sheet "
            f"'{declared['sheet']}' (sha256 `{declared['sha256']}`, {declared['count']} "
            "parameter(s))."
        )
    elif kind == "fixture":
        add(
            f"Declared values read from the fixture `{declared['name']}` (sha256 "
            f"`{declared['sha256']}`, {declared['count']} parameter(s))."
        )
        add("")
        add(declared["fixture_note"])
    else:
        add(f"Declared values: unknown - {declared['note'] or PERFORMANCE_NO_DECLARATION}.")
    if declared["note"] and kind != "none":
        add("")
        note = str(declared["note"])
        add(note[:1].upper() + note[1:] + ".")
    if declared["not_measured"]:
        add("")
        add(
            "Declared and not measured: "
            + ", ".join(declared["not_measured"])
            + ". That is the one acceptance criterion the procedure states for this section, and "
            "this run does not meet it."
        )
    if kind != "none":
        add("")
        add(declared["sentence"])
    add("")
    platform = (report["S2"].get("tool") or {}).get("platform")
    add(
        f"Measured on: {performance['measured_on']}"
        + (f", running on {platform}." if platform and platform != "unknown" else ".")
    )
    add("")
    for sentence in performance["sentences"]:
        add(f"- {sentence}")
    add("")
    add("## S9. What a laboratory adds")
    add("")
    add(
        "The list itself is on page one, one line per item, under \"Why a laboratory is still "
        "needed\". What follows is the same list with the reason each item cannot come from a test "
        "tool."
    )
    add("")
    for gap in report["S9"]["gaps"]:
        add(f"- **{gap['item']}** - {gap['why_the_suite_cannot']}")
    add("")
    add("## S10. Reproduction")
    add("")
    add(f"- command: `{report['S10']['command']}`")
    add("")
    if report["S10"]["artifacts"]:
        add("| Artifact | SHA-256 | Bytes |")
        add("| --- | --- | --- |")
        for artifact in report["S10"]["artifacts"]:
            add(f"| {artifact['name']} | {artifact['sha256']} | {artifact['bytes']} |")
        add("")
    else:
        add("Nothing: the run directory holds no artifact this report can hash.")
        add("")
    inputs = report["S10"].get("inputs") or []
    named = [one for one in inputs if one.get("name")]
    if named:
        add("| Input the run was given | SHA-256 | Bytes | What it is |")
        add("| --- | --- | --- | --- |")
        for one in named:
            size = one["bytes"] if one["bytes"] is not None else "not recorded"
            add(f"| {one['name']} | {one['sha256']} | {size} | {one['what']} |")
        add("")
    for one in inputs:
        if not one.get("name"):
            add(f"- {one['what']}")
    if inputs:
        add("")
    add(f"- verify: `{report['S10']['verify_command']}` - {report['S10']['verify_means']}")
    add(f"- compare against a baseline: `{report['S10']['compare_command']}`")
    add("")
    return "\n".join(lines)


def write(report: dict, out_dir: str | Path) -> dict[str, Path]:
    """Write precert.json and precert.md; return their paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "precert.json"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    md_path = out / "precert.md"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return {"json": json_path, "markdown": md_path}
