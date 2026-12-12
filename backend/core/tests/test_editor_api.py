"""The in-app editor: fixing and adjusting rows without uploading the file
again. Storage is an in-memory S3 (moto); background jobs run inline."""

from __future__ import annotations

import hashlib
import io
import uuid
from typing import Any

import pytest
from openpyxl import load_workbook

from core.models import AuditEvent, ReportRun, RowEdit, SourceFile
from core.tests.test_validation_api import (
    _confirm_mapping,
    _inspected_upload,
    _mapping,
    _validation,
    _workbook,
)
from core.tests.workspace_helpers import call, invite_and_join, owner_with_business
from core.workspaces import tenancy

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def ask_before_leaving_rows_out(settings: Any) -> None:
    settings.AUTO_EXCLUDE_MAX_SHARE = -1


@pytest.fixture
def owner() -> tuple[Any, dict[str, Any]]:
    _, client, business = owner_with_business()
    return client, business


def _ready_upload(owner: Any, s3: Any, capture: Any) -> tuple[Any, str, str, str]:
    """The small workbook, checked, 4 bad rows left out by the person, processed."""
    client, bid, uid, fid = _inspected_upload(owner, s3, capture, _workbook())
    _confirm_mapping(client, capture, bid, uid, _mapping(client, bid, uid)["entries"])
    with capture(execute=True):
        done = call(client, "POST", f"/b/{bid}/uploads/{uid}/confirm", {"exclude_error_rows": True})
    assert done.status_code == 200, done.content
    assert call(client, "GET", f"/b/{bid}/uploads/{uid}").json()["stage"] == "ready"
    return client, bid, uid, fid


def _editor(client: Any, bid: str, uid: str) -> dict[str, Any]:
    response = call(client, "GET", f"/b/{bid}/uploads/{uid}/editor")
    assert response.status_code == 200, response.content
    data: dict[str, Any] = response.json()
    return data


def _rows(client: Any, bid: str, uid: str, query: str = "") -> dict[str, Any]:
    response = call(client, "GET", f"/b/{bid}/uploads/{uid}/editor/rows{query}")
    assert response.status_code == 200, response.content
    data: dict[str, Any] = response.json()
    return data


def _save(client: Any, capture: Any, bid: str, uid: str, changes: list[dict[str, Any]]) -> Any:
    with capture(execute=True):
        return call(client, "POST", f"/b/{bid}/uploads/{uid}/editor/changes", {"changes": changes})


def test_fixing_rows_in_the_app_updates_the_reports(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, fid = _ready_upload(owner, s3, capture)

    editor = _editor(client, bid, uid)
    assert editor["can_edit"] is True and editor["rows_to_fix"] == 4
    assert [s["sheet"] for s in editor["sheets"]] == ["Orders", "Order items", "Products"]
    orders = editor["sheets"][0]
    assert orders["rows_to_fix"] == 2
    assert {f["key"] for f in orders["fields"]} >= {"order_id", "order_datetime"}

    fix = _rows(client, bid, uid)
    assert fix["total"] == 4
    by_row = {(r["sheet"], r["row"]): r for r in fix["rows"]}
    bad_date = by_row[("Orders", 3)]
    assert bad_date["values"]["order_id"] == "A-2"
    assert [p["field"] for p in bad_date["problems"]] == ["order_datetime"]
    assert by_row[("Orders", 4)]["problems"][0]["field"] == "outlet_id"

    # A typo is caught at once, before anything is saved.
    typo = _save(
        client,
        capture,
        bid,
        uid,
        [{"file_id": fid, "sheet": "Order items", "row": 3, "values": {"quantity": "two"}}],
    )
    assert typo.status_code == 422 and "isn't a number" in typo.json()["detail"]
    with tenancy.scope(business_id=uuid.UUID(bid)):
        assert not RowEdit.objects.exists()

    reports_before = _report_runs(bid)
    saved = _save(
        client,
        capture,
        bid,
        uid,
        [
            {"file_id": fid, "sheet": "Orders", "row": 3, "values": {"order_datetime": "3/6/2026"}},
            {"file_id": fid, "sheet": "Orders", "row": 4, "values": {"outlet_id": "OUT-1"}},
            {"file_id": fid, "sheet": "Order items", "row": 3, "values": {"quantity": "2"}},
            {"file_id": fid, "sheet": "Order items", "row": 4, "removed": True},
        ],
    )
    assert saved.status_code == 200, saved.content
    assert saved.json() == {"edited": 3, "removed": 1, "undone": 0}

    # Checked again with the changes; the person's earlier choice carried
    # over, so new reports were made without another click.
    result = _validation(client, bid, uid)
    assert result["summary"]["totals"]["errors"] == 0
    assert result["summary"]["edited"] == 3 and result["summary"]["removed"] == 1
    assert result["summary"]["totals"]["received"] == 6
    assert result["stage"] == "ready"
    assert _report_runs(bid) == reports_before + 1
    with tenancy.scope(business_id=uuid.UUID(bid)):
        edit = RowEdit.objects.get(sheet="Orders", row=3)
        # Dates are kept as year-month-day, read day first.
        assert edit.values == {"order_datetime": "2026-06-03"}
        event = AuditEvent.objects.filter(action="upload.rows_edited").get()
    assert event.data["edited"] == 3 and event.data["removed"] == 1
    assert {"sheet": "Orders", "row": 4, "values": {"outlet_id": "OUT-1"}} in event.data["changes"]

    # All rows show the edits; the removed row can be found and brought back.
    everything = _rows(client, bid, uid, f"?view=all&file_id={fid}&sheet=Orders")
    assert everything["total"] == 3
    row3 = next(r for r in everything["rows"] if r["row"] == 3)
    assert row3["values"]["order_datetime"] == "2026-06-03" and row3["edited"] == ["order_datetime"]
    changed = _rows(client, bid, uid, f"?view=changed&file_id={fid}&sheet=Order%20items")
    assert [(r["row"], r["removed"]) for r in changed["rows"]] == [(3, False), (4, True)]
    found = _rows(client, bid, uid, f"?view=all&file_id={fid}&sheet=Orders&q=a-2")
    assert [r["row"] for r in found["rows"]] == [3]

    # The uploaded file itself is untouched.
    with tenancy.scope(business_id=uuid.UUID(bid)):
        stored = SourceFile.objects.get(id=fid)
    body = s3.get_object(Bucket="pp-test-bucket", Key=stored.storage_key)["Body"].read()
    assert hashlib.sha256(body).hexdigest() == stored.sha256

    # The data to keep: every column, the changes in place, the removed row gone.
    response = client.get(f"/api/b/{bid}/uploads/{uid}/editor/download.xlsx")
    assert response.status_code == 200
    book = load_workbook(io.BytesIO(b"".join(response.streaming_content)))
    assert book.sheetnames == ["Read me", "Orders", "Order items", "Products"]
    order_rows: list[list[Any]] = [[c.value for c in r] for r in book["Orders"].iter_rows()]
    assert order_rows[0] == ["order_id", "order_date", "outlet_id", "total"]
    assert order_rows[2][0] == "A-2" and order_rows[2][1].date().isoformat() == "2026-06-03"
    assert order_rows[3][2] == "OUT-1"
    assert book["Orders"].cell(row=3, column=2).fill.fgColor.rgb.endswith("FFF2CC")
    item_rows = [[c.value for c in r] for r in book["Order items"].iter_rows()]
    assert item_rows[1:] == [["A-1", "P-1", 1], ["A-2", "P-1", 2]]

    # Undo everything: the data is as uploaded and the rows need fixing again.
    with capture(execute=True):
        undone = call(client, "POST", f"/b/{bid}/uploads/{uid}/editor/undo-all")
    assert undone.json()["undone"] == 4
    assert _validation(client, bid, uid)["summary"]["totals"]["errors"] == 4


def test_undoing_one_row_and_emptying_a_cell(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, fid = _ready_upload(owner, s3, capture)
    _save(
        client, capture, bid, uid, [{"file_id": fid, "sheet": "Orders", "row": 2, "removed": True}]
    )
    assert _validation(client, bid, uid)["summary"]["removed"] == 1
    # Emptying a required cell is allowed; the data check then flags it.
    _save(
        client,
        capture,
        bid,
        uid,
        [
            {"file_id": fid, "sheet": "Orders", "row": 2, "undo": True},
            {"file_id": fid, "sheet": "Products", "row": 2, "values": {"product_name": ""}},
        ],
    )
    summary = _validation(client, bid, uid)["summary"]
    assert summary["removed"] == 0 and summary["edited"] == 1
    assert summary["totals"]["errors"] == 5


def test_changes_are_refused_while_processing_or_for_unknown_cells(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, fid = _inspected_upload(owner, s3, capture, _workbook())
    # Not checked yet: nothing to edit.
    early = _save(client, capture, bid, uid, [{"file_id": fid, "sheet": "Orders", "row": 2}])
    assert early.status_code == 409
    _confirm_mapping(client, capture, bid, uid, _mapping(client, bid, uid)["entries"])
    for change, status in [
        ({"file_id": fid, "sheet": "Nope", "row": 2}, 422),
        ({"file_id": str(uuid.uuid4()), "sheet": "Orders", "row": 2}, 422),
        ({"file_id": fid, "sheet": "Orders", "row": 2, "values": {"secret": "x"}}, 422),
        ({"file_id": fid, "sheet": "Orders", "row": 2, "values": {"order_id": "x" * 600}}, 422),
        ({"file_id": fid, "sheet": "Orders", "row": 0}, 422),
    ]:
        response = _save(client, capture, bid, uid, [change])
        assert response.status_code == status, (change, response.content)
    assert _save(client, capture, bid, uid, []).status_code == 422
    # While processing runs, the data is locked.
    with capture():
        call(client, "POST", f"/b/{bid}/uploads/{uid}/confirm", {"exclude_error_rows": True})
    locked = _save(
        client,
        capture,
        bid,
        uid,
        [{"file_id": fid, "sheet": "Orders", "row": 2, "values": {"order_id": "A-7"}}],
    )
    assert locked.status_code == 409 and "being updated" in locked.json()["detail"]
    assert _editor(client, bid, uid)["can_edit"] is False


def test_only_owners_and_analysts_edit(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _ready_upload(owner, s3, capture)
    _, viewer = invite_and_join(client, bid, "viewer@example.com", "viewer")
    for method, path in [
        ("GET", "/editor"),
        ("GET", "/editor/rows"),
        ("POST", "/editor/changes"),
        ("GET", "/editor/download.xlsx"),
    ]:
        response = call(viewer, method, f"/b/{bid}/uploads/{uid}{path}", {"changes": []})
        assert response.status_code == 403, (path, response.status_code)


def _report_runs(bid: str) -> int:
    with tenancy.scope(business_id=uuid.UUID(bid)):
        return ReportRun.objects.count()
