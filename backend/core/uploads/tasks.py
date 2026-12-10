"""Background inspection of uploaded files (issues #25, #27).

Each step updates the file's Job row in its own short transaction, so the
UI can poll progress while the work runs. Every outcome ends in SUCCEEDED or
FAILED with a reason a person can act on; nothing is swallowed.

Without a worker (Render's free plan), set CELERY_TASK_ALWAYS_EAGER=true and
the task runs inside the request that completed the upload.
"""

from __future__ import annotations

import hashlib
import logging
import tempfile
import uuid
from pathlib import Path
from typing import Any

from celery import shared_task
from defusedxml import DefusedXmlException
from django.utils import timezone

from core import profiles, storage
from core.models import DataUpload, Job, SourceFile
from core.uploads import detect, inspect, safety, service
from core.workspaces import tenancy
from core.workspaces.audit import record

logger = logging.getLogger("profitpilot.uploads")

COULD_NOT_READ = (
    "We couldn't read this file. Check that it opens in Excel, then upload it again. "
    "If it keeps happening, contact support."
)
UNSAFE_XML = (
    "This workbook contains content that can't be read safely. Open it in Excel, save it "
    "as a new .xlsx file and upload that."
)
NOT_STARTED = "Inspection couldn't start. Try again in a minute."


def _update_job(business_id: uuid.UUID, job_id: uuid.UUID, **fields: Any) -> None:
    with tenancy.business_scope(business_id):
        Job.objects.filter(id=job_id).update(**fields)


def mark_not_started(business_id: str, file_id: str, job_id: str) -> None:
    bid = uuid.UUID(business_id)
    with tenancy.business_scope(bid):
        Job.objects.filter(id=job_id).update(
            status=Job.Status.FAILED, error=NOT_STARTED, finished_at=timezone.now()
        )
        SourceFile.objects.filter(id=file_id).update(
            status=SourceFile.Status.FAILED, error=NOT_STARTED
        )


@shared_task(name="core.inspect_source_file", acks_late=True)
def inspect_source_file(business_id: str, file_id: str, job_id: str) -> str:
    bid, fid, jid = uuid.UUID(business_id), uuid.UUID(file_id), uuid.UUID(job_id)

    with tenancy.business_scope(bid):
        file = SourceFile.objects.filter(id=fid).first()
        job = Job.objects.filter(id=jid).first()
        if file is None or job is None or job.status != Job.Status.QUEUED:
            # Removed meanwhile, or already handled (a redelivered message).
            return "skipped"
        Job.objects.filter(id=jid).update(
            status=Job.Status.RUNNING,
            started_at=timezone.now(),
            attempts=job.attempts + 1,
            progress=5,
            step="Downloading the file",
        )
        SourceFile.objects.filter(id=fid).update(status=SourceFile.Status.INSPECTING)
        kind, key, name = file.kind, file.storage_key, file.original_name
        business = file.upload.business
        module = profiles.profiled(file.upload.module_key, business.industry, business.profile)

    def progress(percent: int, step: str) -> None:
        _update_job(bid, jid, progress=min(percent, 99), step=step[:200])

    try:
        with tempfile.TemporaryDirectory(prefix="pp-inspect-") as tmp:
            path = Path(tmp) / f"source.{kind}"
            with path.open("wb") as fh:
                storage.download(bid, key, fh)
            digest = _sha256(path)
            progress(8, "Checking the file is safe to open")
            safety.check_content(path, kind)
            if kind == "xlsx":
                result = inspect.inspect_xlsx(path, progress)
            else:
                result = inspect.inspect_csv(path, Path(name).stem or "Data", progress)
        progress(95, "Matching sheets to tables")
        detect.annotate(module, result)
    except safety.UnsafeFile as exc:
        _finish_rejected(bid, fid, jid, str(exc))
        return "rejected"
    except Exception as exc:
        if _caused_by_unsafe_xml(exc):
            logger.warning("uploads.unsafe_xml file=%s", fid)
            _finish_rejected(bid, fid, jid, UNSAFE_XML)
            return "rejected"
        logger.exception("uploads.inspect_failed file=%s job=%s", fid, jid)
        _finish_failed(bid, fid, jid, COULD_NOT_READ)
        return "failed"

    with tenancy.business_scope(bid):
        file = SourceFile.objects.filter(id=fid).first()
        if file is None:
            Job.objects.filter(id=jid).update(
                status=Job.Status.FAILED,
                error="The file was removed.",
                finished_at=timezone.now(),
            )
            return "removed"
        file.status = SourceFile.Status.INSPECTED
        file.inspection = result
        file.sha256 = digest
        file.inspected_at = timezone.now()
        file.error = ""
        file.save(update_fields=["status", "inspection", "sha256", "inspected_at", "error"])
        Job.objects.filter(id=jid).update(
            status=Job.Status.SUCCEEDED, progress=100, step="Done", finished_at=timezone.now()
        )
        record(
            service.UploadAction.FILE_INSPECTED,
            actor_id=None,
            business_id=bid,
            target=f"source_file:{fid}",
            data={
                "name": file.original_name[:120],
                "sheets": len(result["sheets"]),
                "rows": sum(s["row_count"] for s in result["sheets"]),
            },
        )
        _refresh(file.upload_id)
    return "inspected"


def _refresh(upload_id: uuid.UUID) -> None:
    upload = DataUpload.objects.filter(id=upload_id).first()
    if upload is not None:
        service.refresh_stage(upload)


def _finish_rejected(bid: uuid.UUID, fid: uuid.UUID, jid: uuid.UUID, message: str) -> None:
    with tenancy.business_scope(bid):
        Job.objects.filter(id=jid).update(
            status=Job.Status.FAILED, error=message, finished_at=timezone.now()
        )
        file = SourceFile.objects.filter(id=fid).first()
        if file is not None:
            service.reject(file, message, actor_id=None)
            _refresh(file.upload_id)


def _finish_failed(bid: uuid.UUID, fid: uuid.UUID, jid: uuid.UUID, message: str) -> None:
    with tenancy.business_scope(bid):
        Job.objects.filter(id=jid).update(
            status=Job.Status.FAILED, error=message, finished_at=timezone.now()
        )
        SourceFile.objects.filter(id=fid).update(status=SourceFile.Status.FAILED, error=message)
        file = SourceFile.objects.filter(id=fid).first()
        if file is not None:
            _refresh(file.upload_id)


def _caused_by_unsafe_xml(exc: BaseException | None) -> bool:
    """openpyxl wraps parser errors, so look down the chain of causes."""
    seen = 0
    while exc is not None and seen < 10:
        if isinstance(exc, DefusedXmlException):
            return True
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
