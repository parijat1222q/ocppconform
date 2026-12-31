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


#: Modules that are the suite's measuring instruments rather than cases. A raise whose innermost
#: frame belongs to one of them is our tool failing, whatever the case was doing when it happened:
#: the 2.1 and 1.6 cases call their schema checkers themselves, so the runner cannot see the call
#: and has to judge the exception by where it came from.
INSTRUMENT_MODULES = {
    "ocppconform.payload_checks": "the schema store",
    "ocppconform.cases21._schema_checks": "the 2.1 schema checker",
    "ocppconform.cases16.schema_checks": "the 1.6 schema checker",
    "ocppconform.schema": "the schema store",
    "ocppconform.ocmf": "the OCMF verifier",
    "ocppconform.certissue": "the certificate issuer",
}


#: What each instrument function was doing, in words a reader can act on. A private function name
#: in a client-facing sentence says nothing; "checking the payloads" says what broke.
ACTION_WORDS = {
    "check_payloads": "checking the payloads",
    "check_station_payloads": "checking the payloads",
    "check_csms_payloads": "checking the payloads",
    "_violations": "checking the payloads",
    "violations": "checking the payloads",
    "_message_name": "reading the message names",
}


def instrument_of(exc: BaseException, case: str = "") -> InstrumentFailure | None:
    """The instrument failure an exception is, when it came out of one of our instruments.

    Judged by the innermost frame that belongs to an instrument, not by any frame: a case that
    calls a checker and then fails its own assertion is the case's problem, while an exception
    whose origin is the checker itself is ours. Returns None for anything else, which the caller
    treats as it did before.
    """
    traceback = exc.__traceback__
    origin = None
    function = ""
    while traceback is not None:
        module = traceback.tb_frame.f_globals.get("__name__", "")
        if module in INSTRUMENT_MODULES:
            origin = module
            function = traceback.tb_frame.f_code.co_name
        traceback = traceback.tb_next
    if origin is None:
        return None
    doing = ACTION_WORDS.get(function, function or "measuring")
    action = f"{doing} of {case}" if case else doing
    return InstrumentFailure(INSTRUMENT_MODULES[origin], action, f"{type(exc).__name__}: {exc}")
