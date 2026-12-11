"""Start, follow and retry the processing of a confirmed upload (M5).

Every function runs inside the business's tenancy scope (RLS active).

Stages: CONFIRMED -> PROCESSED (files locked, the job runs) -> READY, or
FAILED with a plain reason and "Try again". A READY or FAILED upload takes
corrections again: a file change sends it back to inspection and a new data
check, while the reports already made stay until the new ones are ready.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import Business, DataUpload, Job, ReportFact, ReportRun, UploadStage
from core.uploads.service import STALE_JOB_MINUTES, UploadError, run_in_thread
from modules import base
from modules.processing import ProcessContext, ProcessingModule

logger = logging.getLogger("profitpilot.processing")

PROCESS_JOB = "process_upload"


class ProcessingAction:
    STARTED = "report.processing_started"
    GENERATED = "report.generated"
    FAILED = "report.failed"


def upload_target(upload_id: uuid.UUID) -> str:
    return f"upload:{upload_id}"


def processing_module(key: str) -> ProcessingModule:
    module = base.get(key)
    if not isinstance(module, ProcessingModule):
        raise UploadError("Reports for this kind of business aren't available yet.", 422)
    return module


def context_for(business: Business) -> ProcessContext:
    """The business settings a module reads: currency, timezone, industry and
    the owner's profile answers with defaults filled in."""
    from core import profiles

    return ProcessContext(
        currency=business.currency,
        timezone=business.timezone,
        industry=business.industry,
        profile=profiles.profile_answers(business.industry, business.profile),
        terms=profiles.terms(business.industry),
    )


def latest_job(upload: DataUpload) -> Job | None:
    job: Job | None = (
        Job.objects.filter(kind=PROCESS_JOB, target=upload_target(upload.id))
        .order_by("-created_at")
        .first()
    )
    return job


def start(upload: DataUpload, actor_id: uuid.UUID | None) -> Job:
    """Lock the files and queue processing. `upload` must be locked and
    CONFIRMED (or FAILED / stuck, to try again)."""
    if upload.stage not in {UploadStage.CONFIRMED, UploadStage.FAILED, UploadStage.PROCESSED}:
        raise UploadError("Confirm the data check before processing.")
    processing_module(upload.module_key)
    if upload.stage == UploadStage.PROCESSED and not can_retry(upload):
        raise UploadError("This upload is already being processed.")
    now = timezone.now()
    upload.stage = UploadStage.PROCESSED
    upload.updated_at = now
    upload.save(update_fields=["stage", "updated_at"])
    Job.objects.filter(
        kind=PROCESS_JOB,
        target=upload_target(upload.id),
        status__in=[Job.Status.QUEUED, Job.Status.RUNNING],
    ).update(status=Job.Status.FAILED, error="Replaced by a new attempt.", finished_at=now)
    job: Job = Job.objects.create(
        business_id=upload.business_id, kind=PROCESS_JOB, target=upload_target(upload.id)
    )
    from core.workspaces.audit import record

    record(
        ProcessingAction.STARTED,
        actor_id=actor_id,
        business_id=upload.business_id,
        target=upload_target(upload.id),
    )
    business_id, upload_id, job_id = str(upload.business_id), str(upload.id), str(job.id)
    actor = str(actor_id) if actor_id else ""

    def dispatch() -> None:
        from core.processing.tasks import mark_not_started, process_upload

        try:
            if settings.JOB_RUNNER == "thread":
                run_in_thread(process_upload, business_id, upload_id, job_id, actor)
            else:
                process_upload.delay(business_id, upload_id, job_id, actor)
        except Exception:
            logger.exception("processing.dispatch_failed job=%s", job_id)
            mark_not_started(business_id, upload_id, job_id)

    transaction.on_commit(dispatch)
    return job


def stale_after() -> timedelta:
    """A processing job older than its time limit plus a margin has died
    (e.g. the server restarted mid-job) and may be started again."""
    limit = int(getattr(settings, "PROCESS_TIME_LIMIT_SECONDS", 900))
    return min(timedelta(seconds=limit + 120), timedelta(minutes=STALE_JOB_MINUTES))


def can_retry(upload: DataUpload) -> bool:
    if upload.stage == UploadStage.FAILED:
        return True
    if upload.stage == UploadStage.CONFIRMED:
        # Confirmed but never started: confirmed before processing existed,
        # or the start was lost. Starting is safe; a running job blocks it.
        job = latest_job(upload)
        return job is None or job.status not in {Job.Status.QUEUED, Job.Status.RUNNING}
    if upload.stage != UploadStage.PROCESSED:
        return False
    job = latest_job(upload)
    if job is None or job.status == Job.Status.FAILED:
        return True
    if job.status in {Job.Status.QUEUED, Job.Status.RUNNING}:
        return job.created_at < timezone.now() - stale_after()
    return False


def latest_ready_run() -> ReportRun | None:
    run: ReportRun | None = (
        ReportRun.objects.filter(status=ReportRun.Status.READY)
        .select_related("dataset")
        .order_by("-finished_at")
        .first()
    )
    return run


def prune_facts(keep: int) -> None:
    """Facts are the bulk of report storage; keep them for the latest `keep`
    ready runs. Older runs keep their record (what was processed, when, with
    which version) but their numbers can no longer be opened."""
    old = list(
        ReportRun.objects.filter(status=ReportRun.Status.READY)
        .order_by("-finished_at")
        .values_list("id", flat=True)[keep:]
    )
    if old:
        ReportFact.objects.filter(run_id__in=old).delete()
        ReportRun.objects.filter(id__in=old).update(fact_counts={})
