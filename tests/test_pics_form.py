"""The PICS reader against a workbook built from the shape it documents.

There was no test that read a spreadsheet at all: the reader was exercised only by hand, and a
hand-built workbook is how a wrong column silently became "this is not a PICS workbook". This
builds a minimal one in the test (zipfile and shared strings, the same parts a real .xlsx has) and
checks the reader and the selection rule against it.
"""

import html
import pathlib
import tempfile
import unittest
import zipfile


def _workbook(path: pathlib.Path, sheets: dict[str, list[list[str]]]) -> None:
    strings: list[str] = []

    def sid(text: str) -> int:
        strings.append(text)
        return len(strings) - 1

    parts = []
    for index, (name, rows) in enumerate(sheets.items(), 1):
        cells = []
        for r, row in enumerate(rows, 1):
            line = "".join(
                f'<c r="{chr(65 + c)}{r}" t="s"><v>{sid(str(v))}</v></c>' for c, v in enumerate(row)
            )
            cells.append(f'<row r="{r}">{line}</row>')
        parts.append((index, name, "".join(cells)))
    shared = "".join(f"<si><t>{html.escape(s)}</t></si>" for s in strings)
    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.spreadsheetml.worksheet+xml"/>'
        for i, _, _ in parts
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sharedStrings+xml"/>' + overrides + "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + "".join(f'<sheet name="{html.escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, n, _ in parts)
            + "</sheets></workbook>",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships">'
            + "".join(
                f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                f'relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                for i, _, _ in parts
            )
            + "</Relationships>",
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            + shared + "</sst>",
        )
        for i, _, data in parts:
            archive.writestr(
                f"xl/worksheets/sheet{i}.xml",
                '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/'
                'main"><sheetData>' + data + "</sheetData></worksheet>",
            )


class PicsFormTest(unittest.TestCase):
    def test_the_reader_and_the_selection_rule_agree_on_a_minimal_workbook(self):
        from ocppconform import pics_form

        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "pics.xlsx"
            _workbook(path, {
                "Profile selection": [
                    ["Certification profile", "Supported"],
                    ["Core", "Yes"],
                ],
                "Charging Station Testcases": [
                    ["Testcase", "Certification profile", "Mandatory", "Feature ID", "Perform test"],
                    ["TC_A_01_CS", "Core", "Yes", "", "Yes"],
                ],
            })
            sheets = pics_form.read_workbook(path)
            self.assertEqual(sorted(sheets), ["Charging Station Testcases", "Profile selection"])
            self.assertEqual(sheets["Profile selection"][1], ["Core", "Yes"])
            selection = pics_form.select(sheets)
            # The row is read: it is either selected or undecided, never silently dropped.
            self.assertIn(
                "TC_A_01_CS",
                set(selection.selected) | set(selection.not_selected) | set(selection.undecided),
            )
