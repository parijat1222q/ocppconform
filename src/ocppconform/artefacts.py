"""Which printing each artefact was read from, declared by the artefact itself.

Every JSON artefact in this package that carries case ids was transcribed from one printing of
one document. The printing is part of the artefact, not something a list in a test knows: a file
that declares nothing cannot say which document it is about, and a file that declares a printing
``document_sources.json`` does not hold is claiming a source we cannot show.

Two shapes are accepted, because the artefacts already come in two: an object carrying
``document`` (one printing) or ``documents`` (a comparison of more than one), and a bare list,
which is treated as carrying no declaration at all and therefore fails the gate.
"""

from __future__ import annotations

from pathlib import Path

FIELDS = ("document", "protocol", "part", "printing", "pages", "held")


def rows(data):
    """The case rows of an artefact, whatever shape the file has.

    Only dict rows count: a bare list of requirement ids or of strings carries no case rows, and
    treating it as one would ask a requirements list to declare a printing it does not have.
    """
    if isinstance(data, dict):
        for key in ("cases", "rows"):
            found = data.get(key)
            if isinstance(found, list) and any(isinstance(row, dict) for row in found):
                return found
        return []
    if isinstance(data, list):
        return data if any(isinstance(row, dict) for row in data) else []
    return []


def declarations(data) -> list[dict]:
    """The printing declarations an artefact carries, if any.

    A file may carry one declaration (``document``), several (``documents``, for an artefact that
    compares printings), or the declaration fields at the top level beside a prose ``document``
    string, which is how the profile matrices were written before this gate existed.
    """
    if not isinstance(data, dict):
        return []
    if isinstance(data.get("document"), dict):
        return [data["document"]]
    if isinstance(data.get("documents"), list):
        return [one for one in data["documents"] if isinstance(one, dict)]
    if "printing" in data:
        return [
            {
                "document": data.get("document"),
                "protocol": data.get("protocol"),
                "part": data.get("part"),
                "printing": data.get("printing"),
                "pages": data.get("pages"),
                "held": data.get("held"),
            }
        ]
    return []


def missing_fields(declaration: dict) -> list[str]:
    """The fields a declaration has to carry to be checkable."""
    return [name for name in FIELDS if name not in declaration]


def known_printings(sources_path: Path) -> set[tuple[str, str, str]]:
    """(protocol, part, printing) for every printing ``document_sources.json`` records."""
    import json

    data = json.loads(Path(sources_path).read_text(encoding="utf-8"))
    return {
        (str(entry.get("protocol")), str(entry.get("part")), str(entry.get("printing")))
        for entry in data.get("documents") or []
    }


def unresolved(data, sources_path: Path) -> list[dict]:
    """Declarations that do not resolve to a printing we hold, with the reason.

    Empty means every declaration in this artefact names a printing in ``document_sources.json``.
    An artefact with no declaration at all is reported as one unresolved entry, not as silence.
    """
    found = declarations(data)
    if not found:
        return [{"reason": "no printing declared"}]
    known = known_printings(sources_path)
    problems = []
    for declaration in found:
        absent = missing_fields(declaration)
        if absent:
            problems.append({"reason": f"declaration missing {absent}", "document": declaration})
            continue
        key = (
            str(declaration.get("protocol")),
            str(declaration.get("part")),
            str(declaration.get("printing")),
        )
        if key not in known:
            problems.append(
                {"reason": "printing is not in document_sources.json", "printing": list(key)}
            )
    return problems
