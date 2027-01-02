"""Runs cases: fresh mock CSMS and fresh charge point per case."""

from __future__ import annotations

import asyncio
import platform
import sys
import time
import traceback
from dataclasses import dataclass, field, replace
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import OCPP_VERSION, __version__, meterkeys, part6_editions, provenance, tls
from .actions import ActionNotSupported
from .case import Case, CaseAborted, CaseContext, CaseSkipped, Check
from .cp import ChargePointConfig, ReferenceChargePoint
from .csms import CsmsConfig, MockCSMS
from .external import ActionUnavailable, ExternalChargePoint, StationRefused
from .faults import Faults
from .instrument import InstrumentFailure, instrument_of
from .payload_checks import check_payloads
from .ports import ListenFailed
from .schema import SchemaStore
from .trace import FrameRecord

def _coverage(edition: int = 3) -> dict:
    """Reconcile one Part 6 edition's case list against the registered cases."""
    from . import coverage as coverage_mod
    from .cases import all_cases

    return coverage_mod.build(all_cases(), edition)



def _loaded_packs() -> list[dict]:
    """The case packs this process loaded, for the report."""
    from . import packs

    return packs.loaded()


class _SetupFailed(Exception):
    """The harness itself could not get to the point where the case starts."""


PART6_DOCUMENT = "OCPP 2.0.1 Part 6 - Test Cases, Core & Advanced Security, FINAL, 2023-06-30"


def _tool_commit() -> str | None:
    """The commit this suite was built from, or None when it is not a checkout.

    One implementation, in provenance, so a run and a product-family declaration cannot name
    different commits for the same build.
    """
    found = provenance.commit()
    return None if found == provenance.NOT_A_CHECKOUT else found


#: A case that may run longer than this announces itself before it starts. Two cases in the 2.1
#: set watch a real sixty-second cost window and declare a 200-second budget; in a terminal the
#: suite went quiet for two minutes in the middle of a run, which reads as a hang even though the
#: budget is enforced and named when it is hit. A customer can run a subset, so this is a
#: shipping behaviour rather than an internal nicety.
LONG_CASE_SECONDS = 30.0


def announce_long_case(case, budget: float, on_case) -> None:
    """Say a long case is starting, so silence in the log reads as work and not as a hang."""
    if on_case is None or budget <= LONG_CASE_SECONDS:
        return
    print(f"RUN   {case.id:12s} budget {budget:g}s  {case.title}", flush=True)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class StatusMeaning:
    """What one case status means to everything that reads a run.

    One table, because the verdict name and the exit code were written down in the runner, in
    the report and in three tests, and each new status found a different copy: an
    instrument-failed run exited 3 in one path and 2 in another, and a run of inconclusive
    cases read as a pass. Everything that needs to know what a status means reads it here.

    ``label`` is what a person sees, ``counter`` the key it adds to in a block summary,
    ``junit`` the element a pipeline sees, ``verdict`` whether the case produced a verdict
    about the device at all, and ``unusable`` whether it makes the run stop being evidence
    (a station that went away, or our own instrument failing).
    """

    label: str
    counter: str
    junit: str
    verdict: bool = True
    unusable: bool = False


#: Every status a case can end in. One table, because four call sites each carried their own
#: copy of this list, and each copy crashed or mislabelled the day ``station_lost`` was added:
#: the report writer raised KeyError('station_lost') and a run that lost its station died with
#: a traceback while writing its own report, which is neither the code nor the verdict it owed.
#: A status that is not here cannot be constructed: CaseResult checks this table.
CASE_STATUSES: dict[str, StatusMeaning] = {
    "pass": StatusMeaning("PASS", "passed", ""),
    "fail": StatusMeaning("FAIL", "failed", "failure"),
    "error": StatusMeaning("ERROR", "errors", "error"),
    # The station went away while this case ran: not our code raising (error), not the device
    # failing a check (fail), and not a case nobody asked for (not_run). A pipeline sees an
    # error, because the case produced no verdict about the device.
    "station_lost": StatusMeaning("STATION LOST", "station_lost", "error", verdict=False, unusable=True),
    "skip": StatusMeaning("SKIP", "skipped", "skipped", verdict=False),
    # The run stopped before it reached this case: nothing was asked of the device.
    "not_run": StatusMeaning("NOT RUN", "not_run", "skipped", verdict=False),
    # One of the suite's own instruments failed while this case ran, so the case measured
    # nothing about the device. A pipeline sees an error - the case produced no verdict - but
    # the run counts it apart from the device's errors, because the fix is ours.
    "instrument_failed": StatusMeaning(
        "INSTRUMENT FAILED", "instrument_failed", "error", verdict=False, unusable=True
    ),
    # The station refused a request the case needs and no declaration says whether it should
    # support it. Not a skip (nothing says the feature is absent), not a pass, and not a
    # failure the suite can stand behind. A pipeline sees a non-pass: the case produced no
    # verdict about the device, and rounding it either way is the thing this state exists to
    # prevent.
    "inconclusive": StatusMeaning("INCONCLUSIVE", "inconclusive", "error", verdict=False),
}


#: The three verdict names a run can have. One meaning each, and no other spelling: the report,
#: the exit code and the tests read these rather than repeating the strings.
VERDICT_PASS = "pass"
VERDICT_FAIL = "fail"
VERDICT_UNTRUSTED = "untrusted"


def exit_code_for_status(status: str) -> int:
    """The exit code a run of one case with this status earns.

    Derived from the table, so a status added there gets a code without a second edit: 0 for a
    pass, 1 for a verdict that is red, 2 for a status that makes the run unusable, 3 for one
    that produced no verdict at all.
    """
    meaning = status_meaning(status)
    if meaning.unusable:
        return 2
    if not meaning.verdict:
        return 3
    return 0 if status == "pass" else 1


def status_meaning(status: str) -> StatusMeaning:
    """What one status means, for a caller that already knows the status is real."""
    try:
        return CASE_STATUSES[status]
    except KeyError:
        raise ValueError(
            f"unknown case status {status!r}; add it to CASE_STATUSES so the reports, the block "
            "summary, the JUnit file and the per-case printer know what it means"
        ) from None


@dataclass
class CaseResult:
    case: Case
    status: str  # one of CASE_STATUSES
    duration_s: float
    checks: list[Check] = field(default_factory=list)
    error: str | None = None
    frames: list[FrameRecord] = field(default_factory=list)
    cp_errors: list[str] = field(default_factory=list)
    cp_events: list[str] = field(default_factory=list)
    #: Which instrument failed and what it was doing, when the status is instrument_failed.
    instrument: dict | None = None
    #: What the case started from, so a reader can see it began clean: a fresh reference station
    #: in a simulated run, or a station put back between cases in external mode, with anything
    #: that would not go back named here rather than only on the run.
    boundary: dict | None = None
    #: The device-model writes the station refused in this case's setup, each with the variable,
    #: the value and the status it answered. Recorded so the report can say which variables
    #: account for the inconclusive cases, most cases first, instead of leaving a maker to read
    #: every case's error text.
    refusals: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        # A status nobody registered is a status no report can print or count, and the run used
        # to find that out with a KeyError halfway through writing its own report. It fails here
        # instead, naming the status and the table, at the case that invented it.
        status_meaning(self.status)

    @property
    def failed_checks(self) -> list[Check]:
        return [c for c in self.checks if not c.ok]

    def failures(self) -> list[dict]:
        """Each failed check with what it wanted, what it found, and the message it judged.

        The last charge-point request in the case is recorded beside every failure because it
        is the message the station sent when the check ran, which is where a station engineer
        starts looking. It is a fact about the case, not a claim that this message is the
        cause: the check's own name says what was expected.
        """
        requests = [
            frame for frame in self.frames if frame.direction == "cp->csms" and frame.kind == "CALL"
        ]
        last = requests[-1] if requests else None
        rows = []
        for check in self.failed_checks:
            rows.append(
                {
                    "check": check.name,
                    "detail": check.detail,
                    "last_charge_point_message": last.action if last else None,
                    "part6": self.case.part6,
                }
            )
        if not rows and self.status == "error" and self.error:
            rows.append(
                {
                    "check": None,
                    "detail": self.error,
                    "last_charge_point_message": last.action if last else None,
                    "part6": self.case.part6,
                }
            )
        return rows

    def to_dict(self) -> dict:
        return {
            "id": self.case.id,
            "title": self.case.title,
            "block": self.case.block,
            "table": self.case.table,
            "part6": self.case.part6,
            "extension": self.case.extension,
            "needs_physical_action": self.case.needs_physical_action,
            "purpose": self.case.purpose,
            "requirements": self.case.requirements,
            "preconditions": self.case.preconditions,
            "assertions": list(self.case.assertions),
            "notes": self.case.notes,
            "fault": self.case.fault.name if self.case.fault else None,
            "status": self.status,
            "duration_s": round(self.duration_s, 3),
            "error": self.error,
            "checks": [c.to_dict() for c in self.checks],
            "failed_checks": [c.name for c in self.failed_checks],
            "failures": self.failures(),
            "charge_point_errors": list(self.cp_errors),
            "charge_point_events": list(self.cp_events),
            "instrument": dict(self.instrument) if self.instrument else None,
            "boundary": dict(self.boundary) if self.boundary else None,
            "refusals": [dict(entry) for entry in self.refusals],
            "frames": [f.to_dict() for f in self.frames],
        }


@dataclass
class SuiteResult:
    cases: list[CaseResult]
    started_at: str
    finished_at: str
    duration_s: float
    target: str
    faults: list[str]
    case_timeout_s: float
    mode: str = "simulated"
    #: How many cases ran at once, so a slow report can be read against it.
    concurrency: int = 1
    coverage: dict | None = None
    #: Which document this run's cases come from, so a report cannot claim the wrong one.
    ocpp_version: str = OCPP_VERSION
    part6_document: str = PART6_DOCUMENT
    #: Which edition of that document a 2.0.1 run tested against: 3 (FINAL 2023-06-30)
    #: or 4 (2025-12-03). None for a 1.6 or 2.1 run, whose document has its own edition.
    part6_edition: int | None = 3
    #: The capability declaration this run was scoped to, if any.
    declaration: dict | None = None
    #: The firmware image the run installed, as {"name", "sha256", "bytes"} when the run was
    #: given one. None means the hash is unknown, which the report says rather than filling in.
    firmware_image: dict | None = None
    #: Cases the declaration left out, with the capability each needs.
    not_run: list[dict] = field(default_factory=list)
    #: SHA-256 of the station's whole device model, taken before the first case and after the
    #: last. Equal hashes are the evidence the OCA procedure asks for that the configuration did
    #: not change during the run; None means no snapshot was taken and the report says unknown.
    config_snapshot_start_sha256: str | None = None
    config_snapshot_end_sha256: str | None = None
    #: Variables the station would not answer during the snapshot. Named, not hidden: a variable a
    #: station need not support must not block a verdict, and one it must support is the case's
    #: business rather than the gate's.
    config_snapshot_unreadable: list[str] = field(default_factory=list)
    #: BootNotification payloads the station sent before the first case - an external station
    #: boots while the suite is waiting for it, so its identity and firmware version are not in
    #: any case's frames and would otherwise be lost.
    boots: list[dict] = field(default_factory=list)
    #: Variables whose reported value differs between the two configuration snapshots, by name,
    #: and how many the station answered at each end. Both are facts the report prints.
    config_snapshot_changed: list[str] = field(default_factory=list)
    config_snapshot_counts: dict = field(default_factory=dict)
    #: Set when the station went away and did not come back: the rest of the run cannot be
    #: read as evidence about it, so it is reported as incomplete rather than green.
    station_lost: bool = False
    #: One entry per case whose measurement failed with the suite's own instrument at fault:
    #: which instrument, what it was doing, and which case. Kept apart from errors.
    instrument_failures: list[dict] = field(default_factory=list)
    #: Set when the run stopped because the instruments kept failing: the case it stopped at.
    #: The cases after it are not_run, never skips.
    abandoned_at: str | None = None
    #: Restore steps that raised during the run. A run with any of these measured cases
    #: against a starting state it did not put back, so it is reported and fails loudly.
    restore_failures: list[str] = field(default_factory=list)
    #: Cases that decided whether the connector was authorised from the connection's last
    #: AuthorizeRequest because the rig would not report the station's own authorization
    #: state. Their verdicts are real, but they were reached on the weaker reading, so the
    #: run names them rather than letting a rig without the field look like one with it.
    authorization_fallbacks: list[str] = field(default_factory=list)
    #: What the run can say about the key that signed its meter values: every record signed
    #: by one key, and that key one the station registered. A per-record check cannot say
    #: this, so it is reported per run.
    ocmf_key_binding: dict = field(default_factory=dict)
    #: The seed the case order was shuffled with, when the run was randomised. Recorded so a
    #: randomised run can be repeated exactly, and so a reader can see the order was not the
    #: registry's.
    shuffle_seed: int | None = None

    def profiles(self) -> dict:
        """The Part 5 view of this run: per profile, what was mandatory and how it went.

        ``registered`` is the protocol's whole registry, not the cases this run was
        scoped to: "implemented" is a fact about the suite, while "passed" is a fact
        about this run, and a scoped run must not make the suite look smaller.
        """
        from . import profiles as profiles_mod

        if self.ocpp_version == "2.1":
            from . import cases21

            registered = [case.id for case in cases21.all_cases21()]
        elif self.ocpp_version == "2.0.1":
            from .cases import all_cases
            from .coverage import edition_ids

            wanted = edition_ids(self.part6_edition or 3)
            registered = [case.id for case in all_cases() if case.id in wanted]
        else:
            return {}
        passed = [case.case.id for case in self.cases if case.status == "pass"]
        report = profiles_mod.summary(self.ocpp_version, registered, passed)
        if report is None:
            return {}
        report["run_cases"] = len(self.cases)
        return report

    def obligation_for(self, case_id: str) -> dict | None:
        """This protocol's Part 5 obligation for one case, on the station's side."""
        from . import profiles as profiles_mod

        return profiles_mod.obligation(self.ocpp_version, case_id)

    def obligation_map(self) -> dict[str, dict] | None:
        """Every case in this run's Part 5 obligation, with the matrix read once."""
        from . import profiles as profiles_mod

        return profiles_mod.obligations_for(
            self.ocpp_version, [case.case.id for case in self.cases]
        )

    def obligations(self) -> dict | None:
        """This run's red split by obligation: mandatory, conditional, and no profile at all."""
        from . import profiles as profiles_mod

        return profiles_mod.by_obligation(
            self.ocpp_version,
            self.cases,
            [str(entry.get("id") or "") for entry in self.not_run],
        )

    def __post_init__(self) -> None:
        """Derive the instrument failures from the cases when the builder did not carry them.

        Every path that builds a SuiteResult - the 2.x runner, the 1.6 runner, a test - gets
        them this way, so a new run path cannot forget to record one and report a run full of
        instrument failures as a clean sheet.
        """
        if not self.instrument_failures:
            # Only CaseResults carry a status. A SuiteResult is also built by tests from a
            # stand-in that has the one attribute the block under test reads (``frames``), and
            # reaching for ``.status`` on one of those turned a fixture into an AttributeError -
            # the class never promised its elements were CaseResults, so the derivation checks.
            self.instrument_failures = [
                {**(case.instrument or {}), "case": case.case.id}
                for case in self.cases
                if isinstance(case, CaseResult) and case.status == "instrument_failed" and case.instrument
            ]
        if self.abandoned_at is None:
            # The 1.6 loop reports the abandonment through the case that carries it, because
            # run16 returns results and not a run. The sentence is ours, so the coupling is
            # explicit rather than a guess about someone else's text.
            for case in self.cases:
                if (
                    isinstance(case, CaseResult)
                    and case.status == "not_run"
                    and (case.error or "").startswith(_ABANDONED_HERE)
                ):
                    self.abandoned_at = case.case.id
                    break

    @property
    def summary(self) -> dict:
        statuses = [c.status for c in self.cases]
        checks = [check for c in self.cases for check in c.checks if not check.name.startswith("note: ")]
        # "ran" is the cases the station was actually put through. It used to be everything
        # that was not skipped, which counted a case the run never reached (not_run) as having
        # run - the same defect as printing a verdict for a case that never executed.
        # "judged" is the smaller set that produced a verdict about the device: a pass, a fail
        # or an error. Everything else (skip, not_run, inconclusive, station_lost,
        # instrument_failed) measured nothing about the device, so it is not a denominator a
        # reader may divide passes by.
        return {
            "total": len(self.cases),
            "ran": len(self.cases) - statuses.count("skip") - statuses.count("not_run"),
            "judged": statuses.count("pass") + statuses.count("fail") + statuses.count("error"),
            "passed": statuses.count("pass"),
            "failed": statuses.count("fail"),
            "errors": statuses.count("error"),
            "skipped": statuses.count("skip"),
            "inconclusive": statuses.count("inconclusive"),
            "not_run": statuses.count("not_run"),
            "station_lost": statuses.count("station_lost"),
            "instrument_failed": statuses.count("instrument_failed"),
            "checks": len(checks),
            "checks_failed": sum(1 for check in checks if not check.ok),
        }

    @property
    def verdict(self) -> str:
        """pass, fail, or untrusted - three names, one meaning each.

        A run whose every case skipped has not tested anything: it is not a pass, and the
        reports and the exit code say so rather than printing PASS over zero executed cases.
        The same name covers the two ways a run stops being evidence about the station: a
        station that was lost mid-run, and a restore step that raised, because every case after
        it was measured from a state the suite did not put back. The exit code keeps the two
        kinds apart (2 unusable, 3 nothing measured); the name does not, because either way the
        answer to "did my charger pass?" is no.
        """
        summary = self.summary
        if summary["total"] == 0 or summary["ran"] == 0 or not self.produced_a_verdict or self.unusable:
            # One name for every run that produced no verdict about the device, whatever the
            # mix: nothing measured at all, or a run that stopped being evidence. The exit
            # code carries the difference (3 nothing measured, 2 unusable); the name does not,
            # because a reader asking "did my charger pass?" gets the same answer either way.
            return VERDICT_UNTRUSTED
        return "pass" if summary["failed"] == 0 and summary["errors"] == 0 else "fail"

    @property
    def produced_a_verdict(self) -> bool:
        """Whether any case in this run produced a verdict about the device.

        Read from the status table, not from a list kept here: a status added to the table
        without being classified would otherwise count as a verdict by default.
        """
        return any(CASE_STATUSES[case.status].verdict for case in self.cases if case.status in CASE_STATUSES)

    @property
    def unusable(self) -> bool:
        """Whether this run stopped being evidence about the station, rather than measuring nothing.

        The distinction the exit code carries: a station that went away or an instrument that
        failed is a re-run (2), and a run whose cases all skipped or were inconclusive is a
        measurement that did not happen (3). Both are untrusted.
        """
        if self.station_lost or self.restore_failures or self.instrument_failures:
            return True
        if (self.ocmf_key_binding or {}).get("verdict") == "failed":
            return True
        return any(
            CASE_STATUSES[case.status].unusable for case in self.cases if case.status in CASE_STATUSES
        )

    @property
    def untrusted_reasons(self) -> list[str]:
        """Why this run cannot be read as a pass about the station, if it cannot.

        Empty means the run is evidence about the station. Anything here means the run is
        still reported, with its cases, but its verdict is not a pass and its exit status is
        not 0: the report says which of the two things went wrong rather than leaving a
        reader to infer it from a missing case.
        """
        reasons: list[str] = []
        summary = self.summary
        if summary["station_lost"] and not self.station_lost:
            # The case statuses are the only record a report loaded back from JSON carries. A
            # suite built from such a file lost its station in the same sense, and reading only
            # the flag let it exit 0.
            reasons.append(
                f"{summary['station_lost']} case(s) lost their station, so those cases are not "
                "evidence about it"
            )
        if summary["instrument_failed"] and not self.instrument_failures:
            reasons.append(
                f"{summary['instrument_failed']} case(s) measured nothing because the suite's own "
                "instrument failed, so this run cannot be read as a statement about the device"
            )
        if self.station_lost:
            reasons.append(
                "the station was lost during the run and did not come back, so the cases after "
                "that point are not evidence about it"
            )
        if self.restore_failures:
            reasons.append(
                f"{len(self.restore_failures)} restore step(s) raised, so cases after them were "
                "measured from a state the suite did not put back"
            )
        if self.instrument_failures:
            named = "; ".join(
                f"{entry['instrument']} while {entry['action']}" for entry in self.instrument_failures[:3]
            )
            reasons.append(
                f"{len(self.instrument_failures)} case(s) measured nothing because the suite's own "
                f"instrument failed ({named}), so this run cannot be read as a statement about the "
                "device until it is repeated"
            )
        binding = self.ocmf_key_binding or {}
        if binding.get("verdict") == "failed":
            reasons.append(
                f"the signed meter values in this run are not evidence about the station: "
                f"{binding.get('detail', 'the signing key did not bind to the station')}"
            )
        return reasons

    def blocks(self) -> dict[str, dict]:
        """Per-block counts, one counter per status in CASE_STATUSES.

        Every counter the table names is in the bucket from the start, so a block whose cases
        all passed still reports zero station_lost and zero not_run rather than leaving a
        reader to guess whether the key is missing or the count is zero.
        """
        counters = {meaning.counter: 0 for meaning in CASE_STATUSES.values()}
        out: dict[str, dict] = {}
        for case in self.cases:
            key = case.case.block or "?"
            bucket = out.setdefault(key, {"total": 0, **counters, "checks": 0})
            bucket["total"] += 1
            bucket[status_meaning(case.status).counter] += 1
            bucket["checks"] += len([c for c in case.checks if not c.name.startswith("note: ")])
        return out

    def performance(self) -> dict:
        """The six certificate performance parameters, measured from this run's frames.

        A laboratory measures these with a fixed network and prints them on the
        certificate; the Vendor Declaration of Conformance excludes them, so a vendor
        cannot see their own numbers before paying for a run. These are the same six
        definitions over the frames this run already recorded, on this machine.
        """
        from . import perf as perf_mod

        frames = [frame for case in self.cases for frame in case.frames]
        return perf_mod.summarise(perf_mod.measure(frames))

    def firmware(self) -> dict:
        """The firmware the run installed, and the version the station reported after it.

        A certificate prints the hash of the image that was under test, and the procedure
        takes it from TC_L_01_CS. The CSMS never holds the bytes - it tells the station where
        to fetch them - so the hash comes from the image the laboratory handed the station,
        given to the run with --firmware-image. Without it the hash is unknown, and the report
        says unknown rather than putting a placeholder where a hash goes.
        """
        reported = None
        for case in self.cases:
            for frame in case.frames:
                if frame.action == "BootNotification" and frame.direction == "cp->csms":
                    payload = frame.payload or {}
                    # 2.0.1 nests it under chargingStation; 1.6 has it at the top level.
                    version = (payload.get("chargingStation") or {}).get("firmwareVersion") or payload.get(
                        "firmwareVersion"
                    )
                    if version:
                        reported = version
        block = {
            "image": self.firmware_image,
            "hash_known": self.firmware_image is not None,
            "reported_version_after_install": reported,
        }
        if self.firmware_image is None:
            block["note"] = (
                "the hash of the firmware image installed during TC_L_01_CS is unknown for this "
                "run: no --firmware-image was given, and the CSMS never holds the bytes it tells "
                "the station to fetch"
            )
        return block

    def continuity(self) -> dict:
        """The three facts the OCA procedure asks a run to be able to show.

        One continuous run without interruptions, a firmware version that is identical at the
        first and the last boot, and a configuration that did not change. The first two are
        facts this run already holds in its frames; the third needs a device-model snapshot at
        both ends, which a run that did not take one must report as unknown rather than assume.
        """
        boots: list[dict] = list(self.boots or [])
        for case in self.cases:
            for frame in case.frames:
                if frame.action == "BootNotification" and frame.direction == "cp->csms":
                    boots.append(frame.payload or {})
        first = boots[0] if boots else {}
        last = boots[-1] if boots else {}
        station = (last.get("chargingStation") or {}) if isinstance(last.get("chargingStation"), dict) else {}
        if not station and isinstance(first.get("chargingStation"), dict):
            station = first.get("chargingStation") or {}
        # An interruption is the station going away, not a restore step this run could not
        # perform because no rig answered: a missing action API is a gap in what the run could
        # do, and it is reported as such in its own field, not as a device that dropped.
        interruptions = 1 if self.station_lost else 0
        return {
            "firmware_version_at_first_boot": (first.get("chargingStation") or {}).get("firmwareVersion")
            or first.get("firmwareVersion"),
            "firmware_version_at_last_boot": (last.get("chargingStation") or {}).get("firmwareVersion")
            or last.get("firmwareVersion"),
            "station": {
                "vendor_name": station.get("vendorName"),
                "model": station.get("model"),
                "serial_number": station.get("serialNumber"),
                "boots": len(boots),
            },
            "single_continuous_run": not self.station_lost,
            "interruptions": interruptions,
            "config_snapshot_start_sha256": getattr(self, "config_snapshot_start_sha256", None),
            "config_snapshot_end_sha256": getattr(self, "config_snapshot_end_sha256", None),
            "config_snapshot_unreadable": list(getattr(self, "config_snapshot_unreadable", []) or []),
            "config_snapshot_changed": list(self.config_snapshot_changed or []),
            "config_snapshot_counts": dict(self.config_snapshot_counts or {}),
            "config_snapshot_note": (
                "a simulated run creates a fresh reference station for every case, so there is no "
                "single device whose configuration could be read at both ends of the run: this "
                "gate only means something against one station held for the whole run, which is "
                "what external mode tests. In external mode the run reads the station's "
                "configuration with GetVariables before the first case and after the last and "
                "records a hash of it; no hash there means the station did not answer, which is "
                "unknown, not unchanged"
            ),
        }

    def to_dict(self) -> dict:
        obligation_map = self.obligation_map()
        return {
            "suite": {
                "name": "ocppconform",
                "version": __version__,
                "ocpp_version": self.ocpp_version,
                "part6_document": self.part6_document,
                "part6_edition": self.part6_edition if self.ocpp_version == OCPP_VERSION else None,
            },
            "ocmf_key_binding": self.ocmf_key_binding or {},
            "run": {
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "duration_s": round(self.duration_s, 2),
                "target": self.target,
                "mode": self.mode,
                "faults": self.faults,
                "case_timeout_s": self.case_timeout_s,
                "concurrency": self.concurrency,
                "shuffle_seed": self.shuffle_seed,
                # Packs are recorded so a report can never be read as the whole case set
                # when part of it came from outside this repository.
                "case_packs": _loaded_packs(),
                "python": sys.version.split()[0],
                "platform": platform.platform(),
                # The commit this suite was built from, when it is a checkout. The report needs it
                # to refuse a fault matrix produced at a different build.
                "tool_commit": _tool_commit(),
                # The wheel this suite was installed from, when the installer recorded which one.
                # A report that prints a hash the run cannot see is worse than one that says so.
                **{f"wheel_{key}": value for key, value in provenance.wheel().items()},
                # The continuity facts a pre-certification report has to show, recorded here
                # rather than derived later so a report cannot invent them.
                **{k: v for k, v in self.continuity().items() if k != "station"},
                "station": self.continuity()["station"],
            },
            "verdict": self.verdict,
            "summary": self.summary,
            "blocks": self.blocks(),
            "coverage": self.coverage or {},
            "profiles": self.profiles(),
            "by_obligation": self.obligations(),
            "declaration": self.declaration,
            "not_run": self.not_run,
            # Cases that decided an authorization question from the connection rather than the
            # station, because the rig does not report the station's own state.
            "authorization_fallbacks": self.authorization_fallbacks,
            "instrument_failures": list(self.instrument_failures),
            "abandoned_at": self.abandoned_at,
            "performance": self.performance(),
            "firmware": self.firmware(),
            "cases": [self._case_dict(case, obligation_map) for case in self.cases],
        }

    def _case_dict(self, case: CaseResult, obligation_map: dict[str, dict] | None) -> dict:
        """One case's entry, with the Part 5 flag and profile it is reported under.

        The flag is added here rather than in the case, because it is a fact about Part 5
        and not about the case: a case does not know which certification profile owes it.
        """
        row = case.to_dict()
        row["part5"] = (obligation_map or {}).get(case.case.id)
        return row


def refusal_verdict(case, exc: "StationRefused", declaration: dict | None, protocol: str) -> tuple[str, str]:
    """What a station's refusal of a request the case needs means for the verdict.

    Three states, decided from what the station declared, never from convenience:

    - the declaration says the station does not carry the variable: the case is not
      applicable, and the skip names the declaration;
    - the declaration says it does carry it, or the profile being certified makes the case
      mandatory: the station has told us it cannot do what the document requires of it, and
      the case is a failure;
    - there is no declaration to consult: inconclusive, with the refusal named. Not a skip
      (nothing says the feature is absent), not a pass, and not a failure we cannot stand
      behind.

    The same rule the report already uses for a declared parameter the run never measured:
    an unknown is recorded as an unknown and never rounded to the nearest colour.
    """
    from . import profiles as profiles_mod

    detail = exc.detail
    variables = (declaration or {}).get("variables") or {}
    declared = None
    if exc.variable:
        # A declaration file keys the variable Component.Variable; the OCA PICS workbook names
        # only the variable, and answers a grouped variable value by value (C-09.2 is
        # TxStartPoint 'Authorized'). The narrowest answer the vendor wrote wins: the value
        # first, then the variable, and nothing is inferred from one to the other.
        bare = exc.variable.split(".")[-1]
        if exc.value is not None:
            declared = variables.get(f"{bare}={exc.value}")
        if declared is None:
            declared = variables.get(exc.variable, variables.get(bare))
    if declared is False:
        return (
            "skip",
            f"not applicable: the declaration says the station does not carry {exc.variable}. {detail}",
        )
    if declared is True:
        return "fail", detail
    obligation = profiles_mod.obligation(protocol, case.id) or {}
    claimed = {name for name, yes in ((declaration or {}).get("profiles") or {}).items() if yes}
    required = obligation.get("requirement") == profiles_mod.MANDATORY and any(
        entry.get("profile") in claimed and entry.get("requirement") == profiles_mod.MANDATORY
        for entry in obligation.get("profiles") or []
    )
    if required:
        return "fail", detail
    named = exc.variable or "the request"
    if exc.value is not None and exc.variable:
        named = f"{exc.variable} = {exc.value!r}"
    return (
        "inconclusive",
        detail
        + f" The run carried no PICS declaration saying whether the station should support {named},"
        " so this case measured neither a pass nor a failure.",
    )


def _case_configuration_wanted(case, config, cp_config) -> dict:
    """The values this case needs set on a station that is not the suite's.

    A case that declares its own starting state gets all of it sent, even where it matches the
    run's defaults: on a station held for the whole run the question is what the last case left,
    not what the configuration file says. Every other case sends only what differs, so a long run
    does not rewrite the station's whole model for each case.
    """
    variables = dict(config.variables)
    instances = dict(config.variable_instances)
    if getattr(case, "enforces_configuration", False):
        return {**variables, **instances}
    return {
        **{key: value for key, value in variables.items() if cp_config.variables.get(key) != value},
        **{
            key: value
            for key, value in instances.items()
            if cp_config.variable_instances.get(key) != value
        },
    }


def _needs_csms_authorization(case: Case, base=None) -> bool:
    """True when the case configures something under AuthCtrlr, so it expects the CSMS to decide.

    The configuration the hook is asked about is the one the run is actually driving: a 2.1
    hook that sets a variable only 2.1 declares raises against a 2.0.1 configuration, and
    swallowing that answer said "no AuthCtrlr" for a case that had one, so the station's
    cache was left in place and the case was judged on an answer it never asked for.
    """
    if case.configure is None:
        return False
    configured = case.configure(base if base is not None else ChargePointConfig())
    return any(component == "AuthCtrlr" for component, _variable in configured.variables)


def _station_events(cp) -> list[str]:
    """The station's own event log when the CP is the suite's own.

    A CSMS cannot read it, and the external driver says so by raising when a case asks:
    the report still needs a list, so a station that has no log to give reports none.
    """
    try:
        return list(cp.events)
    except Exception:  # noqa: BLE001
        return []


def _station_gone(csms: MockCSMS) -> bool:
    """True when the station's connection is closed or there is no session at all.

    The peer's own closed event is the signal: the CSMS waits on it for the whole connection,
    so it is set when the station's socket ends, whoever ended it. ``ws._closed`` is only set
    when this side closes, which is why a station that simply died went unnoticed until the
    next message was written to it.
    """
    session = csms.session
    if session is None:
        return True
    closed = getattr(getattr(session, "peer", None), "closed", None)
    if closed is not None:
        return closed.is_set()
    closed = getattr(getattr(session, "ws", None), "_closed", None)
    return bool(closed is not None and closed.is_set())


_STATION_LOST = (
    "the station went away (a reset, a reboot or a dropped connection) and did not come back "
    "within 90s; this run cannot be read as a pass"
)

#: How many cases a run attempts before the instrument-failure share can stop it, and the share
#: itself: one instrument failure is a case to re-run, a fifth of the cases attempted is an
#: instrument that is not working, and continuing spends the rest of the run measuring nothing.
INSTRUMENT_FAILURE_FLOOR = 10
INSTRUMENT_FAILURE_SHARE = 5


#: How the case the threshold crossed at opens its reason. Shared so the run can find that case
#: again without parsing a sentence it did not write.
_ABANDONED_HERE = "the instrument had failed"


def _abandoned_reason(abandoned_at: str, *, failures: int | None = None, attempted: int | None = None) -> str:
    """What a case the run gave up on says about why.

    Not a skip: a skip says the case does not apply. This says the suite's own instruments kept
    failing and the run stopped asking, so the case has no verdict and a re-run is owed.

    The case the threshold crossed at says so in its own words - how many had failed, over how
    many attempts - because "abandoned at TC_A_23_CS" printed on TC_A_23_CS itself tells a reader
    nothing about which case was last attempted and which were never reached.
    """
    if failures is not None and attempted is not None:
        return (
            f"{_ABANDONED_HERE} {failures} times in the {attempted} cases before this one, "
            "so the run was abandoned here. This case was not run."
        )
    return f"the run was abandoned at {abandoned_at}. This case was not run."


def _budget_error(case: Case, cp, budget: float) -> str:
    """What to say when a case runs out of budget.

    A bare "did not finish" leaves the reader guessing whether the suite or the station
    stalled. When the case was waiting on a physical action the station knows which one,
    and naming it is the difference between a hang and a finding.
    """
    error = f"case did not finish within {budget:g}s"
    waiting_on = getattr(cp, "waiting_on", None)
    if waiting_on:
        error += f": it was waiting for {waiting_on}"
    declared = getattr(case, "timeout", None)
    if declared is not None and declared > budget:
        # An explicit cap is a cap, but the sentence has to say who set it: "did not finish within
        # 60s" reads as a station that stalled, when the case asked for 240s and the run took it
        # away. TC_C_121_CS sleeps 110s on purpose, so this is the sentence its report needs.
        error += (
            f". The case declares a budget of {declared:g}s and this run capped it at {budget:g}s, "
            "so the cap is what stopped it"
        )
    return error


def _last_station_message(csms) -> str | None:
    """The last frame the station sent, in a form a reader can act on."""
    frames = getattr(getattr(csms, "trace", None), "frames", None) or []
    for frame in reversed(frames):
        if getattr(frame, "direction", "in") != "in":
            continue
        action = getattr(frame, "action", None)
        if action:
            return f"its last message was {action}"
    return None


async def _station_still_there(cp, csms, *, timeout: float = 2.0) -> bool:
    """Whether the station is on the wire, with a moment for one that is reconnecting.

    A case that ends with the station gone has not finished testing it: the checks it made
    before the station vanished are a lower bound, not a pass, and a run that reports PASS
    over a station that died is reporting on nothing. The grace period is for a station in
    the middle of a reconnect when the case ends, which the offline cases do on purpose.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    # A station that is somebody else's has no ``online`` flag to read: the driver raises for
    # every member only the suite's own station has, and what a CSMS can see about it is
    # whether its connection is still open. Both drivers are judged here, in one place.
    external = bool(getattr(cp, "external", False))
    while True:
        alive = not _station_gone(csms) if external else bool(cp.online)
        if alive:
            return True
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(0.05)


async def _set_declared_connector_status(cp, case) -> None:
    """Set the connector status a case declares, or fail the case that declared it.

    A case whose declared precondition could not be set up cannot mean anything: running it
    against a state it did not ask for is how a case passes or fails for a reason that is
    not its own. The exception is wrapped in ``_SetupFailed`` rather than collected, so the
    case is reported as a setup failure instead of quietly running anyway.
    """
    try:
        await cp.set_connector_status(case.boot_connector_status)
    except Exception as exc:  # noqa: BLE001 - wrapped, so the case fails on purpose
        raise _SetupFailed(
            f"the connector status this case declares ({case.boot_connector_status}) "
            f"could not be set: {type(exc).__name__}: {exc}"
        ) from exc


class SuiteRunner:
    #: The message schemas this runner validates against. A 2.1 run overrides it.
    schema_directory = None

    #: Whether every message a case carried is checked against those schemas after the
    #: case's body. The 2.0.1 cases do not sweep their own window; the 2.1 cases do, at
    #: the end of each body (``cases21/_schema_checks.py``), so their runner leaves this off
    #: rather than reporting every message twice.
    payload_sweep = True

    #: The station and CSMS a protocol runs against. A later protocol replaces these,
    #: so the runner, the reporting and the checks stay one implementation.
    cp_class = ReferenceChargePoint
    csms_class = MockCSMS
    #: The document this runner's cases come from. A subclass names its own, so the
    #: report and its coverage block cannot describe the wrong edition.
    ocpp_version = OCPP_VERSION
    part6_document = PART6_DOCUMENT

    def _coverage(self) -> dict:
        return _coverage(self.part6_edition or 3)

    def __init__(
        self,
        *,
        csms_config: CsmsConfig | None = None,
        cp_config: ChargePointConfig | None = None,
        faults: Faults | None = None,
        case_timeout: float = 40.0,
        case_timeout_explicit: bool = False,
        verbose: bool = False,
        on_case=None,
        shuffle_seed: int | None = None,
        part6_edition: int = 3,
        declaration: dict | None = None,
    ) -> None:
        self.csms_config = csms_config or CsmsConfig()
        self.cp_config = cp_config or ChargePointConfig()
        self.faults = faults or Faults()
        self.case_timeout = case_timeout
        #: Set when the station went away and did not come back: the rest of the run cannot
        #: be read as evidence about it, so the remaining cases are errors, not skips, and
        #: the run reports it rather than looking green.
        self.station_lost = False
        #: The last case that produced a verdict before the station went away, and the last
        #: message the station sent, so the report can say where the run stopped and on what.
        self.station_last_heard_case: str | None = None
        self.station_last_message: str | None = None
        self.restore_failures: list[str] = []
        #: Cases whose measurement failed with our own instrument at fault, and the case the run
        #: gave up at once they kept failing.
        self.instrument_failures: list[dict] = []
        self.abandoned_at: str | None = None
        #: Cases whose authorization question was answered from the connection's last
        #: AuthorizeRequest because the rig does not report the station's own state.
        self.authorization_fallback_cases: list[str] = []
        #: True when the timeout came from an explicit choice rather than the default: a cap
        #: the operator asked for is a cap, even for a case that declares a longer one.
        self.case_timeout_explicit = case_timeout_explicit
        self.verbose = verbose
        self.on_case = on_case
        self.shuffle_seed = shuffle_seed
        #: The capability declaration this run was scoped to, if any. A station's refusal of a
        #: request a case needs is a skip, a failure or inconclusive depending on it, so the
        #: runner reads it rather than the report deciding after the fact.
        self.declaration = declaration
        #: Which edition of the 2.0.1 Part 6 document this run tests against. The 2.1
        #: runner names its own document and keeps the default; the class attribute is
        #: the Edition 3 string, so an unparameterised 2.0.1 runner still says 3.
        self.part6_edition = int(part6_edition)
        if self.ocpp_version == OCPP_VERSION:
            from .coverage import document as part6_document

            self.part6_document = part6_document(self.part6_edition)
        self.schemas = SchemaStore(self.schema_directory)

    async def _config_snapshot(self, csms, cp, label: str) -> str | None:
        """A hash of the station's device model, read with GetVariables at one end of the run.

        The OCA procedure wants the run to show that the configuration did not change. OCPP's
        whole-model read is GetBaseReport, but a station is not obliged to implement it, and the
        reference station does not; every station that can run these cases answers GetVariables,
        because the cases themselves depend on it. So the sweep asks for every variable the
        suite's own device model declares, in chunks the station's ItemsPerMessage allows, and
        hashes the sorted (component, variable, instance, status, value) tuples. Two sweeps that
        see the same values hash the same; a changed value hashes differently; a variable the
        station does not know is part of the hash by its status, so a station that starts
        answering UnknownVariable where it used to answer a value is a change too.

        Returns None when the station answered nothing at all, which the report shows as unknown
        rather than as unchanged.
        """
        import hashlib as _hashlib
        import json as _json

        from . import device_model as _dm

        model = getattr(cp, "device_model", None) or getattr(csms, "device_model", None)
        if model is None:
            try:
                model = _dm.DeviceModel()
            except Exception:  # noqa: BLE001
                return None
        items: list[dict] = []
        for entry in model.entries():
            if entry.mutability != "ReadWrite":
                # Only the writable settings are the configuration. A ReadOnly variable is the
                # station's runtime state - a connector's availability, a transaction's state of
                # charge - and hashing it would report every ordinary case as a configuration
                # change. A WriteOnly variable cannot be read at all.
                continue
            item: dict = {"component": entry.key.component.to_json(), "variable": {"name": entry.key.variable}}
            if entry.key.instance is not None:
                item["variable"]["instance"] = entry.key.instance
            items.append(item)
        if not items:
            return None
        limit = 0
        try:
            limit = model.get_int("DeviceDataCtrlr", "ItemsPerMessage", 0, instance="GetVariables")
        except Exception:  # noqa: BLE001
            limit = 0
        chunk = max(1, limit) if limit else 50
        rows: list[tuple[str, str, str, str, str]] = []
        failed_chunks = 0
        for offset in range(0, len(items), chunk):
            batch = items[offset : offset + chunk]
            try:
                answer = await csms.call("GetVariables", {"getVariableData": batch}, timeout=20.0)
            except Exception:  # noqa: BLE001
                failed_chunks += 1
                continue
            for result in (answer or {}).get("getVariableResult") or []:
                component = _json.dumps(result.get("component") or {}, sort_keys=True)
                variable = _json.dumps(result.get("variable") or {}, sort_keys=True)
                rows.append(
                    (
                        component,
                        variable,
                        str(result.get("attributeType") or "Actual"),
                        str(result.get("attributeStatus") or ""),
                        str(result.get("attributeValue") or ""),
                    )
                )
        if not rows:
            return None, []
        if label == "start":
            self._snapshot_rows_start = rows
            self._snapshot_count_start = len(rows)
            self._snapshot_failed_start = failed_chunks
        else:
            self._snapshot_rows_end = rows
            self._snapshot_count_end = len(rows)
            self._snapshot_failed_end = failed_chunks
        # What the station would not answer is named rather than folded into the hash: a variable
        # a station is not required to support must not block a verdict, and a variable it is
        # required to support is the case's business, not this gate's.
        unreadable = sorted(
            {
                _json.dumps({"component": r[0], "variable": r[1]})
                for r in rows
                if r[3] not in ("Accepted", "")
            }
        )
        digest = _hashlib.sha256()
        for row in sorted(rows):
            digest.update(("|".join(row) + "\n").encode())
        return digest.hexdigest(), unreadable

    def _snapshot_changes(self) -> list[str]:
        """The variables whose reported value differs between the two ends, by name."""
        start_rows = getattr(self, "_snapshot_rows_start", []) or []
        end_rows = getattr(self, "_snapshot_rows_end", []) or []
        start = {tuple(row[:2]): row[3:] for row in start_rows}
        end = {tuple(row[:2]): row[3:] for row in end_rows}
        changed = []
        for key in sorted(set(start) & set(end)):
            if start[key] != end[key]:
                changed.append(f"{key[0]} {key[1]}: {start[key][-1]!r} -> {end[key][-1]!r}")
        return changed

    async def run(self, cases: list[Case]) -> SuiteResult:
        # The signing key is a fact about this run, not about the process: a second run in
        # the same process must not inherit the first one's records.
        meterkeys.reset()
        started_at = _now()
        started = time.perf_counter()
        results: list[CaseResult] = []
        attempted = 0
        for case in cases:
            if self.abandoned_at or self._instruments_keep_failing(attempted):
                if not self.abandoned_at:
                    self.abandoned_at = case.id
                    reason = _abandoned_reason(
                        case.id, failures=len(self.instrument_failures), attempted=attempted
                    )
                else:
                    reason = _abandoned_reason(self.abandoned_at)
                result = CaseResult(case=case, status="not_run", duration_s=0.0, checks=[],
                                    error=reason)
                results.append(result)
                if self.on_case:
                    self.on_case(result)
                continue
            result = await self.run_case(case)
            if result.status not in ("skip", "not_run"):
                attempted += 1
            results.append(result)
            if self.on_case:
                self.on_case(result)
        return SuiteResult(
            ocmf_key_binding=meterkeys.summary(),
            cases=results,
            started_at=started_at,
            finished_at=_now(),
            duration_s=time.perf_counter() - started,
            target=f"mock CSMS + in-process reference charge point ({self.cp_config.identity})",
            faults=self.faults.enabled(),
            case_timeout_s=self.case_timeout,
            mode="simulated",
            concurrency=1,
            instrument_failures=list(self.instrument_failures),
            abandoned_at=self.abandoned_at,
            coverage=self._coverage(),
            ocpp_version=self.ocpp_version,
            part6_document=self.part6_document,
            part6_edition=self.part6_edition if self.ocpp_version == OCPP_VERSION else None,
            shuffle_seed=self.shuffle_seed,
        )

    async def run_parallel(self, cases: list[Case], concurrency: int = 8) -> SuiteResult:
        """Run cases concurrently, each with its own mock CSMS and charge point.

        Cases are already isolated from each other, so the only shared thing is
        the event loop. Results are returned in registry order, not completion
        order, so the report reads the same as a sequential run.
        """
        started_at = _now()
        started = time.perf_counter()
        semaphore = asyncio.Semaphore(max(1, concurrency))

        async def one(case: Case) -> CaseResult:
            async with semaphore:
                result = await self.run_case(case)
            if self.on_case:
                self.on_case(result)
            return result

        results = list(await asyncio.gather(*(one(case) for case in cases)))
        return SuiteResult(
            ocmf_key_binding=meterkeys.summary(),
            cases=results,
            started_at=started_at,
            finished_at=_now(),
            duration_s=time.perf_counter() - started,
            target=f"mock CSMS + in-process reference charge point ({self.cp_config.identity})",
            faults=self.faults.enabled(),
            case_timeout_s=self.case_timeout,
            mode="simulated",
            concurrency=max(1, concurrency),
            instrument_failures=list(self.instrument_failures),
            abandoned_at=self.abandoned_at,
            coverage=self._coverage(),
            ocpp_version=self.ocpp_version,
            part6_document=self.part6_document,
            part6_edition=self.part6_edition if self.ocpp_version == OCPP_VERSION else None,
            shuffle_seed=self.shuffle_seed,
        )

    def _edition4_skip(self, case: Case) -> str | None:
        """The reason this case is skipped under Edition 4, or None when it runs.

        A case whose Edition 4 assertion is not written still checks Edition 3 text.
        Reporting it as a pass under Edition 4 would claim a check the suite did not
        make, so it is skipped with the reason, and the CI gate keeps the list honest.
        """
        if self.ocpp_version != OCPP_VERSION or self.part6_edition < 4:
            return None
        return part6_editions.edition4_skip_reason(case.id)

    async def run_external(
        self,
        cases: list[Case],
        url: str,
        *,
        connect_timeout: float = 120.0,
        on_case=None,
        actions_url: str | None = None,
        clear_auth_cache: bool = False,
    ) -> SuiteResult:
        """Run cases against a charge point that dials in to the mock CSMS."""
        parsed = urlsplit(url)
        # A wss:// URL is how a rig asks for the TLS dial path: the station dials in over TLS
        # and the cases that assert TLS session properties (A_04, A_22) have a session to
        # read. Without it the listener is plain ws and those cases can never pass externally.
        scheme = parsed.scheme or "ws"
        if scheme not in ("ws", "wss"):
            raise RuntimeError(f"external mode takes a ws:// or wss:// URL, got {url!r}")
        tls_options = tls.ServerOptions() if scheme == "wss" else None
        host = parsed.hostname or "127.0.0.1"
        # The port is the one in the URL the station was given, so it is the user's choice and
        # not the harness's: an external charge point dials the address it was configured
        # with, and a suite cannot move it. 9000 is only the default for a URL that names no
        # port, and the caller who leaves it out is asking for that default.
        port = parsed.port or 9000
        identity = parsed.path.strip("/") or self.cp_config.identity
        # The runner's own CSMS class, not the 2.0.1 one: the subprotocol follows the
        # config today, and a 2.1 run whose handlers live on MockCSMS21 must not be
        # served by a 2.0.1 server in external mode either.
        csms = self.csms_class(
            self.csms_config, host=host, port=port, tls_options=tls_options, faults=self.faults
        )
        try:
            await csms.start()
        except OSError as exc:
            raise ListenFailed(url, exc) from exc
        started_at = _now()
        started = time.perf_counter()
        try:
            await csms.wait_for_cp(timeout=connect_timeout)
        except asyncio.TimeoutError:
            await csms.stop()
            raise RuntimeError(f"no charge point connected to {url} within {connect_timeout:.0f}s") from None
        rig = None
        if actions_url:
            from .actions import ActionClient

            rig = ActionClient(actions_url)
        cp = ExternalChargePoint(replace(self.cp_config, identity=identity), csms, actions=rig)
        # The station's own event log, for the checks that read what it recorded: a CSMS cannot
        # see it, and the rig is the only way to ask for it.
        await cp.start_event_mirror()
        # Off unless the run asked: clearing a station's authorization changes the station.
        cp.clear_auth_cache = clear_auth_cache
        # The socket opens before the station has booted. Give the station its boot
        # before any case drives it: a TriggerMessage sent into a station that is still
        # booting makes some stacks boot twice, and one of them (EVerest 2025.10.0 /
        # libocpp) exits on the second boot.
        try:
            await cp.await_connection_boot(20.0)
        except Exception:
            pass
        # What the station's local authorization list looked like before any case ran. OCPP has
        # no message that reads the entries, so this version is all a restore can start from.
        try:
            await cp.snapshot_local_list_version()
        except Exception as exc:
            cp.errors.append(f"could not read the station's local list version at the start: {exc}")
        # The station booted while this run was waiting for it, so its identity and firmware
        # version are in the CSMS's own log and in no case's frames.
        # The CSMS records every frame it sees in its trace, both directions, including the
        # ones that arrive before the first case starts.
        boots = []
        for frame in getattr(getattr(csms, "trace", None), "frames", []) or []:
            if getattr(frame, "direction", "") != "cp->csms":
                continue
            if getattr(frame, "action", "") == "BootNotification" and isinstance(getattr(frame, "payload", None), dict):
                boots.append(frame.payload)
        # A station writes its own connection settings while it boots and connects - the
        # reference station sets its CSMS URL and OCPP version after dialling in - so a snapshot
        # taken the instant the socket is up reports those as a change later. Give the station a
        # moment to finish settling, and record how long that was, so the report can say when the
        # first snapshot was taken rather than leaving the reader to wonder.
        settle_started = time.monotonic()
        await asyncio.sleep(1.5)
        snapshot_start, unreadable_start = await self._config_snapshot(csms, cp, "start")
        self._snapshot_after_boot_s = round(time.monotonic() - settle_started + 1.5, 1)
        results: list[CaseResult] = []
        try:
            # With an action API the rig can do what the suite cannot: a case that needs a
            # cable plugged, a card presented or a power cycle runs instead of skipping.
            has_rig = getattr(cp, "actions", None) is not None
            attempted = 0
            for case in cases:
                # The CSMS's scripted answers are global: take them as this case found them, so
                # the restore after it puts them back rather than leaving its story in place.
                cp.remember_defaults()
                edition_skip = self._edition4_skip(case)
                if edition_skip is not None:
                    result = CaseResult(
                        case=case, status="skip", duration_s=0.0, checks=[], error=edition_skip
                    )
                elif case.needs_physical_action and not has_rig:
                    result = CaseResult(
                        case=case,
                        status="skip",
                        duration_s=0.0,
                        checks=[],
                        error="needs a physical action at the charge point; not run in external mode",
                    )
                elif case.needs_cold_boot and not has_rig:
                    result = CaseResult(
                        case=case,
                        status="skip",
                        duration_s=0.0,
                        checks=[],
                        error="needs a cold boot (power cycle) of the charge point; not run in external mode",
                    )
                elif case.needs_tls_listener:
                    result = CaseResult(
                        case=case,
                        status="skip",
                        duration_s=0.0,
                        checks=[],
                        error=(
                            "needs the suite to present its own TLS listener (a certificate the station "
                            "does not trust, or a TLS version it must refuse) and to watch the station "
                            "refuse it; the station in external mode is already connected to this run's "
                            "endpoint"
                        ),
                    )
                elif case.needs_controlled_boot and not has_rig:
                    result = CaseResult(
                        case=case,
                        status="skip",
                        duration_s=0.0,
                        checks=[],
                        error=(
                            "asserts on the CSMS's answer to a boot the suite triggers, and this station "
                            "booted before the case started; not run in external mode, and this run has "
                            "no action API to power-cycle the station"
                        ),
                    )
                else:
                    if self.abandoned_at:
                        # The instruments kept failing and the run stopped: this case was never
                        # asked of the device, and calling it a skip would read as "does not apply".
                        result = CaseResult(case=case, status="not_run", duration_s=0.0, checks=[],
                                            error=_abandoned_reason(self.abandoned_at))
                        results.append(result)
                        if on_case:
                            on_case(result)
                        continue
                    if self._instruments_keep_failing(attempted):
                        self.abandoned_at = case.id
                        result = CaseResult(
                            case=case, status="not_run", duration_s=0.0, checks=[],
                            error=_abandoned_reason(
                                case.id,
                                failures=len(self.instrument_failures),
                                attempted=attempted,
                            ),
                        )
                        results.append(result)
                        if on_case:
                            on_case(result)
                        continue
                    if self.station_lost:
                        # Already written off: waiting 90 seconds per remaining case would turn
                        # a dead station into a two-hour run.
                        # Not an error, not a skip and not a failure: the run stopped before it
                        # reached this case. A reader can tell "your device did this" from "we
                        # never asked your device", and a report over a dead station says which.
                        result = CaseResult(case=case, status="not_run", duration_s=0.0, checks=[],
                                            error=self._station_lost_reason())
                        results.append(result)
                        if on_case:
                            on_case(result)
                        continue
                    if _station_gone(csms):
                        # A Reset, a reboot or a crash: the station is not there any more.
                        # Wait for it to come back and register, the way a lab waits for the
                        # unit to finish rebooting, instead of driving a dead connection.
                        if not await self._await_station_return(csms, cp, 90.0):
                            # Not a skip. A skip says this case does not apply; this says the
                            # station stopped existing, and a run that carries on marking cases
                            # skipped ends green over a station that was not there.
                            self.station_lost = True
                            # This is the case the station was lost during: it was measured, and
                            # the station vanished while it ran. That is an error about the run,
                            # not a case nobody reached - the cases after it are the ones that
                            # were never run.
                            # A finding about the device, not an error in our code: the station
                            # stopped responding while this case was running. It goes in the
                            # findings a client reads, and "error" stays reserved for a traceback
                            # or a harness defect.
                            result = CaseResult(case=case, status="station_lost", duration_s=0.0,
                                                checks=[], error=self._station_lost_reason())
                            results.append(result)
                            if on_case:
                                on_case(result)
                            continue
                    fallbacks_before = getattr(cp, "authorization_fallbacks", 0)
                    result = await self._run_case_on_session(case, csms, cp)
                    if getattr(cp, "authorization_fallbacks", 0) > fallbacks_before:
                        # This case decided whether the connector was authorised on the
                        # connection's last AuthorizeRequest instead of on the station's own
                        # state, because the rig does not report that state. Named per case so
                        # the run can say which verdicts were reached on the weaker reading.
                        self.authorization_fallback_cases.append(case.id)
                    if result.status not in ("not_run",):
                        self.station_last_heard_case = case.id
                        attempted += 1
                        self.station_last_message = _last_station_message(csms)
                    if _station_gone(csms):
                        # A case can be the thing that takes the station away: a Reset, a
                        # reboot, a dropped socket. Wait for it to come back here, so the
                        # next case does not open on a dead connection.
                        await self._await_station_return(csms, cp, 90.0)
                results.append(result)
                if on_case:
                    on_case(result)
        finally:
            snapshot_end, _unreadable_end = await self._config_snapshot(csms, cp, "end")
            await cp.close()
            await csms.stop()
        return SuiteResult(
            ocmf_key_binding=meterkeys.summary(),
            cases=results,
            started_at=started_at,
            finished_at=_now(),
            duration_s=time.perf_counter() - started,
            target=f"external charge point at {url} (identity {identity})",
            faults=[],
            case_timeout_s=self.case_timeout,
            mode="external",
            station_lost=self.station_lost,
            instrument_failures=list(self.instrument_failures),
            abandoned_at=self.abandoned_at,
            config_snapshot_start_sha256=snapshot_start,
            config_snapshot_end_sha256=snapshot_end,
            config_snapshot_unreadable=unreadable_start,
            config_snapshot_changed=self._snapshot_changes(),
            config_snapshot_counts={
                "start": getattr(self, "_snapshot_count_start", None),
                "end": getattr(self, "_snapshot_count_end", None),
                "failed_chunks_start": getattr(self, "_snapshot_failed_start", 0),
                "failed_chunks_end": getattr(self, "_snapshot_failed_end", 0),
                "after_boot_s": getattr(self, "_snapshot_after_boot_s", None),
            },
            boots=boots,
            restore_failures=list(self.restore_failures),
            authorization_fallbacks=list(self.authorization_fallback_cases),
            coverage=self._coverage(),
            ocpp_version=self.ocpp_version,
            part6_document=self.part6_document,
            part6_edition=self.part6_edition if self.ocpp_version == OCPP_VERSION else None,
        )

    async def _restore_station(self, cp) -> list[str]:
        """Put the station back between cases, and say what would not go back.

        Every step is best effort, because a station that refuses a restore is a finding
        about the station rather than a failed case. What is not allowed is forgetting that
        it happened: the failures come back to the caller, which records them on the run so
        it can report them and exit non-zero. A restore that raised on every case and was
        collected into a per-case list nobody reads is how the declared connector status was
        dead for a whole round while the report looked like a normal run.
        """
        steps = [
            ("device model", cp.restore_configuration),
            ("display messages", cp.restore_display_messages),
            ("variable monitors", cp.restore_variable_monitors),
            ("reservations", cp.restore_reservations),
            ("certificates", cp.restore_certificates),
            ("local authorization list", cp.restore_local_list),
            ("charging profiles", cp.restore_charging_profiles),
            ("transactions", cp.restore_transactions),
            ("connector locks", cp.restore_locks),
            ("registration", cp.restore_registration),
            ("network profile", cp.restore_network_profile),
            ("connector reset", cp.reset_connectors),
            ("connectors", cp.restore_connectors),
        ]
        failures: list[str] = []
        for name, step in steps:
            before = len(getattr(cp, "errors", []) or [])
            try:
                await step()
            except Exception as exc:  # noqa: BLE001 - recorded, never raised out of the restore
                failures.append(f"could not restore {name}: {type(exc).__name__}: {exc}")
                continue
            # A step that does not raise can still have failed: ClearCache answered Rejected
            # is a refusal, not a success, and it was called a success because the answer was
            # never read. Whatever a step noted while it ran is a failure of the restore.
            for noted in (getattr(cp, "errors", []) or [])[before:]:
                failures.append(f"restore step {name}: {noted}")
        return failures

    async def _await_station_return(self, csms: MockCSMS, cp, wait_s: float = 90.0) -> bool:
        """Wait for a station that went away to reconnect and register again."""
        before = csms.connection_count
        try:
            await csms.wait_for_cp(wait_s, after=before)
        except asyncio.TimeoutError:
            return False
        # A station that rebooted sends its boot on the new connection; one that only lost
        # the socket may not, and then the registration it already had still stands.
        await cp.await_connection_boot(30.0)
        return True

    async def _run_case_on_session(self, case: Case, csms: MockCSMS, cp) -> CaseResult:
        csms.reset_script()
        try:
            await cp.ensure_registered()
        except Exception:
            pass
        await asyncio.sleep(0.2)
        csms.reset_script()
        csms.trace.case_id = case.id
        frames_start = csms.trace.mark()
        if getattr(cp, "external", False):
            # The driver reads the case's own window for the frames it waits on, so it needs
            # the same mark the case's assertions use.
            cp.case_mark = frames_start
        started = time.perf_counter()
        status = "pass"
        error: str | None = None
        instrument: dict | None = None
        # What this case started from. A simulated run builds a fresh reference station for every
        # case, so the boundary is the construction itself; external mode holds one station for the
        # run and puts it back between cases, and what would not go back is named on the case as
        # well as on the run, because the next case's starting state is what it affects.
        boundary: dict = (
            {"mode": "fresh reference station", "detail": "created for this case"}
            if not getattr(cp, "external", False)
            else {"mode": "restored station", "restore_failures": []}
        )
        checks: list[Check] = []
        suite_errors: list[str] = []
        refused_writes: list[dict] = []
        try:
            if case.configure is not None:
                # The case's configure hook sets the reference station's device model in
                # process. A station that is somebody else's has to be asked with
                # SetVariables, and may say no: that is a named skip, not a station failure.
                configured = case.configure(replace(self.cp_config))
                wanted = _case_configuration_wanted(case, configured, self.cp_config)
                await cp.apply_case_configuration(wanted)
                # The connector status the case declared it needs, set before it runs rather
                # than inherited from whatever the previous case left behind.
                await _set_declared_connector_status(cp, case)
            if getattr(cp, "clear_auth_cache", False) and _needs_csms_authorization(case, self.cp_config):
                # A station that answers from its own cache never asks the CSMS, and the
                # case is written for the CSMS's answer. Only when the run asked for it.
                await cp.prepare_authorization()
            ctx = CaseContext(
                case, csms, cp, self.schemas, frames_start, csms.trace,
                part6_edition=self.part6_edition,
            )
            try:
                await asyncio.wait_for(case.run(ctx), self._case_timeout(case))
                self._check_payloads(case, ctx)
            finally:
                checks = ctx.checks
                suite_errors = ctx.suite_errors
                # A request the station sent that this CSMS refused is a fact about the case,
                # whatever the case's own checks concluded. Until it was recorded, a refusal
                # went back to the station's send and raised inside whatever task sent it, so
                # thirteen required messages were refused while the suite stayed green.
                injected = getattr(csms, "injected_refusals", set())
                for refusal in getattr(cp, "refusals", []) or []:
                    if refusal.get("unique_id") in injected:
                        # Answers a fault this suite injected to exercise the station's
                        # handling of a CALLERROR: the fault working, not a refusal.
                        continue
                    detail = (
                        f"the CSMS refused {refusal.get('action')} with "
                        f"{refusal.get('code')}: {refusal.get('description')}"
                    )
                    checks.append(
                        Check(name="the CSMS answers every request the station sends", ok=False, detail=detail)
                    )
                    # A refusal usually makes the station's own send raise, so the case ends as
                    # an error before its checks are read. The error has to name what was
                    # refused, or the report says only that something went wrong.
                    suite_errors.append(detail)
                    if status == "error" and error and detail not in error:
                        error = f"{error}; {detail}"
                # A case that makes the CSMS go away (an offline period, a reconnection)
                # closes the listener on purpose. In external mode the station is not the
                # suite's to restart, so the endpoint has to be listening again before the
                # next case, or every case after it talks to nothing.
                if getattr(cp, "external", False):
                    # Every listener back up, not only the ones a case released: a listener a
                    # case took down still accepts and closes, which the station cannot tell
                    # from a CSMS that is gone.
                    self.restore_failures.extend(await csms.restore_listeners())
                    # One connection carries the run: the device-model values this case
                    # set, and the connector state it left, would otherwise be the next
                    # case's starting state. A restore step that raises is not collected
                    # quietly: the run reports it and exits non-zero, because a run whose
                    # restore is broken has been measuring the wrong starting state all along.
                    failures = await self._restore_station(cp)
                    self.restore_failures.extend(failures)
                    boundary["restore_failures"] = list(failures)
                    boundary["restored"] = not failures
                    cp.errors.extend(failures)
                    # Cleared here, with the rest of the station's state, rather than at the
                    # start of the next case: a refusal belongs to the case that provoked it.
                    try:
                        cp.clear_refusals()
                    except Exception:
                        pass
        except _SetupFailed as exc:
            status = "error"
            error = str(exc)
        except asyncio.TimeoutError:
            if not await _station_still_there(cp, csms):
                # The budget expired with the station off the wire. That is the station going
                # away, reached through the case that was in flight when it went, not an error
                # in our code: "error" is reserved for a traceback or a harness defect, and a
                # reader has to be able to tell a device that stopped answering from a suite
                # that broke. The rest of the run is written off with it.
                self.station_lost = True
                status = "station_lost"
                error = (
                    "the station stopped answering during this case, so the checks it made are "
                    f"a lower bound and not a verdict: {_budget_error(case, cp, self._case_timeout(case))}"
                )
            else:
                status = "error"
                error = _budget_error(case, cp, self._case_timeout(case))
        except CaseSkipped as exc:
            # A precondition the run could not set up: not a pass and not a failure.
            status = "skip"
            error = str(exc)
        except StationRefused as exc:
            # The station refused a request the case needs. Skip, failure or inconclusive
            # depends on what the station declared, so the verdict is decided in one place.
            status, error = refusal_verdict(case, exc, self.declaration, self.ocpp_version)
            refused_writes.extend(exc.refused)
        except (ActionUnavailable, ActionNotSupported) as exc:
            # The case asked for something a CSMS cannot do or see: that is a skip with a
            # reason, not a failure of the station. A rig that answers 501 for an action
            # is the same case: it cannot do it at all, which ACTION-API.md promises is a
            # skip. Reporting it as an error would blame the station for the rig.
            status = "skip"
            error = str(exc)
        except CaseAborted as exc:
            status = "fail"
            error = f"case could not complete: {exc}"
        except InstrumentFailure as exc:
            # Our own instrument failed while this case ran, so the case measured nothing about
            # the device. Caught before the generic handler: that one asks whether the station is
            # still there, and this failure has nothing to do with the station.
            status = "instrument_failed"
            error = str(exc)
            instrument = exc.as_dict()
        except Exception as exc:
            failure = instrument_of(exc, case.id)
            if failure is not None:
                # The exception came out of one of the suite's own instruments - the 2.1 and 1.6
                # cases call their schema checkers themselves, so the runner judges by origin.
                status = "instrument_failed"
                error = str(failure)
                instrument = failure.as_dict()
            elif not await _station_still_there(cp, csms):
                # The station left while this case was running and the case died of it. That is
                # a finding about the device, and the case is the one it died during: the same
                # fact the pre-case check reports, reached through an exception instead of
                # through a quiet socket. "error" stays for our own code raising.
                self.station_lost = True
                status = "station_lost"
                error = (
                    f"the station stopped answering during this case ({type(exc).__name__}: {exc}), "
                    "so the checks it made are a lower bound and not a verdict"
                )
            else:
                status = "error"
                error = f"{type(exc).__name__}: {exc}"
                if self.verbose:
                    traceback.print_exc()
        duration = time.perf_counter() - started
        frames = csms.trace.since(frames_start)
        if (
            status == "pass"
            and not any(not check.ok for check in checks)
            # At least one check has to have held: "no check failed" is also true of a case that
            # asserted nothing before the station left, and that case measured nothing rather
            # than making a finding. It falls through to the "case recorded no checks" error,
            # which is our own defect and says so.
            and any(not check.name.startswith("note: ") for check in checks)
            and not await _station_still_there(cp, csms)
        ):
            # The case's own checks come first: a case that asserted the station would come back
            # and watched it not come back has a failed check, and that is the finding. It falls
            # through to the failed-check conversion and is reported as a FAIL. station_lost is
            # for the case that passed everything it measured before the station left - no
            # verdict about the rest, rather than a finding about the device.
            # Not "fail": no check failed, and the case has no verdict about a station that was
            # not there when it ended. It is the case the station died during, and the rest of
            # the run is written off with it.
            self.station_lost = True
            status = "station_lost"
            error = ("the station stopped responding: it was not connected when the case ended, so "
                     "the checks this case made are a lower bound and not a verdict")
        if status == "pass" and suite_errors:
            # A defect in this tool's own CSMS: the instrument that judges the station broke, so
            # the case is neither a finding about the device nor an error in the case's own code.
            failure = InstrumentFailure(
                "the suite's own CSMS",
                f"answering the station during {case.id}",
                "it sent a message the schema does not allow: " + "; ".join(suite_errors[:3]),
            )
            status = "instrument_failed"
            error = str(failure)
            instrument = failure.as_dict()
        if status == "pass" and any(not check.ok for check in checks):
            status = "fail"
        if status == "skip" and any(not check.ok for check in checks):
            # A skip says this case could not be run here; a failed check says it ran far enough
            # to find something wrong. Reporting the skip alone hides the finding - a station
            # would show green on a case whose assertions were red - and the reason for the skip
            # still belongs in the message, because it is why the rest was not checked.
            failed = [check.name for check in checks if not check.ok]
            status = "fail"
            error = (
                f"{len(failed)} check(s) failed before the case skipped for its own reason "
                f"({error}): {', '.join(failed[:3])}"
            )
        if status == "pass" and not [c for c in checks if not c.name.startswith("note: ")]:
            status = "error"
            error = "case recorded no checks"
        if status == "instrument_failed" and instrument:
            self.instrument_failures.append({**instrument, "case": case.id})
        return CaseResult(
            case=case,
            status=status,
            duration_s=duration,
            checks=checks,
            error=error,
            frames=frames,
            cp_errors=list(getattr(cp, "errors", [])),
            cp_events=_station_events(cp),
            instrument=instrument,
            boundary=boundary,
            refusals=refused_writes,
        )

    def _check_payloads(self, case: Case, ctx: CaseContext) -> None:
        """Every message this case carried, against the document's schemas.

        A raise here is the checker failing, not a finding: the schemas are ours and so is the
        code that reads them, so it is reported as an instrument failure and never as a case that
        failed or errored.
        """
        if not self.payload_sweep or case.skips_payload_check:
            return
        try:
            check_payloads(ctx, case.id.lower())
        except Exception as exc:  # noqa: BLE001 - the checker is ours; a raise is an instrument fault
            raise InstrumentFailure(
                "the schema store",
                f"checking the payloads of {case.id}",
                f"{type(exc).__name__}: {exc}",
            ) from exc

    def _instruments_keep_failing(self, attempted: int) -> bool:
        """Whether the run should stop because the suite's own instruments keep failing.

        The floor of ten keeps a short run from abandoning itself on one bad case; past that, a
        fifth of the cases attempted is an instrument that is not working, and every further case
        would spend real time measuring nothing.
        """
        if attempted < INSTRUMENT_FAILURE_FLOOR:
            return False
        return len(self.instrument_failures) * INSTRUMENT_FAILURE_SHARE > attempted

    def _station_lost_reason(self) -> str:
        """What a case the run never reached says about why.

        Not an error, not a skip: the station went away and the run stopped asking. Naming the
        case that was last answered and the station's last message is what a reader needs to tell
        a device that died from a suite that gave up.
        """
        reason = _STATION_LOST
        if self.station_last_heard_case:
            reason += f". The station was last heard from during {self.station_last_heard_case}"
            if self.station_last_message:
                reason += f", where {self.station_last_message}"
        return reason + ". This case was not run."

    def _case_timeout(self, case: Case) -> float:
        """The budget for one case.

        A case that watches real time for longer than the suite default brings its own
        timeout, so the default never cuts off a case that is doing its job. An explicit
        --case-timeout is different: the operator asked for a cap and gets exactly that,
        even when the case wanted longer and will therefore fail.
        """
        if self.case_timeout_explicit:
            return self.case_timeout
        if case.timeout is not None and case.timeout > self.case_timeout:
            return case.timeout
        return self.case_timeout

    async def run_case(self, case: Case) -> CaseResult:
        announce_long_case(case, self._case_timeout(case), self.on_case)
        from .cases21.withdrawn import withdrawn_reason

        withdrawn = withdrawn_reason(case.id) if getattr(case, "protocol", None) == "2.1" else None
        if withdrawn is not None:
            # The document removed the case. Running it would assert against text nobody has to
            # meet, and a green line would be a claim about a requirement that no longer exists.
            return CaseResult(case=case, status="skip", duration_s=0.0, checks=[], error=withdrawn)
        edition_skip = self._edition4_skip(case)
        if edition_skip is not None:
            return CaseResult(case=case, status="skip", duration_s=0.0, checks=[], error=edition_skip)
        csms = self.csms_class(self.csms_config, tls_options=case.csms_tls, faults=self.faults)
        await csms.start()
        started = time.perf_counter()
        status = "pass"
        error: str | None = None
        instrument: dict | None = None
        checks: list[Check] = []
        refused_writes: list[dict] = []
        cp: ReferenceChargePoint | None = None
        frames: list[FrameRecord] = []
        suite_errors: list[str] = []
        duration = 0.0
        csms.trace.case_id = case.id
        frames_start = csms.trace.mark()
        try:
            overrides: dict = {}
            if case.prepare is not None:
                overrides = await case.prepare(csms) or {}
            base_config = replace(self.cp_config)
            config = case.configure(base_config) if case.configure else base_config
            url = overrides.pop("url", None) if overrides else None
            if overrides:
                config = replace(config, **overrides)
            cp = self.cp_class(config, self.faults)
            url = url or csms.url_for(config.identity)
            try:
                await cp.connect(url)
                await csms.wait_for_cp(timeout=10.0)
            except Exception as exc:  # noqa: BLE001 - a station that cannot connect is a result, not a crash
                status = "error"
                error = f"the charge point could not establish the connection: {type(exc).__name__}: {exc}"
                raise _SetupFailed(error) from exc
            if getattr(cp, "external", False) and case.configure is not None:
                # A case's configure hook sets the reference station's device model in
                # process. A station that is somebody else's has to be asked, and may say
                # no: that is a named skip, not a failure of the station.
                wanted = _case_configuration_wanted(case, config, self.cp_config)
                await cp.apply_case_configuration(wanted)
                # The connector status the case declared it needs, set before it runs rather
                # than inherited from whatever the previous case left behind.
                await _set_declared_connector_status(cp, case)
            ctx = CaseContext(
                case, csms, cp, self.schemas, frames_start, csms.trace,
                part6_edition=self.part6_edition,
            )
            try:
                await asyncio.wait_for(case.run(ctx), self._case_timeout(case))
                # A case that raised is already a failure or a skip, and a verdict over a
                # window that stopped halfway is not one a reader can use.
                self._check_payloads(case, ctx)
            finally:
                checks = ctx.checks
                suite_errors = ctx.suite_errors
        except _SetupFailed as exc:
            status = "error"
            error = str(exc)
        except asyncio.TimeoutError:
            if not await _station_still_there(cp, csms):
                # The budget expired with the station off the wire. That is the station going
                # away, reached through the case that was in flight when it went, not an error
                # in our code: "error" is reserved for a traceback or a harness defect, and a
                # reader has to be able to tell a device that stopped answering from a suite
                # that broke. The rest of the run is written off with it.
                self.station_lost = True
                status = "station_lost"
                error = (
                    "the station stopped answering during this case, so the checks it made are "
                    f"a lower bound and not a verdict: {_budget_error(case, cp, self._case_timeout(case))}"
                )
            else:
                status = "error"
                error = _budget_error(case, cp, self._case_timeout(case))
        except CaseSkipped as exc:
            # A precondition the run could not set up: not a pass and not a failure. The
            # external path has always read it this way; a case whose precondition depends
            # on what the station implements needs the same answer against our own station.
            status = "skip"
            error = str(exc)
        except CaseAborted as exc:
            status = "fail"
            error = f"case could not complete: {exc}"
        except StationRefused as exc:
            status, error = refusal_verdict(case, exc, self.declaration, self.ocpp_version)
            refused_writes.extend(exc.refused)
        except (ActionUnavailable, ActionNotSupported) as exc:
            # Same rule as the external path: something a CSMS cannot do or see, or an
            # action the rig answers 501 for, is a skip with a reason.
            status = "skip"
            error = str(exc)
        except InstrumentFailure as exc:
            status = "instrument_failed"
            error = str(exc)
            instrument = exc.as_dict()
        except Exception as exc:
            failure = instrument_of(exc, case.id)
            if failure is not None:
                status = "instrument_failed"
                error = str(failure)
                instrument = failure.as_dict()
            elif cp is not None and not await _station_still_there(cp, csms):
                # Same rule as the external path: a station that left during the case is a
                # finding about the device, not a defect in our code.
                self.station_lost = True
                status = "station_lost"
                error = (
                    f"the station stopped answering during this case ({type(exc).__name__}: {exc}), "
                    "so the checks it made are a lower bound and not a verdict"
                )
            else:
                status = "error"
                error = f"{type(exc).__name__}: {exc}"
                if self.verbose:
                    traceback.print_exc()
        finally:
            duration = time.perf_counter() - started
            frames = csms.trace.since(frames_start)
            if cp is not None:
                injected = getattr(csms, "injected_refusals", set())
                for refusal in getattr(cp, "refusals", []) or []:
                    if refusal.get("unique_id") in injected:
                        # Answers a fault this suite injected to exercise the station's
                        # handling of a CALLERROR: the fault working, not a refusal.
                        continue
                    detail = (
                        f"the CSMS refused {refusal.get('action')} with "
                        f"{refusal.get('code')}: {refusal.get('description')}"
                    )
                    checks.append(
                        Check(name="the CSMS answers every request the station sends", ok=False, detail=detail)
                    )
                    if status == "error" and error and detail not in error:
                        error = f"{error}; {detail}"
                if (
            status == "pass"
            and not any(not check.ok for check in checks)
            # At least one check has to have held: "no check failed" is also true of a case that
            # asserted nothing before the station left, and that case measured nothing rather
            # than making a finding. It falls through to the "case recorded no checks" error,
            # which is our own defect and says so.
            and any(not check.name.startswith("note: ") for check in checks)
            and not await _station_still_there(cp, csms)
        ):
            # The case's own checks come first: a case that asserted the station would come back
            # and watched it not come back has a failed check, and that is the finding. It falls
            # through to the failed-check conversion and is reported as a FAIL. station_lost is
            # for the case that passed everything it measured before the station left - no
            # verdict about the rest, rather than a finding about the device.
                    self.station_lost = True
                    status = "station_lost"
                    error = ("the station stopped responding: it was not connected when the case "
                             "ended, so the checks this case made are a lower bound and not a verdict")
                await cp.close()
            await csms.stop()

        if status == "pass" and suite_errors:
            # The suite's own CSMS sent a message its own schema does not allow: that is a defect
            # in this tool, so it is an instrument failure, not a case that failed or errored.
            failure = InstrumentFailure(
                "the suite's own CSMS",
                f"answering the station during {case.id}",
                "it sent a message the schema does not allow: " + "; ".join(suite_errors[:3]),
            )
            status = "instrument_failed"
            error = str(failure)
            instrument = failure.as_dict()
        if status == "pass" and any(not check.ok for check in checks):
            status = "fail"
        if status == "skip" and any(not check.ok for check in checks):
            # A skip says this case could not be run here; a failed check says it ran far enough
            # to find something wrong. Reporting the skip alone hides the finding - a station
            # would show green on a case whose assertions were red - and the reason for the skip
            # still belongs in the message, because it is why the rest was not checked.
            failed = [check.name for check in checks if not check.ok]
            status = "fail"
            error = (
                f"{len(failed)} check(s) failed before the case skipped for its own reason "
                f"({error}): {', '.join(failed[:3])}"
            )
        if status == "pass" and not [c for c in checks if not c.name.startswith("note: ")]:
            status = "error"
            error = "case recorded no checks"
        if status == "instrument_failed" and instrument:
            self.instrument_failures.append({**instrument, "case": case.id})
        return CaseResult(
            case=case,
            status=status,
            duration_s=duration,
            checks=checks,
            error=error,
            frames=frames,
            cp_errors=list(getattr(cp, "errors", []) if cp else []),
            cp_events=list(getattr(cp, "events", []) if cp else []),
            instrument=instrument,
            # A simulated run builds the reference station for this case, so every case here starts
            # from a station that has done nothing. The record says which boundary it started from
            # rather than leaving a reader to assume one.
            boundary={"mode": "fresh reference station", "detail": "created for this case"}
            if cp is not None
            else None,
        )
