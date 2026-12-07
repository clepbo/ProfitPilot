"""The validation checks against the synthetic workbooks. The messy
workbook's README sheet is the test oracle: each injected problem must be
reported with the expected severity and count. The clean workbook must pass
without errors. No database needed."""

from __future__ import annotations

from collections import Counter
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from core.uploads import detect, inspect
from core.validation import engine, mapping
from core.validation.reader import read_sheet
from modules.restaurant.module import module as restaurant

FIXTURES = Path(__file__).resolve().parents[2] / "modules" / "restaurant" / "tests" / "fixtures"


@cache
def _inspected(name: str) -> dict[str, Any]:
    result = inspect.inspect_xlsx(FIXTURES / name, lambda *_: None)
    return detect.annotate(restaurant, result)


def run(name: str, change: Any = None) -> engine.Result:
    path = FIXTURES / name
    inspection = _inspected(name)
    file = SimpleNamespace(id="f1", original_name=name, inspection=inspection)
    sheets = mapping.sheets_of([file])
    entries = mapping.suggest(restaurant, sheets, None, {})
    if change:
        change(entries)
    assert mapping.problems(restaurant, sheets, entries) == []
    by_name = {s["name"]: s for s in inspection["sheets"]}
    tables = {t.key: t for t in restaurant.dataset_tables()}
    inputs = []
    for entry in entries:
        if not entry["table"]:
            continue
        columns = {c: f for c, f in entry["columns"].items() if f}
        inputs.append(
            engine.SheetInput(
                file_id="f1",
                file_name=name,
                sheet=entry["sheet"],
                table=tables[entry["table"]],
                columns=columns,
                unmapped=[c for c, f in entry["columns"].items() if not f],
                rows=read_sheet(path, "xlsx", by_name[entry["sheet"]], inspection, list(columns)),
            )
        )
    return engine.validate(restaurant, inputs)


def groups(result: engine.Result) -> dict[tuple[str, str, str], dict[str, Any]]:
    return {(g["table"], g["field"], g["code"]): g for g in result.summary["groups"]}


@pytest.fixture(scope="module")
def messy() -> engine.Result:
    return run("restaurant_sample_messy.xlsx")


def test_renamed_columns_are_mapped_through_synonyms() -> None:
    file = SimpleNamespace(
        id="f1",
        original_name="m.xlsx",
        inspection=_inspected("restaurant_sample_messy.xlsx"),
    )
    entries = {
        e["sheet"]: e for e in mapping.suggest(restaurant, mapping.sheets_of([file]), None, {})
    }
    assert entries["Orders"]["columns"]["Transaction_Date"] == "order_datetime"
    assert entries["Orders"]["columns"]["Sales_Amount"] == "order_total"
    assert entries["Products"]["columns"]["Item_Name"] == "product_name"
    assert entries["Order_Items"]["columns"]["Item_Code"] == "product_id"
    assert entries["README"]["table"] is None


def test_clean_workbook_has_no_errors() -> None:
    result = run("restaurant_sample_clean.xlsx")
    errors = [g for g in result.summary["groups"] if g["severity"] == "error"]
    assert errors == []
    assert result.summary["totals"]["errors"] == 0
    assert result.summary["totals"]["received"] > 40_000


def test_exact_duplicate_orders_are_warnings(messy: engine.Result) -> None:
    group = groups(messy)[("orders", "", "duplicate_row")]
    assert group["count"] == 15
    assert group["severity"] == "warning"


def test_invalid_order_dates(messy: engine.Result) -> None:
    g = groups(messy)
    invalid = g[("orders", "order_datetime", "invalid_date")]["count"]
    blank = g[("orders", "order_datetime", "missing_value")]["count"]
    assert invalid + blank == 8
    assert g[("orders", "order_datetime", "invalid_date")]["severity"] == "error"


def test_bad_quantities_are_errors(messy: engine.Result) -> None:
    g = groups(messy)
    count = sum(
        g[("order_items", "quantity", code)]["count"]
        for code in ("invalid_number", "not_positive", "missing_value")
        if ("order_items", "quantity", code) in g
    )
    assert count == 10


def test_orphan_and_unknown_product_lines(messy: engine.Result) -> None:
    g = groups(messy)
    assert g[("order_items", "order_id", "missing_reference")]["count"] == 6
    assert g[("order_items", "product_id", "missing_reference")]["count"] == 4
    assert g[("order_items", "product_id", "missing_reference")]["severity"] == "error"
    values = {
        i.value for i in messy.issues if i.code == "missing_reference" and i.field == "product_id"
    }
    assert values == {"PRD-404"}


def test_inconsistent_drink_categories(messy: engine.Result) -> None:
    flagged = [
        i for i in messy.issues if i.code == "inconsistent_category" and i.table == "products"
    ]
    assert {i.value for i in flagged} == {"drinks", "Beverages"}
    assert len(flagged) == 4  # the other 2 of the 6 drinks already use "Drinks"
    assert all(i.severity == "warning" for i in flagged)
    assert "Drinks" in flagged[0].suggestion


def test_missing_unit_cost_is_a_warning(messy: engine.Result) -> None:
    group = groups(messy)[("products", "unit_cost", "missing_optional")]
    assert group["count"] == 4
    assert group["severity"] == "warning"


def test_blank_outlet_on_orders_is_an_error(messy: engine.Result) -> None:
    group = groups(messy)[("orders", "outlet_id", "missing_value")]
    assert group["count"] == 12
    assert group["severity"] == "error"


def test_walk_in_orders_are_not_errors(messy: engine.Result) -> None:
    assert not any(i.field == "customer_id" and i.table == "orders" for i in messy.issues)
    assert any("anonymous" in note for note in messy.summary["notes"])


def test_unexpected_column_is_reported(messy: engine.Result) -> None:
    issue = next(i for i in messy.issues if i.code == "unexpected_column")
    assert (issue.table, issue.column, issue.row) == ("expenses", "Approved_By", None)
    expenses = next(t for t in messy.summary["tables"] if t["table"] == "expenses")
    assert expenses["unmatched_columns"] == ["Approved_By"]


def test_amounts_typed_as_text_are_read_with_a_notice(messy: engine.Result) -> None:
    group = groups(messy)[("expenses", "amount", "number_reformatted")]
    assert group["count"] == 3
    assert group["severity"] == "warning"
    issue = next(i for i in messy.issues if i.code == "number_reformatted")
    assert "₦" in issue.value and "isn't changed" in issue.message


def test_blank_counted_quantity_is_a_warning(messy: engine.Result) -> None:
    group = groups(messy)[("inventory", "counted_quantity", "missing_optional")]
    assert group["count"] == 1


def test_row_counts_add_up(messy: engine.Result) -> None:
    for table in messy.summary["tables"]:
        assert table["valid"] + table["warnings"] + table["errors"] == table["received"]
    orders = next(t for t in messy.summary["tables"] if t["table"] == "orders")
    assert orders["received"] == 12342
    assert orders["errors"] == 8 + 12 - _overlap(messy, "orders")


def _overlap(result: engine.Result, table: str) -> int:
    rows = Counter(i.row for i in result.issues if i.table == table and i.severity == "error")
    return sum(n - 1 for n in rows.values() if n > 1)


def test_issue_rows_point_at_the_spreadsheet_row(messy: engine.Result) -> None:
    issue = next(i for i in messy.issues if i.code == "invalid_date" and i.value == "2026-13-05")
    assert issue.sheet == "Orders" and issue.row is not None and issue.row > 1
    assert issue.column == "Transaction_Date"


def test_reference_check_is_skipped_without_the_other_table() -> None:
    def drop_products(entries: list[dict[str, Any]]) -> None:
        for e in entries:
            if e["table"] == "products":
                e["table"] = None

    with pytest.raises(AssertionError):
        # Products is required, so the mapping can't be confirmed without it.
        run("restaurant_sample_clean.xlsx", drop_products)


def test_mapping_problems_list_missing_required_fields() -> None:
    file = SimpleNamespace(
        id="f1",
        original_name="m.xlsx",
        inspection=_inspected("restaurant_sample_messy.xlsx"),
    )
    sheets = mapping.sheets_of([file])
    entries = mapping.suggest(restaurant, sheets, None, {})
    orders = next(e for e in entries if e["table"] == "orders")
    orders["columns"]["Transaction_Date"] = None
    found = mapping.problems(restaurant, sheets, entries)
    assert [p["field"] for p in found] == ["order_datetime"]
    orders["columns"]["Transaction_Date"] = "order_id"
    found = mapping.problems(restaurant, sheets, entries)
    assert {p["field"] for p in found} == {"order_datetime", "order_id"}


def test_clean_rejects_unknown_names() -> None:
    file = SimpleNamespace(
        id="f1", original_name="m.xlsx", inspection=_inspected("restaurant_sample_clean.xlsx")
    )
    sheets = mapping.sheets_of([file])
    with pytest.raises(mapping.MappingInvalid):
        mapping.clean(restaurant, sheets, [{"file_id": "f1", "sheet": "Nope", "table": None}])
    with pytest.raises(mapping.MappingInvalid):
        mapping.clean(restaurant, sheets, [{"file_id": "f1", "sheet": "Orders", "table": "x"}])
    with pytest.raises(mapping.MappingInvalid):
        mapping.clean(
            restaurant,
            sheets,
            [{"file_id": "f1", "sheet": "Orders", "table": "orders", "columns": {"zzz": None}}],
        )
    with pytest.raises(mapping.MappingInvalid):
        mapping.clean(
            restaurant,
            sheets,
            [
                {
                    "file_id": "f1",
                    "sheet": "Orders",
                    "table": "orders",
                    "columns": {"order_id": "not_a_field"},
                }
            ],
        )


def test_saved_mapping_is_reused_for_the_same_layout() -> None:
    file = SimpleNamespace(
        id="f1", original_name="m.xlsx", inspection=_inspected("restaurant_sample_messy.xlsx")
    )
    sheets = mapping.sheets_of([file])
    expenses = next(s for s in sheets if s.name == "Expenses")
    remembered = {
        mapping.signature("restaurant", expenses.column_names): {
            "table": "expenses",
            "columns": {"approvedby": "description", "expensedate": "expense_date"},
        }
    }
    entry = next(
        e for e in mapping.suggest(restaurant, sheets, None, remembered) if e["sheet"] == "Expenses"
    )
    assert entry["source"] == "saved"
    assert entry["columns"]["Approved_By"] == "description"
    assert entry["columns"]["amount"] is None  # the saved mapping skipped it


def test_category_groups_list_every_spelling(messy: engine.Result) -> None:
    groups = [g for g in messy.summary["category_groups"] if g["table"] == "products"]
    assert len(groups) == 1
    group = groups[0]
    assert group["preferred"] == "Drinks"
    assert {v["text"] for v in group["variants"]} == {"Drinks", "drinks", "Beverages"}
    assert sum(v["count"] for v in group["variants"]) == 6


def test_recognised_only_when_everything_is_confidently_matched() -> None:
    file = SimpleNamespace(
        id="f1", original_name="m.xlsx", inspection=_inspected("restaurant_sample_messy.xlsx")
    )
    sheets = mapping.sheets_of([file])
    entries = mapping.suggest(restaurant, sheets, None, {})
    assert mapping.recognised(entries, mapping.problems(restaurant, sheets, entries))
    entries[1]["level"] = "medium"
    assert not mapping.recognised(entries, [])
