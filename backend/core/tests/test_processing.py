"""Processing confirmed uploads and reading reports (M5, issues #35, #36,
#43, #44). Storage is an in-memory S3 (moto); background jobs run inline."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any
from unittest import mock

import pytest
from django.db import DatabaseError, transaction

from core.models import DatasetVersion, Job, ReportFact, ReportRun, UploadStage
from core.processing import periods, service
from core.processing.tasks import process_upload
from core.tests.processing_helpers import make_run
from core.tests.test_validation_api import _confirm_mapping, _inspected_upload, _mapping
from core.tests.upload_helpers import fixture_bytes
from core.tests.workspace_helpers import call, invite_and_join, owner_with_business
from core.workspaces import tenancy
from modules import base
from modules.base import FieldSpec, TableSpec
from modules.processing import (
    Dataset,
    FactReader,
    FilterOption,
    Metric,
    ProcessContext,
    ProcessingModule,
    ProcessOutput,
    ReportQuery,
    Section,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner() -> tuple[Any, dict[str, Any]]:
    _, client, business = owner_with_business()
    return client, business


def _ready(owner: Any, s3: Any, capture: Any, settings: Any) -> tuple[Any, str, str]:
    """The messy sample workbook, uploaded and processed on its own."""
    settings.AUTO_EXCLUDE_MAX_SHARE = 0.02
    client, bid, uid, _ = _inspected_upload(
        owner, s3, capture, fixture_bytes("restaurant_sample_messy.xlsx"), "messy.xlsx"
    )
    _confirm_mapping(client, capture, bid, uid, _mapping(client, bid, uid)["entries"])
    return client, bid, uid


def test_confirmed_data_becomes_a_traceable_report(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, bid, uid = _ready(owner, s3, django_capture_on_commit_callbacks, settings)
    processing = call(client, "GET", f"/b/{bid}/uploads/{uid}/processing").json()
    assert processing["stage"] == "ready" and processing["run_id"]

    with tenancy.scope(business_id=uuid.UUID(bid)):
        run = ReportRun.objects.get()
        version = run.dataset
        # Issue #36: dataset version, mapping, module version, parameters, row counts.
        assert version.files[0]["sha256"] and len(version.fingerprint) == 64
        assert version.mapping["sheets"] and version.decisions["auto"] is True
        assert version.row_counts["orders"] == {
            "received": 12342,
            "kept": 12307,
            "left_out": 20,
            "duplicates": 15,
        }
        assert run.module_key == "restaurant" and run.module_version == "0.3.0"
        assert run.parameters["currency"] == "NGN"
        assert (run.data_start, run.data_end) == (dt.date(2026, 6, 1), dt.date(2026, 11, 30))
        assert run.fact_counts["sales"] > 0
        # The dataset record can't be changed afterwards.
        with pytest.raises(DatabaseError), transaction.atomic():
            DatasetVersion.objects.filter(id=version.id).update(fingerprint="x" * 64)

    report = call(client, "GET", f"/b/{bid}/reports/latest").json()
    assert report["period"]["label"] == "November 2026"
    assert report["previous"]["label"] == "October 2026"
    coverage = report["coverage"]
    assert coverage["automatic"] is True and coverage["rows_left_out_total"] == 40
    assert 0.99 < coverage["share_used"] <= 1
    assert coverage["undated_rows_left_out"] == 8  # the orders with impossible dates
    sections = {s["key"]: s for s in report["sections"]}
    assert set(sections) == {"sales", "products", "customers", "outlets", "profit", "inventory"}
    gross = next(m for m in sections["profit"]["metrics"] if m["key"] == "gross_profit")
    assert gross["value"] is None and "95%" in gross["unavailable"]
    assert report["definitions"]["revenue"].startswith("Sales:")
    # M6: the restaurant's dashboard pages come with the report.
    pages = [p["key"] for p in report["dashboards"]]
    assert pages == ["overview", "performance", "customers", "items", "profit", "stock"]
    assert report["filter_options"][0]["key"] == "outlet"


def test_periods_filters_and_history(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, bid, _ = _ready(owner, s3, django_capture_on_commit_callbacks, settings)
    base_url = f"/b/{bid}/reports/latest"
    whole = call(client, "GET", f"{base_url}?period=all").json()
    assert whole["previous"] is None
    june = call(client, "GET", f"{base_url}?period=month&anchor=2026-06-15").json()
    assert june["period"]["label"] == "June 2026" and june["previous"] is None
    quarter = call(client, "GET", f"{base_url}?period=quarter&anchor=2026-11-01").json()
    assert quarter["period"]["label"] == "Q4 2026" and quarter["previous"]["label"] == "Q3 2026"
    custom = call(client, "GET", f"{base_url}?period=custom&start=2026-11-01&end=2026-11-07")
    assert custom.json()["previous"]["start"] == "2026-10-25"
    backwards = call(client, "GET", f"{base_url}?period=custom&start=2026-11-07&end=2026-11-01")
    assert backwards.status_code == 422
    one = call(client, "GET", f"{base_url}?outlet=OUT-01").json()
    assert one["filters"] == {"outlet": "OUT-01"}
    unknown = call(client, "GET", f"{base_url}?outlet=OUT-99").json()
    assert unknown["filters"] == {}
    runs = call(client, "GET", f"/b/{bid}/reports").json()["runs"]
    assert len(runs) == 1 and runs[0]["has_numbers"] is True
    same = call(client, "GET", f"/b/{bid}/reports/{runs[0]['id']}").json()
    assert same["run"]["id"] == runs[0]["id"]


def test_every_role_can_read_reports_but_only_data_managers_see_processing() -> None:
    _, client, business = owner_with_business()
    bid = business["id"]
    run = make_run(bid)
    _, viewer = invite_and_join(client, bid, "viewer@example.com", "viewer")
    assert call(viewer, "GET", f"/b/{bid}/reports/latest").status_code == 200
    assert call(viewer, "GET", f"/b/{bid}/reports/{run.id}").status_code == 200
    assert call(viewer, "GET", f"/b/{bid}/uploads/{run.upload_id}/processing").status_code == 403


def test_no_report_yet_is_a_plain_404() -> None:
    _, client, business = owner_with_business()
    response = call(client, "GET", f"/b/{business['id']}/reports/latest")
    assert response.status_code == 404
    assert "Upload your data" in response.json()["detail"]


def test_failures_are_plain_and_can_be_retried(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    settings.AUTO_EXCLUDE_MAX_SHARE = 0.02
    client, bid, uid, _ = _inspected_upload(
        owner, s3, capture, fixture_bytes("restaurant_sample_clean.xlsx"), "clean.xlsx"
    )
    module = base.get("restaurant")
    with mock.patch.object(type(module), "process", side_effect=RuntimeError("boom at line 3")):
        _confirm_mapping(client, capture, bid, uid, _mapping(client, bid, uid)["entries"])
    failed = call(client, "GET", f"/b/{bid}/uploads/{uid}/processing").json()
    assert failed["stage"] == "failed" and failed["can_retry"] is True
    assert failed["job"]["status"] == "failed"
    assert "couldn't work out your numbers" in failed["job"]["error"]
    assert "boom" not in str(failed)  # the trace is for platform staff only
    with tenancy.scope(business_id=uuid.UUID(bid)):
        assert "boom at line 3" in Job.objects.get(kind=service.PROCESS_JOB).detail
        assert ReportRun.objects.count() == 0
    # Files can be corrected after a failure...
    assert call(client, "GET", f"/b/{bid}/uploads/{uid}").json()["editable"] is True
    # ...or processing tried again.
    with capture(execute=True):
        again = call(client, "POST", f"/b/{bid}/uploads/{uid}/processing")
    assert again.status_code == 200, again.content
    assert call(client, "GET", f"/b/{bid}/uploads/{uid}/processing").json()["stage"] == "ready"
    assert call(client, "POST", f"/b/{bid}/uploads/{uid}/processing").status_code == 409


def test_confirmed_but_never_started_can_be_started(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    """Uploads confirmed before processing existed (or whose start was lost)
    must not wait forever: they report can_retry and start on request."""
    capture = django_capture_on_commit_callbacks
    settings.AUTO_EXCLUDE_MAX_SHARE = 0.02
    client, bid, uid, _ = _inspected_upload(
        owner, s3, capture, fixture_bytes("restaurant_sample_clean.xlsx"), "clean.xlsx"
    )
    with mock.patch.object(service, "start"):
        _confirm_mapping(client, capture, bid, uid, _mapping(client, bid, uid)["entries"])
    waiting = call(client, "GET", f"/b/{bid}/uploads/{uid}/processing").json()
    assert waiting["stage"] == "confirmed" and waiting["job"] is None
    assert waiting["can_retry"] is True
    with capture(execute=True):
        started = call(client, "POST", f"/b/{bid}/uploads/{uid}/processing")
    assert started.status_code == 200, started.content
    assert call(client, "GET", f"/b/{bid}/uploads/{uid}/processing").json()["stage"] == "ready"


def test_a_job_runs_once(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    _, bid, uid = _ready(owner, s3, django_capture_on_commit_callbacks, settings)
    with tenancy.scope(business_id=uuid.UUID(bid)):
        job = Job.objects.get(kind=service.PROCESS_JOB)
    assert process_upload.run(bid, uid, str(job.id)) == "skipped"
    with tenancy.scope(business_id=uuid.UUID(bid)):
        assert ReportRun.objects.count() == 1


def test_only_the_latest_runs_keep_their_numbers(settings: Any) -> None:
    settings.REPORT_RUNS_WITH_FACTS = 2
    _, client, business = owner_with_business()
    bid = business["id"]
    runs = [make_run(bid) for _ in range(3)]
    with tenancy.scope(business_id=uuid.UUID(bid)):
        service.prune_facts(settings.REPORT_RUNS_WITH_FACTS)
        kept = set(ReportFact.objects.values_list("run_id", flat=True))
    assert kept == {runs[1].id, runs[2].id}
    gone = call(client, "GET", f"/b/{bid}/reports/{runs[0].id}")
    assert gone.status_code == 410


def test_periods_compare_only_with_covered_history() -> None:
    start, end = dt.date(2026, 6, 1), dt.date(2026, 11, 30)
    month = periods.resolve("month", data_start=start, data_end=end)
    assert month.period.label == "November 2026" and month.previous is not None
    week = periods.resolve("week", anchor=dt.date(2026, 6, 3), data_start=start, data_end=end)
    assert week.previous is None  # the week before starts in May
    sunday = periods.span("week", dt.date(2026, 11, 4), week_start=6)
    assert sunday.start == dt.date(2026, 11, 1)
    year = periods.resolve("year", data_start=start, data_end=end, compare=False)
    assert (year.period.days, year.previous) == (365, None)
    with pytest.raises(periods.PeriodError):
        periods.resolve(
            "custom",
            start=start,
            end=start + dt.timedelta(days=2000),
            data_start=start,
            data_end=end,
        )


# --- a second module works without platform changes (issue #35) -------------------


@dataclass(frozen=True)
class _Gym:
    key: str = "gym-test"
    name: str = "Gym"
    version: str = "1"

    def dataset_tables(self) -> tuple[TableSpec, ...]:
        return (
            TableSpec(
                "visits",
                "Visits",
                fields=(
                    FieldSpec("visit_date", "Date", required=True, type="date"),
                    FieldSpec("fee", "Fee", required=True, type="number"),
                ),
                required=True,
                measure="fee",
            ),
        )

    def process(self, dataset: Dataset, ctx: ProcessContext) -> ProcessOutput:
        visits = dataset.get("visits")
        rows = visits.rows if visits else ()
        return ProcessOutput(
            {"fees": [{"day": r["visit_date"].date(), "fee": r["fee"]} for r in rows]}
        )

    def report(self, facts: FactReader, query: ReportQuery, ctx: ProcessContext) -> list[Section]:
        fees = sum(r["fee"] for r in facts.rows("fees", query.period.start, query.period.end))
        return [
            Section("fees", "Fees", f"{fees:g} in fees.", [Metric("fees", "Fees", fees, "money")])
        ]

    def filter_options(self, facts: FactReader, ctx: ProcessContext) -> list[FilterOption]:
        return []

    def metric_definitions(self) -> dict[str, str]:
        return {"fees": "Fees: what members paid."}


def test_another_module_needs_no_platform_changes(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    from core.tests.upload_helpers import new_upload, put_and_complete

    gym = _Gym()
    assert isinstance(gym, ProcessingModule)
    base.register(gym)
    try:
        client, business = owner
        bid = business["id"]
        capture = django_capture_on_commit_callbacks
        uid = new_upload(client, bid)
        with tenancy.scope(business_id=uuid.UUID(bid)):
            from core.models import DataUpload

            DataUpload.objects.filter(id=uid).update(module_key=gym.key)
        csv = b"visit_date,fee\n2026-11-02,500\n2026-11-03,700\n2026-11-04,oops\n"
        put_and_complete(client, s3, capture, bid, uid, "visits.csv", csv)
        view = _mapping(client, bid, uid)
        _confirm_mapping(client, capture, bid, uid, view["entries"])
        with capture(execute=True):
            call(client, "POST", f"/b/{bid}/uploads/{uid}/confirm", {"exclude_error_rows": True})
        report = call(client, "GET", f"/b/{bid}/reports/latest").json()
        assert report["sections"][0]["verdict"] == "1200 in fees."
        assert report["coverage"]["rows_left_out"] == 1
        # No layout of its own: each section becomes a dashboard page.
        assert [p["key"] for p in report["dashboards"]] == [
            s["key"] for s in report["sections"] if not s["missing"]
        ]
    finally:
        base._registry.pop(gym.key, None)


def test_stage_is_locked_while_processing() -> None:
    _, client, business = owner_with_business()
    bid = business["id"]
    run = make_run(bid)
    with tenancy.scope(business_id=uuid.UUID(bid)):
        from core.models import DataUpload

        DataUpload.objects.filter(id=run.upload_id).update(stage=UploadStage.PROCESSED)
    started = call(
        client, "POST", f"/b/{bid}/uploads/{run.upload_id}/files", {"name": "x.csv", "size": 10}
    )
    assert started.status_code == 409
