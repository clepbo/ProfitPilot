"""The in-app editor (edits.py), mounted at /api. Owners and Analysts only
(Perm.MANAGE_DATASETS), like the data check: rows quote the uploaded data.

    GET  /b/{id}/uploads/{uid}/editor                what can be edited, counts
    GET  /b/{id}/uploads/{uid}/editor/rows           a page of rows (to fix, all, changed)
    POST /b/{id}/uploads/{uid}/editor/changes        save changes, check the data again
    POST /b/{id}/uploads/{uid}/editor/undo-all       take back every change
    GET  /b/{id}/uploads/{uid}/editor/download.xlsx  the data with changes, to keep

No `from __future__ import annotations` here (see core/workspaces/api.py).
"""

import tempfile
import uuid
from pathlib import Path
from typing import Any, Literal, NoReturn

from django.db import transaction
from django.http import FileResponse, HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from core.accounts import ratelimit
from core.accounts.security import verified_user
from core.models import DataUpload, User
from core.uploads.api import UPLOAD_NOT_FOUND
from core.uploads.service import UploadError
from core.validation import edits, service
from core.workspaces.access import workspace
from core.workspaces.permissions import Perm

router = Router(tags=["data editor"], auth=verified_user)

# Reading rows and downloading read the whole file from storage each time.
READS_PER_USER = ratelimit.Rule("editor-reads-user", 600, 60 * 60)
DOWNLOADS_PER_USER = ratelimit.Rule("editor-downloads-user", 30, 60 * 60)
# Each save runs the data check again.
SAVES_PER_USER = ratelimit.Rule("editor-saves-user", 120, 60 * 60)
SAVES_PER_BUSINESS = ratelimit.Rule("editor-saves-business", 240, 60 * 60)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class FieldOut(Schema):
    key: str
    label: str
    type: str
    required: bool


class SheetOut(Schema):
    file_id: str
    file_name: str
    sheet: str
    table: str
    table_label: str
    row_count: int
    rows_to_fix: int
    changed_rows: int
    corrections: bool
    fields: list[FieldOut]


class EditorOut(Schema):
    stage: str
    can_edit: bool
    blocked_reason: str
    checking: bool
    rows_to_fix: int
    rows_to_fix_listed: int
    rows: int
    edited_rows: int
    removed_rows: int
    sheets: list[SheetOut]


class ProblemOut(Schema):
    field: str
    message: str
    suggestion: str


class RowOut(Schema):
    file_id: str
    sheet: str
    row: int
    where: str
    table: str
    values: dict[str, Any]
    problems: list[ProblemOut]
    edited: list[str]
    removed: bool


class RowPageOut(Schema):
    view: str
    rows: list[RowOut]
    total: int
    page: int
    pages: int
    listed_all: bool


class RowFilters(Schema):
    view: Literal["fix", "all", "changed"] = "fix"
    file_id: str | None = Field(default=None, max_length=64)
    sheet: str | None = Field(default=None, max_length=255)
    page: int = Field(default=1, ge=1, le=10_000)
    q: str = Field(default="", max_length=100)


class ChangeIn(Schema):
    file_id: uuid.UUID
    sheet: str = Field(max_length=255)
    row: int = Field(ge=1)
    values: dict[str, str | None] | None = Field(default=None, max_length=64)
    removed: bool = False
    undo: bool = False


class ChangesIn(Schema):
    changes: list[ChangeIn] = Field(max_length=edits.MAX_CHANGES_PER_SAVE)


class SavedOut(Schema):
    edited: int
    removed: int
    undone: int


def _user(request: HttpRequest) -> User:
    return request.auth  # type: ignore[attr-defined, no-any-return]


def _upload(upload_id: uuid.UUID, *, lock: bool = False) -> DataUpload:
    upload = (
        service.lock_upload(upload_id) if lock else DataUpload.objects.filter(id=upload_id).first()
    )
    if upload is None:
        raise HttpError(404, UPLOAD_NOT_FOUND)
    return upload


def _raise(exc: UploadError) -> NoReturn:
    raise HttpError(exc.status, str(exc)) from exc


@router.get("/b/{business_id}/uploads/{upload_id}/editor", response=EditorOut)
@workspace(Perm.MANAGE_DATASETS)
def get_editor(request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID) -> EditorOut:
    upload = _upload(upload_id)
    return EditorOut(**edits.overview(upload, service.module_of(upload)))


@router.get("/b/{business_id}/uploads/{upload_id}/editor/rows", response=RowPageOut)
@workspace(Perm.MANAGE_DATASETS)
def get_rows(
    request: HttpRequest,
    business_id: uuid.UUID,
    upload_id: uuid.UUID,
    filters: Query[RowFilters],
) -> RowPageOut:
    upload = _upload(upload_id)
    module = service.module_of(upload)
    if filters.view == "fix":
        return RowPageOut(**edits.fix_page(upload, module, filters.page))
    ratelimit.hit(READS_PER_USER, str(_user(request).pk))
    sheets = edits.editable_sheets(upload, module)
    chosen = next(
        (
            s
            for s in sheets
            if (filters.file_id is None or str(s.file.id) == filters.file_id)
            and (filters.sheet is None or s.sheet == filters.sheet)
        ),
        None,
    )
    if chosen is None:
        raise HttpError(404, "That sheet isn't part of this upload's data.")
    try:
        page = edits.sheet_page(
            upload, module, str(chosen.file.id), chosen.sheet, filters.view, filters.page, filters.q
        )
    except UploadError as exc:
        _raise(exc)
    return RowPageOut(**page)


@router.post("/b/{business_id}/uploads/{upload_id}/editor/changes", response=SavedOut)
@workspace(Perm.MANAGE_DATASETS)
def save_changes(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID, payload: ChangesIn
) -> SavedOut:
    user = _user(request)
    ratelimit.hit(SAVES_PER_USER, str(user.pk))
    ratelimit.hit(SAVES_PER_BUSINESS, str(business_id))
    with transaction.atomic():
        upload = _upload(upload_id, lock=True)
        try:
            counts = edits.save(
                upload,
                service.module_of(upload),
                user.pk,
                [c.model_dump(mode="json") for c in payload.changes],
            )
        except UploadError as exc:
            _raise(exc)
    return SavedOut(**counts)


@router.post("/b/{business_id}/uploads/{upload_id}/editor/undo-all", response=SavedOut)
@workspace(Perm.MANAGE_DATASETS)
def undo_all(request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID) -> SavedOut:
    user = _user(request)
    ratelimit.hit(SAVES_PER_USER, str(user.pk))
    with transaction.atomic():
        upload = _upload(upload_id, lock=True)
        try:
            undone = edits.undo_all(upload, user.pk)
        except UploadError as exc:
            _raise(exc)
    return SavedOut(edited=0, removed=0, undone=undone)


@router.get("/b/{business_id}/uploads/{upload_id}/editor/download.xlsx")
@workspace(Perm.MANAGE_DATASETS)
def download(request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID) -> FileResponse:
    """The data with every change applied, as one workbook to keep."""
    ratelimit.hit(DOWNLOADS_PER_USER, str(_user(request).pk))
    upload = _upload(upload_id)
    if not upload.mapping:
        raise HttpError(409, "Check the data first. Then you can download it with your changes.")
    out = tempfile.NamedTemporaryFile(prefix="pp-data-", suffix=".xlsx")  # noqa: SIM115
    edits.build_download(upload, service.module_of(upload), Path(out.name))
    out.seek(0)
    response = FileResponse(out, content_type=XLSX, as_attachment=True, filename="your-data.xlsx")
    response["Cache-Control"] = "no-store"
    return response
