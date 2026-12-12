"""Background validation of an upload's mapped data (issues #31, #32).

Reads each mapped sheet from storage, runs the checks and stores the
summary and issues. The source files are only read. Every outcome ends in
SUCCEEDED or FAILED with a reason a person can act on.
"""

from __future__ import annotations

import logging
import tempfile
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from core import storage
from core.models import DataUpload, Job, SourceFile, UploadStage, ValidationIssue, ValidationRun
from core.validation import engine
from core.validation.edits import SheetEdits, carried_choice, load_edits
from core.validation.mapping import REF_HEADER
from core.validation.reader import read_sheet
from core.validation.service import ValidationAction, auto_confirmable, confirm, module_of
from core.workspaces import tenancy
from core.workspaces.audit import record
from modules.base import IndustryModule

logger = logging.getLogger("profitpilot.validation")

COULD_NOT_CHECK = (
    "We couldn't check this data. Try again in a minute. If it keeps happening, contact support."
)
FILES_CHANGED = "The files changed while they were being checked."
NOT_STARTED = "The data check couldn't start. Try again in a minute."


def mark_not_started(business_id: str, job_id: str) -> None:
    with tenancy.business_scope(uuid.UUID(business_id)):
        Job.objects.filter(id=job_id).update(
            status=Job.Status.FAILED, error=NOT_STARTED, finished_at=timezone.now()
        )


def _fail(bid: uuid.UUID, jid: uuid.UUID, message: str) -> None:
    with tenancy.business_scope(bid):
        Job.objects.filter(id=jid).update(
            status=Job.Status.FAILED, error=message, finished_at=timezone.now()
        )


@shared_task(name="core.validate_upload", acks_late=True)
def validate_upload(business_id: str, run_id: str, job_id: str) -> str:
    bid, rid, jid = uuid.UUID(business_id), uuid.UUID(run_id), uuid.UUID(job_id)

    with tenancy.business_scope(bid):
        run = ValidationRun.objects.filter(id=rid).select_related("upload").first()
        job = Job.objects.filter(id=jid).first()
        if run is None or job is None or job.status != Job.Status.QUEUED:
            return "skipped"
        Job.objects.filter(id=jid).update(
            status=Job.Status.RUNNING,
            started_at=timezone.now(),
            attempts=job.attempts + 1,
            progress=5,
            step="Getting the files",
        )
        upload = run.upload
        module = module_of(upload)
        entries = [e for e in run.mapping.get("sheets", []) if e.get("table")]
        file_ids = {e["file_id"] for e in entries}
        files = {
            str(f.id): f
            for f in SourceFile.objects.filter(
                upload=upload, id__in=file_ids, status=SourceFile.Status.INSPECTED
            )
        }
        edits = load_edits(upload)

    def progress(percent: int, step: str) -> None:
        with tenancy.business_scope(bid):
            Job.objects.filter(id=jid).update(progress=min(percent, 99), step=step[:200])

    if set(files) != file_ids:
        _fail(bid, jid, FILES_CHANGED)
        return "changed"

    try:
        with tempfile.TemporaryDirectory(prefix="pp-validate-") as tmp:
            inputs = sheet_inputs(bid, module, entries, files, Path(tmp), progress, edits)
            if inputs is None:
                _fail(bid, jid, FILES_CHANGED)
                return "changed"
            result = engine.validate(module, inputs)
    except Exception:
        logger.exception("validation.failed run=%s job=%s", rid, jid)
        _fail(bid, jid, COULD_NOT_CHECK)
        return "failed"

    progress(90, "Saving the results")
    with tenancy.business_scope(bid), transaction.atomic():
        upload_row = DataUpload.objects.select_for_update().filter(id=upload.id).first()
        run = ValidationRun.objects.filter(id=rid).first()
        if upload_row is None or run is None:
            Job.objects.filter(id=jid).update(
                status=Job.Status.FAILED, error=FILES_CHANGED, finished_at=timezone.now()
            )
            return "changed"
        ValidationIssue.objects.bulk_create(
            [_issue_row(bid, run, issue) for issue in result.issues], batch_size=1000
        )
        run.summary = result.summary
        run.fix_rows = result.fix if result.fix.get("total") else None
        run.finished_at = timezone.now()
        run.save(update_fields=["summary", "fix_rows", "finished_at"])
        Job.objects.filter(id=jid).update(
            status=Job.Status.SUCCEEDED, progress=100, step="Done", finished_at=timezone.now()
        )
        if upload_row.stage == UploadStage.MAPPED:
            upload_row.stage = UploadStage.VALIDATED
            upload_row.updated_at = timezone.now()
            upload_row.save(update_fields=["stage", "updated_at"])
        record(
            ValidationAction.VALIDATED,
            actor_id=None,
            business_id=bid,
            target=f"upload:{upload.id}",
            data=result.summary["totals"],
        )
        carried = carried_choice(run, result.summary)
        if upload_row.stage == UploadStage.VALIDATED and auto_confirmable(result.summary):
            # Nothing big is wrong: carry on without asking (decided 2026-12-08).
            # The rows left out and the merged spellings are recorded and shown.
            confirm(
                upload_row,
                actor_id=upload_row.mapped_by_id,
                exclude_error_rows=True,
                merge_categories=[g["id"] for g in result.summary.get("category_groups", [])],
                auto=True,
            )
        elif upload_row.stage == UploadStage.VALIDATED and carried is not None:
            # Rows were edited in the app after the person confirmed: nothing got
            # worse, so their earlier choices stand and the reports update.
            actor = carried["actor"]
            confirm(
                upload_row,
                actor_id=uuid.UUID(actor) if actor else upload_row.mapped_by_id,
                exclude_error_rows=carried["exclude_error_rows"],
                merge_categories=carried["merge_categories"],
            )
    return "validated"


def sheet_inputs(
    bid: uuid.UUID,
    module: IndustryModule,
    entries: list[dict[str, Any]],
    files: dict[str, SourceFile],
    tmp: Path,
    progress: Callable[[int, str], None],
    edits: dict[tuple[str, str], SheetEdits] | None = None,
) -> list[engine.SheetInput] | None:
    """Download the mapped files into `tmp` and stream each mapped sheet, the
    same way for the data check and for processing (M5), so both read the
    same rows. None if a sheet is no longer in its file."""
    tables = {t.key: t for t in module.dataset_tables()}
    paths: dict[str, Path] = {}
    for file_id, file in files.items():
        path = tmp / f"{file_id}.{file.kind}"
        with path.open("wb") as fh:
            storage.download(bid, file.storage_key, fh)
        paths[file_id] = path
    inputs = []
    total = max(len(entries), 1)
    for index, entry in enumerate(entries):
        file = files[entry["file_id"]]
        inspection = file.inspection or {}
        sheet = next((s for s in inspection.get("sheets", []) if s["name"] == entry["sheet"]), None)
        if sheet is None:
            return None
        columns = {c: f for c, f in entry["columns"].items() if f}
        fixes = REF_HEADER in [c.get("name") for c in sheet.get("columns", [])]
        read = [*columns, REF_HEADER] if fixes else list(columns)
        changed = (edits or {}).get((entry["file_id"], entry["sheet"]), SheetEdits())
        inputs.append(
            engine.SheetInput(
                file_id=entry["file_id"],
                file_name=file.original_name,
                sheet=entry["sheet"],
                table=tables[entry["table"]],
                columns=columns,
                unmapped=[c for c, f in entry["columns"].items() if not f],
                fixes=fixes,
                edits=changed.values,
                removed=changed.removed,
                rows=_reporting(
                    read_sheet(paths[entry["file_id"]], file.kind, sheet, inspection, read),
                    progress,
                    10 + int(70 * index / total),
                    f"Reading {entry['sheet']}",
                ),
            )
        )
    return inputs


def _reporting(
    rows: Iterator[tuple[int, list[Any]]], progress: Any, percent: int, step: str
) -> Iterator[tuple[int, list[Any]]]:
    progress(percent, step)
    yield from rows


def _issue_row(bid: uuid.UUID, run: ValidationRun, issue: engine.Issue) -> ValidationIssue:
    try:
        file_id: uuid.UUID | None = uuid.UUID(issue.file_id)
    except ValueError:
        file_id = None
    return ValidationIssue(
        business_id=bid,
        run=run,
        table=issue.table[:64],
        file_id=file_id,
        sheet=issue.sheet[:255],
        row=issue.row,
        column=issue.column[:255],
        field=issue.field[:64],
        severity=issue.severity,
        code=issue.code[:32],
        message=issue.message,
        suggestion=issue.suggestion,
        value=issue.value[:100],
    )
