"""Mapping, validation and confirmation of an upload (issues #29-#34).
Every function runs inside the business's tenancy scope (RLS active)."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core import profiles
from core.models import (
    DataUpload,
    Job,
    SavedMapping,
    SourceFile,
    UploadStage,
    ValidationRun,
)
from core.uploads.service import STALE_JOB_MINUTES, UploadError, run_in_thread
from core.validation import ai_match, mapping
from core.workspaces.audit import record
from modules.base import IndustryModule

logger = logging.getLogger("profitpilot.validation")

VALIDATE_JOB = "validate_upload"
MAPPABLE_STAGES = frozenset({UploadStage.INSPECTED, UploadStage.MAPPED, UploadStage.VALIDATED})
SAMPLES_PER_COLUMN = 3


class ValidationAction:
    MAPPING_CONFIRMED = "upload.mapping_confirmed"
    VALIDATED = "upload.validated"
    CONFIRMED = "upload.confirmed"


def run_target(run_id: uuid.UUID) -> str:
    return f"validation_run:{run_id}"


def module_of(upload: DataUpload) -> IndustryModule:
    """The upload's module, adjusted to the business's profile answers."""
    business = upload.business
    return profiles.profiled(upload.module_key, business.industry, business.profile)


def current_files(upload: DataUpload) -> list[SourceFile]:
    return list(
        SourceFile.objects.filter(
            upload=upload, status=SourceFile.Status.INSPECTED, replaces__isnull=True
        ).order_by("created_at")
    )


def _saved(module_key: str) -> dict[str, dict[str, Any]]:
    return {
        s.signature: {"table": s.table, "columns": s.columns}
        for s in SavedMapping.objects.filter(module_key=module_key)
    }


def _samples(sheet: mapping.Sheet) -> dict[str, list[Any]]:
    samples: dict[str, list[Any]] = {name: [] for name in sheet.column_names}
    for row in sheet.preview:
        for name, value in zip(sheet.column_names, row, strict=False):
            if value not in (None, "") and len(samples[name]) < SAMPLES_PER_COLUMN:
                samples[name].append(value)
    return samples


def mapping_view(upload: DataUpload) -> dict[str, Any]:
    """Everything the mapping screen needs: the module's tables and fields,
    the sheets with sample values, the suggested mapping and what's missing."""
    module = module_of(upload)
    sheets = mapping.sheets_of(current_files(upload))
    entries = mapping.suggest(module, sheets, upload.mapping, _saved(module.key))
    found = mapping.problems(module, sheets, entries)
    samples = [_samples(s) for s in sheets]
    if (
        upload.stage in MAPPABLE_STAGES
        and ai_match.enabled()
        and (found or any(e["table"] and e["level"] != "high" for e in entries))
    ):
        # Our rules left something unsure or missing: ask Claude, then check again.
        files = "|".join(f"{s.file_id}:{s.name}:{','.join(s.column_names)}" for s in sheets)
        hint = ai_match.suggest(module, sheets, samples, f"{upload.id}|{files}")
        if hint:
            entries = ai_match.merge(module, entries, hint)
            found = mapping.problems(module, sheets, entries)
    return {
        "can_edit": upload.stage in MAPPABLE_STAGES,
        "tables": [
            {
                "key": t.key,
                "label": t.label,
                "description": t.description,
                "required": t.required,
                "fields": [
                    {
                        "key": f.key,
                        "label": f.label,
                        "required": f.required,
                        "type": f.type,
                        "synonyms": list(f.synonyms),
                    }
                    for f in t.fields
                ],
            }
            for t in module.dataset_tables()
        ],
        "sheets": [
            {
                "file_id": s.file_id,
                "file_name": s.file_name,
                "sheet": s.name,
                "row_count": s.row_count,
                "columns": [
                    {
                        "name": c["name"],
                        "type": c.get("type", ""),
                        "filled": c.get("filled"),
                        "blank": c.get("blank"),
                        "samples": samples[i][c["name"]],
                    }
                    for c in s.columns
                ],
            }
            for i, s in enumerate(sheets)
        ],
        "entries": entries,
        "problems": found,
        "recognised": mapping.recognised(entries, found),
        "checks": _checks(upload),
    }


def _checks(upload: DataUpload) -> list[dict[str, Any]]:
    """Per sheet, what the latest data check found, so the matching screen
    can flag the sheets with problems."""
    run = latest_run(upload)
    if run is None or not run.summary:
        return []
    return [
        {
            "file_id": s["file_id"],
            "sheet": s["sheet"],
            "table": t["table"],
            "errors": s.get("errors", 0),
            "warnings": s.get("warnings", 0),
        }
        for t in run.summary.get("tables", [])
        for s in t.get("sheets", [])
    ]


def lock_upload(upload_id: uuid.UUID) -> DataUpload | None:
    found: DataUpload | None = DataUpload.objects.select_for_update().filter(id=upload_id).first()
    return found


def confirm_mapping(
    upload: DataUpload, actor_id: uuid.UUID, requested: list[dict[str, Any]]
) -> ValidationRun:
    """Save the person's mapping, remember it for next time and start
    validation. `upload` must be locked (lock_upload)."""
    if upload.stage not in MAPPABLE_STAGES:
        raise UploadError("The mapping can't be changed at this stage.")
    require_idle()
    module = module_of(upload)
    sheets = mapping.sheets_of(current_files(upload))
    try:
        entries = mapping.clean(module, sheets, requested)
    except mapping.MappingInvalid as exc:
        raise UploadError(str(exc), 422) from exc
    found = mapping.problems(module, sheets, entries)
    if found:
        raise UploadError(" ".join(p["message"] for p in found[:5]), 422)
    rows = {(s.file_id, s.name): s.row_count for s in sheets}
    total = sum(rows[(e["file_id"], e["sheet"])] for e in entries if e["table"])
    if total > settings.VALIDATION_MAX_ROWS:
        raise UploadError(
            f"These sheets have {total:,} rows; one upload can check up to "
            f"{settings.VALIDATION_MAX_ROWS:,}. Split the data into smaller uploads, for "
            "example one per month.",
            422,
        )

    now = timezone.now()
    upload.mapping = {"sheets": entries}
    upload.mapped_at = now
    upload.mapped_by_id = actor_id
    upload.stage = UploadStage.MAPPED
    upload.updated_at = now
    upload.save(update_fields=["mapping", "mapped_at", "mapped_by_id", "stage", "updated_at"])

    by_key = {(s.file_id, s.name): s for s in sheets}
    for entry in entries:
        sheet = by_key[(entry["file_id"], entry["sheet"])]
        if sheet.is_fixes:
            continue  # a one-off file of corrections, not a layout to remember
        remembered = mapping.saved_entry(entry)
        SavedMapping.objects.update_or_create(
            business_id=upload.business_id,
            module_key=module.key,
            signature=mapping.signature(module.key, sheet.column_names),
            defaults={**remembered, "updated_by_id": actor_id, "updated_at": now},
        )
    record(
        ValidationAction.MAPPING_CONFIRMED,
        actor_id=actor_id,
        business_id=upload.business_id,
        target=f"upload:{upload.id}",
        data={"tables": sorted({e["table"] for e in entries if e["table"]})},
    )
    return start_validation(upload)


def require_idle() -> None:
    """One data check at a time per business: each reads whole files into
    memory, so repeated clicks or scripts can't pile them up."""
    recent = timezone.now() - timedelta(minutes=STALE_JOB_MINUTES)
    busy = Job.objects.filter(
        kind=VALIDATE_JOB,
        status__in=[Job.Status.QUEUED, Job.Status.RUNNING],
        created_at__gte=recent,
    ).exists()
    if busy:
        raise UploadError("A data check is already running for this business. Try again soon.")


def start_validation(upload: DataUpload) -> ValidationRun:
    """Replace any earlier results with a new run and queue it."""
    module = module_of(upload)
    ValidationRun.objects.filter(upload=upload).delete()
    run: ValidationRun = ValidationRun.objects.create(
        business_id=upload.business_id,
        upload=upload,
        mapping=upload.mapping or {"sheets": []},
        module_version=module.version,
    )
    job: Job = Job.objects.create(
        business_id=upload.business_id, kind=VALIDATE_JOB, target=run_target(run.id)
    )
    business_id, run_id, job_id = str(upload.business_id), str(run.id), str(job.id)

    def dispatch() -> None:
        from core.validation.tasks import mark_not_started, validate_upload

        try:
            if settings.JOB_RUNNER == "thread":
                run_in_thread(validate_upload, business_id, run_id, job_id)
            else:
                validate_upload.delay(business_id, run_id, job_id)
        except Exception:
            logger.exception("validation.dispatch_failed job=%s", job_id)
            mark_not_started(business_id, job_id)

    transaction.on_commit(dispatch)
    return run


def latest_run(upload: DataUpload) -> ValidationRun | None:
    run: ValidationRun | None = (
        ValidationRun.objects.filter(upload=upload)
        .defer("fix_rows")
        .order_by("-created_at")
        .first()
    )
    return run


def run_job(run: ValidationRun) -> Job | None:
    job: Job | None = (
        Job.objects.filter(target=run_target(run.id), kind=VALIDATE_JOB)
        .order_by("-created_at")
        .first()
    )
    return job


def can_retry(upload: DataUpload, run: ValidationRun | None, job: Job | None) -> bool:
    """Validation can be started again when it failed or got stuck."""
    if upload.stage != UploadStage.MAPPED or not upload.mapping:
        return False
    if run is None or job is None or job.status == Job.Status.FAILED:
        return True
    if job.status in {Job.Status.QUEUED, Job.Status.RUNNING}:
        return job.created_at < timezone.now() - timedelta(minutes=STALE_JOB_MINUTES)
    return False


def auto_confirmable(summary: dict[str, Any]) -> bool:
    """Small problems don't stop the person. Rows with errors may be left out
    without asking only when they are at most AUTO_EXCLUDE_MAX_SHARE of all
    rows AND of the sales value, and no outlet or month loses more than
    AUTO_EXCLUDE_MAX_SLICE_SHARE of its value. Otherwise the person decides."""
    totals = summary.get("totals", {})
    received = int(totals.get("received", 0))
    errors = int(totals.get("errors", 0))
    limit = settings.AUTO_EXCLUDE_MAX_SHARE
    if not (received > errors and errors <= received * limit):
        return False
    impact = summary.get("impact")
    if not errors or not impact:
        return True
    if float(impact.get("share", 0)) > limit:
        return False
    worst = impact.get("worst_slice")
    return not (worst and float(worst.get("share", 0)) > settings.AUTO_EXCLUDE_MAX_SLICE_SHARE)


def confirm(
    upload: DataUpload,
    actor_id: uuid.UUID | None,
    exclude_error_rows: bool,
    merge_categories: list[str] | None = None,
    auto: bool = False,
) -> ValidationRun:
    """The person accepts the warnings (issue #34). Rows with errors block
    processing unless they choose to leave them out, which is recorded.
    `upload` must be locked."""
    if upload.stage != UploadStage.VALIDATED:
        raise UploadError("Check the data quality first; validation hasn't finished.")
    run = latest_run(upload)
    if run is None or run.summary is None:
        raise UploadError("Check the data quality first; validation hasn't finished.")
    totals = run.summary["totals"]
    errors = int(totals.get("errors", 0))
    if errors and not exclude_error_rows:
        raise UploadError(
            f"{errors:,} rows need correction. Upload corrected files, or choose to leave "
            "those rows out."
        )
    if totals.get("received", 0) - (errors if exclude_error_rows else 0) <= 0:
        raise UploadError("There are no rows left to process.")
    groups = {g["id"]: g for g in run.summary.get("category_groups", [])}
    unknown = set(merge_categories or []) - set(groups)
    if unknown:
        raise UploadError("Those categories aren't part of this data check.", 422)
    merges = [
        {
            "id": g["id"],
            "table": g["table"],
            "field": g["field"],
            "into": g["preferred"],
            "from": [v["text"] for v in g["variants"] if v["text"] != g["preferred"]],
        }
        for gid in dict.fromkeys(merge_categories or [])
        for g in [groups[gid]]
    ]
    now = timezone.now()
    run.confirmed_at = now
    run.confirmed_by_id = actor_id
    run.exclude_error_rows = bool(errors and exclude_error_rows)
    run.decisions = {"merge_categories": merges, "auto": auto}
    run.save(update_fields=["confirmed_at", "confirmed_by_id", "exclude_error_rows", "decisions"])
    upload.stage = UploadStage.CONFIRMED
    upload.updated_at = now
    upload.save(update_fields=["stage", "updated_at"])
    record(
        ValidationAction.CONFIRMED,
        actor_id=actor_id,
        business_id=upload.business_id,
        target=f"upload:{upload.id}",
        data={
            "rows": totals.get("received", 0),
            "warnings": totals.get("warnings", 0),
            "errors": errors,
            "excluded_error_rows": run.exclude_error_rows,
            "merged_categories": len(merges),
            "automatic": auto,
        },
    )
    # Least work for the owner: processing starts as soon as the data is confirmed.
    from core.processing import service as processing

    processing.start(upload, actor_id)
    return run


def drop_results(upload: DataUpload) -> None:
    """Files changed after mapping: the results no longer describe them."""
    ValidationRun.objects.filter(upload=upload).delete()
