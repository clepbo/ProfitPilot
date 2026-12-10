"""Data uploads (M3), mounted at /api. Owners and Analysts only
(Perm.MANAGE_DATASETS): raw files can hold customer details that Viewers
and Managers only ever see as aggregates.

    GET    /b/{id}/uploads                               uploads + storage use
    POST   /b/{id}/uploads                               start a new upload
    GET    /b/{id}/uploads/{uid}                         files, status, progress
    DELETE /b/{id}/uploads/{uid}                         discard (before processing)
    POST   /b/{id}/uploads/{uid}/files                   add or replace a file: signed URL
    POST   /b/{id}/uploads/{uid}/files/{fid}/complete    file is stored: check, inspect
    POST   /b/{id}/uploads/{uid}/files/{fid}/inspect     run inspection again
    GET    /b/{id}/uploads/{uid}/files/{fid}/inspection  sheets, columns, preview
    DELETE /b/{id}/uploads/{uid}/files/{fid}             remove (before processing)

Files never pass through this API: the browser PUTs them straight to private
storage with a URL signed for five minutes and for one key under the
business's prefix. Their content is checked on the server afterwards.

No `from __future__ import annotations` here (see core/workspaces/api.py).
"""

import uuid
from typing import NoReturn

from django.conf import settings
from django.http import HttpRequest
from ninja import Router, Status
from ninja.errors import HttpError

from core.accounts import ratelimit
from core.accounts.security import verified_user
from core.models import Business, DataUpload, Job, SourceFile, User
from core.uploads import quota, service
from core.uploads.schemas import (
    FileOut,
    FileStartIn,
    FileStartOut,
    InspectionOut,
    JobOut,
    SheetSummaryOut,
    SignedUploadOut,
    StorageOut,
    UploadDetailOut,
    UploadListOut,
    UploadOut,
)
from core.workspaces.access import current_membership, workspace
from core.workspaces.permissions import Perm
from modules import base

router = Router(tags=["uploads"], auth=verified_user)

UPLOAD_NOT_FOUND = "Upload not found."
FILE_NOT_FOUND = "File not found."
LIST_LIMIT = 50

UPLOADS_PER_USER = ratelimit.Rule("uploads-user", 30, 60 * 60)
FILES_PER_USER = ratelimit.Rule("upload-files-user", 120, 60 * 60)
FILES_PER_BUSINESS = ratelimit.Rule("upload-files-business", 300, 60 * 60)


def _user(request: HttpRequest) -> User:
    return request.auth  # type: ignore[attr-defined, no-any-return]


def _job_out(job: Job | None) -> JobOut | None:
    if job is None:
        return None
    return JobOut(
        id=job.id,
        status=job.status,
        progress=job.progress,
        step=job.step,
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _file_out(file: SourceFile, job: Job | None) -> FileOut:
    sheets = []
    for sheet in (file.inspection or {}).get("sheets", []):
        detected = sheet.get("detected") or {}
        sheets.append(
            SheetSummaryOut(
                name=sheet["name"],
                hidden=bool(sheet.get("hidden")),
                row_count=sheet["row_count"],
                column_count=len(sheet["columns"]),
                detected_table=detected.get("table"),
                detected_label=detected.get("label"),
                detected_level=detected.get("level"),
            )
        )
    return FileOut(
        id=file.id,
        name=file.original_name,
        kind=file.kind,
        size_bytes=file.size_bytes,
        status=file.status,
        error=file.error,
        created_at=file.created_at,
        uploaded_at=file.uploaded_at,
        inspected_at=file.inspected_at,
        replaces=file.replaces_id,
        can_retry=service.can_retry(file),
        job=_job_out(job),
        sheets=sheets,
    )


def _upload_out(upload: DataUpload, names: dict[uuid.UUID, str] | None = None) -> UploadOut:
    files = list(SourceFile.objects.filter(upload=upload).order_by("created_at"))
    targets = [service.file_target(f.id) for f in files]
    jobs: dict[str, Job] = {}
    for job in Job.objects.filter(target__in=targets).order_by("created_at"):
        jobs[job.target] = job  # latest wins
    if names is None:
        names = _names([upload.created_by_id])
    return UploadOut(
        id=upload.id,
        module_key=upload.module_key,
        stage=upload.stage,
        editable=upload.editable,
        created_at=upload.created_at,
        updated_at=upload.updated_at,
        created_by_name=names.get(upload.created_by_id, "") if upload.created_by_id else "",
        file_count=sum(1 for f in files if f.replaces_id is None),
        total_bytes=sum(f.size_bytes for f in files if f.status != SourceFile.Status.REJECTED),
        files=[_file_out(f, jobs.get(service.file_target(f.id))) for f in files],
    )


def _names(user_ids: list[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    """Display names of members (memberships are readable in this scope)."""
    from core.models import Membership

    ids = [i for i in user_ids if i]
    rows = Membership.objects.filter(user_id__in=ids).values_list(
        "user_id", "user__full_name", "user__email"
    )
    return {uid: (full or email) for uid, full, email in rows}


def _storage_out() -> StorageOut:
    return StorageOut(
        used_bytes=quota.business_bytes_used(),
        limit_bytes=quota.business_limit(),
        max_file_bytes=settings.UPLOAD_MAX_FILE_MB * 1024 * 1024,
        max_files_per_upload=settings.UPLOAD_MAX_FILES_PER_UPLOAD,
    )


def _upload(upload_id: uuid.UUID) -> DataUpload:
    upload: DataUpload | None = DataUpload.objects.filter(id=upload_id).first()
    if upload is None:
        raise HttpError(404, UPLOAD_NOT_FOUND)
    return upload


def _file(upload: DataUpload, file_id: uuid.UUID, *, lock: bool = False) -> SourceFile:
    file: SourceFile | None = (
        service.lock_file(upload, file_id)
        if lock
        else SourceFile.objects.filter(upload=upload, id=file_id).first()
    )
    if file is None:
        raise HttpError(404, FILE_NOT_FOUND)
    return file


def _module_key(business: Business) -> str:
    """The industry module new uploads are for: the one the business's
    industry uses (onboarding), or the general module when it isn't set."""
    try:
        return base.module_for_industry(business.industry).key
    except IndexError as exc:
        raise HttpError(503, "No industry module is available.") from exc


def _raise(exc: service.UploadError) -> NoReturn:
    raise HttpError(exc.status, str(exc)) from exc


@router.get("/b/{business_id}/uploads", response=UploadListOut)
@workspace(Perm.MANAGE_DATASETS)
def list_uploads(request: HttpRequest, business_id: uuid.UUID) -> UploadListOut:
    service.cleanup_stale_files()
    uploads = list(DataUpload.objects.order_by("-created_at")[:LIST_LIMIT])
    names = _names([u.created_by_id for u in uploads])
    return UploadListOut(uploads=[_upload_out(u, names) for u in uploads], storage=_storage_out())


def _detail_out(upload: DataUpload) -> UploadDetailOut:
    return UploadDetailOut(**_upload_out(upload).model_dump(), storage=_storage_out())


@router.post("/b/{business_id}/uploads", response={201: UploadDetailOut})
@workspace(Perm.MANAGE_DATASETS)
def create_upload(request: HttpRequest, business_id: uuid.UUID) -> Status[UploadDetailOut]:
    user = _user(request)
    ratelimit.hit(UPLOADS_PER_USER, str(user.pk))
    upload = service.create_upload(
        business_id, user.pk, _module_key(current_membership(request).business)
    )
    return Status(201, _detail_out(upload))


@router.get("/b/{business_id}/uploads/{upload_id}", response=UploadDetailOut)
@workspace(Perm.MANAGE_DATASETS)
def get_upload(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID
) -> UploadDetailOut:
    return _detail_out(_upload(upload_id))


@router.delete("/b/{business_id}/uploads/{upload_id}", response={204: None})
@workspace(Perm.MANAGE_DATASETS)
def discard_upload(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID
) -> Status[None]:
    try:
        service.discard_upload(_upload(upload_id), _user(request).pk)
    except service.UploadError as exc:
        _raise(exc)
    return Status(204, None)


@router.post("/b/{business_id}/uploads/{upload_id}/files", response={201: FileStartOut})
@workspace(Perm.MANAGE_DATASETS)
def start_file(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID, payload: FileStartIn
) -> Status[FileStartOut]:
    user = _user(request)
    ratelimit.hit(FILES_PER_USER, str(user.pk))
    ratelimit.hit(FILES_PER_BUSINESS, str(business_id))
    upload = _upload(upload_id)
    try:
        file, signed = service.start_file(
            upload, user.pk, payload.name, payload.size, payload.replaces
        )
    except service.UploadError as exc:
        _raise(exc)
    return Status(201, FileStartOut(file=_file_out(file, None), upload=SignedUploadOut(**signed)))


@router.post("/b/{business_id}/uploads/{upload_id}/files/{file_id}/complete", response=FileOut)
@workspace(Perm.MANAGE_DATASETS)
def complete_file(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID, file_id: uuid.UUID
) -> FileOut:
    file = _file(_upload(upload_id), file_id, lock=True)
    try:
        job = service.complete_file(file, _user(request).pk)
    except service.UploadError as exc:
        _raise(exc)
    return _file_out(file, job)


@router.post("/b/{business_id}/uploads/{upload_id}/files/{file_id}/inspect", response=FileOut)
@workspace(Perm.MANAGE_DATASETS)
def retry_inspection(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID, file_id: uuid.UUID
) -> FileOut:
    upload = _upload(upload_id)
    file = _file(upload, file_id, lock=True)
    if not upload.editable or not service.can_retry(file):
        raise HttpError(409, "This file can't be inspected again right now.")
    job = service.queue_inspection(file)
    service.refresh_stage(upload)
    return _file_out(file, job)


@router.get(
    "/b/{business_id}/uploads/{upload_id}/files/{file_id}/inspection", response=InspectionOut
)
@workspace(Perm.MANAGE_DATASETS)
def file_inspection(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID, file_id: uuid.UUID
) -> InspectionOut:
    file = _file(_upload(upload_id), file_id)
    return InspectionOut(file=_file_out(file, service.latest_job(file)), inspection=file.inspection)


@router.delete("/b/{business_id}/uploads/{upload_id}/files/{file_id}", response={204: None})
@workspace(Perm.MANAGE_DATASETS)
def remove_file(
    request: HttpRequest, business_id: uuid.UUID, upload_id: uuid.UUID, file_id: uuid.UUID
) -> Status[None]:
    file = _file(_upload(upload_id), file_id, lock=True)
    try:
        service.remove_file(file, _user(request).pk)
    except service.UploadError as exc:
        _raise(exc)
    return Status(204, None)
