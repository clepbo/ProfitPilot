"""Upload operations shared by the API and the background task. Every
function runs inside the business's tenancy scope (RLS active)."""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from core import storage
from core.models import DataUpload, Job, SourceFile, UploadStage
from core.uploads import quota, safety
from core.workspaces.audit import record

logger = logging.getLogger("profitpilot.uploads")

INSPECT_JOB = "inspect_file"
# A job still "running" after this long is assumed lost (worker restarted)
# and may be started again.
STALE_JOB_MINUTES = 20


class UploadAction:
    CREATED = "upload.created"
    DISCARDED = "upload.discarded"
    FILE_ADDED = "upload.file_added"
    FILE_REPLACED = "upload.file_replaced"
    FILE_REMOVED = "upload.file_removed"
    FILE_REJECTED = "upload.file_rejected"
    FILE_INSPECTED = "upload.file_inspected"


class UploadError(Exception):
    """A request that can't be done right now; the message is for the user."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


def file_target(file_id: uuid.UUID) -> str:
    return f"source_file:{file_id}"


def _file_audit(file: SourceFile) -> dict[str, Any]:
    return {"name": file.original_name[:120], "size": file.size_bytes, "kind": file.kind}


def require_editable(upload: DataUpload) -> None:
    if not upload.editable:
        raise UploadError("Files can't be changed while your numbers are being worked out.")


def create_upload(business_id: uuid.UUID, actor_id: uuid.UUID, module_key: str) -> DataUpload:
    upload: DataUpload = DataUpload.objects.create(
        business_id=business_id, module_key=module_key, created_by_id=actor_id
    )
    record(
        UploadAction.CREATED,
        actor_id=actor_id,
        business_id=business_id,
        target=f"upload:{upload.id}",
    )
    return upload


def cleanup_stale_files() -> int:
    """Delete files of the active business whose upload was started but never
    finished. Run opportunistically, so no scheduler is needed."""
    cutoff = timezone.now() - timedelta(hours=settings.UPLOAD_PENDING_TTL_HOURS)
    stale = list(
        SourceFile.objects.filter(status=SourceFile.Status.AWAITING_UPLOAD, created_at__lt=cutoff)
    )
    for file in stale:
        _delete_stored(file)
        file.delete()
    return len(stale)


def start_file(
    upload: DataUpload,
    actor_id: uuid.UUID,
    name: str,
    size: int,
    replaces_id: uuid.UUID | None,
) -> tuple[SourceFile, dict[str, Any]]:
    """Check the request, reserve storage and return a signed upload URL."""
    require_editable(upload)
    display = safety.clean_display_name(name)
    if not display:
        raise UploadError("The file needs a name.", 422)
    try:
        kind = safety.kind_from_name(display)
        safety.check_declared_size(size)
    except safety.UnsafeFile as exc:
        raise UploadError(str(exc), 422) from exc

    replaces = None
    if replaces_id is not None:
        replaces = SourceFile.objects.filter(upload=upload, id=replaces_id).first()
        if replaces is None:
            raise UploadError("The file to replace was not found.", 404)
    current = SourceFile.objects.filter(upload=upload).exclude(
        status=SourceFile.Status.AWAITING_UPLOAD, replaces__isnull=False
    )
    if replaces is None and current.count() >= settings.UPLOAD_MAX_FILES_PER_UPLOAD:
        raise UploadError(
            f"An upload can have at most {settings.UPLOAD_MAX_FILES_PER_UPLOAD} files.", 422
        )

    cleanup_stale_files()
    try:
        quota.reserve(size)
    except quota.QuotaExceeded as exc:
        raise UploadError(str(exc), 507) from exc

    file_id = uuid.uuid4()
    key = storage.business_key(upload.business_id, "uploads", str(upload.id), f"{file_id}.{kind}")
    file = SourceFile.objects.create(
        id=file_id,
        business_id=upload.business_id,
        upload=upload,
        original_name=display,
        kind=kind,
        size_bytes=size,
        storage_key=key,
        replaces=replaces,
        uploaded_by_id=actor_id,
    )
    return file, storage.signed_upload(upload.business_id, key, size)


def _delete_stored(file: SourceFile) -> None:
    """Delete the stored object and give its bytes back to the quota."""
    if file.status != SourceFile.Status.REJECTED:
        storage.delete(file.business_id, file.storage_key)
        quota.release(file.size_bytes)


def reject(file: SourceFile, message: str, actor_id: uuid.UUID | None) -> None:
    _delete_stored(file)
    file.status = SourceFile.Status.REJECTED
    file.error = message
    file.inspection = None
    file.save(update_fields=["status", "error", "inspection"])
    record(
        UploadAction.FILE_REJECTED,
        actor_id=actor_id,
        business_id=file.business_id,
        target=f"source_file:{file.id}",
        data={**_file_audit(file), "reason": message[:200]},
    )


def complete_file(file: SourceFile, actor_id: uuid.UUID) -> Job | None:
    """The browser says the upload finished: check what was stored, then
    queue the inspection. Returns the job, or None if the file was rejected."""
    upload = file.upload
    require_editable(upload)
    if file.status != SourceFile.Status.AWAITING_UPLOAD:
        raise UploadError("This file's upload was already completed.")
    stored = storage.stored_size(file.business_id, file.storage_key)
    if stored is None:
        raise UploadError("We didn't receive this file. Check your connection and upload it again.")
    if stored != file.size_bytes:
        reject(
            file, "The file we received doesn't match the one you chose. Upload it again.", actor_id
        )
        refresh_stage(upload)
        return None

    file.status = SourceFile.Status.UPLOADED
    file.uploaded_at = timezone.now()
    replaced = (
        SourceFile.objects.select_for_update().filter(id=file.replaces_id).first()
        if file.replaces_id
        else None
    )
    file.replaces = None
    file.save(update_fields=["status", "uploaded_at", "replaces"])
    if replaced is not None:
        record(
            UploadAction.FILE_REPLACED,
            actor_id=actor_id,
            business_id=file.business_id,
            target=f"source_file:{file.id}",
            data={**_file_audit(file), "replaced": replaced.original_name[:120]},
        )
        _delete_stored(replaced)
        replaced.delete()
    else:
        record(
            UploadAction.FILE_ADDED,
            actor_id=actor_id,
            business_id=file.business_id,
            target=f"source_file:{file.id}",
            data=_file_audit(file),
        )
    job = queue_inspection(file)
    refresh_stage(upload)
    return job


def queue_inspection(file: SourceFile) -> Job:
    """Create the job row and hand the work to the queue once the current
    transaction commits (so the worker sees the rows)."""
    job: Job = Job.objects.create(
        business_id=file.business_id, kind=INSPECT_JOB, target=file_target(file.id)
    )
    file.status = SourceFile.Status.UPLOADED
    file.error = ""
    file.save(update_fields=["status", "error"])
    business_id, file_id, job_id = str(file.business_id), str(file.id), str(job.id)

    def dispatch() -> None:
        from core.uploads.tasks import inspect_source_file, mark_not_started

        try:
            if settings.JOB_RUNNER == "thread":
                run_in_thread(inspect_source_file, business_id, file_id, job_id)
            else:
                inspect_source_file.delay(business_id, file_id, job_id)
        except Exception:
            logger.exception("uploads.dispatch_failed job=%s", job_id)
            mark_not_started(business_id, file_id, job_id)

    transaction.on_commit(dispatch)
    return job


new_thread = threading.Thread  # replaced in tests


def run_in_thread(task: Any, *args: str) -> None:
    """Run a task in a background thread of this process (JOB_RUNNER=thread).
    The request returns at once and the UI follows the job's progress."""

    def target() -> None:
        try:
            task(*args)
        except Exception:
            logger.exception("uploads.thread_job_failed")
        finally:
            connections.close_all()

    new_thread(target=target, name="pp-job", daemon=True).start()


def lock_file(upload: DataUpload, file_id: uuid.UUID) -> SourceFile | None:
    """The file row, locked until the transaction ends, so two requests
    can't complete, replace or remove the same file at once."""
    file: SourceFile | None = (
        SourceFile.objects.select_for_update().filter(upload=upload, id=file_id).first()
    )
    return file


def latest_job(file: SourceFile) -> Job | None:
    return (
        Job.objects.filter(target=file_target(file.id), kind=INSPECT_JOB)
        .order_by("-created_at")
        .first()
    )


def can_retry(file: SourceFile) -> bool:
    if file.status in {SourceFile.Status.UPLOADED, SourceFile.Status.FAILED}:
        job = latest_job(file)
        return (
            job is None
            or job.status in {Job.Status.FAILED, Job.Status.SUCCEEDED}
            or (job.created_at < timezone.now() - timedelta(minutes=STALE_JOB_MINUTES))
        )
    if file.status == SourceFile.Status.INSPECTING:
        job = latest_job(file)
        return job is None or (
            job.started_at is not None
            and job.started_at < timezone.now() - timedelta(minutes=STALE_JOB_MINUTES)
        )
    return False


def remove_file(file: SourceFile, actor_id: uuid.UUID) -> None:
    upload = file.upload
    require_editable(upload)
    _delete_stored(file)
    if file.status != SourceFile.Status.AWAITING_UPLOAD:
        record(
            UploadAction.FILE_REMOVED,
            actor_id=actor_id,
            business_id=file.business_id,
            target=f"source_file:{file.id}",
            data=_file_audit(file),
        )
    abandoned = file.status == SourceFile.Status.AWAITING_UPLOAD
    file.delete()
    if abandoned and upload.stage in {UploadStage.MAPPED, UploadStage.VALIDATED}:
        return  # a file that never arrived changes nothing that was checked
    refresh_stage(upload)


def discard_upload(upload: DataUpload, actor_id: uuid.UUID) -> None:
    require_editable(upload)
    files = list(SourceFile.objects.select_for_update().filter(upload=upload))
    for file in files:
        _delete_stored(file)
    record(
        UploadAction.DISCARDED,
        actor_id=actor_id,
        business_id=upload.business_id,
        target=f"upload:{upload.id}",
        data={"files": len(files)},
    )
    upload.delete()


def refresh_stage(upload: DataUpload) -> None:
    """UPLOADED while any file is still arriving or being inspected,
    INSPECTED once every remaining file is inspected (rejected files don't
    count; they must be removed or replaced before mapping). Called whenever
    files change, so a mapped or validated upload goes back to inspection."""
    if not upload.editable:
        return
    if upload.stage in {
        UploadStage.MAPPED,
        UploadStage.VALIDATED,
        UploadStage.CONFIRMED,
        UploadStage.READY,
        UploadStage.FAILED,
    }:
        # A file changed after mapping (a correction): validate again once
        # the files are inspected. The mapping is kept as the suggestion.
        from core.validation.service import drop_results

        drop_results(upload)
    statuses = set(SourceFile.objects.filter(upload=upload).values_list("status", flat=True))
    busy = {
        SourceFile.Status.AWAITING_UPLOAD,
        SourceFile.Status.UPLOADED,
        SourceFile.Status.INSPECTING,
    }
    stage = (
        UploadStage.INSPECTED
        if SourceFile.Status.INSPECTED in statuses and not statuses & busy
        else UploadStage.UPLOADED
    )
    upload.stage = stage
    upload.updated_at = timezone.now()
    upload.save(update_fields=["stage", "updated_at"])
