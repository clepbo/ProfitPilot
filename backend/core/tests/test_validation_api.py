"""Mapping, validation and confirmation through the API (M4, issues
#29-#34). Storage is an in-memory S3 (moto); background jobs run inline."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any
from unittest import mock

import pytest

from core.models import AuditEvent, SavedMapping, ValidationIssue, ValidationRun
from core.tests.upload_helpers import fixture_bytes, new_upload, put_and_complete, xlsx_bytes
from core.tests.workspace_helpers import call, invite_and_join, owner_with_business
from core.workspaces import tenancy

pytestmark = pytest.mark.django_db

ORDERS: list[list[Any]] = [
    ["order_id", "order_date", "outlet_id", "total"],
    ["A-1", "2026-06-01", "OUT-1", 1000],
    ["A-2", "31/06/2026", "OUT-1", "₦2,500"],
    ["A-3", "2026-06-02", "", 500],
]
ITEMS: list[list[Any]] = [
    ["order_id", "product_id", "qty"],
    ["A-1", "P-1", 1],
    ["A-2", "P-1", "two"],
    ["A-9", "P-1", 1],
]
PRODUCTS: list[list[Any]] = [["product_id", "product_name", "price"], ["P-1", "Rice", 1000]]


def _workbook(orders: list[list[Any]] = ORDERS) -> bytes:
    import io

    from openpyxl import Workbook

    workbook = Workbook()
    first = workbook.active
    assert first is not None
    for title, rows, sheet in (
        ("Orders", orders, first),
        ("Order items", ITEMS, None),
        ("Products", PRODUCTS, None),
    ):
        sheet = sheet or workbook.create_sheet()
        sheet.title = title
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def ask_before_leaving_rows_out(settings: Any) -> None:
    """Most tests walk the manual confirm step; the automatic one has its own test."""
    settings.AUTO_EXCLUDE_MAX_SHARE = -1


@pytest.fixture
def owner() -> tuple[Any, dict[str, Any]]:
    _, client, business = owner_with_business()
    return client, business


def _inspected_upload(
    owner: Any, s3: Any, capture: Any, data: bytes, name: str = "Sales.xlsx"
) -> tuple[Any, str, str, str]:
    client, business = owner
    bid = business["id"]
    uid = new_upload(client, bid)
    fid, done = put_and_complete(client, s3, capture, bid, uid, name, data)
    assert done.status_code == 200, done.content
    return client, bid, uid, fid


def _mapping(client: Any, bid: str, uid: str) -> dict[str, Any]:
    response = call(client, "GET", f"/b/{bid}/uploads/{uid}/mapping")
    assert response.status_code == 200, response.content
    data: dict[str, Any] = response.json()
    return data


def _confirm_mapping(client: Any, capture: Any, bid: str, uid: str, entries: list[Any]) -> Any:
    body = {
        "sheets": [
            {
                "file_id": e["file_id"],
                "sheet": e["sheet"],
                "table": e["table"],
                "columns": e["columns"],
            }
            for e in entries
        ]
    }
    with capture(execute=True):
        return call(client, "POST", f"/b/{bid}/uploads/{uid}/mapping", body)


def _validation(client: Any, bid: str, uid: str) -> dict[str, Any]:
    response = call(client, "GET", f"/b/{bid}/uploads/{uid}/validation")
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


def test_small_workbook_end_to_end(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, fid = _inspected_upload(owner, s3, capture, _workbook())

    view = _mapping(client, bid, uid)
    assert view["can_edit"] is True
    assert {t["key"] for t in view["tables"] if t["required"]} == {
        "orders",
        "order_items",
        "products",
    }
    entries = {e["sheet"]: e for e in view["entries"]}
    assert entries["Orders"]["table"] == "orders"
    assert entries["Orders"]["columns"]["order_date"] == "order_datetime"
    assert entries["Order items"]["columns"]["qty"] == "quantity"
    assert view["problems"] == []
    orders_sheet = next(s for s in view["sheets"] if s["sheet"] == "Orders")
    assert orders_sheet["columns"][0]["samples"] == ["A-1", "A-2", "A-3"]

    response = _confirm_mapping(client, capture, bid, uid, view["entries"])
    assert response.status_code == 200, response.content
    result = _validation(client, bid, uid)
    assert result["stage"] == "validated"
    assert result["job"]["status"] == "succeeded"
    totals = result["summary"]["totals"]
    # Orders: A-2 bad date, A-3 no outlet. Items: "two", A-9 missing order.
    assert totals == {"received": 7, "valid": 3, "warnings": 0, "errors": 4}

    page = call(client, "GET", f"/b/{bid}/uploads/{uid}/validation/issues?severity=error").json()
    codes = sorted(i["code"] for i in page["issues"])
    assert codes == ["invalid_date", "invalid_number", "missing_reference", "missing_value"]
    bad_date = next(i for i in page["issues"] if i["code"] == "invalid_date")
    assert (bad_date["sheet"], bad_date["row"], bad_date["column"]) == ("Orders", 3, "order_date")
    assert bad_date["value"] == "31/06/2026" and bad_date["suggestion"]
    reformatted = call(
        client, "GET", f"/b/{bid}/uploads/{uid}/validation/issues?code=number_reformatted"
    ).json()
    assert reformatted["total"] == 1

    # Errors block confirmation unless the person chooses to leave them out.
    blocked = call(client, "POST", f"/b/{bid}/uploads/{uid}/confirm", {})
    assert blocked.status_code == 409
    assert "need correction" in blocked.json()["detail"]
    with capture() as callbacks:
        done = call(
            client, "POST", f"/b/{bid}/uploads/{uid}/confirm", {"exclude_error_rows": True}
        )
    assert done.status_code == 200, done.content
    # Confirming starts processing straight away; files are locked meanwhile.
    assert done.json()["stage"] == "processed"
    assert done.json()["exclude_error_rows"] is True
    assert done.json()["confirmed_by_name"]
    assert call(client, "GET", f"/b/{bid}/uploads/{uid}").json()["editable"] is False

    actions = _actions(bid)
    assert "upload.mapping_confirmed" in actions
    assert "upload.validated" in actions
    assert actions[-2:] == ["upload.confirmed", "report.processing_started"]
    for callback in callbacks:
        callback()
    processing = call(client, "GET", f"/b/{bid}/uploads/{uid}/processing").json()
    assert processing["stage"] == "ready", processing
    assert processing["job"]["status"] == "succeeded"
    assert _actions(bid)[-1] == "report.generated"
    # The mapping can't change once confirmed, but corrections can still be
    # added after processing (they send it back to a new check).
    detail = call(client, "GET", f"/b/{bid}/uploads/{uid}").json()
    assert detail["editable"] is True
    again = _confirm_mapping(client, capture, bid, uid, view["entries"])
    assert again.status_code == 409
    # The source file is untouched.
    with tenancy.scope(business_id=uuid.UUID(bid)):
        from core.models import SourceFile

        stored = SourceFile.objects.get(id=fid)
    body = s3.get_object(Bucket="pp-test-bucket", Key=stored.storage_key)["Body"].read()
    assert hashlib.sha256(body).hexdigest() == stored.sha256


def test_required_fields_block_the_mapping(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    entries = _mapping(client, bid, uid)["entries"]
    orders = next(e for e in entries if e["sheet"] == "Orders")
    orders["columns"]["order_date"] = None
    response = _confirm_mapping(client, capture, bid, uid, entries)
    assert response.status_code == 422
    assert "Order date and time" in response.json()["detail"]
    orders["columns"]["order_date"] = "order_datetime"
    products = next(e for e in entries if e["sheet"] == "Products")
    products["table"] = None
    response = _confirm_mapping(client, capture, bid, uid, entries)
    assert response.status_code == 422
    assert "Products" in response.json()["detail"]


@pytest.mark.parametrize(
    "change",
    [
        {"sheet": "Nope"},
        {"table": "payroll"},
        {"columns": {"not a column": None}},
        {"columns": {"order_id": "salary"}},
    ],
)
def test_unknown_names_are_refused(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any, change: dict[str, Any]
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    entries = _mapping(client, bid, uid)["entries"]
    orders = next(e for e in entries if e["sheet"] == "Orders")
    orders.update(change)
    assert _confirm_mapping(client, capture, bid, uid, entries).status_code == 422


def test_mapping_needs_every_file_inspected(owner: Any, s3: Any) -> None:
    client, business = owner
    bid = business["id"]
    uid = new_upload(client, bid)
    response = call(client, "POST", f"/b/{bid}/uploads/{uid}/mapping", {"sheets": []})
    assert response.status_code == 409


def test_confirmed_mapping_is_reused_next_time(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    entries = _mapping(client, bid, uid)["entries"]
    # The person maps "total" by hand to something else and skips a column.
    orders = next(e for e in entries if e["sheet"] == "Orders")
    orders["columns"]["total"] = "order_total"
    orders["columns"]["outlet_id"] = "outlet_id"
    items = next(e for e in entries if e["sheet"] == "Order items")
    items["table"] = "order_items"
    assert _confirm_mapping(client, capture, bid, uid, entries).status_code == 200
    with tenancy.scope(business_id=uuid.UUID(bid)):
        assert SavedMapping.objects.count() == 3

    # Next period: same columns in a CSV file with another name.
    uid2 = new_upload(client, bid)
    csv = b"Outlet_ID,Total,Order_ID,Order_Date\nOUT-1,10,B-1,2026-07-01\n"
    put_and_complete(client, s3, capture, bid, uid2, "July orders.csv", csv)
    view = _mapping(client, bid, uid2)
    entry = view["entries"][0]
    assert entry["source"] == "saved"
    assert entry["table"] == "orders"
    assert entry["columns"] == {
        "Outlet_ID": "outlet_id",
        "Total": "order_total",
        "Order_ID": "order_id",
        "Order_Date": "order_datetime",
    }


def test_replacing_a_file_after_validation_starts_again(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, fid = _inspected_upload(owner, s3, capture, _workbook())
    entries = _mapping(client, bid, uid)["entries"]
    assert _confirm_mapping(client, capture, bid, uid, entries).status_code == 200
    assert _validation(client, bid, uid)["stage"] == "validated"

    # Upload a corrected file in place of the first one.
    fixed_orders = [r[:] for r in ORDERS]
    fixed_orders[2][1] = "2026-06-30"
    fixed_orders[3][2] = "OUT-1"
    fixed = _workbook(fixed_orders)
    new_id, done = put_and_complete(client, s3, capture, bid, uid, "Sales v2.xlsx", fixed, fid)
    assert done.status_code == 200, done.content
    detail = call(client, "GET", f"/b/{bid}/uploads/{uid}").json()
    assert detail["stage"] == "inspected"
    with tenancy.scope(business_id=uuid.UUID(bid)):
        assert ValidationRun.objects.count() == 0
        assert ValidationIssue.objects.count() == 0
    view = _mapping(client, bid, uid)
    assert {e["source"] for e in view["entries"]} == {"saved"}
    assert _confirm_mapping(client, capture, bid, uid, view["entries"]).status_code == 200
    result = _validation(client, bid, uid)
    assert result["summary"]["totals"]["errors"] == 2  # the item-level ones remain
    assert new_id != fid


def test_failed_validation_can_be_retried(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    entries = _mapping(client, bid, uid)["entries"]
    with mock.patch("core.validation.tasks.storage.download", side_effect=OSError("boom")):
        assert _confirm_mapping(client, capture, bid, uid, entries).status_code == 200
    result = _validation(client, bid, uid)
    assert result["stage"] == "mapped"
    assert result["job"]["status"] == "failed"
    assert "boom" not in result["job"]["error"]
    assert result["can_retry"] is True
    with capture(execute=True):
        retried = call(client, "POST", f"/b/{bid}/uploads/{uid}/validation")
    assert retried.status_code == 200, retried.content
    assert _validation(client, bid, uid)["stage"] == "validated"
    # Nothing to retry once it worked.
    assert call(client, "POST", f"/b/{bid}/uploads/{uid}/validation").status_code == 409


def test_missing_required_tables_are_listed(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    data = xlsx_bytes(
        [["order_id", "order_date", "outlet_id", "total"], ["A-1", "2026-06-01", "O", 10]],
        "Orders",
    )
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, data)
    view = _mapping(client, bid, uid)
    assert [p["table"] for p in view["problems"]] == ["products", "order_items"]


@pytest.mark.parametrize("role", ["viewer", "manager"])
def test_only_owners_and_analysts_map_and_validate(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any, role: str
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    _, other = invite_and_join(client, bid, f"{role}@example.com", role)
    for method, path in (
        ("GET", "mapping"),
        ("POST", "mapping"),
        ("GET", "validation"),
        ("GET", "validation/issues"),
        ("POST", "confirm"),
    ):
        response = call(other, method, f"/b/{bid}/uploads/{uid}/{path}", {"sheets": []})
        assert response.status_code == 403, (method, path)


def test_messy_workbook_through_the_api(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(
        owner, s3, capture, fixture_bytes("restaurant_sample_messy.xlsx"), "messy.xlsx"
    )
    view = _mapping(client, bid, uid)
    assert view["problems"] == []
    assert _confirm_mapping(client, capture, bid, uid, view["entries"]).status_code == 200
    summary = _validation(client, bid, uid)["summary"]
    assert summary["totals"]["errors"] == 40
    groups = {(g["table"], g["code"]) for g in summary["groups"]}
    assert ("orders", "duplicate_row") in groups
    assert ("expenses", "unexpected_column") in groups
    page = call(client, "GET", f"/b/{bid}/uploads/{uid}/validation/issues?page=2").json()
    assert page["page"] == 2 and page["total"] == 68 and len(page["issues"]) == 18


def test_too_many_rows_are_refused(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any, settings: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    settings.VALIDATION_MAX_ROWS = 5
    response = _confirm_mapping(client, capture, bid, uid, _mapping(client, bid, uid)["entries"])
    assert response.status_code == 422
    assert "Split the data" in response.json()["detail"]


def test_one_data_check_at_a_time(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    entries = _mapping(client, bid, uid)["entries"]
    body = {
        "sheets": [{k: e[k] for k in ("file_id", "sheet", "table", "columns")} for e in entries]
    }
    # Without running the queued job, a second confirmation is refused.
    with capture(execute=False):
        first = call(client, "POST", f"/b/{bid}/uploads/{uid}/mapping", body)
    assert first.status_code == 200, first.content
    second = call(client, "POST", f"/b/{bid}/uploads/{uid}/mapping", body)
    assert second.status_code == 409
    assert "already running" in second.json()["detail"]


def test_download_rows_to_fix_and_merge_categories(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    data = _workbook(
        [*ORDERS, ["A-4", "@SUM(1)", "OUT-1", 10]],
    )
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, data)
    view = _mapping(client, bid, uid)
    assert view["recognised"] is False or view["problems"] == []
    assert _confirm_mapping(client, capture, bid, uid, view["entries"]).status_code == 200

    response = client.get(f"/api/b/{bid}/uploads/{uid}/validation/issues.csv?severity=error")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    assert "attachment" in response["Content-Disposition"]
    text = response.content.decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert lines[0].startswith("Table,Sheet,Row,Column,Value,Problem")
    assert any("Orders,Orders,3,order_date,31/06/2026" in line for line in lines)
    # A cell quoted from the upload can't run as a formula in Excel.
    assert ",'@SUM(1)," in text and ",@SUM(1)," not in text

    bogus = call(
        client,
        "POST",
        f"/b/{bid}/uploads/{uid}/confirm",
        {"exclude_error_rows": True, "merge_categories": ["orders.channel.nope"]},
    )
    assert bogus.status_code == 422


def test_merge_categories_is_recorded(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    products: list[list[Any]] = [
        ["product_id", "product_name", "price", "category"],
        ["P-1", "Rice", 1000, "Drinks"],
        ["P-2", "Coke", 500, "drinks"],
        ["P-3", "Malt", 500, "Beverages"],
    ]
    import io

    from openpyxl import Workbook

    workbook = Workbook()
    sheets: list[tuple[str, list[list[Any]]]] = [
        ("Orders", [ORDERS[0], ORDERS[1]]),
        ("Order items", ITEMS[:2]),
        ("Products", products),
    ]
    for index, (title, rows) in enumerate(sheets):
        sheet = workbook.active if index == 0 else workbook.create_sheet()
        assert sheet is not None
        sheet.title = title
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, buffer.getvalue())
    view = _mapping(client, bid, uid)
    assert view["recognised"] is True
    assert _confirm_mapping(client, capture, bid, uid, view["entries"]).status_code == 200
    summary = _validation(client, bid, uid)["summary"]
    assert summary["totals"]["errors"] == 0
    group = summary["category_groups"][0]
    done = call(
        client, "POST", f"/b/{bid}/uploads/{uid}/confirm", {"merge_categories": [group["id"]]}
    )
    assert done.status_code == 200, done.content
    merge = done.json()["decisions"]["merge_categories"][0]
    assert merge["into"] == "Drinks"
    assert sorted(merge["from"]) == ["Beverages", "drinks"]


def test_small_problems_are_left_out_without_asking(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    settings.AUTO_EXCLUDE_MAX_SHARE = 0.02
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(
        owner, s3, capture, fixture_bytes("restaurant_sample_messy.xlsx"), "messy.xlsx"
    )
    view = _mapping(client, bid, uid)
    assert _confirm_mapping(client, capture, bid, uid, view["entries"]).status_code == 200
    result = _validation(client, bid, uid)
    # 40 of 48,705 rows need correction: under 2%, so they're left out and
    # the spellings merged, recorded as automatic. Processing follows.
    assert result["stage"] == "ready"
    assert result["exclude_error_rows"] is True
    assert result["decisions"]["auto"] is True
    assert result["decisions"]["merge_categories"]
    with tenancy.scope(business_id=uuid.UUID(bid)):
        event = AuditEvent.objects.filter(action="upload.confirmed").get()
    assert event.data["automatic"] is True and event.data["excluded_error_rows"] is True


def test_big_problems_still_ask(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    settings.AUTO_EXCLUDE_MAX_SHARE = 0.02
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    view = _mapping(client, bid, uid)
    _confirm_mapping(client, capture, bid, uid, view["entries"])
    # 4 of 7 rows have errors: the person decides.
    assert _validation(client, bid, uid)["stage"] == "validated"


def test_ai_fills_what_our_rules_missed(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    from core.validation import ai_match

    settings.AI_MATCH_ENABLED = True
    capture = django_capture_on_commit_callbacks
    renamed = [["Txn", *ORDERS[0][1:]], *ORDERS[1:]]
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook(renamed))

    def answer(module: Any, payload: str) -> dict[str, Any]:
        assert '"Txn"' in payload and '"A-1"' in payload
        return {
            "sheets": [
                {"sheet": 0, "table": "orders", "columns": [{"column": 0, "field": "order_id"}]}
            ]
        }

    with mock.patch.object(ai_match, "_ask", side_effect=answer) as ask:
        view = _mapping(client, bid, uid)
    assert ask.called
    orders = next(e for e in view["entries"] if e["sheet"] == "Orders")
    assert orders["columns"]["Txn"] == "order_id"
    assert view["problems"] == []


def test_left_out_rows_are_measured_flagged_and_downloadable(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    import io

    from openpyxl import load_workbook

    capture = django_capture_on_commit_callbacks
    client, bid, uid, fid = _inspected_upload(owner, s3, capture, _workbook())
    view = _mapping(client, bid, uid)
    assert view["checks"] == []
    orders = next(s for s in view["sheets"] if s["sheet"] == "Orders")
    outlet = next(c for c in orders["columns"] if c["name"] == "outlet_id")
    assert (outlet["filled"], outlet["blank"]) == (2, 1)
    _confirm_mapping(client, capture, bid, uid, view["entries"])

    # What the rows needing correction are worth: A-2 (₦2,500, bad date)
    # and A-3 (500, no outlet) of 4,000 in sales; OUT-1 loses 2,500 of 3,500.
    impact = _validation(client, bid, uid)["summary"]["impact"]
    assert impact["table"] == "orders" and impact["field"] == "order_total"
    assert (impact["total"], impact["left_out"]) == (4000, 3000)
    assert impact["share"] == 0.75
    worst = impact["worst_slice"]
    assert (worst["field"], worst["value"], worst["left_out"]) == ("outlet_id", "OUT-1", 2500)

    # The matching screen now flags the sheets with problems.
    checks = {c["sheet"]: c for c in _mapping(client, bid, uid)["checks"]}
    assert checks["Orders"]["errors"] == 2
    assert checks["Order items"]["errors"] == 2
    assert checks["Products"]["errors"] == 0

    response = client.get(f"/api/b/{bid}/uploads/{uid}/validation/rows-to-fix.xlsx")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/vnd.openxmlformats")
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["Read me", "Orders", "Order items"]
    sheet = book["Orders"]
    header = [c.value for c in sheet[1]]
    assert header[0] == "Where in your file" and header[-1] == "ProfitPilot ref"
    assert "What to fix" in header
    rows = list(sheet.iter_rows(min_row=2, values_only=True))
    assert [r[header.index("Order ID")] for r in rows] == ["A-2", "A-3"]
    assert rows[0][0] == "Sales.xlsx / Orders, row 3"
    assert rows[0][-1] == f"{fid}|Orders|3"
    date_cell = sheet.cell(row=2, column=header.index("Order date and time") + 1)
    assert date_cell.fill.fgColor.rgb.endswith("FFC7CE")
    assert date_cell.comment is not None and "isn't a date" in date_cell.comment.text
    assert sheet.column_dimensions["H"].hidden or any(
        d.hidden for d in sheet.column_dimensions.values()
    )


def test_rows_to_fix_needs_problems(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    assert client.get(f"/api/b/{bid}/uploads/{uid}/validation/rows-to-fix.xlsx").status_code == 404


@pytest.mark.parametrize(
    ("impact", "expected"),
    [
        (None, True),
        ({"share": 0.001, "worst_slice": None}, True),
        ({"share": 0.03, "worst_slice": None}, False),
        ({"share": 0.001, "worst_slice": {"share": 0.04}}, True),
        ({"share": 0.001, "worst_slice": {"share": 0.2}}, False),
    ],
)
def test_leaving_rows_out_on_its_own_weighs_their_value(
    settings: Any, impact: Any, expected: bool
) -> None:
    from core.validation.service import auto_confirmable

    settings.AUTO_EXCLUDE_MAX_SHARE = 0.02
    summary = {"totals": {"received": 1000, "errors": 5}, "impact": impact}
    assert auto_confirmable(summary) is expected


def test_corrected_rows_go_back_in_place_of_the_old_ones(
    owner: Any, s3: Any, django_capture_on_commit_callbacks: Any
) -> None:
    import io

    from openpyxl import load_workbook

    capture = django_capture_on_commit_callbacks
    client, bid, uid, _ = _inspected_upload(owner, s3, capture, _workbook())
    _confirm_mapping(client, capture, bid, uid, _mapping(client, bid, uid)["entries"])
    with capture(execute=True):
        done = call(
            client, "POST", f"/b/{bid}/uploads/{uid}/confirm", {"exclude_error_rows": True}
        )
    assert done.json()["stage"] == "processed"
    assert call(client, "GET", f"/b/{bid}/uploads/{uid}").json()["stage"] == "ready"

    # The person fixes A-2's date and A-9's order in the downloaded file...
    response = client.get(f"/api/b/{bid}/uploads/{uid}/validation/rows-to-fix.xlsx")
    book = load_workbook(io.BytesIO(response.content))
    orders = book["Orders"]
    header = [c.value for c in orders[1]]
    orders.cell(row=2, column=header.index("Order date and time") + 1, value="2026-06-03")
    items = book["Order items"]
    item_header = [c.value for c in items[1]]
    for row in range(2, items.max_row + 1):
        cell = items.cell(row=row, column=item_header.index("Order ID") + 1)
        if cell.value == "A-9":
            cell.value = "A-1"
    fixed = io.BytesIO()
    book.save(fixed)

    # ...and drops it back into the same, already processed, upload.
    _, added = put_and_complete(client, s3, capture, bid, uid, "rows-to-fix.xlsx", fixed.getvalue())
    assert added.status_code == 200, added.content
    view = _mapping(client, bid, uid)
    fixes = {e["sheet"]: e for e in view["entries"] if e["source"] == "fixes"}
    assert fixes["Orders"]["table"] == "orders"
    assert fixes["Orders"]["columns"]["Order date and time"] == "order_datetime"
    assert fixes["Orders"]["columns"]["ProfitPilot ref"] is None
    assert fixes["Order items"]["table"] == "order_items"
    assert view["problems"] == [] and view["recognised"] is True
    assert _confirm_mapping(client, capture, bid, uid, view["entries"]).status_code == 200

    summary = _validation(client, bid, uid)["summary"]
    # 4 rows replaced; A-3 (no outlet) and the "two" quantity still need fixing.
    assert summary["corrected"] == 4
    assert summary["totals"]["errors"] == 2
    assert summary["totals"]["received"] == 7
    codes = {g["code"] for g in summary["groups"]}
    assert "unexpected_column" not in codes and "duplicate_key" not in codes
