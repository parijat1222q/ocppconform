"""Read the Open Charge Alliance PICS spreadsheet and run its own case selection.

The PICS is an Excel workbook, and this module reads it without a dependency: an xlsx
is a zip of XML, so the cells are parsed directly. What it produces is the list of test
cases the form itself says will be performed for the declaration it holds - the same
selection the lab makes from the same form - so a run can be scoped to exactly that list
instead of to a profile guess.

The form's own rule, read from the "Charging Station Testcases" sheet:

    a case is performed when its Certification Profile is declared supported, and
    either it is a mandatory test for a mandatory feature, or the expression in its
    Feature ID column evaluates true against the declaration's answers.

Those expressions are a small language over the form's own identifiers:
``C-61 OR Advanced Security``, ``Not C-56``, ``HFS-8 > 1``,
``NOT AQ-2 and (C-30 or C-31 or C-32)``, with parentheses, AND/OR/NOT and comparisons.
"""

from __future__ import annotations

import datetime
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _column_index(reference: str) -> int:
    """'C12' -> 2 (zero based), the column of a cell reference."""
    letters = re.match(r"([A-Z]+)", reference or "")
    if not letters:
        return 0
    index = 0
    for char in letters.group(1):
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def read_workbook(path: str | Path) -> dict[str, list[list[str]]]:
    """Every sheet of an xlsx as rows of cell text, keyed by sheet name."""
    sheets: dict[str, list[list[str]]] = {}
    with zipfile.ZipFile(path) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("m:si", _NS):
                shared.append("".join(node.text or "" for node in item.iter(f"{{{_NS['m']}}}t")))
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        relationships = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {
            rel.get("Id"): rel.get("Target") for rel in relationships
        }
        for sheet in workbook.findall("m:sheets/m:sheet", _NS):
            name = sheet.get("name") or ""
            rel_id = sheet.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            ) or sheet.get("id")
            target = targets.get(rel_id, "")
            if not target:
                continue
            member = target.lstrip("/")
            if not member.startswith("xl/"):
                member = "xl/" + member
            if member not in archive.namelist():
                continue
            root = ElementTree.fromstring(archive.read(member))
            rows: list[list[str]] = []
            for row in root.findall("m:sheetData/m:row", _NS):
                cells: dict[int, str] = {}
                for cell in row.findall("m:c", _NS):
                    kind = cell.get("t")
                    value = cell.find("m:v", _NS)
                    inline = cell.find("m:is", _NS)
                    if kind == "s" and value is not None and value.text is not None:
                        position = int(value.text)
                        text = shared[position] if position < len(shared) else ""
                    elif kind == "inlineStr" and inline is not None:
                        text = "".join(node.text or "" for node in inline.iter(f"{{{_NS['m']}}}t"))
                    elif value is not None:
                        text = value.text or ""
                    else:
                        text = ""
                    cells[_column_index(cell.get("r") or "")] = text
                width = max(cells) + 1 if cells else 0
                rows.append([cells.get(index, "") for index in range(width)])
            sheets[name] = rows
    return sheets


def _find_columns(rows: list[list[str]], wanted: dict[str, list[str]]) -> dict[str, int] | None:
    """Locate columns by header text; the form's sheets do not share a layout."""
    for row in rows[:12]:
        labels = [str(cell).strip().lower() for cell in row]
        found: dict[str, int] = {}
        for key, needles in wanted.items():
            for index, label in enumerate(labels):
                if any(needle in label for needle in needles):
                    found[key] = index
                    break
        if len(found) == len(wanted):
            return found
    return None


_EXCEL_EPOCH = datetime.date(1899, 12, 30)


def _as_date(value: str) -> str:
    """A form date as text: an Excel serial becomes an ISO date, anything else is left alone."""
    text = str(value or "").strip()
    if text.isdigit() and 20000 <= int(text) <= 80000:
        return (_EXCEL_EPOCH + datetime.timedelta(days=int(text))).isoformat()
    return text


def identity(sheets: dict[str, list[list[str]]]) -> dict[str, str]:
    """The workbook's own name for itself, from its Explanation sheet.

    A reader of the report has to be able to tell a current declaration from one written against a
    superseded PICS version or errata, the same way the report names the printing of every document
    it rests on. The workbook carries all of it on that one sheet.
    """
    wanted = {
        "pics version": "version",
        "date": "date",
        "ocpp spec version": "spec",
        "ocpp errata version": "errata",
        "pics id": "id",
    }
    found: dict[str, str] = {}
    for row in sheets.get("Explanation", []):
        for index, cell in enumerate(row):
            label = str(cell).strip().lower().rstrip(":")
            key = wanted.get(label)
            if not key or key in found:
                continue
            value = next((str(later).strip() for later in row[index + 1:] if str(later).strip()), "")
            if value:
                found[key] = _as_date(value) if key == "date" else value
    return found


def section_verdicts(sheets: dict[str, list[list[str]]]) -> dict[str, str]:
    """Each sheet's own VALID/INVALID check, which the form puts on its top row.

    The form's instruction is that every tab with a check shows a green VALID status before the
    workbook goes to a laboratory. Reading them individually is what lets a report say which part
    of a declaration is still unanswered instead of only that the whole thing is not valid.
    """
    verdicts: dict[str, str] = {}
    for name, rows in sheets.items():
        for row in rows[:3]:
            for cell in row:
                text = str(cell).strip().upper()
                if text in ("VALID", "INVALID"):
                    verdicts[name] = text
                    break
            if name in verdicts:
                break
    return verdicts


def approval(sheets: dict[str, list[list[str]]]) -> str | None:
    """The form's own verdict on whether this workbook is a completed declaration.

    The workbook states it in two places (the Statement of Approval sheet and the Optional
    features header): "... is currently: VALID" or "INVALID". Until it reads VALID the answers
    inside it are the template's defaults, not a vendor's declaration, and reading them as one
    would put words in a maker's mouth.
    """
    for rows in sheets.values():
        for row in rows:
            for index, cell in enumerate(row):
                text = str(cell).strip().lower().rstrip(":")
                if not text.endswith("is currently"):
                    continue
                for later in row[index + 1:]:
                    value = str(later).strip()
                    if value:
                        return value.upper()
    return None


def declaration(sheets: dict[str, list[list[str]]]) -> dict[str, object]:
    """The answers a filled-in PICS holds, keyed by the form's own identifiers."""
    table: dict[str, object] = {}
    rows = sheets.get("Profile selection", [])
    columns = _find_columns(rows, {"id": ["certification profile"], "answer": ["supported"]})
    if columns:
        for row in rows:
            ident = _cell(row, columns["id"])
            answer = _cell(row, columns["answer"])
            if ident and answer in ("Yes", "No"):
                table[ident] = answer == "Yes"
    rows = sheets.get("Optional features", [])
    columns = _find_columns(rows, {"id": ["id"], "answer": ["supported"]})
    if columns:
        for row in rows:
            ident = _cell(row, columns["id"])
            answer = _cell(row, columns["answer"])
            # The form's optional features are grouped by prefix: C- (core), DM- (device
            # model), UI-, LA- (local authorization), R- (reservation). All of them are
            # answered in this one sheet and all of them can appear in a case's expression.
            if ident and re.fullmatch(r"[A-Z]{1,3}-\d+(\.\d+)?", ident):
                table[ident] = (answer == "Yes") if answer in ("Yes", "No") else None
    rows = sheets.get("Additional questions", [])
    columns = _find_columns(rows, {"id": ["id"], "answer": ["answer"]})
    if columns:
        for row in rows:
            ident = _cell(row, columns["id"])
            answer = _cell(row, columns["answer"])
            if ident and re.fullmatch(r"AQ-\d+", ident):
                table[ident] = answer == "Yes"
    # A parent feature (C-06) is answered by its suboptions (C-06.1, C-06.2): the form's
    # own rule is that the parent is supported when at least one suboption is.
    parents = {
        key.split(".")[0]
        for key in list(table)
        if "." in key and key.split(".")[0] not in table
    }
    for parent in parents:
        children = [value for key, value in table.items() if key.startswith(parent + ".")]
        if any(value is True for value in children):
            table[parent] = True
        elif any(value is None for value in children):
            table[parent] = None
        else:
            table[parent] = False
    for row in sheets.get("Hardware Feature set", []):
        label = str(row[1]).strip().lower() if len(row) > 1 else ""
        if label.startswith("product subtype"):
            value = next((str(cell).strip() for cell in row[2:] if str(cell).strip()), "")
            table["Product Subtype"] = value
        for index, cell in enumerate(row[:3]):
            text = str(cell).strip()
            if re.fullmatch(r"HFS-\d+", text):
                rest = [c for c in row[index + 1:] if str(c).strip()]
                table[text] = rest[1] if len(rest) > 1 else None
                break
    return table


#: A device-model variable named in an optional feature's text, in parentheses: C-09 is
#: "Supported Transaction Start points (TxStartPoint)". The workbook declares the variable
#: the feature governs, not a component.variable pair, so this is the whole of the mapping:
#: no variable is mapped unless the form's own text names it.
_VARIABLE = re.compile(r"\(([A-Za-z][A-Za-z0-9]+)\)")


def variables(sheets: dict[str, list[list[str]]], table: dict[str, object]) -> dict[str, bool]:
    """The device-model variables the workbook declares, from its optional features.

    A variable named by two features (MasterPassGroupId is C-07 and C-08, with and without a
    UI) is supported when either answer is yes. A feature whose answer the form leaves to its
    suboptions is read after the parent rollup in :func:`declaration`, so a parent answered
    only by its children is resolved here rather than guessed.

    A variable the workbook never names is absent from this map on purpose: the run records it
    as inconclusive, not as unsupported, because the form never asked the question.
    """
    out: dict[str, bool] = {}
    parent_variable: dict[str, str] = {}
    rows = sheets.get("Optional features", [])
    columns = _find_columns(rows, {"id": ["id"], "name": ["core features", "features"], "answer": ["supported"]})
    if not columns:
        return out
    for row in rows:
        ident = _cell(row, columns["id"]).strip()
        if not re.fullmatch(r"[A-Z]{1,3}-\d+", ident):
            continue
        match = _VARIABLE.search(_cell(row, columns["name"]))
        if not match:
            continue
        value = table.get(ident)
        if value is None:
            # The form answers a grouped feature through its suboptions ("At least one of the
            # suboptions below is required"), so the parent is resolved from the children: any
            # child yes is a yes, every child no is a no, and a child the vendor left blank
            # keeps the answer unknown rather than turning it into a no.
            children = [answer for key, answer in table.items() if key.startswith(ident + ".")]
            if any(answer is True for answer in children):
                value = True
            elif children and all(answer is False for answer in children):
                value = False
            else:
                continue
        variable = match.group(1)
        out[variable] = bool(out.get(variable, False) or value is True)
        parent_variable[ident] = variable
    # A grouped feature answers each value of its variable separately: C-09.2 is "Start
    # transaction options - Authorized", which is what a case asking for TxStartPoint
    # 'Authorized' needs to know. The value is the text after the last " - ", which is the
    # form's own spelling of it.
    for row in rows:
        ident = _cell(row, columns["id"]).strip()
        if "." not in ident:
            continue
        parent, _, _child = ident.partition(".")
        variable = parent_variable.get(parent)
        answer = table.get(ident)
        if not variable or answer is None:
            continue
        value = _cell(row, columns["name"]).split(" - ")[-1].strip()
        if value:
            out[f"{variable}={value}"] = bool(answer)
    return out


def performance(sheets: dict[str, list[list[str]]]) -> dict[str, object]:
    """The declared performance values from the form's performance sheet.

    The form asks the vendor for a value per performance parameter, and the report has to put that
    value beside what the run measured. The sheet's name and its column labels are the only things
    this can key on, so a sheet that is missing, or present with labels this does not recognise,
    says so instead of returning an empty reading that looks like a vendor who declared nothing.
    """
    candidates = [name for name in sheets if "performance" in str(name).strip().lower()]
    if not candidates:
        return {
            "found": False,
            "sheet": None,
            "declared": {},
            "why_not": (
                "the workbook has no sheet whose name contains 'performance', so it declares no "
                "performance value to compare against"
            ),
        }
    sheet = candidates[0]
    rows = sheets[sheet]
    columns = _find_columns(
        rows,
        {
            "name": ["parameter", "name"],
            "value": ["declared", "value", "target", "limit", "required"],
        },
    )
    if not columns:
        return {
            "found": False,
            "sheet": sheet,
            "declared": {},
            "why_not": (
                f"the workbook's '{sheet}' sheet has no row that names a parameter column and a "
                "declared-value column, so no declared value could be read from it"
            ),
        }
    declared: dict[str, str] = {}
    for row in rows:
        name = _cell(row, columns["name"])
        value = _cell(row, columns["value"])
        if not name or not value:
            continue
        if name.strip().lower() in ("parameter", "name"):
            continue
        declared[name] = value
    if not declared:
        return {
            "found": False,
            "sheet": sheet,
            "declared": {},
            "why_not": (
                f"the workbook's '{sheet}' sheet has the columns but no filled-in row, so it "
                "declares no performance value"
            ),
        }
    return {"found": True, "sheet": sheet, "declared": declared, "why_not": None}


def _cell(row: list[str], index: int) -> str:
    return str(row[index]).strip() if index < len(row) else ""


def evaluate(expr: str, table: dict[str, object]) -> bool | None:
    """Evaluate a PICS Feature ID expression against a declaration.

    Returns None when the expression names something the declaration does not answer,
    which is different from false: an unanswered identifier must not silently become
    a "no" through a NOT.
    """
    text = str(expr).replace("\u00a0", " ").strip()
    # A subtype comparison names the answer in the expression itself:
    # NOT Product Subtype "Mode 1/2-only Charging Station".
    table = dict(table)
    for match in re.finditer(r'Product Subtype\s+"([^"]+)"', text):
        wanted = match.group(1)
        key = "SUBTYPE_" + re.sub(r"[^A-Za-z0-9]+", "_", wanted)
        declared = str(table.get("Product Subtype", "")).strip()
        table[key] = declared == wanted
        text = text.replace(match.group(0), key)
    placeholders: dict[str, str] = {}
    for index, key in enumerate(sorted(table, key=len, reverse=True)):
        if " " in key and key.lower() in text.lower():
            token = f"K{index}"
            placeholders[token] = key
            text = re.sub(re.escape(key), token, text, flags=re.I)
    text = re.sub(r"\b(AND|OR|NOT)\b", r" \1 ", text, flags=re.I)
    text = text.replace("(", " ( ").replace(")", " ) ")
    tokens = [token for token in text.split() if token]
    position = 0

    def peek() -> str | None:
        return tokens[position].upper() if position < len(tokens) else None

    def take() -> str:
        nonlocal position
        token = tokens[position]
        position += 1
        return token

    def lookup(token: str) -> object:
        if token in placeholders:
            return table[placeholders[token]]
        for key, value in table.items():
            if key.lower() == token.lower():
                return value
        return None

    def parse_or():
        left = parse_and()
        while peek() == "OR":
            take()
            right = parse_and()
            left = _or(left, right)
        return left

    def parse_and():
        left = parse_not()
        while peek() == "AND":
            take()
            right = parse_not()
            left = _and(left, right)
        return left

    def parse_not():
        if peek() == "NOT":
            take()
            inner = parse_not()
            return None if inner is None else (not bool(inner))
        return parse_atom()

    def parse_atom():
        if peek() == "(":
            take()
            value = parse_or()
            if peek() == ")":
                take()
            return value
        token = take()
        if peek() in (">", "<", ">=", "<=", "="):
            operator = take()
            right = take()
            left_value = lookup(token)
            try:
                left_number = float(str(left_value).strip())
                right_number = float(str(right).strip())
            except (TypeError, ValueError):
                return None
            return {
                ">": left_number > right_number,
                "<": left_number < right_number,
                ">=": left_number >= right_number,
                "<=": left_number <= right_number,
                "=": left_number == right_number,
            }[operator]
        value = lookup(token)
        return None if value is None else bool(value)

    try:
        return parse_or()
    except (IndexError, KeyError):
        return None


def _and(left, right):
    if left is False or right is False:
        return False
    if left is None or right is None:
        return None
    return True


def _or(left, right):
    if left is True or right is True:
        return True
    if left is None or right is None:
        return None
    return False


@dataclass
class Selection:
    """What one declaration selects, and how the reading compares with the form's own."""

    profile: str = ""
    selected: list[str] = field(default_factory=list)
    not_selected: list[str] = field(default_factory=list)
    undecided: list[str] = field(default_factory=list)
    #: Case ids where this reading and the form's own "Perform test" column disagree.
    disagreements: list[str] = field(default_factory=list)
    #: Cases whose Certification Profile is not declared, with the profile that gates them.
    gated_by_profile: dict[str, str] = field(default_factory=dict)
    #: Why each case is where it is, in one line, for the report and the command line.
    reasons: dict[str, str] = field(default_factory=dict)

    @property
    def agrees(self) -> bool:
        return not self.disagreements and not self.undecided


def select(sheets: dict[str, list[list[str]]]) -> Selection:
    """Run the form's selection rule over the declaration it holds."""
    table = declaration(sheets)
    rows = sheets.get("Charging Station Testcases", [])
    columns = _find_columns(
        rows,
        {
            "case": ["testcase"],
            "profile": ["certification profile"],
            "mandatory": ["mandatory"],
            "feature": ["feature id"],
            "perform": ["perform test"],
        },
    )
    result = Selection()
    if not columns:
        return result
    for row in rows:
        case_id = _cell(row, columns["case"])
        if not case_id.startswith("TC_"):
            continue
        profile = _cell(row, columns["profile"])
        mandatory = _cell(row, columns["mandatory"]).lower()
        feature = _cell(row, columns["feature"])
        form_says = _cell(row, columns["perform"]).strip().lower() in ("true", "1", "yes")
        profile_supported = table.get(profile)
        if profile and profile_supported is False:
            chosen: bool | None = False
            result.gated_by_profile[case_id] = profile
        elif feature:
            chosen = evaluate(feature, table)
        elif mandatory.startswith("mandatory test for a mandatory"):
            chosen = True
        else:
            chosen = None
        if chosen is None:
            result.undecided.append(case_id)
            result.reasons[case_id] = (
                f"undecided: {feature or mandatory} names something the declaration does not answer"
            )
            continue
        (result.selected if chosen else result.not_selected).append(case_id)
        if chosen:
            result.reasons[case_id] = (
                f"selected: mandatory for a mandatory feature of {profile}"
                if not feature
                else f"selected: {feature} holds for this declaration"
            )
        elif profile and profile_supported is False:
            result.reasons[case_id] = f"not selected: the {profile} profile is not declared"
        else:
            result.reasons[case_id] = f"not selected: {feature} does not hold for this declaration"
        if chosen != form_says:
            result.disagreements.append(case_id)
    result.profile = ", ".join(
        f"{name}={'yes' if value else 'no'}"
        for name, value in table.items()
        if name in ("Core", "Advanced Security", "Smart Charging", "ISO 15118 Support")
    )
    return result
