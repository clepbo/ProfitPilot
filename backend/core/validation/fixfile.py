"""The "rows to fix" workbook: every row that needs correction, with its
values, the problem cells highlighted and a note on each saying what's wrong
and how to fix it. Built from ValidationRun.fix_rows (engine.fix_rows()).

Every text cell quotes uploaded data, so it is formula-neutralised. The last
column holds a reference to the row in the person's file, so a corrected
copy can later be matched back to the rows it fixes.
"""

from __future__ import annotations

import datetime as dt
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.uploads.safety import neutralize_formula
from core.validation.mapping import REF_HEADER

PROBLEM = PatternFill("solid", fgColor="FFC7CE")
HEADER = PatternFill("solid", fgColor="E2EFDA")


def _cell(value: Any) -> Any:
    if isinstance(value, dict) and "date" in value:
        try:
            return dt.datetime.fromisoformat(str(value["date"]))
        except ValueError:
            return neutralize_formula(str(value["date"]))
    if isinstance(value, str):
        return neutralize_formula(value)
    return value


def _sheet_title(label: str, used: set[str]) -> str:
    base = "".join(c for c in label if c not in "[]:*?/\\")[:28] or "Rows"
    title, n = base, 2
    while title in used:
        title, n = f"{base} {n}", n + 1
    used.add(title)
    return title


def build(fix: dict[str, Any]) -> bytes:
    book = Workbook()
    guide = book.create_sheet("Read me")
    book.remove(book.worksheets[0])
    total, kept = int(fix.get("total", 0)), int(fix.get("kept", 0))
    lines = [
        "Rows to fix",
        "",
        f"{total:,} rows can't be used as they are. Each tab lists them for one kind of data.",
        "Red cells are the problem. Hover over one to see what's wrong and how to fix it.",
        "The first column says where the row is in your file.",
        "Fix the red cells here, save, and drop this file into the same upload under "
        "Add more files. We put the corrected rows in place of the old ones.",
        "Keep the tabs and their columns as they are, and don't delete the hidden last column.",
        "Or fix your own file and upload it again. Until then, reports leave these rows out.",
    ]
    if kept < total:
        lines.append(f"This file holds the first {kept:,} of them.")
    for line in lines:
        guide.append([line])
    guide["A1"].font = Font(bold=True, size=14)
    guide.column_dimensions["A"].width = 100

    used: set[str] = {guide.title}
    for table in fix.get("tables", []):
        fields = table["fields"]
        sheet = book.create_sheet(_sheet_title(table["label"], used))
        headers = ["Where in your file", *(f["label"] for f in fields), "What to fix"]
        sheet.append([*headers, REF_HEADER])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.fill = HEADER
        position = {f["key"]: i + 2 for i, f in enumerate(fields)}
        for number, row in enumerate(table["rows"], start=2):
            fixes = "; ".join(
                dict.fromkeys(f"{p['message']} {p['suggestion']}" for p in row["problems"])
            )
            sheet.append(
                [
                    neutralize_formula(f"{row['file_name']} / {row['sheet']}, row {row['row']}"),
                    *(_cell(row["values"].get(f["key"])) for f in fields),
                    neutralize_formula(fixes),
                    neutralize_formula(f"{row['file_id']}|{row['sheet']}|{row['row']}"),
                ]
            )
            for problem in row["problems"]:
                col = position.get(problem["field"])
                if col is None:
                    continue
                cell = sheet.cell(row=number, column=col)
                cell.fill = PROBLEM
                note = f"{problem['message']}\n{problem['suggestion']}"
                if cell.comment is not None:
                    note = f"{cell.comment.text}\n\n{note}"
                cell.comment = Comment(note[:1000], "ProfitPilot")
        widths = [28, *([18] * len(fields)), 60]
        for i, width in enumerate(widths, start=1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        for cell in sheet[get_column_letter(len(headers))][1:]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.column_dimensions[get_column_letter(len(headers) + 1)].hidden = True
        sheet.freeze_panes = "B2"
    out = BytesIO()
    book.save(out)
    return out.getvalue()
