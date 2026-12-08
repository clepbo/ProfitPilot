"""Data uploads (M3): upload, safety checks, inspection, detection, file
list changes, quota and audit. Storage is an in-memory S3 (moto)."""

from __future__ import annotations

import uuid
from typing import Any
from unittest import mock

import pytest
from django.core import mail

from core.models import AuditEvent, StorageUsage
from core.tests.upload_helpers import (
    BUCKET,
    fixture_bytes,
    keys,
    new_upload,
    put_and_complete,
    rezip,
    start,
    xlsx_bytes,
)
from core.tests.workspace_helpers import call, invite_and_join, owner_with_business
from core.workspaces import tenancy

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner() -> tuple[Any, dict[str, Any]]:
    _, client, business = owner_with_business()
    return client, business


def _detail(client: Any, bid: str, uid: str) -> dict[str, Any]:
    response = call(client, "GET", f"/b/{bid}/uploads/{uid}")
    assert response.status_code == 200, response.content
    data: dict[str, Any] = response.json()
    return data


def _actions(bid: str) -> list[str]:
    with tenancy.scope(business_id=uuid.UUID(bid)):
        return list(
            AuditEvent.objects.filter(business_id=bid)
            .order_by("at", "id")
            .values_list("action", flat=True)
        )


def test_clean_workbook_is_inspected_and_tables_detected(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, business = owner
    bid = business["id"]
    uid = new_upload(client, bid)
    fid, done = put_and_complete(
        client, s3, django_capture_on_commit_callbacks, bid, uid, "Sales Q1.xlsx", fixture_bytes()
    )
    assert done.status_code == 200, done.content

    detail = _detail(client, bid, uid)
    assert detail["stage"] == "inspected"
    file = detail["files"][0]
    assert file["status"] == "inspected", file
    assert file["name"] == "Sales Q1.xlsx"
    assert file["job"]["status"] == "succeeded" and file["job"]["progress"] == 100
    detected = {s["name"]: s["detected_table"] for s in file["sheets"]}
    assert detected["Orders"] == "orders"
    assert detected["Order_Items"] == "order_items"
    assert detected["README"] is None

    inspection = call(client, "GET", f"/b/{bid}/uploads/{uid}/files/{fid}/inspection").json()
    orders = next(s for s in inspection["inspection"]["sheets"] if s["name"] == "Orders")
    assert orders["row_count"] == 12327
    assert len(orders["preview"]) == 50
    assert [c["name"] for c in orders["columns"]][:2] == ["order_id", "order_datetime"]
    assert orders["columns"][1]["type"] == "date"

    # Stored under the business's prefix, with a generated name.
    (key,) = keys(s3)
    assert key.startswith(f"businesses/{bid}/uploads/{uid}/") and key.endswith(".xlsx")
    assert "Sales" not in key
    assert _actions(bid)[-3:] == ["upload.created", "upload.file_added", "upload.file_inspected"]


def test_messy_workbook_maps_renamed_columns(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, business = owner
    bid, uid = business["id"], new_upload(owner[0], business["id"])
    fid, _ = put_and_complete(
        client,
        s3,
        django_capture_on_commit_callbacks,
        bid,
        uid,
        "messy.xlsx",
        fixture_bytes("restaurant_sample_messy.xlsx"),
    )
    sheets = call(client, "GET", f"/b/{bid}/uploads/{uid}/files/{fid}/inspection").json()[
        "inspection"
    ]["sheets"]
    orders = next(s for s in sheets if s["name"] == "Orders")["detected"]
    assert orders["table"] == "orders"
    assert orders["matched_columns"]["Transaction_Date"] == "order_datetime"
    assert orders["matched_columns"]["Sales_Amount"] == "order_total"
    expenses = next(s for s in sheets if s["name"] == "Expenses")["detected"]
    assert expenses["unmatched_columns"] == ["Approved_By"]


def test_csv_with_semicolons_and_windows_text(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    data = (
        "order_id;Transaction_Date;outlet_id;Sales_Amount\n"
        "A1;2026-01-02;O1;1200\nA2;2026-01-03;O1;Café\n"
    )
    fid, done = put_and_complete(
        client,
        s3,
        django_capture_on_commit_callbacks,
        bid,
        uid,
        "orders.csv",
        data.encode("cp1252"),
    )
    assert done.status_code == 200
    result = call(client, "GET", f"/b/{bid}/uploads/{uid}/files/{fid}/inspection").json()
    inspection = result["inspection"]
    assert inspection["delimiter"] == "semicolon" and inspection["encoding"] == "cp1252"
    sheet = inspection["sheets"][0]
    assert sheet["name"] == "orders" and sheet["row_count"] == 2
    assert sheet["preview"][1][3] == "Café"
    assert sheet["detected"]["table"] == "orders"


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("data.xls", "save it as an Excel Workbook"),
        ("data.xlsm", "save it as an Excel Workbook"),
        ("notes.pdf", "Only Excel workbooks (.xlsx) and CSV files"),
        ("noextension", "Only Excel workbooks"),
    ],
)
def test_unsupported_types_are_refused_with_a_clear_message(
    owner: Any, s3: Any, name: str, message: str
) -> None:
    client, business = owner
    uid = new_upload(client, business["id"])
    response = start(client, business["id"], uid, name, 100)
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert keys(s3) == []


def test_oversize_files_are_refused(owner: Any, s3: Any, settings: Any) -> None:
    settings.UPLOAD_MAX_FILE_MB = 1
    client, business = owner
    uid = new_upload(client, business["id"])
    response = start(client, business["id"], uid, "big.xlsx", 1024 * 1024 + 1)
    assert response.status_code == 422
    assert "larger than the 1 MB limit" in response.json()["detail"]


def test_signed_url_is_short_lived_and_scoped(owner: Any, s3: Any) -> None:
    client, business = owner
    uid = new_upload(client, business["id"])
    signed = start(client, business["id"], uid, "a.csv", 10).json()["upload"]
    assert signed["method"] == "PUT"
    assert signed["expires_in"] <= 300
    assert f"businesses/{business['id']}/uploads/{uid}/" in signed["url"]
    assert "X-Amz-Expires=300" in signed["url"]
    assert "content-length" in signed["url"].lower()  # size is part of the signature
    assert signed["headers"] == {"Content-Type": "application/octet-stream"}


def test_complete_without_a_stored_file_is_refused(owner: Any, s3: Any) -> None:
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    fid = start(client, bid, uid, "a.csv", 10).json()["file"]["id"]
    response = call(client, "POST", f"/b/{bid}/uploads/{uid}/files/{fid}/complete")
    assert response.status_code == 409
    assert "didn't receive" in response.json()["detail"]


def test_stored_size_must_match_the_declared_size(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    started = start(client, bid, uid, "a.csv", 10).json()
    key = keys_from(started)
    s3.put_object(Bucket=BUCKET, Key=key, Body=b"x" * 5000)
    fid = started["file"]["id"]
    response = call(client, "POST", f"/b/{bid}/uploads/{uid}/files/{fid}/complete")
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert keys(s3) == []
    assert "upload.file_rejected" in _actions(bid)


def keys_from(started: dict[str, Any]) -> str:
    from urllib.parse import unquote, urlparse

    return unquote(urlparse(started["upload"]["url"]).path).lstrip("/").removeprefix(f"{BUCKET}/")


def _rejected(owner: Any, s3: Any, capture: Any, name: str, data: bytes) -> dict[str, Any]:
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    fid, done = put_and_complete(client, s3, capture, bid, uid, name, data)
    assert done.status_code == 200, done.content
    file: dict[str, Any] = next(f for f in _detail(client, bid, uid)["files"] if f["id"] == fid)
    assert file["status"] == "rejected", file
    assert keys(s3) == [], "a rejected file must be deleted from storage"
    assert file["job"]["status"] == "failed" and file["job"]["error"] == file["error"]
    return file


def test_content_must_match_the_extension(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    file = _rejected(owner, s3, django_capture_on_commit_callbacks, "fake.xlsx", b"a,b\n1,2\n")
    assert "not a valid Excel workbook" in file["error"]


def test_workbook_named_csv_is_refused(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    file = _rejected(
        owner, s3, django_capture_on_commit_callbacks, "data.csv", xlsx_bytes([["a", "b"]])
    )
    assert "Rename it to .xlsx" in file["error"]


def test_binary_csv_is_refused(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    file = _rejected(owner, s3, django_capture_on_commit_callbacks, "x.csv", b"a,b\x00\x01\x02")
    assert "text CSV" in file["error"]


def test_old_xls_or_encrypted_workbooks_are_refused(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600
    file = _rejected(owner, s3, django_capture_on_commit_callbacks, "locked.xlsx", data)
    assert "password" in file["error"]


def test_workbooks_with_macros_are_refused(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    data = rezip(xlsx_bytes([["a", "b"], [1, 2]]), {"xl/vbaProject.bin": b"\x00" * 100})
    file = _rejected(owner, s3, django_capture_on_commit_callbacks, "m.xlsx", data)
    assert "macros" in file["error"]


def test_zip_bombs_are_refused(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    data = rezip(xlsx_bytes([["a", "b"]]), {"xl/media/pad.bin": b"\x00" * (20 << 20)})
    file = _rejected(owner, s3, django_capture_on_commit_callbacks, "bomb.xlsx", data)
    assert "unsafe size" in file["error"]


def test_xml_entity_attacks_are_refused(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    laughs = (
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
        b'<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>'
        b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        b'<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>&lol2;</t></is></c></row>'
        b"</sheetData></worksheet>"
    )
    data = rezip(xlsx_bytes([["a", "b"]]), {}, {"xl/worksheets/sheet1.xml": laughs})
    file = _rejected(owner, s3, django_capture_on_commit_callbacks, "x.xlsx", data)
    assert "can't be read safely" in file["error"]


def test_row_cap(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    settings.UPLOAD_MAX_ROWS_PER_SHEET = 5
    rows = "a,b\n" + "".join(f"{i},{i}\n" for i in range(10))
    file = _rejected(owner, s3, django_capture_on_commit_callbacks, "r.csv", rows.encode())
    assert "more than 5 rows" in file["error"]


def test_column_cap(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    settings.UPLOAD_MAX_COLUMNS = 3
    file = _rejected(
        owner, s3, django_capture_on_commit_callbacks, "c.xlsx", xlsx_bytes([list("abcd"), [1] * 4])
    )
    assert "more than 3 columns" in file["error"]


def test_unexpected_errors_fail_with_a_readable_reason_and_can_be_retried(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    with mock.patch("core.uploads.inspect.inspect_csv", side_effect=RuntimeError("boom")):
        fid, _ = put_and_complete(
            client, s3, django_capture_on_commit_callbacks, bid, uid, "a.csv", b"a,b\n1,2\n"
        )
    file = _detail(client, bid, uid)["files"][0]
    assert file["status"] == "failed" and "couldn't read this file" in file["error"]
    assert "boom" not in file["error"]
    assert file["can_retry"] is True
    assert keys(s3), "a failed file is kept so it can be inspected again"

    with django_capture_on_commit_callbacks(execute=True):
        retried = call(client, "POST", f"/b/{bid}/uploads/{uid}/files/{fid}/inspect")
    assert retried.status_code == 200
    file = _detail(client, bid, uid)["files"][0]
    assert file["status"] == "inspected" and file["job"]["status"] == "succeeded"


def test_queue_outage_marks_the_job_failed(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    with mock.patch(
        "core.uploads.tasks.inspect_source_file.delay", side_effect=ConnectionError("down")
    ):
        put_and_complete(
            client, s3, django_capture_on_commit_callbacks, bid, uid, "a.csv", b"a,b\n1,2\n"
        )
    file = _detail(client, bid, uid)["files"][0]
    assert file["status"] == "failed" and file["job"]["status"] == "failed"
    assert "couldn't start" in file["error"]


def test_replace_and_remove_files(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    capture = django_capture_on_commit_callbacks
    first, _ = put_and_complete(client, s3, capture, bid, uid, "jan.csv", b"a,b\n1,2\n")
    second, _ = put_and_complete(
        client, s3, capture, bid, uid, "jan-fixed.csv", b"a,b\n1,3\n", replaces=first
    )
    files = _detail(client, bid, uid)["files"]
    assert [f["name"] for f in files] == ["jan-fixed.csv"]
    assert len(keys(s3)) == 1

    removed = call(client, "DELETE", f"/b/{bid}/uploads/{uid}/files/{second}")
    assert removed.status_code == 204
    assert _detail(client, bid, uid)["files"] == []
    assert keys(s3) == []
    actions = _actions(bid)
    assert "upload.file_replaced" in actions and "upload.file_removed" in actions
    with tenancy.scope(business_id=bid):
        replaced = AuditEvent.objects.get(action="upload.file_replaced")
    assert replaced.data["replaced"] == "jan.csv" and replaced.data["name"] == "jan-fixed.csv"
    assert StorageUsage.objects.get().bytes_used == 0


def test_discarding_an_upload_deletes_its_files(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    put_and_complete(client, s3, django_capture_on_commit_callbacks, bid, uid, "a.csv", b"a\n1\n")
    assert call(client, "DELETE", f"/b/{bid}/uploads/{uid}").status_code == 204
    assert keys(s3) == []
    assert call(client, "GET", f"/b/{bid}/uploads/{uid}").status_code == 404
    assert "upload.discarded" in _actions(bid)


def test_files_are_locked_once_processing_starts(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    from core.models import DataUpload, UploadStage

    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    fid, _ = put_and_complete(
        client, s3, django_capture_on_commit_callbacks, bid, uid, "a.csv", b"a\n1\n"
    )
    with tenancy.scope(business_id=bid):
        DataUpload.objects.filter(id=uid).update(stage=UploadStage.PROCESSED)
    assert call(client, "DELETE", f"/b/{bid}/uploads/{uid}/files/{fid}").status_code == 409
    assert start(client, bid, uid, "b.csv", 5).status_code == 409
    assert call(client, "DELETE", f"/b/{bid}/uploads/{uid}").status_code == 409
    assert keys(s3)


def test_file_count_limit(owner: Any, s3: Any, settings: Any) -> None:
    settings.UPLOAD_MAX_FILES_PER_UPLOAD = 2
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    assert start(client, bid, uid, "a.csv", 5).status_code == 201
    assert start(client, bid, uid, "b.csv", 5).status_code == 201
    third = start(client, bid, uid, "c.csv", 5)
    assert third.status_code == 422 and "at most 2 files" in third.json()["detail"]


def test_business_quota(owner: Any, s3: Any, settings: Any) -> None:
    settings.STORAGE_BUSINESS_QUOTA_MB = 1
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    assert start(client, bid, uid, "a.csv", 600_000).status_code == 201
    full = start(client, bid, uid, "b.csv", 600_000)
    assert full.status_code == 507
    assert "used its 1 MB" in full.json()["detail"]
    listing = call(client, "GET", f"/b/{bid}/uploads").json()
    assert listing["storage"]["used_bytes"] == 600_000


def test_total_quota_and_operator_alert(owner: Any, s3: Any, settings: Any) -> None:
    settings.STORAGE_TOTAL_QUOTA_MB = 1
    settings.STORAGE_ALERT_PERCENT = 50
    settings.OPS_ALERT_EMAILS = ["ops@example.com"]
    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    assert start(client, bid, uid, "a.csv", 400_000).status_code == 201
    assert mail.outbox == []
    assert start(client, bid, uid, "b.csv", 200_000).status_code == 201  # passes 50%
    assert [m.to for m in mail.outbox] == [["ops@example.com"]]
    assert "storage is" in mail.outbox[0].subject
    assert start(client, bid, uid, "c.csv", 100_000).status_code == 201
    assert len(mail.outbox) == 1, "at most one alert a day"
    full = start(client, bid, uid, "d.csv", 400_000)
    assert full.status_code == 507 and "storage is full" in full.json()["detail"]
    assert StorageUsage.objects.get().bytes_used == 700_000


def test_unfinished_uploads_are_cleaned_up(owner: Any, s3: Any, settings: Any) -> None:
    from datetime import timedelta

    from django.utils import timezone

    from core.models import SourceFile

    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    started = start(client, bid, uid, "a.csv", 10).json()
    s3.put_object(Bucket=BUCKET, Key=keys_from(started), Body=b"x" * 10)
    with tenancy.scope(business_id=bid):
        SourceFile.objects.update(created_at=timezone.now() - timedelta(hours=25))
    start(client, bid, uid, "b.csv", 10)
    names = [f["name"] for f in _detail(client, bid, uid)["files"]]
    assert names == ["b.csv"]
    assert keys(s3) == []
    assert StorageUsage.objects.get().bytes_used == 10


@pytest.mark.parametrize("role", ["viewer", "manager"])
def test_only_owners_and_analysts_manage_uploads(owner: Any, s3: Any, role: str) -> None:
    client, business = owner
    bid = business["id"]
    uid = new_upload(client, bid)
    _, other = invite_and_join(client, bid, f"{role}@example.com", role)
    assert call(other, "GET", f"/b/{bid}/uploads").status_code == 403
    assert call(other, "POST", f"/b/{bid}/uploads").status_code == 403
    assert call(other, "GET", f"/b/{bid}/uploads/{uid}").status_code == 403


def test_analysts_can_upload(owner: Any, s3: Any) -> None:
    client, business = owner
    _, analyst = invite_and_join(client, business["id"], "analyst@example.com", "analyst")
    assert call(analyst, "POST", f"/b/{business['id']}/uploads").status_code == 201


def test_display_names_are_cleaned() -> None:
    from core.uploads.safety import clean_display_name

    assert clean_display_name("../../etc/passwd.csv") == "passwd.csv"
    assert clean_display_name("C:\\Users\\me\\Sales.xlsx") == "Sales.xlsx"
    assert clean_display_name("a\x00b\u202ec.csv") == "abc.csv"
    assert len(clean_display_name("x" * 400 + ".xlsx")) == 255


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('=HYPERLINK("http://x")', '\'=HYPERLINK("http://x")'),
        ("+1", "'+1"),
        ("-2+3", "'-2+3"),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("\tcmd", "'\tcmd"),
        ("Jollof rice", "Jollof rice"),
        (-5, -5),
        (None, None),
    ],
)
def test_formula_injection_guard_for_exports(value: Any, expected: Any) -> None:
    from core.uploads.safety import neutralize_formula

    assert neutralize_formula(value) == expected


def test_thread_runner_for_hosts_without_a_worker(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    settings.JOB_RUNNER = "thread"
    started: list[Any] = []

    class InlineThread:
        def __init__(self, target: Any, **_: Any) -> None:
            self.target = target

        def start(self) -> None:
            started.append(self)
            with mock.patch("core.uploads.service.connections.close_all"):
                self.target()

    client, business = owner
    bid, uid = business["id"], new_upload(client, business["id"])
    with mock.patch("core.uploads.service.new_thread", InlineThread):
        put_and_complete(
            client, s3, django_capture_on_commit_callbacks, bid, uid, "a.csv", b"a,b\n1,2\n"
        )
    assert len(started) == 1
    assert _detail(client, bid, uid)["files"][0]["status"] == "inspected"


def test_previews_are_capped_for_huge_workbooks(monkeypatch: Any) -> None:
    from core.uploads import inspect

    monkeypatch.setattr(inspect, "MAX_PREVIEW_CELLS", 300)
    sheet = {"columns": [{}] * 10, "preview": [[1] * 10] * 50, "notes": []}
    result = inspect.limit_previews({"sheets": [dict(sheet, notes=[]), dict(sheet, notes=[])]})
    assert [len(s["preview"]) for s in result["sheets"]] == [30, 0]
    assert "shortened" in result["sheets"][0]["notes"][0]
