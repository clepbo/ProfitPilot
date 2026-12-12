"""Dashboards (M6): pages per industry, built only from the report's figures."""

from __future__ import annotations

import datetime as dt
from typing import Any

from modules import dashboards
from modules.dashboards import DashboardPage, Widget
from modules.general.module import module as general
from modules.processing import (
    MemoryFacts,
    Metric,
    Period,
    ProcessContext,
    ReportQuery,
    Section,
    Series,
)
from modules.restaurant.module import module as restaurant
from modules.restaurant.tests.test_metrics import CTX, _report


def _pages(
    sections: dict[str, Section], module: Any = restaurant, ctx: ProcessContext = CTX
) -> dict[str, dict[str, Any]]:
    return {p["key"]: p for p in dashboards.resolve(module.dashboards(ctx), sections.values())}


def _refs(page: dict[str, Any]) -> list[str]:
    return [r for w in page["widgets"] for r in ([w["ref"]] if w["ref"] else []) + w["refs"]]


def _find(sections: dict[str, Section], ref: str) -> Any:
    section_key, _, key = ref.partition(".")
    section = sections[section_key]
    every: list[Any] = [*section.metrics, *section.series, *section.tables]
    return next(x for x in every if x.key == key)


def test_restaurant_gets_a_page_per_part_of_the_business() -> None:
    sections = _report("restaurant_sample_clean.xlsx")
    pages = _pages(sections)
    assert list(pages) == ["overview", "performance", "customers", "items", "profit", "stock"]
    assert pages["items"]["title"] == "Menu"
    assert pages["overview"]["verdict"] == sections["sales"].verdict
    # Several outlets: performance leads with the outlet comparison.
    assert pages["performance"]["section"] == "outlets"
    compare = next(w for w in pages["performance"]["widgets"] if w["ref"] == "outlets.compare")
    assert compare["filter"] == "outlet"
    assert all(row["outlet"] for row in _find(sections, "outlets.compare").rows)
    # Every widget points at a figure the report holds: nothing is recomputed.
    for page in pages.values():
        assert page["widgets"], page["key"]
        for ref in _refs(page):
            assert _find(sections, ref) is not None


def test_new_trends_agree_with_the_headline_figures() -> None:
    sections = _report("restaurant_sample_clean.xlsx")
    sales, customers = sections["sales"], sections["customers"]
    orders = next(m for m in sales.metrics if m.key == "orders").value
    orders_trend = next(s for s in sales.series if s.key == "orders_trend")
    assert sum(y for _, y in orders_trend.points) == orders
    new = next(m for m in customers.metrics if m.key == "new_customers").value
    new_trend = next(s for s in customers.series if s.key == "new_customers_trend")
    assert sum(y for _, y in new_trend.points) == new
    each = next(s for s in customers.series if s.key == "customers_trend")
    count = next(m for m in customers.metrics if m.key == "customers").value
    assert count is not None
    # A customer who comes back on another day is counted on each of those days.
    assert max(y for _, y in each.points) <= count <= sum(y for _, y in each.points)


def test_one_outlet_drops_the_comparison_and_keeps_the_rest() -> None:
    sections = _report("restaurant_sample_clean.xlsx", outlet="OUT-01")
    pages = _pages(sections)
    performance = pages["performance"]
    assert "outlets.compare" not in _refs(performance)
    assert performance["section"] == "sales"
    assert performance["verdict"] == sections["sales"].verdict


def test_unavailable_profit_stays_with_its_reason() -> None:
    sections = _report("restaurant_sample_messy.xlsx")
    profit = _pages(sections)["profit"]
    assert "profit.gross_profit" in _refs(profit)
    gross = _find(sections, "profit.gross_profit")
    assert gross.value is None and "95%" in gross.unavailable


def _tiny_sections(**missing: str) -> list[Section]:
    sales = Section(
        "sales",
        "Sales",
        "₦1,000 from 2 orders.",
        metrics=[Metric("revenue", "Sales", 1000, "money")],
        series=[Series("revenue_trend", "Sales", "money", [("2026-11-01", 0.0)])],
        missing=missing.get("sales", ""),
    )
    return [sales, Section("profit", "Profit", "", missing="Add your costs to see profit.")]


def test_resolve_drops_what_the_data_cannot_fill() -> None:
    pages = [
        DashboardPage(
            "overview",
            "Overview",
            "sales",
            "sales",
            (
                Widget("kpi", "sales.revenue"),
                Widget("kpi", "sales.nothing"),
                # A trend that is all zeros says nothing.
                Widget("trend", "sales.revenue_trend"),
                Widget("ranking", refs=("sales.a", "sales.b"), toggles=("A", "B")),
            ),
        ),
        DashboardPage("profit", "Profit", "profit", "profit", (Widget("kpi", "profit.x"),)),
        DashboardPage("empty", "Empty", "x", "nowhere", (Widget("kpi", "nowhere.x"),)),
    ]
    out = dashboards.resolve(pages, _tiny_sections())
    assert [p["key"] for p in out] == ["overview", "profit"]
    assert [w["ref"] for w in out[0]["widgets"]] == ["sales.revenue"]
    # A page with nothing to draw says what to add instead.
    assert out[1]["widgets"] == [] and out[1]["missing"] == "Add your costs to see profit."


def test_general_pages_speak_the_industry_words() -> None:
    facts = MemoryFacts(
        {
            "sales": [
                {
                    "day": dt.date(2026, 11, 2),
                    "outlet": "",
                    "channel": "",
                    "payment": "Card",
                    "status": "",
                    "counted": True,
                    "orders": 3,
                    "amount": 300.0,
                }
            ]
        }
    )
    period = Period(dt.date(2026, 11, 1), dt.date(2026, 11, 30), "month", "November 2026")
    ctx = ProcessContext(
        "NGN",
        "Africa/Lagos",
        "services",
        {"locations": "one"},
        {"item": "service", "items": "services", "location": "branch", "locations": "branches"},
    )
    sections = general.report(facts, ReportQuery(period), ctx)
    pages = {p["key"]: p for p in dashboards.resolve(general.dashboards(ctx), sections)}
    assert pages["customers"]["title"] == "Clients"
    assert pages["items"]["title"] == "Services"
    assert pages["performance"]["section"] == "sales"
    assert "stock" not in pages


def test_trends_cover_only_the_days_with_data() -> None:
    from modules.commerce import trend

    year = Period(dt.date(2026, 1, 1), dt.date(2026, 12, 31), "year", "2026")
    query = ReportQuery(year, data_start=dt.date(2026, 6, 1), data_end=dt.date(2026, 11, 30))
    grain, points = trend([{"day": dt.date(2026, 7, 4), "v": 5}], lambda r: r["v"], query)
    assert grain == "month"
    assert [x for x, _ in points] == [
        "2026-06",
        "2026-07",
        "2026-08",
        "2026-09",
        "2026-10",
        "2026-11",
    ]
    assert dict(points)["2026-07"] == 5
