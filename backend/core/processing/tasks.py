"""Background processing of a confirmed upload (issues #35, #36, #44).

1. Read the mapped sheets with the same reader and engine as the data check,
   so the rows left out and the parsed values match what the person saw.
2. Check that the result still matches the confirmed check (row and error
   counts); otherwise the files changed and nothing is guessed.
3. Apply the confirmed decisions (category spellings treated as one).
4. Record the DatasetVersion, run the module's `process`, store its facts
   and the coverage for a ReportRun, and mark the upload READY.

Idempotent (a job runs once; a retry is a new job), time-limited, retried a
limited number of times on storage hiccups, and any failure ends in FAILED
with a message a person can act on. The technical detail is kept on the job
for platform staff only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import tempfile
import traceback
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import (
    DatasetVersion,
    DataUpload,
    Job,
    ReportFact,
    ReportRun,
    SourceFile,
    UploadStage,
    ValidationRun,
)
from core.processing import coverage
from core.processing.service import (
    PROCESS_JOB,
    ProcessingAction,
    context_for,
    processing_module,
    prune_facts,
)
from core.validation import engine
from core.validation.edits import edits_digest, load_edits
from core.validation.service import module_of
from core.validation.tasks import sheet_inputs
from core.workspaces import tenancy
from core.workspaces.audit import record
from modules import base
from modules.processing import Dataset, Table

logger = logging.getLogger("profitpilot.processing")

COULD_NOT_PROCESS = (
    "We couldn't work out your numbers. Try again in a minute. If it keeps happening, "
    "contact support."
)
FILES_CHANGED = "The files changed after the data check. Check the data again, then confirm."
NOT_STARTED = "Processing couldn't start. Try again in a minute."
TOO_SLOW = (
    "Working out your numbers took too long. Try again, or split the data into smaller uploads."
)
TOO_MANY_FACTS = "This data is too detailed to report on in one go. Split it into smaller uploads."
STORAGE_RETRIES = 2
FACT_BATCH = 2000


class _Fail(Exception):
    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


def mark_not_started(business_id: str, upload_id: str, job_id: str) -> None:
    _finish_failed(uuid.UUID(business_id), uuid.UUID(upload_id), uuid.UUID(job_id), NOT_STARTED, "")


def _finish_failed(
    bid: uuid.UUID, uid: uuid.UUID, jid: uuid.UUID, message: str, detail: str
) -> None:
    with tenancy.business_scope(bid), transaction.atomic():
        Job.objects.filter(id=jid).update(
            status=Job.Status.FAILED,
            error=message,
            detail=detail[-8000:],
            finished_at=timezone.now(),
        )
        upload = DataUpload.objects.select_for_update().filter(id=uid).first()
        if upload is not None and upload.stage == UploadStage.PROCESSED:
            upload.stage = UploadStage.FAILED
            upload.updated_at = timezone.now()
            upload.save(update_fields=["stage", "updated_at"])
        record(
            ProcessingAction.FAILED,
            actor_id=None,
            business_id=bid,
            target=f"upload:{uid}",
            data={"reason": message[:200]},
        )


@shared_task(
    bind=True,
    name="core.process_upload",
    acks_late=True,
    soft_time_limit=settings.PROCESS_TIME_LIMIT_SECONDS,
    time_limit=settings.PROCESS_TIME_LIMIT_SECONDS + 30,
    max_retries=STORAGE_RETRIES,
)
def process_upload(
    self: Any, business_id: str, upload_id: str, job_id: str, actor_id: str = ""
) -> str:
    bid, uid, jid = uuid.UUID(business_id), uuid.UUID(upload_id), uuid.UUID(job_id)
    with tenancy.business_scope(bid):
        job = Job.objects.filter(id=jid, kind=PROCESS_JOB).first()
        upload = DataUpload.objects.filter(id=uid).first()
        if job is None or upload is None or job.status != Job.Status.QUEUED:
            return "skipped"  # already ran, or replaced by a newer attempt
        if upload.stage != UploadStage.PROCESSED:
            return "skipped"
        Job.objects.filter(id=jid).update(
            status=Job.Status.RUNNING,
            started_at=timezone.now(),
            attempts=job.attempts + 1,
            progress=5,
            step="Getting your files",
        )
    try:
        outcome = _process(bid, uid, jid, uuid.UUID(actor_id) if actor_id else None)
    except _Fail as exc:
        _finish_failed(bid, uid, jid, str(exc), exc.detail)
        return "failed"
    except (BotoCoreError, ClientError) as exc:
        if settings.JOB_RUNNER != "thread" and self.request.retries < STORAGE_RETRIES:
            # Storage hiccup: queue the same job again, a little later.
            with tenancy.business_scope(bid):
                Job.objects.filter(id=jid).update(status=Job.Status.QUEUED, step="Retrying")
            raise self.retry(exc=exc, countdown=30 * (self.request.retries + 1)) from exc
        logger.exception("processing.storage_failed upload=%s job=%s", uid, jid)
        _finish_failed(bid, uid, jid, COULD_NOT_PROCESS, traceback.format_exc())
        return "failed"
    except SoftTimeLimitExceeded:
        logger.warning("processing.too_slow upload=%s job=%s", uid, jid)
        _finish_failed(bid, uid, jid, TOO_SLOW, traceback.format_exc())
        return "failed"
    except Exception:
        logger.exception("processing.failed upload=%s job=%s", uid, jid)
        _finish_failed(bid, uid, jid, COULD_NOT_PROCESS, traceback.format_exc())
        return "failed"
    return outcome


def _process(bid: uuid.UUID, uid: uuid.UUID, jid: uuid.UUID, actor: uuid.UUID | None) -> str:
    def progress(percent: int, step: str) -> None:
        with tenancy.business_scope(bid):
            Job.objects.filter(id=jid).update(progress=min(percent, 99), step=step[:200])

    with tenancy.business_scope(bid):
        upload = DataUpload.objects.select_related("business").get(id=uid)
        run = (
            ValidationRun.objects.filter(upload=upload, confirmed_at__isnull=False)
            .defer("fix_rows")
            .order_by("-created_at")
            .first()
        )
        if run is None or run.summary is None:
            raise _Fail(FILES_CHANGED, "no confirmed validation run")
        # The tables as they apply to this business (e.g. no location column
        # needed with one location), exactly as the data check read them.
        module = module_of(upload)
        processor = processing_module(upload.module_key)
        ctx = context_for(upload.business)
        entries = [e for e in run.mapping.get("sheets", []) if e.get("table")]
        file_ids = {e["file_id"] for e in entries}
        files = {
            str(f.id): f
            for f in SourceFile.objects.filter(
                upload=upload, id__in=file_ids, status=SourceFile.Status.INSPECTED
            )
        }
        edits = load_edits(upload)
    if set(files) != file_ids:
        raise _Fail(FILES_CHANGED, "mapped files missing")

    with tempfile.TemporaryDirectory(prefix="pp-process-") as tmp:
        inputs = sheet_inputs(bid, module, entries, files, Path(tmp), progress, edits)
        if inputs is None:
            raise _Fail(FILES_CHANGED, "mapped sheet missing")
        cleaned = engine.clean(module, inputs)

    confirmed, now = run.summary.get("totals", {}), cleaned.result.summary["totals"]
    if (confirmed.get("received"), confirmed.get("errors")) != (now["received"], now["errors"]):
        raise _Fail(FILES_CHANGED, f"totals changed: {confirmed} -> {now}")
    if now["errors"] and not run.exclude_error_rows:
        raise _Fail(FILES_CHANGED, "errors present but not excluded")

    progress(82, "Working out your numbers")
    tables = apply_decisions(cleaned.tables, run.decisions or {})
    dataset = Dataset(
        {key: Table(key, t.fields, tuple(t.rows), tuple(t.left_out)) for key, t in tables.items()}
    )
    output = processor.process(dataset, ctx)
    facts = {kind: rows for kind, rows in output.facts.items() if rows}
    facts.update(measure_facts(module, tables))
    total_facts = sum(len(rows) for rows in facts.values())
    if total_facts > settings.REPORT_MAX_FACTS:
        raise _Fail(TOO_MANY_FACTS, f"{total_facts} facts")
    days = [r["day"] for rows in facts.values() for r in rows if isinstance(r.get("day"), dt.date)]
    meta = _json_safe(output.meta)
    cover = coverage.summarise(module, run, cleaned.result.summary, tables)
    row_counts = {
        key: {
            "received": t.received,
            "kept": len(t.rows),
            "left_out": len(t.left_out),
            "duplicates": t.duplicates,
        }
        for key, t in tables.items()
    }

    progress(90, "Saving your reports")
    with tenancy.business_scope(bid), transaction.atomic():
        locked = DataUpload.objects.select_for_update().filter(id=uid).first()
        job = Job.objects.filter(id=jid).first()
        if locked is None or job is None or job.status != Job.Status.RUNNING:
            return "skipped"
        if locked.stage != UploadStage.PROCESSED:
            return "skipped"
        described = [
            {"id": fid, "name": f.original_name[:255], "sha256": f.sha256, "size": f.size_bytes}
            for fid, f in sorted(files.items())
        ]
        version = DatasetVersion.objects.create(
            business_id=bid,
            upload=locked,
            validation_run_id=run.id,
            fingerprint=_fingerprint(
                described, run.mapping, run.decisions, run.exclude_error_rows, edits_digest(edits)
            ),
            files=described,
            mapping=run.mapping,
            decisions=run.decisions or {},
            exclude_error_rows=run.exclude_error_rows,
            row_counts=row_counts,
        )
        report = ReportRun.objects.create(
            business_id=bid,
            upload=locked,
            dataset=version,
            module_key=module.key,
            module_version=module.version,
            parameters={
                "currency": ctx.currency,
                "timezone": ctx.timezone,
                "industry": ctx.industry,
                "profile": _json_safe(dict(ctx.profile)),
                "terms": dict(ctx.terms),
            },
            coverage=cover,
            meta=meta,
            fact_counts={kind: len(rows) for kind, rows in facts.items()},
            data_start=min(days) if days else None,
            data_end=max(days) if days else None,
            created_by_id=actor,
        )
        batch: list[ReportFact] = []
        for kind, rows in facts.items():
            for row in rows:
                day = row.get("day")
                data = {k: _json_value(v) for k, v in row.items() if k != "day"}
                batch.append(
                    ReportFact(
                        business_id=bid,
                        run=report,
                        kind=kind[:32],
                        day=day if isinstance(day, dt.date) else None,
                        data=data,
                    )
                )
                if len(batch) >= FACT_BATCH:
                    ReportFact.objects.bulk_create(batch)
                    batch = []
        ReportFact.objects.bulk_create(batch)
        report.status = ReportRun.Status.READY
        report.finished_at = timezone.now()
        report.save(update_fields=["status", "finished_at"])
        locked.stage = UploadStage.READY
        locked.updated_at = timezone.now()
        locked.save(update_fields=["stage", "updated_at"])
        Job.objects.filter(id=jid).update(
            status=Job.Status.SUCCEEDED, progress=100, step="Done", finished_at=timezone.now()
        )
        record(
            ProcessingAction.GENERATED,
            actor_id=actor,
            business_id=bid,
            target=f"report_run:{report.id}",
            data={
                "upload": str(uid),
                "module": module.key,
                "module_version": module.version,
                "rows_used": cover.get("rows_used"),
                "rows_left_out": cover.get("rows_left_out"),
            },
        )
        prune_facts(settings.REPORT_RUNS_WITH_FACTS)
    return "ready"


def apply_decisions(
    tables: dict[str, engine.CleanTable], decisions: dict[str, Any]
) -> dict[str, engine.CleanTable]:
    """Spellings the person chose to treat as one category become the chosen
    spelling, in kept and left-out rows alike. The files stay unchanged."""
    renames: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for merge in decisions.get("merge_categories", []) or []:
        table, field, into = merge.get("table"), merge.get("field"), merge.get("into")
        if not (table and field and isinstance(into, str)):
            continue
        for text in merge.get("from", []) or []:
            if isinstance(text, str):
                renames[(table, field)][text.strip()] = into.strip()
    for (table_key, field), names in renames.items():
        table = tables.get(table_key)
        if table is None:
            continue
        for row in [*table.rows, *table.left_out]:
            value = row.get(field)
            if isinstance(value, str) and value.strip() in names:
                row[field] = names[value.strip()]
    return tables


def measure_facts(
    module: base.IndustryModule, tables: dict[str, engine.CleanTable]
) -> dict[str, list[dict[str, Any]]]:
    """Per day, the module's money measure (e.g. order totals) of the rows
    used and of the rows left out, so every report can say what share of the
    period's value it is based on. Kinds start with "_": they're the
    platform's, not the module's."""
    for spec in module.dataset_tables():
        table = tables.get(spec.key)
        if not spec.measure or table is None or spec.measure not in table.fields:
            continue
        date_field = next(
            (
                f.key
                for f in spec.fields
                if f.type in {"date", "datetime"} and f.key in table.fields
            ),
            None,
        )
        result: dict[str, list[dict[str, Any]]] = {}
        for kind, rows in (("_used", table.rows), ("_left_out", table.left_out)):
            buckets: dict[dt.date | None, list[float]] = defaultdict(lambda: [0, 0.0])
            for row in rows:
                value = row.get(spec.measure)
                when = row.get(date_field) if date_field else None
                day = when.date() if isinstance(when, dt.datetime) else None
                bucket = buckets[day]
                bucket[0] += 1
                if isinstance(value, int | float) and math.isfinite(value):
                    bucket[1] += float(value)
            result[kind] = [
                {"day": day, "rows": v[0], "value": round(v[1], 4)} for day, v in buckets.items()
            ]
        return result
    return {}


def _fingerprint(
    files: list[dict[str, Any]], mapping: Any, decisions: Any, exclude: bool, edits: str = ""
) -> str:
    """What the dataset was made from. Edits made in the app count only when
    there are some, so earlier fingerprints stay as they were."""
    content: dict[str, Any] = {
        "files": files,
        "mapping": mapping,
        "decisions": decisions,
        "exclude": exclude,
    }
    if edits:
        content["edits"] = edits
    payload = json.dumps(content, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _json_value(value: Any) -> Any:
    if isinstance(value, bool | str) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return str(value)


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    return _json_value(value)
