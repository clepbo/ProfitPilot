"""The in-app editor: owners fix or adjust rows without editing the file and
uploading it again.

An edit never changes the uploaded file. It is a RowEdit on top of one row
of one mapped sheet, and the validation engine applies it whenever the
sheet is read: the data check, processing, and the download of the
corrected data. So the rows left out, the reports and the download all
agree. Saving edits runs the data check again; when the person had already
accepted leaving out rows, that choice carries over so reports update
without another click (see tasks.validate_upload).

Every function runs inside the business's tenancy scope (RLS active).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill

from core import storage
from core.models import DataUpload, RowEdit, SourceFile, UploadStage, ValidationRun
from core.uploads.safety import neutralize_formula
from core.uploads.service import UploadError
from core.validation import values
from core.validation.engine import _ref
from core.validation.mapping import REF_HEADER
from core.validation.reader import read_sheet
from modules.base import FieldSpec, IndustryModule

# Stages in which the data can be edited: it has been matched to columns
# and isn't being processed right now.
EDITABLE = frozenset(
    {
        UploadStage.MAPPED,
        UploadStage.VALIDATED,
        UploadStage.CONFIRMED,
        UploadStage.READY,
        UploadStage.FAILED,
    }
)
ROWS_PER_PAGE = 50
FIX_ROWS_PER_PAGE = 100
MAX_CHANGES_PER_SAVE = 1000
MAX_EDITED_ROWS = 20_000
MAX_TEXT = 500
MAX_EXCEL_ROW = 1_048_576
AUDITED_CHANGES = 50
EDITED = PatternFill("solid", fgColor="FFF2CC")
HEADER = PatternFill("solid", fgColor="E2EFDA")


class EditAction:
    ROWS_EDITED = "upload.rows_edited"
    EDITS_UNDONE = "upload.edits_undone"


@dataclass(frozen=True)
class SheetEdits:
    """The edits of one sheet, as the engine takes them."""

    values: dict[int, dict[str, Any]] = field(default_factory=dict)
    removed: frozenset[int] = frozenset()


def load_edits(upload: DataUpload) -> dict[tuple[str, str], SheetEdits]:
    """Every edit of the upload, by (file id, sheet)."""
    found: dict[tuple[str, str], tuple[dict[int, dict[str, Any]], set[int]]] = {}
    for edit in RowEdit.objects.filter(upload=upload).order_by("id"):
        changed, removed = found.setdefault((str(edit.file_id), edit.sheet), ({}, set()))
        if edit.removed:
            removed.add(edit.row)
        if edit.values:
            changed[edit.row] = dict(edit.values)
    return {
        key: SheetEdits(values=changed, removed=frozenset(removed))
        for key, (changed, removed) in found.items()
    }


def edits_digest(edits: dict[tuple[str, str], SheetEdits]) -> str:
    """A fingerprint of the edits a dataset was made with ("" for none)."""
    if not any(e.values or e.removed for e in edits.values()):
        return ""
    payload = json.dumps(
        [
            [file_id, sheet, sorted(e.removed), sorted(e.values.items())]
            for (file_id, sheet), e in sorted(edits.items())
        ],
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


# --- what can be edited -----------------------------------------------------------


@dataclass(frozen=True)
class EditableSheet:
    file: SourceFile
    sheet: str
    table: str
    table_label: str
    fixes: bool
    # Source column -> field key, for mapped columns.
    columns: dict[str, str]
    fields: list[FieldSpec]
    inspection: dict[str, Any]
    row_count: int


def editable_sheets(upload: DataUpload, module: IndustryModule) -> list[EditableSheet]:
    """The mapped sheets of the upload, in mapping order."""
    entries = [e for e in (upload.mapping or {}).get("sheets", []) if e.get("table")]
    files = {
        str(f.id): f
        for f in SourceFile.objects.filter(
            upload=upload,
            id__in={e["file_id"] for e in entries},
            status=SourceFile.Status.INSPECTED,
        )
    }
    specs = {t.key: t for t in module.dataset_tables()}
    found = []
    for entry in entries:
        file, spec = files.get(entry["file_id"]), specs.get(entry["table"])
        if file is None or spec is None:
            continue
        inspection = next(
            (s for s in (file.inspection or {}).get("sheets", []) if s["name"] == entry["sheet"]),
            None,
        )
        if inspection is None:
            continue
        columns = {c: f for c, f in entry["columns"].items() if f}
        mapped = set(columns.values())
        found.append(
            EditableSheet(
                file=file,
                sheet=entry["sheet"],
                table=spec.key,
                table_label=spec.label,
                fixes=REF_HEADER in [c.get("name") for c in inspection.get("columns", [])],
                columns=columns,
                fields=[f for f in spec.fields if f.key in mapped],
                inspection=inspection,
                row_count=int(inspection.get("row_count") or 0),
            )
        )
    return found


def blocked_reason(upload: DataUpload) -> str:
    """Why the data can't be edited right now, or "" if it can."""
    if upload.stage == UploadStage.PROCESSED:
        return "Your reports are being updated. You can make changes again in a minute."
    if upload.stage not in EDITABLE or not upload.mapping:
        return "Check the data first. You can make changes once it has been checked."
    return ""


def _field_out(spec: FieldSpec) -> dict[str, Any]:
    return {"key": spec.key, "label": spec.label, "type": spec.type, "required": spec.required}


def overview(upload: DataUpload, module: IndustryModule) -> dict[str, Any]:
    run = _latest_run(upload)
    fix = _fix_rows(run)
    problems: dict[tuple[str, str], int] = {}
    for table in fix.get("tables", []):
        for row in table.get("rows", []):
            key = (row["file_id"], row["sheet"])
            problems[key] = problems.get(key, 0) + 1
    counts = {"edited": 0, "removed": 0}
    per_sheet: dict[tuple[str, str], int] = {}
    for edit in RowEdit.objects.filter(upload=upload).only("file_id", "sheet", "removed"):
        counts["removed" if edit.removed else "edited"] += 1
        key = (str(edit.file_id), edit.sheet)
        per_sheet[key] = per_sheet.get(key, 0) + 1
    summary = (run.summary if run else None) or {}
    return {
        "stage": upload.stage,
        "can_edit": not blocked_reason(upload),
        "blocked_reason": blocked_reason(upload),
        "checking": bool(run and run.summary is None),
        "rows_to_fix": int(fix.get("total", 0)) if fix else 0,
        "rows_to_fix_listed": int(fix.get("kept", 0)) if fix else 0,
        "rows": int(summary.get("totals", {}).get("received", 0)),
        "edited_rows": counts["edited"],
        "removed_rows": counts["removed"],
        "sheets": [
            {
                "file_id": str(s.file.id),
                "file_name": s.file.original_name,
                "sheet": s.sheet,
                "table": s.table,
                "table_label": s.table_label,
                "row_count": s.row_count,
                "rows_to_fix": problems.get((str(s.file.id), s.sheet), 0),
                "changed_rows": per_sheet.get((str(s.file.id), s.sheet), 0),
                "corrections": s.fixes,
                "fields": [_field_out(f) for f in s.fields],
            }
            for s in editable_sheets(upload, module)
        ],
    }


def _latest_run(upload: DataUpload) -> ValidationRun | None:
    run: ValidationRun | None = (
        ValidationRun.objects.filter(upload=upload).order_by("-created_at").first()
    )
    return run


def _fix_rows(run: ValidationRun | None) -> dict[str, Any]:
    return (run.fix_rows if run is not None else None) or {}


# --- reading rows ---------------------------------------------------------------


def _cell_out(value: Any) -> Any:
    """A cell for the editor: text, numbers and ISO dates (no time at midnight)."""
    if isinstance(value, dict) and "date" in value:
        value = value["date"]
        if isinstance(value, str) and value.endswith("T00:00:00"):
            return value[:10]
        return value
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time(0) else value.isoformat()
    if isinstance(value, dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return int(value) if value.is_integer() else value
    if value is None or isinstance(value, bool | int | str):
        return value
    return str(value)


def _edits_by_row(upload: DataUpload, file_id: str, sheet: str) -> dict[int, RowEdit]:
    return {e.row: e for e in RowEdit.objects.filter(upload=upload, file_id=file_id, sheet=sheet)}


def fix_page(upload: DataUpload, module: IndustryModule, page: int) -> dict[str, Any]:
    """The rows that need fixing, as the last data check found them (their
    values already include earlier edits), with the problem in each cell."""
    fix = _fix_rows(_latest_run(upload))
    sheets = {(str(s.file.id), s.sheet): s for s in editable_sheets(upload, module)}
    rows: list[dict[str, Any]] = []
    for table in fix.get("tables", []):
        for row in table.get("rows", []):
            if (row["file_id"], row["sheet"]) in sheets:
                rows.append(row)
    total = len(rows)
    pages = max(1, math.ceil(total / FIX_ROWS_PER_PAGE))
    page = min(page, pages)
    chosen = rows[(page - 1) * FIX_ROWS_PER_PAGE : page * FIX_ROWS_PER_PAGE]
    edited: dict[tuple[str, str, int], RowEdit] = {}
    for edit in RowEdit.objects.filter(upload=upload, row__in={r["row"] for r in chosen}):
        edited[(str(edit.file_id), edit.sheet, edit.row)] = edit
    out = []
    for row in chosen:
        sheet = sheets[(row["file_id"], row["sheet"])]
        edit = edited.get((row["file_id"], row["sheet"], row["row"]))
        out.append(
            {
                "file_id": row["file_id"],
                "sheet": row["sheet"],
                "row": row["row"],
                "where": f"{row['file_name']} / {row['sheet']}, row {row['row']:,}",
                "table": sheet.table,
                "values": {f.key: _cell_out(row["values"].get(f.key)) for f in sheet.fields},
                "problems": [
                    {"field": p["field"], "message": p["message"], "suggestion": p["suggestion"]}
                    for p in row.get("problems", [])
                ],
                "edited": sorted(edit.values) if edit else [],
                "removed": False,
            }
        )
    return {
        "view": "fix",
        "rows": out,
        "total": total,
        "page": page,
        "pages": pages,
        "listed_all": int(fix.get("kept", 0)) >= int(fix.get("total", 0)),
    }


def _download_to(upload: DataUpload, file: SourceFile, folder: Path) -> Path:
    path = folder / f"{file.id}.{file.kind}"
    with path.open("wb") as fh:
        storage.download(upload.business_id, file.storage_key, fh)
    return path


def _matches(query: str, cells: dict[str, Any]) -> bool:
    return any(query in str(v).casefold() for v in cells.values() if v is not None)


def sheet_page(
    upload: DataUpload,
    module: IndustryModule,
    file_id: str,
    sheet_name: str,
    view: str,
    page: int,
    query: str,
) -> dict[str, Any]:
    """One page of a mapped sheet's rows as they are now (with edits), for
    the "All rows" and "Changed by you" views. Reads the file from storage."""
    sheet = next(
        (
            s
            for s in editable_sheets(upload, module)
            if str(s.file.id) == file_id and s.sheet == sheet_name
        ),
        None,
    )
    if sheet is None:
        raise UploadError("That sheet isn't part of this upload's data.", 404)
    edits = _edits_by_row(upload, file_id, sheet_name)
    problems: dict[int, list[dict[str, str]]] = {}
    for table in _fix_rows(_latest_run(upload)).get("tables", []):
        for row in table.get("rows", []):
            if row["file_id"] == file_id and row["sheet"] == sheet_name:
                problems[row["row"]] = [
                    {"field": p["field"], "message": p["message"], "suggestion": p["suggestion"]}
                    for p in row.get("problems", [])
                ]
    if view == "changed" and not edits:
        return {"view": view, "rows": [], "total": 0, "page": 1, "pages": 1, "listed_all": True}
    needle = query.strip().casefold()
    start = (page - 1) * ROWS_PER_PAGE
    out: list[dict[str, Any]] = []
    matched = 0
    keys = list(sheet.columns.values())
    with tempfile.TemporaryDirectory(prefix="pp-editor-") as tmp:
        path = _download_to(upload, sheet.file, Path(tmp))
        for number, cells in read_sheet(
            path,
            sheet.file.kind,
            sheet.inspection,
            sheet.file.inspection or {},
            list(sheet.columns),
        ):
            edit = edits.get(number)
            if view == "changed" and edit is None:
                continue
            current = {k: _cell_out(v) for k, v in zip(keys, cells, strict=False)}
            if edit and edit.values:
                current.update(
                    {k: (v or None) for k, v in edit.values.items() if k in sheet.columns.values()}
                )
            if needle and not _matches(needle, current):
                continue
            matched += 1
            if start < matched <= start + ROWS_PER_PAGE:
                out.append(
                    {
                        "file_id": file_id,
                        "sheet": sheet_name,
                        "row": number,
                        "where": f"Row {number:,}",
                        "table": sheet.table,
                        "values": {f.key: current.get(f.key) for f in sheet.fields},
                        "problems": problems.get(number, []),
                        "edited": sorted(edit.values) if edit else [],
                        "removed": bool(edit and edit.removed),
                    }
                )
    pages = max(1, math.ceil(matched / ROWS_PER_PAGE))
    return {
        "view": view,
        "rows": out,
        "total": matched,
        "page": min(page, pages),
        "pages": pages,
        "listed_all": True,
    }


# --- saving -----------------------------------------------------------------------


def _clean_value(spec: FieldSpec, text: str | None, row: int) -> str:
    """The text to keep for one cell, checked so a typo is caught at once
    rather than after the data check. Blank is allowed: the data check says
    whether the field may be empty."""
    if text is None or values.is_blank(text):
        return ""
    text = "".join(ch for ch in text if ch.isprintable()).strip()
    if len(text) > MAX_TEXT:
        raise UploadError(f"Row {row:,}: {spec.label} is too long.", 422)
    if spec.type == "number":
        number, _ = values.parse_number(text)
        if number is None:
            raise UploadError(
                f"Row {row:,}: {spec.label} “{values.short(text)}” isn't a number. "
                "Type a number, such as 1500.",
                422,
            )
        return text
    if spec.type in {"date", "datetime"}:
        parsed, _ = values.parse_date(text, "dmy")
        if parsed is None:
            raise UploadError(
                f"Row {row:,}: {spec.label} “{values.short(text)}” isn't a date. "
                "Type it as 2026-06-30 or 30/06/2026.",
                422,
            )
        # Kept as year-month-day so it can't change how the rest of the
        # sheet's dates are read (day/month or month/day).
        if spec.type == "date" or parsed.time() == dt.time(0):
            return parsed.date().isoformat()
        return parsed.isoformat(sep=" ")
    return text


def save(
    upload: DataUpload,
    module: IndustryModule,
    actor_id: uuid.UUID,
    changes: list[dict[str, Any]],
) -> dict[str, int]:
    """Apply the person's changes and check the data again. `upload` must be
    locked. Each change is {file_id, sheet, row, values?, removed?, undo?}."""
    reason = blocked_reason(upload)
    if reason:
        raise UploadError(reason, 409)
    if not changes:
        raise UploadError("There are no changes to save.", 422)
    if len(changes) > MAX_CHANGES_PER_SAVE:
        raise UploadError(
            f"Save up to {MAX_CHANGES_PER_SAVE:,} rows at a time. Save what you have, then go on.",
            422,
        )
    from core.validation.service import require_idle

    require_idle()
    sheets = {(str(s.file.id), s.sheet): s for s in editable_sheets(upload, module)}
    now = timezone.now()
    counts = {"edited": 0, "removed": 0, "undone": 0}
    audited: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()
    for change in changes:
        key = (str(change["file_id"]), str(change["sheet"]))
        sheet = sheets.get(key)
        row = int(change["row"])
        if sheet is None:
            raise UploadError("That sheet isn't part of this upload's data.", 422)
        if not 1 <= row <= MAX_EXCEL_ROW:
            raise UploadError("That row isn't in the sheet.", 422)
        if (*key, row) in seen:
            raise UploadError(f"Row {row:,} is in the changes twice.", 422)
        seen.add((*key, row))
        existing = RowEdit.objects.filter(
            upload=upload, file_id=key[0], sheet=key[1], row=row
        ).first()
        if change.get("undo"):
            if existing is not None:
                existing.delete()
                counts["undone"] += 1
                audited.append({"sheet": key[1], "row": row, "undo": True})
            continue
        specs = {f.key: f for f in sheet.fields}
        typed = change.get("values") or {}
        unknown = set(typed) - set(specs)
        if unknown:
            raise UploadError("That column isn't part of this sheet's data.", 422)
        cleaned = {k: _clean_value(specs[k], v, row) for k, v in typed.items()}
        removed = bool(change.get("removed"))
        if existing is None:
            existing = RowEdit(
                business_id=upload.business_id,
                upload=upload,
                file_id=key[0],
                sheet=key[1],
                row=row,
            )
        existing.values = {**(existing.values or {}), **cleaned}
        existing.removed = removed
        existing.edited_by_id = actor_id
        existing.edited_at = now
        if not existing.values and not existing.removed:
            if existing.pk:
                existing.delete()
            continue
        existing.save()
        counts["removed" if removed else "edited"] += 1
        audited.append(
            {
                "sheet": key[1],
                "row": row,
                **({"removed": True} if removed else {}),
                "values": cleaned,
            }
        )
    if RowEdit.objects.filter(upload=upload).count() > MAX_EDITED_ROWS:
        raise UploadError(
            f"One upload can have up to {MAX_EDITED_ROWS:,} changed rows. For bigger changes, "
            "fix the file and upload it again.",
            422,
        )
    from core.workspaces.audit import record

    record(
        EditAction.ROWS_EDITED,
        actor_id=actor_id,
        business_id=upload.business_id,
        target=f"upload:{upload.id}",
        data={
            **counts,
            "changes": audited[:AUDITED_CHANGES],
            "more": len(audited) > AUDITED_CHANGES,
        },
    )
    _check_again(upload, actor_id)
    return counts


def undo_all(upload: DataUpload, actor_id: uuid.UUID) -> int:
    """Take back every edit: the data is as uploaded again. `upload` must be locked."""
    reason = blocked_reason(upload)
    if reason:
        raise UploadError(reason, 409)
    from core.validation.service import require_idle

    require_idle()
    count, _ = RowEdit.objects.filter(upload=upload).delete()
    if not count:
        return 0
    from core.workspaces.audit import record

    record(
        EditAction.EDITS_UNDONE,
        actor_id=actor_id,
        business_id=upload.business_id,
        target=f"upload:{upload.id}",
        data={"rows": count},
    )
    _check_again(upload, actor_id)
    return count


def _check_again(upload: DataUpload, actor_id: uuid.UUID) -> None:
    """Run the data check on the edited data. If the person had confirmed
    the last check, remember what they chose, so the new check can carry on
    to reports without asking again when nothing got worse."""
    from core.validation.service import start_validation

    previous = (
        ValidationRun.objects.filter(upload=upload, confirmed_at__isnull=False)
        .defer("fix_rows")
        .order_by("-created_at")
        .first()
    )
    carry: dict[str, Any] = {}
    if previous is not None and previous.summary:
        carry = {
            "errors": int(previous.summary.get("totals", {}).get("errors", 0)),
            "exclude_error_rows": previous.exclude_error_rows,
            "merge_categories": [
                m["id"] for m in (previous.decisions or {}).get("merge_categories", []) if "id" in m
            ],
            "actor": str(actor_id),
        }
    upload.stage = UploadStage.MAPPED
    upload.updated_at = timezone.now()
    upload.save(update_fields=["stage", "updated_at"])
    run = start_validation(upload)
    if carry:
        run.decisions = {"carry": carry}
        run.save(update_fields=["decisions"])


def carried_choice(run: ValidationRun, summary: dict[str, Any]) -> dict[str, Any] | None:
    """After edits: the person's earlier choices, if they still hold (no more
    rows need fixing than before, and rows were left out then if any are now)."""
    carry = (run.decisions or {}).get("carry")
    if not carry:
        return None
    errors = int(summary.get("totals", {}).get("errors", 0))
    if errors > int(carry.get("errors", 0)):
        return None
    if errors and not carry.get("exclude_error_rows"):
        return None
    groups = {g["id"] for g in summary.get("category_groups", [])}
    return {
        "actor": carry.get("actor"),
        "exclude_error_rows": bool(errors),
        "merge_categories": [g for g in carry.get("merge_categories", []) if g in groups],
    }


# --- the corrected data, to keep --------------------------------------------------


def _typed(spec: FieldSpec | None, text: Any) -> Any:
    """An edited cell written back as a real number or date where it is one."""
    if not isinstance(text, str) or spec is None or not text:
        return text or None
    if spec.type == "number":
        number, _ = values.parse_number(text)
        if number is not None:
            return int(number) if number.is_integer() else number
    if spec.type in {"date", "datetime"}:
        parsed, _ = values.parse_date(text, "dmy")
        if parsed is not None:
            return parsed
    return text


def _out_cell(sheet: Any, value: Any, *, edited: bool = False) -> Any:
    if isinstance(value, str):
        value = neutralize_formula(value)
    cell = WriteOnlyCell(sheet, value=value)
    if edited:
        cell.fill = EDITED
    return cell


def _tab_title(sheet: EditableSheet, used: set[str], many_files: bool) -> str:
    label = f"{Path(sheet.file.original_name).stem} - {sheet.sheet}" if many_files else sheet.sheet
    base = "".join(c for c in label if c not in "[]:*?/\\")[:28] or "Data"
    title, n = base, 2
    while title in used:
        title, n = f"{base} {n}", n + 1
    used.add(title)
    return title


def build_download(upload: DataUpload, module: IndustryModule, target: Path) -> None:
    """The data as it is now, to keep: each mapped sheet with all its
    columns, edits applied (changed cells shaded), removed rows left out,
    and rows corrected through a "rows to fix" file put back in place."""
    sheets = editable_sheets(upload, module)
    edits = load_edits(upload)
    book = Workbook(write_only=True)
    guide = book.create_sheet("Read me")
    bold = Font(bold=True)
    for line in [
        "Your data, with the changes made in ProfitPilot",
        "",
        "Each tab is one sheet of your upload, with all its columns.",
        "Cells changed in ProfitPilot are shaded yellow. Rows you removed are left out.",
        "Rows you corrected with a rows-to-fix file are back in their place.",
        f"Downloaded {timezone.now():%Y-%m-%d %H:%M} UTC.",
    ]:
        guide.append([line])

    with tempfile.TemporaryDirectory(prefix="pp-download-") as tmp:
        folder = Path(tmp)
        paths: dict[str, Path] = {}

        def path_of(file: SourceFile) -> Path:
            if str(file.id) not in paths:
                paths[str(file.id)] = _download_to(upload, file, folder)
            return paths[str(file.id)]

        # Corrected rows from "rows to fix" files, by the row they replace.
        corrections: dict[tuple[str, str, int], dict[str, Any]] = {}
        for sheet in sheets:
            if not sheet.fixes:
                continue
            change = edits.get((str(sheet.file.id), sheet.sheet), SheetEdits())
            names = list(sheet.columns)
            for number, cells in read_sheet(
                path_of(sheet.file),
                sheet.file.kind,
                sheet.inspection,
                sheet.file.inspection or {},
                [*names, REF_HEADER],
            ):
                ref = _ref(cells[len(names)] if len(cells) > len(names) else None)
                if ref is None:
                    continue
                if number in change.removed:
                    corrections[ref] = {"__removed__": True}
                    continue
                row = dict(zip(sheet.columns.values(), cells[: len(names)], strict=False))
                row.update(
                    {
                        k: _typed(_spec(sheet, k), v)
                        for k, v in change.values.get(number, {}).items()
                    }
                )
                corrections[ref] = row

        used: set[str] = {"Read me"}
        many = len({s.file.id for s in sheets if not s.fixes}) > 1
        for sheet in sheets:
            if sheet.fixes:
                continue
            tab = book.create_sheet(_tab_title(sheet, used, many))
            headers = [c["name"] for c in sheet.inspection.get("columns", []) if c.get("name")]
            header_cells = []
            for name in headers:
                cell = WriteOnlyCell(tab, value=neutralize_formula(name))
                cell.font = bold
                cell.fill = HEADER
                header_cells.append(cell)
            tab.append(header_cells)
            field_of = sheet.columns
            change = edits.get((str(sheet.file.id), sheet.sheet), SheetEdits())
            for number, cells in _rows(path_of(sheet.file), sheet, headers):
                if number in change.removed:
                    continue
                fixed = corrections.get((str(sheet.file.id), sheet.sheet, number))
                if fixed and fixed.get("__removed__"):
                    continue
                typed = change.values.get(number, {})
                out = []
                for name, value in zip(headers, cells, strict=False):
                    key = field_of.get(name)
                    edited = False
                    if key is not None and fixed is not None and key in fixed:
                        edited = fixed[key] != value
                        value = fixed[key]
                    if key is not None and key in typed:
                        value, edited = _typed(_spec(sheet, key), typed[key]), True
                    out.append(_out_cell(tab, _excel_value(value), edited=edited))
                tab.append(out)
        book.save(target)


def _spec(sheet: EditableSheet, key: str) -> FieldSpec | None:
    return next((f for f in sheet.fields if f.key == key), None)


def _rows(path: Path, sheet: EditableSheet, headers: list[str]) -> Iterator[tuple[int, list[Any]]]:
    return read_sheet(path, sheet.file.kind, sheet.inspection, sheet.file.inspection or {}, headers)


def _excel_value(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, bool | int | float | str | dt.datetime | dt.date):
        return value
    return str(value)
