"""Processing and reports (M5), mounted at /api.

    GET  /b/{id}/uploads/{uid}/processing   processing progress (Owner, Analyst)
    POST /b/{id}/uploads/{uid}/processing   try processing again after a failure
    GET  /b/{id}/reports                    report runs, newest first (everyone)
    GET  /b/{id}/reports/latest             the latest report for a period (everyone)
    GET  /b/{id}/reports/{run_id}           an earlier report for a period (everyone)
    GET  /b/{id}/reports/latest/export      the latest report as PDF or Excel (everyone)
    GET  /b/{id}/reports/{run_id}/export    an earlier report as PDF or Excel (everyone)

Exports are drawn from the same payload as the page (core/exports), so they
never show a number the page doesn't.

Reports hold aggregates only, so every role that may view reports can read
them. Raw rows and files stay behind Perm.MANAGE_DATASETS.

No `from __future__ import annotations` here (see core/workspaces/api.py).
"""

import datetime as dt
import uuid
from typing import Any, NoReturn

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from core.accounts import ratelimit
from core.accounts.security import verified_user
from core.exports import common as export_common
from core.exports import pdf as export_pdf
from core.exports import xlsx as export_xlsx
from core.models import Business, DataUpload, ReportRun, User
from core.processing import periods, reports, service
from core.uploads.api import UPLOAD_NOT_FOUND, _job_out
from core.uploads.schemas import JobOut
from core.uploads.service import UploadError
from core.workspaces.access import workspace
from core.workspaces.audit import record
from core.workspaces.permissions import Perm

router = Router(tags=["reports"], auth=verified_user)

REPORT_NOT_FOUND = "Report not found."
NO_REPORT = "There's no report yet. Upload your data to get one."
RUNS_LISTED = 20
RETRIES_PER_USER = ratelimit.Rule("processing-user", 30, 60 * 60)
REPORTS_PER_USER = ratelimit.Rule("reports-user", 600, 60 * 60)
EXPORTS_PER_USER = ratelimit.Rule("exports-user", 60, 60 * 60)
EXPORTED = "report.exported"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ProcessingOut(Schema):
    stage: str
    job: JobOut | None
    can_retry: bool
    run_id: uuid.UUID | None


class RunOut(Schema):
    id: uuid.UUID
    upload_id: uuid.UUID
    status: str
    module_key: str
    module_version: str
    data_start: dt.date | None
    data_end: dt.date | None
    finished_at: dt.datetime | None
    rows_used: int
    rows_left_out: int
    has_numbers: bool


class RunListOut(Schema):
    runs: list[RunOut]


class ExportQueryIn(Schema):
    format: str = Field(default="pdf", pattern="^(pdf|xlsx)$")


class ReportQueryIn(Schema):
    period: str | None = Field(default=None, pattern="^(day|week|month|quarter|year|custom|all)$")
    anchor: dt.date | None = None
    start: dt.date | None = None
    end: dt.date | None = None
    outlet: str | None = Field(default=None, max_length=100)
    compare: bool = True


def _user(request: HttpRequest) -> User:
    return request.auth  # type: ignore[attr-defined, no-any-return]


def _raise(exc: UploadError) -> NoReturn:
    raise HttpError(exc.status, str(exc)) from exc


def _upload(upload_id: uuid.UUID, *, lock: bool = False) -> DataUpload:
    query = DataUpload.objects.select_for_update() if lock else DataUpload.objects
    upload: DataUpload | None = query.filter(id=upload_id).first()
    if upload is None:
        raise HttpError(404, UPLOAD_NOT_FOUND)
    return upload


def _processing_out(upload: DataUpload) -> ProcessingOut:
    run = (
        ReportRun.objects.filter(upload=upload, status=ReportRun.Status.READY)
        .order_by("-finished_at")
        .values_list("id", flat=True)
        .first()
    )
    return ProcessingOut(
        stage=upload.stage,
        job=_job_out(service.latest_job(upload)),
        can_retry=service.can_retry(upload),
        run_id=run,
    )


@router.get("/b/{business_id}/uploads/{upload_id}/processing", response=ProcessingOut)
@workspace(Perm.MANAGE_DATASETS)
def get_processing(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID
) -> ProcessingOut:
    return _processing_out(_upload(upload_id))


@router.post("/b/{business_id}/uploads/{upload_id}/processing", response=ProcessingOut)
@workspace(Perm.MANAGE_DATASETS)
def retry_processing(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID
) -> ProcessingOut:
    ratelimit.hit(RETRIES_PER_USER, str(_user(request).pk))
    with transaction.atomic():
        upload = _upload(upload_id, lock=True)
        if not service.can_retry(upload):
            raise HttpError(409, "This upload can't be processed again right now.")
        try:
            service.start(upload, _user(request).pk)
        except UploadError as exc:
            _raise(exc)
    return _processing_out(upload)


@router.get("/b/{business_id}/reports", response=RunListOut)
@workspace(Perm.VIEW_REPORTS)
def list_runs(request: HttpRequest, business_id: uuid.UUID) -> RunListOut:
    runs = ReportRun.objects.filter(status=ReportRun.Status.READY).order_by("-finished_at")[
        :RUNS_LISTED
    ]
    return RunListOut(
        runs=[
            RunOut(
                id=r.id,
                upload_id=r.upload_id,
                status=r.status,
                module_key=r.module_key,
                module_version=r.module_version,
                data_start=r.data_start,
                data_end=r.data_end,
                finished_at=r.finished_at,
                rows_used=int(r.coverage.get("rows_used") or 0),
                rows_left_out=int(r.coverage.get("rows_left_out") or 0),
                has_numbers=bool(r.fact_counts),
            )
            for r in runs
        ]
    )


def _report(
    request: HttpRequest,
    business_id: uuid.UUID,
    run: ReportRun,
    q: ReportQueryIn,
    rule: ratelimit.Rule = REPORTS_PER_USER,
) -> Any:
    ratelimit.hit(rule, str(_user(request).pk))
    if not run.fact_counts:
        raise HttpError(410, "This older report's numbers are no longer kept. Open the latest one.")
    business = Business.objects.get(id=business_id)
    try:
        return reports.build(
            run,
            business,
            kind=q.period,
            anchor=q.anchor,
            start=q.start,
            end=q.end,
            filters={"outlet": q.outlet} if q.outlet else {},
            compare=q.compare,
        )
    except periods.PeriodError as exc:
        raise HttpError(422, str(exc)) from exc


@router.get("/b/{business_id}/reports/latest", response=dict[str, Any])
@workspace(Perm.VIEW_REPORTS)
def latest_report(request: HttpRequest, business_id: uuid.UUID, q: Query[ReportQueryIn]) -> Any:
    run = service.latest_ready_run()
    if run is None:
        raise HttpError(404, NO_REPORT)
    return _report(request, business_id, run, q)


@router.get("/b/{business_id}/reports/{run_id}", response=dict[str, Any])
@workspace(Perm.VIEW_REPORTS)
def report(
    request: HttpRequest, business_id: uuid.UUID, run_id: uuid.UUID, q: Query[ReportQueryIn]
) -> Any:
    run = ReportRun.objects.filter(id=run_id, status=ReportRun.Status.READY).first()
    if run is None:
        raise HttpError(404, REPORT_NOT_FOUND)
    return _report(request, business_id, run, q)


def _export(
    request: HttpRequest,
    business_id: uuid.UUID,
    run: ReportRun,
    q: ReportQueryIn,
    fmt: str,
) -> HttpResponse:
    report = _report(request, business_id, run, q, EXPORTS_PER_USER)
    name = Business.objects.filter(id=business_id).values_list("name", flat=True).first() or ""
    if fmt == "xlsx":
        body, content_type = export_xlsx.render(report, name), XLSX
    else:
        body, content_type = export_pdf.render(report, name), "application/pdf"
    record(
        EXPORTED,
        actor_id=_user(request).pk,
        business_id=business_id,
        target=f"report:{run.id}",
        data={"format": fmt, "period": report["period"]["label"]},
    )
    response = HttpResponse(body, content_type=content_type)
    filename = export_common.filename(name, report, fmt)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    return response


# Registered before /reports/{run_id} would matter: "latest" is not a UUID.
@router.get("/b/{business_id}/reports/latest/export")
@workspace(Perm.VIEW_REPORTS)
def export_latest(
    request: HttpRequest,
    business_id: uuid.UUID,
    q: Query[ReportQueryIn],
    e: Query[ExportQueryIn],
) -> HttpResponse:
    run = service.latest_ready_run()
    if run is None:
        raise HttpError(404, NO_REPORT)
    return _export(request, business_id, run, q, e.format)


@router.get("/b/{business_id}/reports/{run_id}/export")
@workspace(Perm.VIEW_REPORTS)
def export_run(
    request: HttpRequest,
    business_id: uuid.UUID,
    run_id: uuid.UUID,
    q: Query[ReportQueryIn],
    e: Query[ExportQueryIn],
) -> HttpResponse:
    run = ReportRun.objects.filter(id=run_id, status=ReportRun.Status.READY).first()
    if run is None:
        raise HttpError(404, REPORT_NOT_FOUND)
    return _export(request, business_id, run, q, e.format)
