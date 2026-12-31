"""The suite's own measuring instruments, and the failure that says one of them broke.

A conformance run drives instruments of its own: the mock CSMS it judges the station with, the
schema store it holds payloads to, the certificate issuer, the OCMF verifier. When one of them
raises, the case measured nothing about the device. That is not a finding about the device, and
it is not the "error" the report uses for a case that raised inside its own code: it is the tool
failing to measure, and the reader has to be told which instrument and which action, because the
fix is on our side and the run has to be repeated.

Nothing under ``cases/``, ``cases16/`` or ``cases21/`` raises this. A case that raises while it
asserts is a finding about the device or a defect in the case; only the runner's own machinery
raises here, which is what ``tests/test_instrument.py`` holds.
"""

from __future__ import annotations


class InstrumentFailure(RuntimeError):
    """One of the suite's own instruments failed, so a case measured nothing about the device.

    ``instrument`` names the thing that broke ("the suite's own CSMS", "the schema store") and
    ``action`` names what it was doing when it broke, because "a case errored" sends the reader
    to the station's logs and this sends them to ours.
    """

    def __init__(self, instrument: str, action: str, detail: str = "") -> None:
        self.instrument = instrument
        self.action = action
        self.detail = detail
        message = f"{instrument} failed while {action}"
        if detail:
            message += f": {detail}"
        super().__init__(message)

    def as_dict(self) -> dict:
        return {"instrument": self.instrument, "action": self.action, "detail": self.detail}
