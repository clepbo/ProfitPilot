"""Mapping, validation and confirmation (M4), mounted at /api. Owners and
Analysts only (Perm.MANAGE_DATASETS), like uploads: issues quote cells of
the raw files.

    GET  /b/{id}/uploads/{uid}/mapping             tables, sheets, suggested mapping
    POST /b/{id}/uploads/{uid}/mapping             confirm mapping, start validation
    GET  /b/{id}/uploads/{uid}/validation          job progress and quality summary
    POST /b/{id}/uploads/{uid}/validation          run validation again (after a failure)
    GET  /b/{id}/uploads/{uid}/validation/issues   row-level issues, filtered and paged
    GET  /b/{id}/uploads/{uid}/validation/issues.csv  the same as a spreadsheet to fix from
    GET  /b/{id}/uploads/{uid}/validation/rows-to-fix.xlsx  the rows themselves, problems marked
    POST /b/{id}/uploads/{uid}/confirm             accept warnings, ready for processing

No `from __future__ import annotations` here (see core/workspaces/api.py).
"""

import csv
import math
import uuid
from typing import Any, NoReturn

from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from core.accounts import ratelimit
from core.accounts.security import verified_user
from core.models import DataUpload, User, ValidationIssue, ValidationRun
from core.uploads.api import UPLOAD_NOT_FOUND, _job_out, _names
from core.uploads.safety import neutralize_formula
from core.uploads.service import UploadError
from core.validation import fixfile, service
from core.validation.schemas import (
    ConfirmIn,
    IssueOut,
    IssuePageOut,
    MappingIn,
    MappingOut,
    ValidationOut,
)
from core.workspaces.access import workspace
from core.workspaces.permissions import Perm

router = Router(tags=["mapping and validation"], auth=verified_user)

ISSUES_PER_PAGE = 50
# Each confirmation reads every mapped sheet again, so cap how often.
VALIDATIONS_PER_USER = ratelimit.Rule("validations-user", 60, 60 * 60)
VALIDATIONS_PER_BUSINESS = ratelimit.Rule("validations-business", 120, 60 * 60)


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


def _limit(request: HttpRequest, business_id: uuid.UUID) -> None:
    ratelimit.hit(VALIDATIONS_PER_USER, str(_user(request).pk))
    ratelimit.hit(VALIDATIONS_PER_BUSINESS, str(business_id))


def _validation_out(upload: DataUpload) -> ValidationOut:
    run = service.latest_run(upload)
    job = service.run_job(run) if run else None
    confirmed_by = ""
    if run is not None and run.confirmed_by_id:
        confirmed_by = _names([run.confirmed_by_id]).get(run.confirmed_by_id, "")
    return ValidationOut(
        stage=upload.stage,
        run_id=run.id if run else None,
        job=_job_out(job),
        can_retry=service.can_retry(upload, run, job),
        summary=run.summary if run else None,
        created_at=run.created_at if run else None,
        finished_at=run.finished_at if run else None,
        confirmed_at=run.confirmed_at if run else None,
        confirmed_by_name=confirmed_by,
        exclude_error_rows=bool(run and run.exclude_error_rows),
        decisions=(run.decisions if run else {}) or {},
    )


@router.get("/b/{business_id}/uploads/{upload_id}/mapping", response=MappingOut)
@workspace(Perm.MANAGE_DATASETS)
def get_mapping(request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID) -> MappingOut:
    return MappingOut(**service.mapping_view(_upload(upload_id)))


@router.post("/b/{business_id}/uploads/{upload_id}/mapping", response=ValidationOut)
@workspace(Perm.MANAGE_DATASETS)
def confirm_mapping(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID, payload: MappingIn
) -> ValidationOut:
    _limit(request, business_id)
    with transaction.atomic():
        upload = _upload(upload_id, lock=True)
        try:
            service.confirm_mapping(
                upload, _user(request).pk, [s.model_dump(mode="json") for s in payload.sheets]
            )
        except UploadError as exc:
            _raise(exc)
    return _validation_out(upload)


@router.get("/b/{business_id}/uploads/{upload_id}/validation", response=ValidationOut)
@workspace(Perm.MANAGE_DATASETS)
def get_validation(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID
) -> ValidationOut:
    return _validation_out(_upload(upload_id))


@router.post("/b/{business_id}/uploads/{upload_id}/validation", response=ValidationOut)
@workspace(Perm.MANAGE_DATASETS)
def retry_validation(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID
) -> ValidationOut:
    _limit(request, business_id)
    with transaction.atomic():
        upload = _upload(upload_id, lock=True)
        run = service.latest_run(upload)
        if not service.can_retry(upload, run, service.run_job(run) if run else None):
            raise HttpError(409, "The data can't be checked again right now.")
        try:
            service.require_idle()
        except UploadError as exc:
            _raise(exc)
        service.start_validation(upload)
    return _validation_out(upload)


class IssueFilters(Schema):
    table: str | None = Field(default=None, max_length=64)
    severity: str | None = Field(default=None, pattern="^(error|warning)$")
    code: str | None = Field(default=None, max_length=32)
    field: str | None = Field(default=None, max_length=64)
    page: int = Field(default=1, ge=1, le=10_000)


def _filtered(query: QuerySet[ValidationIssue], filters: IssueFilters) -> Any:
    if filters.table:
        query = query.filter(table=filters.table)
    if filters.severity:
        query = query.filter(severity=filters.severity)
    if filters.code:
        query = query.filter(code=filters.code)
    if filters.field is not None:
        query = query.filter(field=filters.field)
    return query


@router.get("/b/{business_id}/uploads/{upload_id}/validation/issues", response=IssuePageOut)
@workspace(Perm.MANAGE_DATASETS)
def list_issues(
    request: HttpRequest,
    business_id: uuid.UUID,
    upload_id: uuid.UUID,
    filters: Query[IssueFilters],
) -> IssuePageOut:
    run = service.latest_run(_upload(upload_id))
    if run is None:
        return IssuePageOut(issues=[], total=0, page=1, pages=1)
    query = _filtered(ValidationIssue.objects.filter(run=run), filters)
    total = query.count()
    pages = max(1, math.ceil(total / ISSUES_PER_PAGE))
    page = min(filters.page, pages)
    start = (page - 1) * ISSUES_PER_PAGE
    rows = query.order_by("table", "sheet", "row", "id")[start : start + ISSUES_PER_PAGE]
    return IssuePageOut(
        issues=[
            IssueOut(
                id=i.id,
                table=i.table,
                sheet=i.sheet,
                row=i.row,
                column=i.column,
                field=i.field,
                severity=i.severity,
                code=i.code,
                message=i.message,
                suggestion=i.suggestion,
                value=i.value,
            )
            for i in rows
        ],
        total=total,
        page=page,
        pages=pages,
    )


CSV_HEADER = ["Table", "Sheet", "Row", "Column", "Value", "Problem", "How to fix", "Severity"]


@router.get("/b/{business_id}/uploads/{upload_id}/validation/issues.csv")
@workspace(Perm.MANAGE_DATASETS)
def download_issues(
    request: HttpRequest,
    business_id: uuid.UUID,
    upload_id: uuid.UUID,
    filters: Query[IssueFilters],
) -> HttpResponse:
    """The rows to fix, for opening next to the file in Excel. Every text
    cell is formula-neutralised, since it quotes the uploaded data."""
    upload = _upload(upload_id)
    run = service.latest_run(upload)
    module = service.module_of(upload)
    labels = {t.key: t.label for t in module.dataset_tables()}
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="rows-to-fix.csv"'
    response["Cache-Control"] = "no-store"
    response.write("\ufeff")  # so Excel reads the file as UTF-8
    writer = csv.writer(response)
    writer.writerow(CSV_HEADER)
    if run is None:
        return response
    for i in _filtered(ValidationIssue.objects.filter(run=run), filters).order_by(
        "table", "sheet", "row", "id"
    ):
        writer.writerow(
            [
                neutralize_formula(value)
                for value in (
                    labels.get(i.table, i.table),
                    i.sheet,
                    i.row if i.row is not None else "",
                    i.column,
                    i.value,
                    i.message,
                    i.suggestion,
                    "Needs correction" if i.severity == "error" else "Warning",
                )
            ]
        )
    return response


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/b/{business_id}/uploads/{upload_id}/validation/rows-to-fix.xlsx")
@workspace(Perm.MANAGE_DATASETS)
def download_rows_to_fix(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID
) -> HttpResponse:
    """Every row needing correction with its values, problem cells marked."""
    run = service.latest_run(_upload(upload_id))
    fix = None
    if run is not None:
        fix = ValidationRun.objects.filter(id=run.id).values_list("fix_rows", flat=True).first()
    if not fix:
        raise HttpError(404, "There are no rows to fix.")
    response = HttpResponse(fixfile.build(fix), content_type=XLSX)
    response["Content-Disposition"] = 'attachment; filename="rows-to-fix.xlsx"'
    response["Cache-Control"] = "no-store"
    return response


@router.post("/b/{business_id}/uploads/{upload_id}/confirm", response=ValidationOut)
@workspace(Perm.MANAGE_DATASETS)
def confirm_upload(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID, payload: ConfirmIn
) -> ValidationOut:
    with transaction.atomic():
        upload = _upload(upload_id, lock=True)
        try:
            service.confirm(
                upload, _user(request).pk, payload.exclude_error_rows, payload.merge_categories
            )
        except UploadError as exc:
            _raise(exc)
    return _validation_out(upload)
