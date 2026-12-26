"""Which key signed a run's meter values, and whether the station registered it.

A per-record check proves a signed meter value was signed by *a* key: the signature is
verified against the public key the message itself carries. That is all one record can say,
and a station that signs with a throwaway key passes it. Binding is a fact about the run:

- every signed record in the run was signed by the same key, and
- that key is one the run was told to expect, from a register the station's key was recorded
  in out of band.

When no register is supplied the run says the key was not bound rather than passing quietly,
and a key that changes mid-run or is not in the register fails the check - which makes the
run untrusted, because its signed meter values are then not evidence about the station.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from . import x509


def fingerprint(spki: bytes) -> str:
    """A stable name for a public key: the SHA-256 of its SubjectPublicKeyInfo, in hex."""
    return hashlib.sha256(spki).hexdigest()


def keys_in_file(path: str | Path) -> list[bytes]:
    """The SubjectPublicKeyInfo of every key in a register file.

    A register is PEM: ``PUBLIC KEY`` blocks are taken as they are, and ``CERTIFICATE``
    blocks contribute the key inside them, because a station's key is usually known to a
    customer as a certificate rather than as a bare key.
    """
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = ""
    found: list[bytes] = []
    for label, der in x509.pem_blocks(text) if text else []:
        if label == "PUBLIC KEY":
            found.append(der)
        elif label == "CERTIFICATE":
            found.append(x509.parse_certificate(der).spki)
    if not found and raw[:1] == b"\x30":
        # A bare SubjectPublicKeyInfo, which is what a station's own key export usually is.
        found.append(raw)
    if not found:
        raise ValueError(f"{path}: no PUBLIC KEY or CERTIFICATE block and not a DER public key")
    return found


class KeyBinding:
    """The run's record of which key signed its meter values."""

    def __init__(self) -> None:
        #: How many verified signed records the run saw, and by which key.
        self.records = 0
        self.keys: dict[str, int] = {}
        #: The fingerprints the run was told to expect, and whether any register was given.
        self.register: list[str] = []
        self.register_supplied = False

    def reset(self) -> None:
        """Start a new run: forget the records, keep the register the run was given."""
        self.records = 0
        self.keys.clear()

    def configure(self, paths: list[str] | None) -> None:
        """Read the station key register: files of PEM public keys or certificates."""
        self.register = []
        self.register_supplied = False
        for path in paths or []:
            for spki in keys_in_file(path):
                self.register.append(fingerprint(spki))
        self.register_supplied = bool(self.register)

    def note(self, spki: bytes) -> None:
        """Record one verified signed meter value and the key that signed it."""
        self.records += 1
        key = fingerprint(spki)
        self.keys[key] = self.keys.get(key, 0) + 1

    def summary(self) -> dict[str, Any]:
        """What the run can say about the signing key, and what it cannot."""
        keys = sorted(self.keys)
        if self.records == 0:
            return {
                "verdict": "not-exercised",
                "records": 0,
                "keys": [],
                "register": list(self.register),
                "register_supplied": self.register_supplied,
                "detail": "no signed meter value was verified in this run",
            }
        same_key = len(keys) == 1
        detail: str
        if not same_key:
            verdict = "failed"
            detail = (
                f"{len(keys)} different keys signed the {self.records} signed meter value(s) in "
                "this run; a station signs with one key"
            )
        elif not self.register_supplied:
            verdict = "unbound"
            detail = (
                f"the {self.records} signed meter value(s) were all signed by key {keys[0][:16]}, "
                "and no station key register was supplied, so that key was not bound to the "
                "station: a station signing with a throwaway key would pass this run"
            )
        elif keys[0] not in self.register:
            verdict = "failed"
            detail = (
                f"the signing key {keys[0][:16]} is not in the station key register supplied "
                f"to this run ({len(self.register)} key(s))"
            )
        else:
            verdict = "bound"
            detail = (
                f"all {self.records} signed meter value(s) were signed by key {keys[0][:16]}, "
                "which is in the station key register"
            )
        return {
            "verdict": verdict,
            "records": self.records,
            "keys": keys,
            "register": list(self.register),
            "register_supplied": self.register_supplied,
            "same_key": same_key,
            "detail": detail,
        }


#: The run's binding, reset when a run starts and read when it ends.
BINDING = KeyBinding()


def reset() -> None:
    BINDING.reset()


def configure(paths: list[str] | None) -> None:
    BINDING.configure(paths)


def note(spki: bytes) -> None:
    BINDING.note(spki)


def summary() -> dict[str, Any]:
    return BINDING.summary()
