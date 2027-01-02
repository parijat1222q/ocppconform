"""Part 6 block L - Secure firmware update (charge-point side).

The station downloads, verifies and installs firmware, reporting each step with
FirmwareStatusNotification, then reboots with reason FirmwareUpdate and reports
the security event FirmwareUpdated.
"""

from __future__ import annotations

from dataclasses import replace

from ..case import CaseContext, case
from ..faults import FaultSpec, register
from . import _common as common

BLOCK = "L"
DOC = "Part 6 (2023-06-30)"

#: A real station downloads and flashes firmware, so the flow is not over in the second and
#: a half these cases used to allow. This is the deadline they give it, not a sleep: the wait
#: returns as soon as the status the case asserts on has arrived, and only a station that will
#: never send it pays the whole budget. A rig whose station flashes for longer than this
#: raises --case-timeout with it.
FIRMWARE_DEADLINE = 45.0

#: How long a case watches for something that must *not* happen before the transaction
#: ends. A negative check needs a window: asking the instant the expected status arrives
#: passes a station that is simply a little slower to do the wrong thing, which is how the
#: two faults below stopped being caught. The station that does it wrongly sends the status
#: within milliseconds of the one before it, so this is short on purpose.
FORBIDDEN_DEADLINE = 3.0

#: What a station may answer to UpdateFirmware. The suite has no firmware trust store and no
#: file server, so the location and certificate it offers are whatever the rig configured; a
#: station that refuses them is conformant, and the case then reports the refusal and checks
#: what the station said happened, instead of pretending to have installed anything.
ACCEPTED_ANSWERS = ("Accepted",)
REFUSED_ANSWERS = ("Rejected", "InvalidCertificate", "RevokedCertificate")
REFUSAL_STATUSES = ("InvalidSignature", "InvalidCertificate", "DownloadFailed")


def _cfg(**variables: str):
    def _apply(config):
        return replace(
            config,
            variables={(name.split(".")[0], name.split(".")[1]): value for name, value in variables.items()},
        )

    return _apply


def _l(case_id, table, title, purpose, requirements, assertions, fault, *, configure=None, preconditions="", notes=""):
    return case(
        id=case_id,
        block=BLOCK,
        table=table,
        title=title,
        part6=f"{DOC} {table}, {case_id}",
        purpose=purpose,
        requirements=requirements,
        requirements_note="the case document's requirement column names no requirement id for this case" if not requirements else "",
        preconditions=preconditions,
        assertions=assertions,
        fault=fault,
        configure=configure,
        notes=notes,
    )


def _fault(case_id: str, name: str, description: str, check: str) -> FaultSpec:
    return FaultSpec(name=name, description=description, expected_case=case_id, expected_check=check)


def _force(ctx: CaseContext, *names: str) -> None:
    """Turn on the station behaviour this scenario needs (not the case's own fault)."""
    if getattr(ctx.cp, "external", False):
        # The case's subject is a station defect it has to create. A CSMS cannot inject one:
        # fault injection belongs to simulated mode, where the station is ours to break. The
        # skip says that, rather than "reads the station's own faults", which describes a read
        # that never happens and makes the coverage number read like a limitation.
        ctx.skip(
            "the case injects a station fault, which a CSMS cannot do: fault injection belongs "
            "to simulated mode, where the station is the suite's to break"
        )
    from ..faults import Faults

    ctx.cp.faults = Faults(names=frozenset(set(names) | set(ctx.cp.faults.names)))


def _statuses(ctx: CaseContext) -> list[str]:
    return [f.payload.get("status") for f in ctx.cp_calls("FirmwareStatusNotification")]


def _has_in_order(statuses: list[str], expected: list[str]) -> bool:
    it = iter(statuses)
    return all(any(status == want for status in it) for want in expected)


def _firmware(ctx: CaseContext) -> dict:
    """The firmware the CSMS offers, from the rig's configuration.

    No constant is acceptable to a station: the suite has no firmware trust store and no
    file server, so these defaults are placeholders no real station can validate or reach.
    A rig sets them to values its station accepts, exactly as TC_F_19_CS does.
    """
    return {
        "location": ctx.cp.cfg.firmware_location,
        "retrieveDateTime": "2026-01-01T00:00:00Z",
        "signingCertificate": ctx.cp.cfg.firmware_signing_certificate,
        "signature": "c2lnbmF0dXJl",
    }


async def _update(ctx: CaseContext, request_id: int = 1) -> dict:
    return await ctx.send("UpdateFirmware", {"requestId": request_id, "firmware": _firmware(ctx)})


async def _refused(ctx: CaseContext, response: dict, label: str) -> bool:
    """Report how the station answered, and whether it refused the update.

    A refusal is a conformant answer to a certificate the station does not trust, so it is
    reported as such rather than as a failure; a station that refuses has still to say what
    happened to the update, which is the second check here.
    """
    status = response.get("status")
    ctx.check(
        f"{label}: UpdateFirmware is answered Accepted, Rejected or InvalidCertificate",
        status in ACCEPTED_ANSWERS + REFUSED_ANSWERS,
        f"status={status}",
    )
    if status not in REFUSED_ANSWERS:
        return False
    await common.wait_until(lambda: any(s in REFUSAL_STATUSES for s in _statuses(ctx)), FIRMWARE_DEADLINE)
    ctx.check(
        f"{label}: a station that refuses the update reports why",
        any(s in REFUSAL_STATUSES for s in _statuses(ctx)),
        f"statuses={_statuses(ctx)}",
    )
    return True


async def _check_install_completed(ctx: CaseContext, label: str) -> None:
    """The station reports Installed after Installing, where the table's validations say so.

    Both documents held ask for this on the paths that name it: Edition 3's Table 199 and
    Table 201 (L_12 and L_14) list Installed in their tool validations, and Edition 4 lists
    it on every successful path. Where a case's Edition 3 table does not name Installed, its
    call to this stays behind the edition guard.
    """
    # Installed is reported after the reboot, which is a separate step from the status
    # sequence the case waited for, so it gets its own deadline rather than a stopwatch.
    await common.wait_until(lambda: _has_in_order(_statuses(ctx), ["Installing", "Installed"]), FIRMWARE_DEADLINE)
    statuses = _statuses(ctx)
    ctx.check(
        f"{label}: the station reports Installed after the install",
        _has_in_order(statuses, ["Installing", "Installed"]),
        f"statuses={statuses}",
    )


async def _check_unavailable_before_install(ctx: CaseContext, label: str) -> None:
    """The connector goes Unavailable before the install: an Edition 4 tool validation."""
    connector = [f.payload.get("connectorStatus") for f in ctx.cp_calls("StatusNotification")]
    ctx.check(
        f"{label}: the connector reports Unavailable before the install",
        "Unavailable" in connector,
        f"statuses={connector}",
    )


async def _check_edition4_install(ctx: CaseContext, label: str) -> None:
    """The two assertions Edition 4 adds to a successful install, where Edition 3 names neither.

    Edition 4 has the connector go Unavailable before the install (L_01 step 9) and the
    station report Installed once the reboot is done (step 18). Edition 3 asked for neither
    on those paths: it had no Unavailable bullet, and it stopped at InstallRebooting.
    """
    await _check_unavailable_before_install(ctx, label)
    await _check_install_completed(ctx, label)


async def _check_firmware_updated(ctx: CaseContext, label: str) -> None:
    """The FirmwareUpdated security event a completed update ends with, where the table names it."""
    await common.wait_until(
        lambda: "FirmwareUpdated" in [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")],
        FIRMWARE_DEADLINE,
    )
    types = [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")]
    ctx.check(
        f"{label}: a SecurityEventNotification type FirmwareUpdated is sent",
        "FirmwareUpdated" in types,
        f"types={types}",
    )


async def _run(ctx: CaseContext, expected: list[str], *, label: str) -> bool:
    """Offer the update and wait for the status notifications the case asserts on.

    Returns False when the station refused the update: the install assertions do not apply
    then, and the refusal has already been reported. Waiting on the sequence itself rather
    than on a stopwatch is what lets a station that really downloads and flashes pass.
    """
    response = await _update(ctx)
    if await _refused(ctx, response, label):
        return False
    await common.wait_until(lambda: _has_in_order(_statuses(ctx), expected), FIRMWARE_DEADLINE)
    statuses = _statuses(ctx)
    ctx.check(
        f"{label}: the firmware status notifications follow {expected}",
        _has_in_order(statuses, expected),
        f"statuses={statuses}",
    )
    return True


# ---------------------------------------------------------------------------
# Table 190-204
# ---------------------------------------------------------------------------
@_l(
    "TC_L_01_CS", "Table 190", "Secure Firmware Update - Installation successful",
    "A firmware update downloads, verifies, installs, reboots and reports the new firmware.",
    "L01.FR.01, L01.FR.04, L01.FR.05, L01.FR.09, L01.FR.10, L01.FR.12, L01.FR.13, L01.FR.15, L01.FR.20, L01.FR.21, L01.FR.23",
    ("the status notifications run Downloading, Downloaded, SignatureVerified, Installing, InstallRebooting",
     "the reboot reports reason FirmwareUpdate", "a SecurityEventNotification type FirmwareUpdated is sent",
     "the connectors report Available again"),
    _fault("TC_L_01_CS", "firmware_stops_after_download", "Never installs the firmware it downloaded.",
           "the firmware status notifications follow"),
)
async def tc_l_01_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    # The boot's own Available is not what this case asks about: the station has to report
    # the connector back in service after the firmware reboot, so only frames after this
    # mark count, and an empty window is a failed check rather than an IndexError.
    statuses_before = len(ctx.cp_calls("StatusNotification"))
    if not await _run(ctx, ["Downloading", "Downloaded", "SignatureVerified", "Installing", "InstallRebooting"], label="L01"):
        return
    await common.wait_until(
        lambda: any((b.payload or {}).get("reason") == "FirmwareUpdate" for b in ctx.cp_calls("BootNotification")),
        FIRMWARE_DEADLINE,
    )
    boots = [f.payload or {} for f in ctx.cp_calls("BootNotification")]
    ctx.check("the reboot reports reason FirmwareUpdate", any(b.get("reason") == "FirmwareUpdate" for b in boots),
              f"reasons={[b.get('reason') for b in boots]}",
        fr="Part 6 (2.0.1) TC_L_01_CS, the reboot reports reason FirmwareUpdate"
    )
    await common.wait_until(
        lambda: "FirmwareUpdated" in [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")],
        FIRMWARE_DEADLINE,
    )
    types = [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")]
    ctx.check("a SecurityEventNotification type FirmwareUpdated is sent", "FirmwareUpdated" in types, f"types={types}",
        fr="Part 6 (2.0.1) TC_L_01_CS, a SecurityEventNotification type FirmwareUpdated is sent"
    )
    await common.wait_until(
        lambda: [f.payload.get("connectorStatus") for f in ctx.cp_calls("StatusNotification")[statuses_before:]][-1:] == ["Available"],
        FIRMWARE_DEADLINE,
    )
    after = [f.payload.get("connectorStatus") for f in ctx.cp_calls("StatusNotification")[statuses_before:]]
    ctx.check("the connectors report Available again", bool(after) and after[-1] == "Available",
              f"statuses after the update={after}",
        fr="Part 6 (2.0.1) TC_L_01_CS, the connectors report Available again"
    )
    if common.edition_at_least(ctx, 4):
        await _check_edition4_install(ctx, "L01")


@_l(
    "TC_L_02_CS", "Table 191", "Secure Firmware Update - InstallScheduled",
    "The station may schedule the installation: InstallScheduled then Installing.",
    "L01.FR.01, L01.FR.04, L01.FR.05, L01.FR.09, L01.FR.10, L01.FR.12, L01.FR.15, L01.FR.16, L01.FR.20, L01.FR.21, L01.FR.23",
    ("the status notifications include InstallScheduled before Installing",),
    _fault("TC_L_02_CS", "firmware_skips_install_scheduled", "Installs without reporting InstallScheduled.",
           "L02: the firmware status notifications follow ['Downloading', 'Downloaded', 'SignatureVerified', 'InstallScheduled', 'Installing', 'InstallRebooting']"),
    configure=_cfg(**{"FirmwareStatusCtrlr.InstallSchedule" if False else "OCPPCommCtrlr.RetryBackOffWaitMinimum": "1"}),
)
async def tc_l_02_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_install_scheduled")
    await _run(ctx, ["Downloading", "Downloaded", "SignatureVerified", "InstallScheduled", "Installing", "InstallRebooting"], label="L02")
    if common.edition_at_least(ctx, 4):
        await _check_edition4_install(ctx, "L02")


@_l(
    "TC_L_03_CS", "Table 192", "Secure Firmware Update - DownloadScheduled",
    "The station may schedule the download: DownloadScheduled then Downloading.",
    "L01.FR.01, L01.FR.04, L01.FR.05, L01.FR.09, L01.FR.10, L01.FR.12, L01.FR.13, L01.FR.15, L01.FR.20, L01.FR.21, L01.FR.23",
    ("the status notifications include DownloadScheduled before Downloading",),
    _fault("TC_L_03_CS", "firmware_skips_download_scheduled", "Downloads without reporting DownloadScheduled.",
           "L03: the firmware status notifications follow ['DownloadScheduled', 'Downloading', 'Downloaded', 'SignatureVerified', 'Installing', 'InstallRebooting']"),
)
async def tc_l_03_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_download_scheduled")
    await _run(ctx, ["DownloadScheduled", "Downloading", "Downloaded", "SignatureVerified", "Installing", "InstallRebooting"], label="L03")
    if common.edition_at_least(ctx, 4):
        await _check_edition4_install(ctx, "L03")


@_l(
    "TC_L_05_CS", "Table 193", "Secure Firmware Update - InvalidCertificate",
    "A firmware signing certificate the station does not trust is refused.",
    "L01.FR.01, L01.FR.02, L01.FR.10, L01.FR.20, L01.FR.21, L01.FR.22",
    ("UpdateFirmwareResponse status is InvalidCertificate or RevokedCertificate",),
    _fault("TC_L_05_CS", "firmware_accepts_bad_certificate", "Accepts a firmware update whose signing certificate is not trusted.",
           "UpdateFirmwareResponse status is InvalidCertificate or RevokedCertificate"),
)
async def tc_l_05_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_bad_certificate")
    response = await _update(ctx)
    ctx.check_in("UpdateFirmwareResponse status is InvalidCertificate or RevokedCertificate",
                 response.get("status"), ("InvalidCertificate", "RevokedCertificate"),
        fr="Part 6 (2.0.1) TC_L_05_CS, UpdateFirmwareResponse status is InvalidCertificate or RevokedCertificate"
    )
    if common.edition_at_least(ctx, 4):
        await common.wait_until(
            lambda: "InvalidFirmwareSigningCertificate" in [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")],
            FIRMWARE_DEADLINE,
        )
        types = [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")]
        ctx.check(
            "a SecurityEventNotification type InvalidFirmwareSigningCertificate is sent",
            "InvalidFirmwareSigningCertificate" in types,
            f"types={types}",
            fr="Part 6 (2.0.1) TC_L_05_CS, a SecurityEventNotification type InvalidFirmwareSigningCertificate is sent"
        )


@_l(
    "TC_L_06_CS", "Table 194", "Secure Firmware Update - InvalidSignature",
    "A firmware image whose signature does not verify is not installed.",
    "L01.FR.01, L01.FR.03, L01.FR.04, L01.FR.10, L01.FR.20",
    ("the status notifications report InvalidSignature after Downloaded",
     "a SecurityEventNotification type InvalidFirmwareSignature is sent"),
    _fault("TC_L_06_CS", "firmware_installs_invalid_signature", "Installs firmware whose signature does not verify.",
           "L06: the firmware status notifications follow ['Downloading', 'Downloaded', 'InvalidSignature']"),
)
async def tc_l_06_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_invalid_signature")
    if not await _run(ctx, ["Downloading", "Downloaded", "InvalidSignature"], label="L06"):
        return
    await common.wait_until(
        lambda: "InvalidFirmwareSignature" in [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")],
        FIRMWARE_DEADLINE,
    )
    types = [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")]
    ctx.check("a SecurityEventNotification type InvalidFirmwareSignature is sent", "InvalidFirmwareSignature" in types, f"types={types}",
        fr="Part 6 (2.0.1) TC_L_06_CS, a SecurityEventNotification type InvalidFirmwareSignature is sent"
    )


@_l(
    "TC_L_07_CS", "Table 195", "Secure Firmware Update - DownloadFailed",
    "A download that fails is reported and nothing is installed.",
    "L01.FR.01, L01.FR.10, L01.FR.20",
    ("the status notifications report DownloadFailed", "no Installing status follows"),
    _fault("TC_L_07_CS", "firmware_hides_download_failure", "Reports Downloaded although the download failed.",
           "L07: the firmware status notifications follow ['Downloading', 'DownloadFailed']"),
)
async def tc_l_07_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_download_failed")
    await _run(ctx, ["Downloading", "DownloadFailed"], label="L07")
    ctx.check("no Installing status follows", "Installing" not in _statuses(ctx), f"statuses={_statuses(ctx)}",
        fr="Part 6 (2.0.1) TC_L_07_CS, no Installing status follows"
    )


@_l(
    "TC_L_08_CS", "Table 196", "Secure Firmware Update - InstallVerificationFailed or InstallationFailed",
    "The scheduled download path still ends in a full install.",
    "L01.FR.01, L01.FR.10, L01.FR.12, L01.FR.20",
    ("the status notifications include DownloadScheduled and InstallRebooting",),
    _fault("TC_L_08_CS", "firmware_scheduled_path_broken", "Loses the scheduled download path.",
           "L08: the firmware status notifications follow ['DownloadScheduled', 'Downloading', 'Downloaded', 'SignatureVerified', 'Installing', 'InstallRebooting']"),
)
async def tc_l_08_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    if ctx.part6_edition >= 4:
        # Edition 4's scenario ends in a failed install verification, not in a reboot:
        # Downloading, Downloaded, SignatureVerified, Unavailable, Installing, Available,
        # then InstallVerificationFailed or InstallationFailed.
        _force(ctx, "firmware_install_verification_failed")
        await _run(
            ctx,
            ["Downloading", "Downloaded", "SignatureVerified", "Installing", "InstallVerificationFailed"],
            label="L08",
        )
        connector = [f.payload.get("connectorStatus") for f in ctx.cp_calls("StatusNotification")]
        ctx.check(
            "L08: the connector reports Unavailable before the install",
            "Unavailable" in connector,
            f"statuses={connector}",
            fr="Part 6 (2.0.1) TC_L_08_CS, the connector reports Unavailable before the install"
        )
        last_unavailable = max((index for index, value in enumerate(connector) if value == "Unavailable"), default=-1)
        ctx.check(
            "L08: the connector reports Available again before the failure",
            last_unavailable >= 0 and "Available" in connector[last_unavailable + 1 :],
            f"statuses={connector}",
            fr="Part 6 (2.0.1) TC_L_08_CS, the connector reports Available again before the failure"
        )
        statuses = _statuses(ctx)
        ctx.check(
            "L08: the status notifications end with InstallVerificationFailed or InstallationFailed",
            bool(statuses) and statuses[-1] in ("InstallVerificationFailed", "InstallationFailed"),
            f"statuses={statuses}",
            fr="Part 6 (2.0.1) TC_L_08_CS, the status notifications end with InstallVerificationFailed or InstallationFailed"
        )
        return
    _force(ctx, "firmware_download_scheduled")
    await _run(ctx, ["DownloadScheduled", "Downloading", "Downloaded", "SignatureVerified", "Installing", "InstallRebooting"], label="L08")


@_l(
    "TC_L_10_CS", "Table 197", "Secure Firmware Update - AcceptedCanceled",
    "A second UpdateFirmware while downloading cancels the first and is answered AcceptedCanceled.",
    "L01.FR.01, L01.FR.10, L01.FR.20, L01.FR.24",
    ("the second UpdateFirmwareResponse status is AcceptedCanceled", "the flow completes with InstallRebooting"),
    _fault("TC_L_10_CS", "firmware_cancel_ignored", "Accepts a second update without cancelling the first.",
           "the second UpdateFirmwareResponse status is AcceptedCanceled"),
)
async def tc_l_10_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    first = await _update(ctx, 1)
    if await _refused(ctx, first, "L10"):
        return
    await ctx.settle(0.05)
    second = await _update(ctx, 2)
    ctx.check_equal("the second UpdateFirmwareResponse status is AcceptedCanceled", second.get("status"), "AcceptedCanceled",
        fr="Part 6 (2.0.1) TC_L_10_CS, the second UpdateFirmwareResponse status is AcceptedCanceled"
    )
    await common.wait_until(lambda: "InstallRebooting" in _statuses(ctx), FIRMWARE_DEADLINE)
    ctx.check("the flow completes with InstallRebooting", "InstallRebooting" in _statuses(ctx), f"statuses={_statuses(ctx)}",
        fr="Part 6 (2.0.1) TC_L_10_CS, the flow completes with InstallRebooting"
    )
    if common.edition_at_least(ctx, 4):
        # Edition 4 (L_10 tool validations) ties every status notification to the request
        # that owns the flow: id 1 before the second request, id 2 after it, and the
        # second update ends with Installed and FirmwareUpdated.
        frames = ctx.frames()
        updates = [
            frame for frame in frames
            if frame.action == "UpdateFirmware" and frame.direction == "csms->cp" and frame.kind == "CALL"
        ]
        notifications = [
            frame for frame in frames
            if frame.action == "FirmwareStatusNotification" and frame.direction == "cp->csms" and frame.kind == "CALL"
        ]
        second_at = updates[1].index if len(updates) > 1 else None
        before = [f.payload.get("requestId") for f in notifications if second_at is not None and f.index < second_at]
        after = [f.payload.get("requestId") for f in notifications if second_at is not None and f.index > second_at]
        ctx.check(
            "L10: the status notifications before the second request name requestId 1",
            bool(before) and set(before) == {1},
            f"requestIds={before}",
            fr="Part 6 (2.0.1) TC_L_10_CS, the status notifications before the second request name requestId 1"
        )
        ctx.check(
            "L10: the status notifications after it name requestId 2",
            bool(after) and set(after) == {2},
            f"requestIds={after}",
            fr="Part 6 (2.0.1) TC_L_10_CS, the status notifications after it name requestId 2"
        )
        await common.wait_until(lambda: _statuses(ctx)[-1:] == ["Installed"], FIRMWARE_DEADLINE)
        ctx.check("L10: the update ends with Installed", _statuses(ctx)[-1:] == ["Installed"], f"statuses={_statuses(ctx)}",
            fr="Part 6 (2.0.1) TC_L_10_CS, the update ends with Installed"
        )
        await common.wait_until(
            lambda: "FirmwareUpdated" in [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")],
            FIRMWARE_DEADLINE,
        )
        types = [f.payload.get("type") for f in ctx.cp_calls("SecurityEventNotification")]
        ctx.check("L10: a SecurityEventNotification type FirmwareUpdated is sent", "FirmwareUpdated" in types, f"types={types}",
            fr="Part 6 (2.0.1) TC_L_10_CS, a SecurityEventNotification type FirmwareUpdated is sent"
        )


@_l(
    "TC_L_11_CS", "Table 198", "Secure Firmware Update - Unable to cancel",
    "A station that cannot cancel answers the second request Rejected and finishes the first update.",
    "L01.FR.01, L01.FR.10, L01.FR.20, L01.FR.27",
    ("the second UpdateFirmwareResponse status is Rejected", "the first update still completes"),
    _fault("TC_L_11_CS", "firmware_claims_cancel_it_cannot_do", "Answers AcceptedCanceled although it cannot cancel.",
           "the second UpdateFirmwareResponse status is Rejected"),
)
async def tc_l_11_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_cannot_cancel")
    if await _refused(ctx, await _update(ctx, 1), "L11"):
        return
    await ctx.settle(0.05)
    second = await _update(ctx, 2)
    ctx.check_equal("the second UpdateFirmwareResponse status is Rejected", second.get("status"), "Rejected",
        fr="Part 6 (2.0.1) TC_L_11_CS, the second UpdateFirmwareResponse status is Rejected"
    )
    await common.wait_until(lambda: "InstallRebooting" in _statuses(ctx), FIRMWARE_DEADLINE)
    ctx.check("the first update still completes", "InstallRebooting" in _statuses(ctx), f"statuses={_statuses(ctx)}",
        fr="Part 6 (2.0.1) TC_L_11_CS, the first update still completes"
    )
    if common.edition_at_least(ctx, 4):
        await _check_edition4_install(ctx, "L11")
        await _check_firmware_updated(ctx, "L11")


async def _busy_firmware(ctx: CaseContext, expected: list[str], *, label: str) -> None:
    await common.booted(ctx)
    await common.energy_transfer_started(ctx)
    await _run(ctx, expected, label=label)
    await common.stop_authorized(ctx)
    await common.wait_until(lambda: "InstallRebooting" in _statuses(ctx), FIRMWARE_DEADLINE)
    ctx.check(f"{label}: the update completes once the transaction has ended",
              "InstallRebooting" in _statuses(ctx), f"statuses={_statuses(ctx)}")


register(
    FaultSpec(
        name="new_session_refused_pending_update",
        description="Refuses a new session while a firmware update is pending.",
        expected_case="TC_L_12_CS",
        expected_check="L12: a second transaction starts while the update is pending",
        protocol="2.1",
    )
)


@_l(
    "TC_L_12_CS", "Table 199", "Secure Firmware Update - download scheduled during a transaction",
    "During a transaction the download is scheduled and runs once the transaction ends.",
    "L01.FR.01, L01.FR.06, L01.FR.07, L01.FR.10, L01.FR.20",
    ("the status notifications include DownloadScheduled", "no download starts before the transaction has ended",
     "the update completes once the transaction has ended"),
    _fault("TC_L_12_CS", "firmware_downloads_during_transaction", "Downloads and installs while the EV is charging.",
           "no download starts before the transaction has ended"),
    preconditions="State is EnergyTransferStarted",
)
async def tc_l_12_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_waits_for_transaction_download")
    await common.energy_transfer_started(ctx)
    await _run(ctx, ["DownloadScheduled"], label="L12")
    # Step 5 of the table: a second transaction, on the second connector, started while the
    # update is pending. The table's note is the point of the case - "It is allowed to start a
    # second transaction while there is a (scheduled) firmware update" - so a station that
    # refuses new sessions while an update is pending has to fail here.
    second = ctx.cp.cfg.connectors[1] if len(ctx.cp.cfg.connectors) > 1 else None
    if second is not None:
        events_before = len(common.tx_events(ctx))
        await ctx.cp.plug_in(*second)
        await ctx.cp.present_token(ctx.cp.cfg.valid_id_token, *second)
        # A fixed window, not wait_until: the check below is what has to report a station that
        # refuses the session, and a wait that gives up first would turn that into an error.
        await ctx.settle(1.0)
        started = [
            event
            for event in common.tx_events(ctx)[events_before:]
            if event.get("eventType") == "Started"
        ]
        second_transaction = (started[-1].get("transactionInfo") or {}).get("transactionId") if started else None
        ctx.check(
            "L12: a second transaction starts while the update is pending",
            bool(started),
            f"events={[(e.get('eventType'), (e.get('transactionInfo') or {}).get('transactionId')) for e in common.tx_events(ctx)[events_before:]]}",
            fr="Part 6 TC_L_12_CS, step 5 tool validation (Execute Reusable State EnergyTransferStarted "
            "for the configured second Connector; the step's note allows a second transaction while a "
            "firmware update is scheduled)",
        )
    await common.wait_until(lambda: "Downloading" in _statuses(ctx), FORBIDDEN_DEADLINE)
    ctx.check(
        "no download starts before the transaction has ended",
        "Downloading" not in _statuses(ctx),
        f"statuses={_statuses(ctx)}",
        fr="Part 6 (2.0.1) TC_L_12_CS, no download starts before the transaction has ended"
    )
    await common.stop_authorized(ctx)
    if second is not None and second_transaction is not None:
        # Step 7: the second transaction ends too, and only then does the download proceed. A
        # CSMS-requested stop, not a local one: these tables configure the stop point that makes
        # a local token stop end a session, and the second session has to end by the same route.
        await ctx.csms.call("RequestStopTransaction", {"transactionId": second_transaction})
        await ctx.cp.unplug(*second)
        await ctx.settle(0.5)
    await common.wait_until(
        lambda: _has_in_order(_statuses(ctx), ["DownloadScheduled", "Downloading", "Downloaded",
                                               "SignatureVerified", "Installing", "InstallRebooting"]),
        FIRMWARE_DEADLINE,
    )
    ctx.check(
        "L12: the update completes once the transaction has ended",
        _has_in_order(_statuses(ctx), ["DownloadScheduled", "Downloading", "Downloaded", "SignatureVerified", "Installing", "InstallRebooting"]),
        f"statuses={_statuses(ctx)}",
        fr="Part 6 (2.0.1) TC_L_12_CS, the update completes once the transaction has ended"
    )
    # Edition 3's Table 199 names both in its tool validations, so they are not Edition 4
    # additions on this path: only the Unavailable bullet is.
    await _check_install_completed(ctx, "L12")
    await _check_firmware_updated(ctx, "L12")
    if common.edition_at_least(ctx, 4):
        await _check_unavailable_before_install(ctx, "L12")


@_l(
    "TC_L_13_CS", "Table 200", "Secure Firmware Update - connector made unavailable during a transaction",
    "The station may take the connector out of service before the update.",
    "L01.FR.01, L01.FR.06, L01.FR.07, L01.FR.10, L01.FR.20",
    ("the status notifications include DownloadScheduled", "the connectors report Unavailable during the update"),
    _fault("TC_L_13_CS", "firmware_no_unavailable", "Keeps the connector Available while it installs firmware.",
           "the connectors report Unavailable during the update"),
    preconditions="State is EnergyTransferStarted",
)
async def tc_l_13_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_waits_for_transaction_download")
    _force(ctx, "firmware_marks_unavailable")
    await common.energy_transfer_started(ctx)
    await _run(ctx, ["DownloadScheduled"], label="L13")
    statuses = [f.payload.get("connectorStatus") for f in ctx.cp_calls("StatusNotification")]
    ctx.check("the connectors report Unavailable during the update", "Unavailable" in statuses, f"statuses={statuses}",
        fr="Part 6 (2.0.1) TC_L_13_CS, the connectors report Unavailable during the update"
    )
    await common.stop_authorized(ctx)
    await common.wait_until(
        lambda: "InstallRebooting" in _statuses(ctx) or "Installed" in _statuses(ctx), FIRMWARE_DEADLINE
    )
    if not common.edition_at_least(ctx, 4):
        ctx.check("the update completes once the transaction has ended", "InstallRebooting" in _statuses(ctx), f"statuses={_statuses(ctx)}",
            fr="Part 6 (2.0.1) TC_L_13_CS, the update completes once the transaction has ended"
        )
    else:
        # Edition 4 drops the InstallRebooting and BootNotification reason FirmwareUpdate bullets
        # Edition 3 required, so the completion is Installing then Installed with the
        # FirmwareUpdated event; it also adds step 14: once the transaction has ended every
        # connector reports Unavailable, through a StatusNotification or a NotifyEvent.
        statuses = _statuses(ctx)
        ctx.check(
            "L13: the update completes once the transaction has ended",
            "Installing" in statuses or "Installed" in statuses,
            f"statuses={statuses}",
            fr="Part 6 (2.0.1) TC_L_13_CS, the update completes once the transaction has ended"
        )
        unavailable = [
            (frame.payload or {}).get("connectorStatus")
            for frame in ctx.cp_calls("StatusNotification")
        ]
        notify_unavailable = [
            data
            for frame in ctx.cp_calls("NotifyEvent")
            for data in (frame.payload or {}).get("eventData") or []
            if (data.get("component") or {}).get("name") == "Connector"
            and (data.get("variable") or {}).get("name") == "AvailabilityState"
            and data.get("actualValue") == "Unavailable"
        ]
        ctx.check(
            "L13: every connector reports Unavailable after the transaction, by StatusNotification or NotifyEvent",
            unavailable.count("Unavailable") >= len(ctx.cp.cfg.connectors) or bool(notify_unavailable),
            f"statuses={unavailable} notifyEvents={len(notify_unavailable)}",
            fr="Part 6 (2.0.1) TC_L_13_CS, every connector reports Unavailable after the transaction, by StatusNotification or NotifyEvent"
        )
        await _check_edition4_install(ctx, "L13")
        await _check_firmware_updated(ctx, "L13")


@_l(
    "TC_L_14_CS", "Table 201", "Secure Firmware Update - install scheduled during a transaction",
    "During a transaction the download runs and the install waits: InstallScheduled then Installing.",
    "L01.FR.01, L01.FR.06, L01.FR.07, L01.FR.10, L01.FR.20",
    ("the status notifications include InstallScheduled before Installing",
     "no install starts before the transaction has ended", "the update completes after the transaction"),
    _fault("TC_L_14_CS", "firmware_installs_during_transaction", "Installs the firmware while the EV is charging.",
           "no install starts before the transaction has ended"),
    preconditions="State is EnergyTransferStarted",
)
async def tc_l_14_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_waits_for_transaction_install")
    await common.energy_transfer_started(ctx)
    await _run(ctx, ["Downloading", "Downloaded", "SignatureVerified", "InstallScheduled"], label="L14")
    # Step 5 of this table too: a second transaction on the second connector while the update is
    # pending, and the note that it is allowed.
    second = ctx.cp.cfg.connectors[1] if len(ctx.cp.cfg.connectors) > 1 else None
    if second is not None:
        events_before = len(common.tx_events(ctx))
        await ctx.cp.plug_in(*second)
        await ctx.cp.present_token(ctx.cp.cfg.valid_id_token, *second)
        # A fixed window, not wait_until: the check below is what has to report a station that
        # refuses the session, and a wait that gives up first would turn that into an error.
        await ctx.settle(1.0)
        started = [
            event
            for event in common.tx_events(ctx)[events_before:]
            if event.get("eventType") == "Started"
        ]
        second_transaction = (started[-1].get("transactionInfo") or {}).get("transactionId") if started else None
        ctx.check(
            "L14: a second transaction starts while the update is pending",
            bool(started),
            f"events={[(e.get('eventType'), (e.get('transactionInfo') or {}).get('transactionId')) for e in common.tx_events(ctx)[events_before:]]}",
            fr="Part 6 TC_L_14_CS, step 5 tool validation (Execute Reusable State EnergyTransferStarted "
            "for the configured second Connector; the step's note allows a second transaction while a "
            "firmware update is scheduled)",
        )
    await common.wait_until(lambda: "Installing" in _statuses(ctx), FORBIDDEN_DEADLINE)
    ctx.check(
        "no install starts before the transaction has ended",
        "Installing" not in _statuses(ctx),
        f"statuses={_statuses(ctx)}",
        fr="Part 6 (2.0.1) TC_L_14_CS, no install starts before the transaction has ended"
    )
    await common.stop_authorized(ctx)
    if second is not None and second_transaction is not None:
        # Step 7 of this table: the second transaction ends too, and the install proceeds only
        # after both have ended. A CSMS-requested stop, not a local one: the case has already
        # asserted that the station accepts the session, and the table's step 7 stops the
        # transaction, so it is stopped by the route the CSMS owns.
        await ctx.csms.call("RequestStopTransaction", {"transactionId": second_transaction})
        await ctx.cp.unplug(*second)
        await ctx.settle(0.5)
    await common.wait_until(lambda: "InstallRebooting" in _statuses(ctx), FIRMWARE_DEADLINE)
    ctx.check("the update completes after the transaction", "InstallRebooting" in _statuses(ctx), f"statuses={_statuses(ctx)}",
        fr="Part 6 (2.0.1) TC_L_14_CS, the update completes after the transaction"
    )
    if common.edition_at_least(ctx, 4):
        # Edition 4 allows either schedule at step 9 (InstallScheduled when the install
        # has to wait, Installing when it does not), and requires the connector
        # Unavailable, Installed after the reboot and the FirmwareUpdated event.
        statuses = _statuses(ctx)
        ctx.check(
            "L14: the install phase is reported as InstallScheduled or Installing",
            "InstallScheduled" in statuses or "Installing" in statuses,
            f"statuses={statuses}",
            fr="Part 6 (2.0.1) TC_L_14_CS, the install phase is reported as InstallScheduled or Installing"
        )
        await _check_unavailable_before_install(ctx, "L14")

    # Edition 3's Table 201 names Installed and FirmwareUpdated in its tool validations, so
    # the install completing is asserted under both documents; only the Unavailable bullet
    # above is Edition 4's.
    await _check_install_completed(ctx, "L14")
    await _check_firmware_updated(ctx, "L14")


@_l(
    "TC_L_15_CS", "Table 202", "Secure Firmware Update - unavailable and install scheduled during a transaction",
    "The station can take the connector out of service, then schedule the install.",
    "L01.FR.01, L01.FR.06, L01.FR.07, L01.FR.10, L01.FR.20",
    ("the connectors report Unavailable",
     "the install phase is reported and the update completes once the transaction has ended"),
    _fault("TC_L_15_CS", "firmware_unavailable_and_schedule_lost", "Loses the Unavailable report or the scheduled install.",
           "the connectors report Unavailable"),
    preconditions="State is EnergyTransferStarted",
)
async def tc_l_15_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_waits_for_transaction_install")
    _force(ctx, "firmware_marks_unavailable")
    await common.energy_transfer_started(ctx)
    await _run(ctx, ["Downloading", "Downloaded", "SignatureVerified", "InstallScheduled"], label="L15")
    statuses = [f.payload.get("connectorStatus") for f in ctx.cp_calls("StatusNotification")]
    ctx.check("the connectors report Unavailable", "Unavailable" in statuses, f"statuses={statuses}",
        fr="Part 6 (2.0.1) TC_L_15_CS, the connectors report Unavailable"
    )
    # The rest of the table is not an Edition 4 addition. Part 6 Edition 2 (2025-12-03)
    # TC_L_15_CS carries steps 11 to 19: the connectors set Unavailable, the transaction
    # ended (step 13, reusable state ParkingBayUnoccupied), Installing (step 17) and the
    # firmware activated after the reboot. The 2.0.1 document of 2023-06-30 carries the
    # same tail at its steps 16 to 24, ending in a FirmwareStatusNotification and a
    # SecurityEventNotification type FirmwareUpdated. Gating this on part6_edition >= 4
    # compared a 2.0.1 edition number against a 2.1 case, so under the 2.1 document the
    # case stopped at InstallScheduled and asserted the first half of its table.
    flow = _statuses(ctx)
    ctx.check(
        "L15: the install phase is reported as InstallScheduled or Installing",
        "InstallScheduled" in flow or "Installing" in flow,
        f"statuses={flow}",
        fr="Part 6 (2.0.1) TC_L_15_CS, the install phase is reported as InstallScheduled or Installing"
    )
    await common.stop_authorized(ctx)
    await common.wait_until(lambda: "Installed" in _statuses(ctx), FIRMWARE_DEADLINE)
    await _check_edition4_install(ctx, "L15")
    await _check_firmware_updated(ctx, "L15")


@_l(
    "TC_L_16_CS", "Table 203", "Secure Firmware Update - Able to update firmware with ongoing transaction",
    "A station that can update without a reboot ends at Installed.",
    "L01.FR.01, L01.FR.06, L01.FR.10, L01.FR.20",
    ("the status notifications end with Installed", "no InstallRebooting is reported"),
    _fault("TC_L_16_CS", "firmware_reboots_when_it_should_not", "Reboots although it can install without one.",
           "the status notifications end with Installed"),
    preconditions="State is EnergyTransferStarted",
)
async def tc_l_16_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    _force(ctx, "firmware_no_reboot")
    await common.energy_transfer_started(ctx)
    response = await _update(ctx)
    if await _refused(ctx, response, "L16"):
        return
    # Wait for the flow to end, not for the end this case wants: a station that reboots when
    # it should not reaches InstallRebooting, and waiting for Installed would then sit out the
    # whole deadline and still pass a station that reports Installed after the reboot.
    await common.wait_until(
        lambda: any(s in ("Installed", "InstallRebooting") for s in _statuses(ctx)), FIRMWARE_DEADLINE
    )
    ctx.check_equal("the status notifications end with Installed", _statuses(ctx)[-1] if _statuses(ctx) else None, "Installed",
        fr="Part 6 (2.0.1) TC_L_16_CS, the status notifications end with Installed"
    )
    ctx.check("no InstallRebooting is reported", "InstallRebooting" not in _statuses(ctx), f"statuses={_statuses(ctx)}",
        fr="Part 6 (2.0.1) TC_L_16_CS, no InstallRebooting is reported"
    )
    # Installing and Installed are in Edition 3's Table 203 too - step 9 Installing, step 11
    # Installed - so the order is asserted under both documents. Only the FirmwareUpdated
    # security event is Edition 4's: Edition 3's table names no security event on this path.
    statuses = _statuses(ctx)
    ctx.check(
        "L16: the install is reported as Installing before Installed",
        _has_in_order(statuses, ["Installing", "Installed"]),
        f"statuses={statuses}",
        fr="Part 6 Table 203 (2023-06-30), step 9 Installing and step 11 Installed",
    )
    if common.edition_at_least(ctx, 4):
        # Edition 4 closes the flow with a FirmwareUpdated security event at step 14.
        await _check_firmware_updated(ctx, "L16")


@_l(
    "TC_L_18_CS", "Table 204", "Secure Firmware Update - Missing firmware signing certificate and signature",
    "An update without a signing certificate and signature is refused.",
    "",
    ("UpdateFirmwareResponse status is Rejected or InvalidCertificate",),
    _fault("TC_L_18_CS", "firmware_accepts_missing_signature", "Accepts an update with no signing certificate and no signature.",
           "UpdateFirmwareResponse status is Rejected or InvalidCertificate"),
)
async def tc_l_18_cs(ctx: CaseContext) -> None:
    await common.booted(ctx)
    response = await ctx.send(
        "UpdateFirmware",
        {"requestId": 3, "firmware": {"location": ctx.cp.cfg.firmware_location, "retrieveDateTime": "2026-01-01T00:00:00Z"}},
    )
    ctx.check_in("UpdateFirmwareResponse status is Rejected or InvalidCertificate", response.get("status"),
                 ("Rejected", "InvalidCertificate"),
        fr="Part 6 (2.0.1) TC_L_18_CS, UpdateFirmwareResponse status is Rejected or InvalidCertificate"
    )
