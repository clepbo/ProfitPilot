"""Report runs for tests, without files or a job."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from django.utils import timezone

from core.models import DatasetVersion, DataUpload, ReportFact, ReportRun, UploadStage
from core.workspaces import tenancy

DAY = dt.date(2026, 11, 3)


def make_run(business_id: Any, facts: dict[str, list[dict[str, Any]]] | None = None) -> ReportRun:
    """A READY restaurant run with a few facts (sales of one outlet)."""
    facts = facts or {
        "sales": [
            {
                "day": DAY,
                "outlet": "OUT-01",
                "channel": "Dine-in",
                "payment": "Card",
                "status": "Completed",
                "counted": True,
                "orders": 4,
                "amount": 40000.0,
            }
        ],
        "_used": [{"day": DAY, "rows": 4, "value": 40000.0}],
    }
    bid = uuid.UUID(str(business_id))
    with tenancy.business_scope(bid):
        upload = DataUpload.objects.create(
            business_id=bid, module_key="restaurant", stage=UploadStage.READY
        )
        version = DatasetVersion.objects.create(
            business_id=bid,
            upload=upload,
            validation_run_id=uuid.uuid4(),
            fingerprint="0" * 64,
            mapping={"sheets": []},
        )
        days = [r["day"] for rows in facts.values() for r in rows if r.get("day")]
        run: ReportRun = ReportRun.objects.create(
            business_id=bid,
            upload=upload,
            dataset=version,
            module_key="restaurant",
            module_version="test",
            status=ReportRun.Status.READY,
            parameters={"currency": "NGN"},
            coverage={"rows_used": 4, "rows_left_out": 0},
            fact_counts={k: len(v) for k, v in facts.items()},
            data_start=min(days),
            data_end=max(days),
            finished_at=timezone.now(),
        )
        ReportFact.objects.bulk_create(
            ReportFact(
                business_id=bid,
                run=run,
                kind=kind,
                day=row.get("day"),
                data={k: v for k, v in row.items() if k != "day"},
            )
            for kind, rows in facts.items()
            for row in rows
        )
    return run
