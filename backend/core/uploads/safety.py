"""File safety checks (issue #24). Every check runs on the server on the
stored bytes: the file name and the browser's claims are never trusted.

* Only .xlsx and .csv are accepted, and the content must match the extension.
* Workbooks must be ordinary zip containers. Encrypted files, macros, old
  binary .xls files and zip bombs are refused before any XML is parsed.
* XML is parsed with defusedxml (openpyxl picks it up automatically), so
  entity-expansion and external-entity attacks fail.
* Row, column and sheet caps are enforced while reading (core.uploads.inspect).
* `neutralize_formula` is for every export that writes user data into a
  spreadsheet or CSV (M7), so a cell like `=HYPERLINK(...)` is shown as text.
"""

from __future__ import annotations

import os
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

from django.conf import settings

ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # old .xls, or an encrypted .xlsx
ALLOWED_EXTENSIONS = {".xlsx": "xlsx", ".csv": "csv"}

# A single XML part may expand this much; real workbooks stay far below it.
MAX_COMPRESSION_RATIO = 200
MAX_ZIP_ENTRIES = 5000
# openpyxl keeps the shared-strings table in memory, so it gets its own cap.
MAX_SHARED_STRINGS_MB = 32


class UnsafeFile(ValueError):
    """The file is refused. The message is shown to the user as-is."""


def _mb(n: int) -> str:
    return f"{n} MB"


def clean_display_name(name: str) -> str:
    """The user's file name, made safe to store and show as text: no folders,
    no control characters, at most 255 characters."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    name = re.sub(r"\s+", " ", name).strip()
    if len(name) > 255:
        stem, ext = os.path.splitext(name)
        name = stem[: 255 - len(ext)] + ext
    return name


def kind_from_name(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    if ext in ALLOWED_EXTENSIONS:
        return ALLOWED_EXTENSIONS[ext]
    if ext in {".xls", ".xlsm", ".xlsb", ".xltx", ".xltm"}:
        raise UnsafeFile(
            f"{ext} files can't be uploaded. Open the file in Excel and save it as an "
            "Excel Workbook (.xlsx) without macros, or export it as CSV."
        )
    raise UnsafeFile("Only Excel workbooks (.xlsx) and CSV files (.csv) can be uploaded.")


def check_declared_size(size: int) -> None:
    limit = settings.UPLOAD_MAX_FILE_MB * 1024 * 1024
    if size <= 0:
        raise UnsafeFile("This file is empty.")
    if size > limit:
        raise UnsafeFile(
            f"This file is larger than the {_mb(settings.UPLOAD_MAX_FILE_MB)} limit. "
            "Split it into smaller files, or remove sheets you don't need."
        )


def check_content(path: Path, kind: str) -> None:
    """Check the stored bytes match the kind and are safe to read."""
    with path.open("rb") as fh:
        head = fh.read(4096)
    if not head:
        raise UnsafeFile("This file is empty.")
    if head.startswith(OLE_MAGIC):
        raise UnsafeFile(
            "This looks like an old-style .xls file or a password-protected workbook. "
            "Remove the password and save it as an Excel Workbook (.xlsx)."
        )
    if kind == "xlsx":
        if not head.startswith(ZIP_MAGIC):
            raise UnsafeFile("This file is not a valid Excel workbook (.xlsx).")
        _check_workbook_zip(path)
    else:
        _check_csv_head(head)


def _check_workbook_zip(path: Path) -> None:
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise UnsafeFile("This file is damaged or is not a valid Excel workbook.") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise UnsafeFile("This workbook has an unusual structure and can't be read safely.")
        names = {i.filename for i in infos}
        if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
            raise UnsafeFile("This file is not a valid Excel workbook (.xlsx).")
        total = 0
        for info in infos:
            if info.flag_bits & 0x1:
                raise UnsafeFile(
                    "This workbook is encrypted. Remove the password and upload it again."
                )
            lower = info.filename.lower()
            if "vbaproject" in lower:
                raise UnsafeFile(
                    "This workbook contains macros. Save a copy as an Excel Workbook "
                    "(.xlsx) without macros and upload that."
                )
            total += info.file_size
            if info.compress_size and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
                raise UnsafeFile("This workbook expands to an unsafe size and can't be read.")
            if lower == "xl/sharedstrings.xml" and info.file_size > MAX_SHARED_STRINGS_MB << 20:
                raise UnsafeFile(
                    "This workbook has too much text to read safely. Split it into smaller files."
                )
        if total > settings.UPLOAD_MAX_UNCOMPRESSED_MB << 20:
            raise UnsafeFile(
                "This workbook is too large to read once opened. Split it into smaller files."
            )
        content_types = archive.read("[Content_Types].xml")[:1_000_000].lower()
        if b"macroenabled" in content_types or b"vbaproject" in content_types:
            raise UnsafeFile(
                "This workbook contains macros. Save a copy as an Excel Workbook "
                "(.xlsx) without macros and upload that."
            )


def _check_csv_head(head: bytes) -> None:
    if head.startswith(ZIP_MAGIC):
        raise UnsafeFile(
            "This file is an Excel workbook, not a CSV. Rename it to .xlsx and upload again."
        )
    if b"\x00" in head:
        raise UnsafeFile("This doesn't look like a text CSV file.")


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n")


def neutralize_formula(value: Any) -> Any:
    """Make a text value safe to write into a spreadsheet or CSV export:
    text starting with = + - @ or a control character would run as a formula
    when opened, so it gets a leading apostrophe. Numbers are left alone."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value
