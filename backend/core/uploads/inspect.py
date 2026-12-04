"""Read a stored file and describe it: sheets, header row, columns with a
rough type, row counts and the first rows as a preview (issue #25).

Reading is streamed (openpyxl read-only mode, the csv module), so memory
stays flat however many rows a sheet has. Nothing is changed: cell values
are only converted to JSON-safe text, numbers and ISO dates for display.
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.conf import settings

from core.uploads.safety import UnsafeFile

PREVIEW_ROWS = 50
MAX_CELL_CHARS = 120
# Preview cells kept for a whole file, so a wide many-sheet workbook can't
# produce a huge result row (stored in Postgres and sent to the browser).
MAX_PREVIEW_CELLS = 60_000
# Rows scanned for the header: the first row with at least two filled cells,
# or the first non-empty row if none has two.
HEADER_SCAN_ROWS = 20

Progress = Callable[[int, str], None]

_DATE_TEXT = re.compile(
    r"^\s*(\d{4}-\d{1,2}-\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2})?)?"
    r"|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}( \d{1,2}:\d{2}(:\d{2})?)?)\s*$"
)
_NUMBER_TEXT = re.compile(r"^\s*-?[\d,]*\.?\d+([eE][-+]?\d+)?\s*$")


def display_value(value: Any) -> Any:
    """A JSON-safe version of a cell for the preview."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dt.datetime):
        if value.time() == dt.time(0, 0):
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, dt.date | dt.time):
        return value.isoformat()
    text = str(value)
    return text if len(text) <= MAX_CELL_CHARS else text[: MAX_CELL_CHARS - 1] + "…"


def value_type(value: Any) -> str | None:
    """number, date, text or bool; None for a blank cell."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, dt.date | dt.datetime | dt.time):
        return "date"
    text = str(value)
    if not text.strip():
        return None
    if _NUMBER_TEXT.match(text):
        return "number"
    if _DATE_TEXT.match(text):
        return "date"
    return "text"


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


@dataclass
class _Column:
    name: str
    filled: int = 0
    types: dict[str, int] = field(default_factory=dict)

    def add(self, value: Any) -> None:
        kind = value_type(value)
        if kind is None:
            return
        self.filled += 1
        self.types[kind] = self.types.get(kind, 0) + 1

    def summary(self, rows: int) -> dict[str, Any]:
        if not self.filled:
            kind = "empty"
        else:
            top, count = max(self.types.items(), key=lambda kv: kv[1])
            kind = top if count >= 0.9 * self.filled else "mixed"
        return {"name": self.name, "type": kind, "filled": self.filled, "blank": rows - self.filled}


def _header_names(raw: list[Any]) -> list[str]:
    names: list[str] = []
    seen: dict[str, int] = {}
    for index, value in enumerate(raw, start=1):
        name = "" if _is_blank(value) else str(display_value(value)).strip()
        name = name or f"Column {index}"
        if name.lower() in seen:
            seen[name.lower()] += 1
            name = f"{name} ({seen[name.lower()]})"
        else:
            seen[name.lower()] = 1
        names.append(name)
    return names


def summarize_rows(sheet_name: str, rows: Iterable[tuple[Any, ...] | list[Any]]) -> dict[str, Any]:
    """Describe one sheet from its rows. Enforces the row and column caps."""
    max_rows = settings.UPLOAD_MAX_ROWS_PER_SHEET
    max_cols = settings.UPLOAD_MAX_COLUMNS
    iterator: Iterator[tuple[Any, ...] | list[Any]] = iter(rows)

    # Find the header among the first rows; keep what came before it.
    leading: list[list[Any]] = []
    header_index: int | None = None
    for raw in iterator:
        row = list(raw)
        leading.append(row)
        filled = sum(1 for v in row if not _is_blank(v))
        if filled >= 2:
            header_index = len(leading) - 1
            break
        if len(leading) >= HEADER_SCAN_ROWS:
            break
    if header_index is None:
        nonblank = [i for i, r in enumerate(leading) if any(not _is_blank(v) for v in r)]
        header_index = nonblank[0] if nonblank else None
    if header_index is None:
        return {
            "name": sheet_name,
            "header_row": None,
            "columns": [],
            "row_count": 0,
            "blank_rows": 0,
            "preview": [],
            "notes": ["This sheet is empty."],
        }

    header_raw = leading[header_index]
    pending = leading[header_index + 1 :]
    width = _last_filled(header_raw)
    columns: list[_Column] = []
    preview: list[list[Any]] = []
    data_rows = 0
    blank_rows = 0
    notes: list[str] = []

    def take(row: list[Any]) -> None:
        nonlocal width, data_rows, blank_rows
        last = _last_filled(row)
        if last == 0:
            blank_rows += 1
            return
        data_rows += 1
        if data_rows > max_rows:
            raise UnsafeFile(
                f"Sheet “{sheet_name}” has more than {max_rows:,} rows, the most one sheet can "
                "have. Split it into smaller files, for example one per month."
            )
        width = max(width, last)
        if width > max_cols:
            raise UnsafeFile(
                f"Sheet “{sheet_name}” has more than {max_cols} columns. Remove columns you "
                "don't need and upload it again."
            )
        while len(columns) < width:
            columns.append(_Column(""))
        for index in range(last):
            columns[index].add(row[index])
        if len(preview) < PREVIEW_ROWS:
            preview.append([display_value(v) for v in row[:last]])

    if width > max_cols:
        raise UnsafeFile(
            f"Sheet “{sheet_name}” has more than {max_cols} columns. Remove columns you "
            "don't need and upload it again."
        )
    for row in pending:
        take(row)
    for raw in iterator:
        take(list(raw))

    names = _header_names(list(header_raw[:width]) + [None] * (width - len(header_raw)))
    for column, name in zip(columns, names, strict=False):
        column.name = name
    while len(columns) < width:
        columns.append(_Column(names[len(columns)]))
    unnamed = [c.name for c in columns if c.name.startswith("Column ")]
    if unnamed:
        notes.append(f"{len(unnamed)} column(s) have no header: {', '.join(unnamed[:5])}.")
    if header_index > 0:
        notes.append(f"The header is on row {header_index + 1}; rows above it are ignored.")
    if blank_rows:
        notes.append(f"{blank_rows:,} empty row(s) are not counted.")
    return {
        "name": sheet_name,
        "header_row": header_index + 1,
        "columns": [c.summary(data_rows) for c in columns],
        "row_count": data_rows,
        "blank_rows": blank_rows,
        "preview": [r + [None] * (width - len(r)) for r in preview],
        "notes": notes,
    }


def _last_filled(row: list[Any] | tuple[Any, ...]) -> int:
    for index in range(len(row) - 1, -1, -1):
        if not _is_blank(row[index]):
            return index + 1
    return 0


def limit_previews(result: dict[str, Any]) -> dict[str, Any]:
    """Shorten previews once the file's preview cell budget is spent."""
    budget = MAX_PREVIEW_CELLS
    for sheet in result["sheets"]:
        width = max(len(sheet["columns"]), 1)
        rows = min(len(sheet["preview"]), budget // width)
        if rows < len(sheet["preview"]):
            sheet["preview"] = sheet["preview"][:rows]
            sheet["notes"].append("The preview is shortened because the file is very large.")
        budget -= rows * width
    return result


def inspect_xlsx(path: Path, progress: Progress) -> dict[str, Any]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        worksheets = workbook.worksheets
        if len(worksheets) > settings.UPLOAD_MAX_SHEETS:
            raise UnsafeFile(
                f"This workbook has more than {settings.UPLOAD_MAX_SHEETS} sheets. "
                "Remove sheets you don't need and upload it again."
            )
        sheets = []
        for index, sheet in enumerate(worksheets):
            progress(10 + int(80 * index / max(len(worksheets), 1)), f"Reading sheet {sheet.title}")
            # Some programs write a wrong size into the file; read every row.
            reset = getattr(sheet, "reset_dimensions", None)
            if reset:
                reset()
            summary = summarize_rows(sheet.title, sheet.iter_rows(values_only=True))
            summary["hidden"] = getattr(sheet, "sheet_state", "visible") != "visible"
            sheets.append(summary)
        return limit_previews({"format": "xlsx", "sheets": sheets})
    finally:
        workbook.close()


def _open_text(path: Path) -> tuple[str, str]:
    """Pick the encoding (UTF-8, else Windows-1252) and the delimiter."""
    encoding = "utf-8-sig"
    try:
        with path.open(encoding=encoding, newline="") as fh:
            while fh.read(1 << 20):
                pass
    except UnicodeDecodeError:
        encoding = "cp1252"
    with path.open(encoding=encoding, newline="", errors="replace") as fh:
        sample = fh.read(16 * 1024)
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    return encoding, delimiter


def inspect_csv(path: Path, name: str, progress: Progress) -> dict[str, Any]:
    progress(10, "Reading the file")
    encoding, delimiter = _open_text(path)
    try:
        with path.open(encoding=encoding, newline="", errors="strict") as fh:
            summary = summarize_rows(name, csv.reader(fh, delimiter=delimiter))
    except UnicodeDecodeError as exc:
        raise UnsafeFile("This CSV file's text encoding couldn't be read.") from exc
    except csv.Error as exc:
        raise UnsafeFile(
            "This CSV file couldn't be read. Check that it was saved as CSV (comma "
            "separated values)."
        ) from exc
    summary["hidden"] = False
    if encoding == "cp1252":
        summary["notes"].append("Read as Windows-1252 text, because it isn't UTF-8.")
    names = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}
    return {
        "format": "csv",
        "encoding": "utf-8" if encoding == "utf-8-sig" else encoding,
        "delimiter": names.get(delimiter, delimiter),
        "sheets": [summary],
    }
