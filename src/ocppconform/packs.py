"""Case packs: cases that live outside this repository.

Some case sets cannot ship with this suite. The 2.1 cases derived from IEC 63584-210 are
one: that document is a paid standard and this tree is Apache-2.0, so none of its text may
enter the repository. A pack is how such a set runs anyway. A pack is a directory with a
``pack.json`` manifest and the Python modules the manifest names; those modules register
cases through the same ``case21(...)`` decorator the built-in cases use, so a pack case is
an ordinary case with the same context, checks and report.

Nothing here knows what a pack contains, and nothing here reads or validates case text. The
loader reads a manifest, imports what it names, and remembers what it loaded so a report can
say which packs were in the run. With no pack configured the suite is exactly what it was.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .case import Case

#: The manifest every pack directory must contain.
MANIFEST = "pack.json"

#: The environment variable that adds packs without touching the configuration file.
ENV = "OCPPCONFORM_CASE_PACKS"

#: Protocols a pack may add cases to.
PROTOCOLS = ("2.0.1", "2.1", "1.6")


class PackError(RuntimeError):
    """A pack that cannot be loaded, named so the run can say which one and why."""

    def __init__(self, path: str, reason: str) -> None:
        super().__init__(f"{path}: {reason}")
        self.path = path
        self.reason = reason


@dataclass
class Pack:
    """One loaded pack, as the manifest describes it."""

    name: str
    path: Path
    protocol: str
    part6_edition: int | None
    modules: list[str]
    cases: list[str]


_configured: list[str] = []
_loaded: list[Pack] = []
_is_loaded = False


def configure(paths: list[str] | None = None) -> None:
    """Set the packs for this process, from the configuration file and the command line.

    ``OCPPCONFORM_CASE_PACKS`` is read here as well, so a run can add a pack without a
    configuration file. Configuring a different set reloads; configuring the same set twice
    does nothing, which keeps a repeated ``register_all()`` from importing a pack twice.
    """
    global _configured, _is_loaded
    wanted = list(paths or [])
    from_env = [part for part in (os.environ.get(ENV) or "").split(os.pathsep) if part]
    merged = [*from_env, *wanted]
    if merged != _configured:
        _configured = merged
        _is_loaded = False


def paths() -> list[str]:
    return list(_configured)


def reset() -> None:
    """Forget the configured and loaded packs.

    For tests, and for a caller that wants the built-in suite back after a pack: the cases a
    pack registered stay in the registry (a module is imported once), so resetting the
    loader is not the same as unloading cases.
    """
    global _configured, _is_loaded
    _configured = []
    _loaded.clear()
    _is_loaded = False


def loaded() -> list[dict[str, Any]]:
    """What this run loaded, for the report: a report must never imply the whole set."""
    _ensure_loaded()
    return [
        {
            "name": pack.name,
            "path": str(pack.path),
            "protocol": pack.protocol,
            "part6_edition": pack.part6_edition,
            "cases": list(pack.cases),
        }
        for pack in _loaded
    ]


def cases() -> list[Case]:
    """The cases the configured packs registered, in load order."""
    _ensure_loaded()
    from . import cases21

    mine: set[str] = {case_id for pack in _loaded for case_id in pack.cases}
    return [case for case in cases21.all_cases21() if case.id in mine]


def load() -> None:
    """Import every configured pack. Called before the case lists are read."""
    _ensure_loaded()


def _ensure_loaded() -> None:
    global _is_loaded
    if _is_loaded:
        return
    _loaded.clear()
    for entry in _configured:
        _loaded.append(_load_one(Path(entry)))
    _is_loaded = True


def _read_manifest(directory: Path) -> dict[str, Any]:
    manifest = directory / MANIFEST
    if not directory.is_dir():
        raise PackError(str(directory), "not a directory")
    if not manifest.is_file():
        raise PackError(str(directory), f"no {MANIFEST} in it")
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PackError(str(manifest), f"not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise PackError(str(manifest), "the manifest has to be a JSON object")
    return data


def _load_one(directory: Path) -> Pack:
    data = _read_manifest(directory)
    name = str(data.get("name") or "").strip()
    if not name:
        raise PackError(str(directory), "the manifest has no name")
    protocol = str(data.get("protocol") or "").strip()
    if protocol not in PROTOCOLS:
        raise PackError(str(directory), f"protocol {protocol!r} is not one of {', '.join(PROTOCOLS)}")
    edition = data.get("part6_edition")
    if edition is not None and not isinstance(edition, int):
        raise PackError(str(directory), "part6_edition has to be a number when it is given")
    modules = data.get("modules")
    if not isinstance(modules, list) or not modules or not all(isinstance(m, str) for m in modules):
        raise PackError(str(directory), "modules has to be a non-empty list of file names")

    before = _registered_ids()
    for index, module_name in enumerate(modules):
        module_file = directory / module_name
        if not module_file.is_file():
            raise PackError(str(directory), f"module {module_name} is named but missing")
        # A unique module name per pack and file: two packs may each have a cases.py, and
        # neither may shadow the other or the package's own modules.
        unique = f"_ocppconform_pack_{abs(hash((str(directory), module_name)))}"
        spec = importlib.util.spec_from_file_location(unique, module_file)
        if spec is None or spec.loader is None:
            raise PackError(str(module_file), "cannot be imported as a module")
        module = importlib.util.module_from_spec(spec)
        sys.modules[unique] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001 - the reason is the point of the message
            raise PackError(
                str(module_file), f"failed to import: {type(exc).__name__}: {exc}"
            ) from None
    added = sorted(_registered_ids() - before)
    if not added:
        raise PackError(str(directory), "it registered no cases")
    return Pack(
        name=name,
        path=directory,
        protocol=protocol,
        part6_edition=edition,
        modules=list(modules),
        cases=added,
    )


def _registered_ids() -> set[str]:
    from . import cases21

    return {case.id for case in cases21.all_cases21()}
