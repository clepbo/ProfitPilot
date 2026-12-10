"""Restaurant metrics against figures worked out by hand from the synthetic
workbooks with pandas, independently of the engine (issues #37-#42).
No database needed."""

from __future__ import annotations

import datetime as dt
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from core.processing import periods
from core.processing.tasks import apply_decisions, measure_facts
from core.uploads import detect, inspect
from core.validation import engine, mapping
from core.validation.reader import read_sheet
from modules.processing import (
    PROFIT_GUARD_COVERAGE,
    Dataset,
    MemoryFacts,
    ProcessContext,
    ReportQuery,
    Section,
    Table,
)
from modules.restaurant.module import module as restaurant

FIXTURES = Path(__file__).resolve().parent / "fixtures"
OCT, NOV, DEC = (pd.Timestamp(f"2026-{m}-01") for m in ("10", "11", "12"))
CTX = ProcessContext(
    "NGN",
    "Africa/Lagos",
    "restaurant",
    {"locations": "few"},
    {"item": "menu item", "items": "menu items", "location": "outlet", "locations": "outlets"},
)
NOVEMBER = periods.resolve(
    "month",
    anchor=dt.date(2026, 11, 1),
    data_start=dt.date(2026, 6, 1),
    data_end=dt.date(2026, 11, 30),
)


@cache
def _cleaned(name: str) -> engine.Cleaned:
    path = FIXTURES / name
    inspection = detect.annotate(restaurant, inspect.inspect_xlsx(path, lambda *_: None))
    file = SimpleNamespace(id="f1", original_name=name, inspection=inspection)
    entries = mapping.suggest(restaurant, mapping.sheets_of([file]), None, {})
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
                unmapped=[],
                rows=read_sheet(path, "xlsx", by_name[entry["sheet"]], inspection, list(columns)),
            )
        )
    return engine.clean(restaurant, inputs)


def _report(
    name: str, ctx: ProcessContext = CTX, decisions: dict[str, Any] | None = None, **filters: str
) -> dict[str, Section]:
    tables = apply_decisions(_cleaned(name).tables, decisions or {})
    dataset = Dataset(
        {k: Table(k, t.fields, tuple(t.rows), tuple(t.left_out)) for k, t in tables.items()}
    )
    output = restaurant.process(dataset, ctx)
    facts = MemoryFacts({**output.facts, **measure_facts(restaurant, tables)})
    query = ReportQuery(NOVEMBER.period, NOVEMBER.previous, filters)
    return {s.key: s for s in restaurant.report(facts, query, ctx)}


def _metric(section: Section, key: str) -> Any:
    return next(m for m in section.metrics if m.key == key)


@cache
def _sheet(name: str) -> pd.DataFrame:
    return pd.read_excel(FIXTURES / "restaurant_sample_clean.xlsx", sheet_name=name)


def _november_orders() -> pd.DataFrame:
    orders = _sheet("Orders")
    when = pd.to_datetime(orders["order_datetime"])
    return orders[(when >= NOV) & (when < DEC)]


def test_sales_match_the_workbook() -> None:
    orders = _november_orders()
    done = orders[orders["order_status"] == "Completed"]
    sales = _report("restaurant_sample_clean.xlsx")["sales"]
    assert _metric(sales, "revenue").value == pytest.approx(done["order_total"].sum())
    assert _metric(sales, "orders").value == len(done)
    assert _metric(sales, "average_order_value").value == pytest.approx(done["order_total"].mean())
    not_counted = orders[orders["order_status"].isin(["Cancelled", "Refunded"])]
    assert _metric(sales, "not_counted").value == len(not_counted)
    channels = {r["label"]: r["amount"] for r in _table(sales, "by_channel").rows}
    assert channels == pytest.approx(done.groupby("channel")["order_total"].sum().to_dict())
    october = _sheet("Orders")
    when = pd.to_datetime(october["order_datetime"])
    october = october[(when >= OCT) & (when < NOV)]
    assert _metric(sales, "revenue").previous == pytest.approx(
        october[october["order_status"] == "Completed"]["order_total"].sum()
    )
    assert "November 2026" not in sales.verdict and "October 2026" in sales.verdict


def _table(section: Section, key: str) -> Any:
    return next(t for t in section.tables if t.key == key)


def test_outlets_match_the_workbook() -> None:
    done = _november_orders().query("order_status == 'Completed'")
    by_outlet = done.groupby("outlet_id")["order_total"].agg(["sum", "count"])
    names = _sheet("Outlets").set_index("outlet_id")["outlet_name"].to_dict()
    outlets = _report("restaurant_sample_clean.xlsx")["outlets"]
    rows = {r["label"]: r for r in _table(outlets, "compare").rows}
    for outlet, (total, count) in by_outlet.iterrows():
        assert rows[names[outlet]]["amount"] == pytest.approx(total)
        assert rows[names[outlet]]["orders"] == count
    leader = names[by_outlet["sum"].idxmax()]
    assert outlets.verdict.startswith(leader)


def _november_lines() -> pd.DataFrame:
    done = _november_orders().query("order_status == 'Completed'")
    items = _sheet("Order_Items")
    return items[items["order_id"].isin(done["order_id"])].merge(
        _sheet("Products"), on="product_id", suffixes=("", "_product")
    )


def test_products_and_gross_profit_match_the_workbook() -> None:
    lines = _november_lines()
    report = _report("restaurant_sample_clean.xlsx")
    products = report["products"]
    by_product = lines.groupby("product_name")["line_total"].sum().sort_values(ascending=False)
    best = _table(products, "best").rows
    assert best[0]["label"] == by_product.index[0]
    assert best[0]["revenue"] == pytest.approx(by_product.iloc[0])
    categories = {r["label"]: r["revenue"] for r in _table(products, "categories").rows}
    assert categories == pytest.approx(lines.groupby("category")["line_total"].sum().to_dict())

    profit = report["profit"]
    revenue = lines["line_total"].sum()
    cost = (lines["quantity"] * lines["unit_cost"]).sum()
    assert _metric(profit, "gross_profit").value == pytest.approx(revenue - cost)
    assert _metric(profit, "gross_margin").value == pytest.approx((revenue - cost) / revenue)
    expenses = _sheet("Expenses")
    when = pd.to_datetime(expenses["expense_date"])
    november = expenses[(when >= NOV) & (when < DEC)]["amount"].sum()
    assert _metric(profit, "expenses").value == pytest.approx(november)
    assert _metric(profit, "operating_profit").value == pytest.approx(revenue - cost - november)


def test_customers_match_the_workbook() -> None:
    orders = _sheet("Orders").query("order_status == 'Completed'")
    when = pd.to_datetime(orders["order_datetime"])
    named = orders[orders["customer_id"].notna()]
    first = named.groupby("customer_id")["order_datetime"].min()
    in_nov = named[(when[named.index] >= NOV) & (when[named.index] < DEC)]
    buyers = set(in_nov["customer_id"])
    new = {c for c in buyers if pd.Timestamp(first[c]) >= NOV}
    customers = _report("restaurant_sample_clean.xlsx")["customers"]
    assert _metric(customers, "customers").value == len(buyers)
    assert _metric(customers, "new_customers").value == len(new)
    assert _metric(customers, "returning_customers").value == len(buyers) - len(new)
    top = in_nov.groupby("customer_id")["order_total"].sum().sort_values(ascending=False)
    names = _sheet("Customers").set_index("customer_id")["customer_name"].to_dict()
    assert _table(customers, "top").rows[0]["label"] == names[top.index[0]]


def test_inventory_matches_the_workbook() -> None:
    purchases = _sheet("Purchases")
    when = pd.to_datetime(purchases["purchase_date"])
    spend = purchases[(when >= NOV) & (when < DEC)]["total_cost"].sum()
    counts = _sheet("Inventory")
    low = counts[counts["counted_quantity"] <= counts["reorder_level"]]
    stock = _report("restaurant_sample_clean.xlsx")["inventory"]
    assert _metric(stock, "purchases").value == pytest.approx(spend)
    assert _metric(stock, "low_stock").value == len(low)


def test_one_outlet_filter_narrows_every_figure() -> None:
    done = _november_orders().query("order_status == 'Completed' and outlet_id == 'OUT-02'")
    report = _report("restaurant_sample_clean.xlsx", outlet="OUT-02")
    assert _metric(report["sales"], "revenue").value == pytest.approx(done["order_total"].sum())
    assert report["outlets"].missing


def test_messy_data_never_counts_twice_and_guards_profit() -> None:
    cleaned = _cleaned("restaurant_sample_messy.xlsx")
    orders = cleaned.tables["orders"]
    # 15 exact copies counted once; 20 rows with errors left out (8 bad
    # dates, 12 without an outlet).
    assert orders.duplicates == 15
    assert len(orders.left_out) == 20
    assert len(orders.rows) == orders.received - 35
    report = _report("restaurant_sample_messy.xlsx")
    profit = report["profit"]
    gross = _metric(profit, "gross_profit")
    # Four products have no cost: coverage falls under 95%, so no profit.
    assert gross.value is None and "95%" in gross.unavailable
    assert profit.tone == "warning" and "isn't shown" in profit.verdict
    assert _table(profit, "missing_costs").rows
    assert PROFIT_GUARD_COVERAGE == 0.95


def test_dish_costs_can_come_from_recipes() -> None:
    ctx = ProcessContext("NGN", "Africa/Lagos", "restaurant", {"cost_source": "recipes"}, CTX.terms)
    recipes = _sheet("Recipes").merge(_sheet("Ingredients"), on="ingredient_id")
    per_dish = (
        (recipes["quantity_per_serving"] * recipes["standard_cost"])
        .groupby(recipes["product_id"])
        .sum()
    )
    lines = _november_lines()
    costed = lines[lines["product_id"].isin(per_dish.index)]
    coverage = costed["line_total"].sum() / lines["line_total"].sum()
    profit = _report("restaurant_sample_clean.xlsx", ctx)["profit"]
    gross = _metric(profit, "gross_profit").value
    if coverage < PROFIT_GUARD_COVERAGE:
        assert gross is None
    else:
        cost = (costed["quantity"] * costed["product_id"].map(per_dish)).sum()
        assert gross == pytest.approx(costed["line_total"].sum() - cost)


def test_merged_category_spellings_are_one_category() -> None:
    cleaned = _cleaned("restaurant_sample_messy.xlsx")
    spellings = {r.get("category") for r in cleaned.tables["products"].rows}
    assert {"drinks", "Beverages"} <= spellings
    decisions = {
        "merge_categories": [
            {
                "table": "products",
                "field": "category",
                "into": "Drinks",
                "from": ["drinks", "Beverages", " Drinks"],
            }
        ]
    }
    products = _report("restaurant_sample_messy.xlsx", decisions=decisions)["products"]
    labels = [r["label"] for r in _table(products, "categories").rows]
    assert "Drinks" in labels and "Beverages" not in labels and "drinks" not in labels


def test_sales_include_tax_when_the_owner_says_so() -> None:
    ctx = ProcessContext(
        "NGN",
        "Africa/Lagos",
        "restaurant",
        {"sales_include_tax": "yes", "tax_rate": 7.5},
        CTX.terms,
    )
    done = _november_orders().query("order_status == 'Completed'")
    sales = _report("restaurant_sample_clean.xlsx", ctx)["sales"]
    assert _metric(sales, "revenue").value == pytest.approx(done["order_total"].sum() / 1.075)
