"""Stream the data rows of one sheet of a stored file, as inspection saw it:
the header on `header_row`, blank rows skipped, every row numbered as the
person sees it in Excel (CSV: the line number)."""

from __future__ import annotations

import csv
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from core.uploads.inspect import _header_names, _is_blank, _last_filled, _open_text

DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|"}


def _raw_rows(path: Path, kind: str, sheet: str, inspection: dict[str, Any]) -> Iterator[list[Any]]:
    if kind == "xlsx":
        from openpyxl import load_workbook

        workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            if sheet not in workbook.sheetnames:
                raise LookupError(sheet)
            worksheet = workbook[sheet]
            reset = getattr(worksheet, "reset_dimensions", None)
            if reset:
                reset()
            for row in worksheet.iter_rows(values_only=True):
                yield list(row)
        finally:
            workbook.close()
    else:
        encoding, _ = _open_text(path)
        delimiter = DELIMITERS.get(str(inspection.get("delimiter")), ",")
        with path.open(encoding=encoding, newline="", errors="strict") as fh:
            yield from csv.reader(fh, delimiter=delimiter)


def read_sheet(
    path: Path,
    kind: str,
    sheet: dict[str, Any],
    inspection: dict[str, Any],
    columns: list[str],
) -> Iterator[tuple[int, list[Any]]]:
    """(row number, values of `columns` in that order) for every data row."""
    header_row = sheet.get("header_row")
    if not header_row:
        return
    rows = _raw_rows(path, kind, sheet["name"], inspection)
    positions: list[int | None] = []
    for number, raw in enumerate(rows, start=1):
        if number < header_row:
            continue
        if number == header_row:
            width = max(_last_filled(raw), len(sheet.get("columns", [])))
            names = _header_names(list(raw[:width]) + [None] * (width - len(raw)))
            index = {name: i for i, name in enumerate(names)}
            positions = [index.get(c) for c in columns]
            continue
        if _last_filled(raw) == 0:
            continue
        yield (
            number,
            [
                (None if _is_blank(raw[p]) else raw[p]) if p is not None and p < len(raw) else None
                for p in positions
            ],
        )
