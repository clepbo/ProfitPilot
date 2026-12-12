"""Metrics every business that sells things shares (PRD 4.1 A-E): sales,
products, customers, locations, expenses and profit with the profit guard.

Industry modules reuse this with their own table and field keys
(`CommerceSchema`) and their own words ("outlet", "branch", "order", "sale").
It turns a cleaned dataset into facts (`process`) and facts for a period into
report sections (`sections`). Pure functions: no database, no Django.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from modules.base import ProfileQuestion
from modules.dashboards import DashboardPage, Widget
from modules.processing import (
    PROFIT_GUARD_COVERAGE,
    Dataset,
    DetailTable,
    FactReader,
    FilterOption,
    Grain,
    Metric,
    Period,
    ProcessContext,
    ReportQuery,
    Section,
    Series,
    as_day,
    change_words,
    money,
    percent,
    plural,
)

# Order statuses that mean the sale didn't happen or was given back. Matched
# as words in the status text, so "Cancelled", "VOID", "Refund issued" all count.
_NOT_COUNTED = re.compile(
    r"cancel|void|refund|reject|fail|declin|return|abandon|chargeback|reversed", re.I
)
# Expense categories that are stock bought for sale. They are already in the
# cost of what was sold, so operating profit doesn't subtract them twice.
_STOCK_EXPENSE = re.compile(
    r"stock|inventory|purchase|ingredient|raw material|food cost|cost of (goods|sales)|cogs|"
    r"goods for resale",
    re.I,
)
WALK_IN = ""  # the customer key of sales without a customer

# How the numbers are read, asked only when the data shows they matter
# (ask_at="later"); until then the defaults hold.
TAX_QUESTIONS: tuple[ProfileQuestion, ...] = (
    ProfileQuestion(
        "sales_include_tax",
        "Do the sale amounts in your files include VAT or sales tax?",
        help="If they do, we can show your sales before tax.",
        type="choice",
        options=(("yes", "Yes, tax is included"), ("no", "No"), ("not_sure", "Not sure")),
        default="not_sure",
    ),
    ProfileQuestion(
        "tax_rate",
        "What is the tax rate, in percent?",
        help="For example 7.5 for VAT in Nigeria.",
        type="number",
    ),
    ProfileQuestion(
        "week_starts",
        "Which day does your week start on?",
        type="choice",
        options=(("monday", "Monday"), ("sunday", "Sunday")),
        default="monday",
    ),
)
TOP_N = 10


@dataclass(frozen=True)
class Words:
    order: str = "order"
    orders: str = "orders"
    outlet: str = "outlet"
    outlets: str = "outlets"
    product: str = "product"
    products: str = "products"
    walk_in: str = "walk-in"


class _Bucket:
    """Orders and their value. An order split over several rows (one per
    product, as many sales files are) is counted once by its ID."""

    __slots__ = ("amount", "ids", "unnamed")

    def __init__(self) -> None:
        self.ids: set[str] = set()
        self.unnamed = 0
        self.amount = 0.0

    def add(self, order_id: str, amount: float) -> None:
        if order_id:
            self.ids.add(order_id)
        else:
            self.unnamed += 1
        self.amount += amount

    @property
    def count(self) -> int:
        return len(self.ids) + self.unnamed


@dataclass(frozen=True)
class CommerceSchema:
    """Where the shared metrics find their data. Empty keys mean the module
    has no such table or field."""

    orders: str = "orders"
    order_id: str = "order_id"
    order_date: str = "order_datetime"
    order_total: str = "order_total"
    order_status: str = "order_status"
    order_channel: str = "channel"
    order_payment: str = "payment_method"
    order_outlet: str = "outlet_id"
    order_customer: str = "customer_id"

    items: str = "order_items"
    item_order: str = "order_id"
    item_product: str = "product_id"
    item_quantity: str = "quantity"
    item_price: str = "unit_price"
    item_discount: str = "discount"
    item_total: str = "line_total"
    # Some files name and price the product on each line instead of in a
    # products table.
    item_name: str = ""
    item_category: str = ""
    item_cost: str = ""

    products: str = "products"
    product_id: str = "product_id"
    product_name: str = "product_name"
    product_category: str = "category"
    product_price: str = "unit_price"
    product_cost: str = "unit_cost"

    customers: str = "customers"
    customer_id: str = "customer_id"
    customer_name: str = "customer_name"

    outlets: str = "outlets"
    outlet_id: str = "outlet_id"
    outlet_name: str = "outlet_name"

    expenses: str = "expenses"
    expense_date: str = "expense_date"
    expense_category: str = "expense_category"
    expense_amount: str = "amount"
    expense_outlet: str = "outlet_id"

    words: Words = Words()


def with_terms(schema: CommerceSchema, ctx: ProcessContext) -> CommerceSchema:
    """The schema speaking the business's words ("menu item", "shop")."""
    t = ctx.terms
    if not t:
        return schema
    w = schema.words
    words = replace(
        w,
        product=t.get("item", w.product),
        products=t.get("items", w.products),
        outlet=t.get("location", w.outlet),
        outlets=t.get("locations", w.outlets),
    )
    return replace(schema, words=words)


def counted(status: str | None) -> bool:
    return not (status and _NOT_COUNTED.search(status))


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def tax_factor(ctx: ProcessContext) -> tuple[float, str]:
    """Sales are shown before tax when the owner says their amounts include
    it and gives the rate. Returns (divisor, note)."""
    if ctx.answer("sales_include_tax") != "yes":
        return 1.0, ""
    rate = _num(ctx.answer("tax_rate"))
    if not rate or rate <= 0 or rate >= 100:
        return 1.0, "Your sales include tax; we show them as recorded because the rate isn't set."
    return 1 + rate / 100, f"Sales are shown before tax ({rate:g}%), as you told us."


# --- processing -------------------------------------------------------------------


def process(
    dataset: Dataset,
    ctx: ProcessContext,
    schema: CommerceSchema,
    unit_costs: Mapping[str, float] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Facts for sales, items, customers and expenses, plus meta notes.
    `unit_costs` (product -> cost of one unit), when given, replaces the
    products table's costs, e.g. a restaurant costing dishes from recipes."""
    s = with_terms(schema, ctx)
    facts: dict[str, list[dict[str, Any]]] = {}
    notes: list[str] = []
    meta: dict[str, Any] = {"notes": notes}
    divisor, tax_note = tax_factor(ctx)
    if tax_note:
        notes.append(tax_note)

    orders = dataset.get(s.orders)
    order_info: dict[str, tuple[dt.date, str, bool]] = {}
    # (day, outlet, counted, row) of every order line, for product figures.
    lines_of: list[tuple[dt.date, str, bool, dict[str, Any]]] = []
    lines_in_orders = s.items == s.orders
    if orders is not None:
        sales: dict[tuple[Any, ...], _Bucket] = defaultdict(_Bucket)
        customers: dict[tuple[Any, ...], _Bucket] = defaultdict(_Bucket)
        for row in orders.rows:
            day = as_day(row.get(s.order_date))
            amount = _num(row.get(s.order_total))
            if day is None or amount is None:
                continue
            amount /= divisor
            status = _text(row.get(s.order_status))
            ok = counted(status)
            outlet = _text(row.get(s.order_outlet))
            order_id = _text(row.get(s.order_id))
            key = (
                day,
                outlet,
                _text(row.get(s.order_channel)),
                _text(row.get(s.order_payment)),
                status,
                ok,
            )
            sales[key].add(order_id, amount)
            if order_id:
                order_info[order_id] = (day, outlet, ok)
            if ok:
                customers[(day, _text(row.get(s.order_customer)), outlet)].add(order_id, amount)
            if lines_in_orders:
                lines_of.append((day, outlet, ok, row))
        facts["sales"] = [
            {
                "day": k[0],
                "outlet": k[1],
                "channel": k[2],
                "payment": k[3],
                "status": k[4],
                "counted": k[5],
                "orders": v.count,
                "amount": round(v.amount, 4),
            }
            for k, v in sales.items()
        ]
        facts["customers"] = [
            {
                "day": k[0],
                "customer": k[1],
                "outlet": k[2],
                "orders": v.count,
                "amount": round(v.amount, 4),
            }
            for k, v in customers.items()
        ]

    products = dataset.get(s.products)
    catalogue: dict[str, dict[str, Any]] = {}
    if products is not None:
        for row in products.rows:
            pid = _text(row.get(s.product_id))
            if not pid:
                continue
            catalogue[pid] = {
                "name": _text(row.get(s.product_name)) or pid,
                "category": _text(row.get(s.product_category)),
                "price": _num(row.get(s.product_price)),
                "cost": _num(row.get(s.product_cost)),
            }
    costs: dict[str, float] = {
        p: c["cost"] for p, c in catalogue.items() if c["cost"] is not None and c["cost"] >= 0
    }
    if unit_costs is not None:
        costs = dict(unit_costs)

    items = None if lines_in_orders else dataset.get(s.items)
    orphans = 0
    if items is not None:
        for row in items.rows:
            info = order_info.get(_text(row.get(s.item_order)))
            if info is None:
                orphans += 1
                continue
            lines_of.append((*info, row))
    if lines_of:
        lines: dict[tuple[Any, ...], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0, 0])
        for day, outlet, ok, row in lines_of:
            if not ok:
                continue
            product = _text(row.get(s.item_product)) or _text(row.get(s.item_name))
            if not product:
                continue
            quantity = _num(row.get(s.item_quantity))
            if quantity is None:
                quantity = 1.0 if lines_in_orders else 0.0
            if s.item_name and product not in catalogue:
                catalogue[product] = {
                    "name": _text(row.get(s.item_name)) or product,
                    "category": _text(row.get(s.item_category)) if s.item_category else "",
                    "price": None,
                    "cost": None,
                }
            line_cost = _num(row.get(s.item_cost)) if s.item_cost else None
            if lines_in_orders:
                revenue = _num(row.get(s.order_total))
            else:
                revenue = _line_revenue(row, s, quantity, catalogue.get(product))
            if revenue is None:
                continue
            revenue /= divisor
            unit_cost = line_cost if line_cost is not None else costs.get(product)
            bucket = lines[(day, outlet, product)]
            bucket[0] += quantity
            bucket[1] += revenue
            if unit_cost is not None:
                bucket[2] += revenue
                bucket[3] += unit_cost * quantity
            bucket[4] += 1
        facts["items"] = [
            {
                "day": k[0],
                "outlet": k[1],
                "product": k[2],
                "quantity": round(v[0], 4),
                "revenue": round(v[1], 4),
                "costed_revenue": round(v[2], 4),
                "cost": round(v[3], 4),
                "lines": v[4],
            }
            for k, v in lines.items()
        ]
        if orphans:
            meta["items_without_order"] = orphans
            notes.append(
                f"{plural(orphans, s.words.order + ' line')} belong to {s.words.orders} that were "
                f"left out or aren't in your {s.words.orders} file, so they're not in "
                f"{s.words.product} figures."
            )
    if catalogue:
        facts["products"] = [
            {
                "day": None,
                "product": pid,
                "name": c["name"],
                "category": c["category"],
                "has_cost": pid in costs,
            }
            for pid, c in catalogue.items()
        ]

    customer_table = dataset.get(s.customers)
    if customer_table is not None and customer_table.has(s.customer_name):
        facts["customer_names"] = [
            {"day": None, "customer": cid, "name": _text(r.get(s.customer_name))}
            for r in customer_table.rows
            if (cid := _text(r.get(s.customer_id))) and _text(r.get(s.customer_name))
        ]

    outlets = dataset.get(s.outlets)
    if outlets is not None:
        facts["outlets"] = [
            {"day": None, "outlet": oid, "name": _text(r.get(s.outlet_name)) or oid}
            for r in outlets.rows
            if (oid := _text(r.get(s.outlet_id)))
        ]

    expenses = dataset.get(s.expenses)
    if expenses is not None:
        spent: dict[tuple[Any, ...], list[float]] = defaultdict(lambda: [0, 0.0])
        for row in expenses.rows:
            day = as_day(row.get(s.expense_date))
            amount = _num(row.get(s.expense_amount))
            if day is None or amount is None:
                continue
            ekey = (day, _text(row.get(s.expense_outlet)), _text(row.get(s.expense_category)))
            spent[ekey][0] += 1
            spent[ekey][1] += amount
        facts["expenses"] = [
            {"day": k[0], "outlet": k[1], "category": k[2], "count": v[0], "amount": round(v[1], 4)}
            for k, v in spent.items()
        ]
    return facts, meta


def _line_revenue(
    row: Mapping[str, Any], s: CommerceSchema, quantity: float, product: dict[str, Any] | None
) -> float | None:
    total = _num(row.get(s.item_total))
    if total is not None:
        return total
    discount = _num(row.get(s.item_discount)) or 0.0
    price = _num(row.get(s.item_price))
    if price is None and product is not None:
        price = product.get("price")
    if price is None:
        return None
    return price * quantity - discount


# --- reporting --------------------------------------------------------------------


def _only(rows: Iterable[dict[str, Any]], filters: Mapping[str, str]) -> list[dict[str, Any]]:
    outlet = filters.get("outlet")
    if not outlet:
        return list(rows)
    return [r for r in rows if r.get("outlet") == outlet]


def _sum(rows: Iterable[Mapping[str, Any]], key: str) -> float:
    return float(sum(r.get(key) or 0 for r in rows))


@dataclass
class _Window:
    """Facts of one period (and the one before, when there is one)."""

    now: list[dict[str, Any]]
    before: list[dict[str, Any]] | None


def _window(facts: FactReader, kind: str, query: ReportQuery) -> _Window:
    p = query.period
    now = _only(facts.rows(kind, p.start, p.end), query.filters)
    before = None
    if query.previous is not None:
        q = query.previous
        before = _only(facts.rows(kind, q.start, q.end), query.filters)
    return _Window(now, before)


def granularity(period: Period) -> Grain:
    if period.days <= 45:
        return "day"
    if period.days <= 190:
        return "week"
    return "month"


def bucket_of(day: dt.date, grain: Grain, week_start: int = 0) -> str:
    if grain == "day":
        return day.isoformat()
    if grain == "week":
        start = day - dt.timedelta(days=(day.weekday() - week_start) % 7)
        return start.isoformat()
    return day.strftime("%Y-%m")


def trend(
    rows: Iterable[Mapping[str, Any]],
    value: Callable[[Mapping[str, Any]], float],
    query: ReportQuery,
) -> tuple[Grain, list[tuple[str, float]]]:
    """Totals per day, week or month across the whole period, with empty
    buckets filled in so gaps show as zero rather than vanishing."""
    period = query.period
    grain = granularity(period)
    totals: dict[str, float] = defaultdict(float)
    for row in rows:
        day = row.get("day")
        if isinstance(day, dt.date):
            totals[bucket_of(day, grain, query.week_start)] += value(row)
    # Only the part of the period the data covers, so a year with data from
    # June doesn't open with five empty months.
    first = max(period.start, query.data_start) if query.data_start else period.start
    last = min(period.end, query.data_end) if query.data_end else period.end
    if first > last:
        first, last = period.start, period.end
    keys: list[str] = []
    day = first
    while day <= last:
        key = bucket_of(day, grain, query.week_start)
        if not keys or keys[-1] != key:
            keys.append(key)
        day += dt.timedelta(days=1)
    return grain, [(k, round(totals.get(k, 0.0), 2)) for k in keys]


def _names(facts: FactReader, kind: str, key: str) -> dict[str, str]:
    return {r[key]: r.get("name") or r[key] for r in facts.rows(kind)}


def sections(
    facts: FactReader, query: ReportQuery, ctx: ProcessContext, schema: CommerceSchema
) -> list[Section]:
    schema = with_terms(schema, ctx)
    w = schema.words
    cur = ctx.currency
    against = query.previous.label if query.previous else ""
    out: list[Section] = []

    sales = _window(facts, "sales", query)
    revenue_rows = [r for r in sales.now if r.get("counted")]
    revenue = _sum(revenue_rows, "amount")
    orders = _sum(revenue_rows, "orders")
    prev_revenue = prev_orders = None
    if sales.before is not None:
        kept = [r for r in sales.before if r.get("counted")]
        prev_revenue, prev_orders = _sum(kept, "amount"), _sum(kept, "orders")
    aov = revenue / orders if orders else None
    prev_aov = prev_revenue / prev_orders if prev_revenue is not None and prev_orders else None

    items = _window(facts, "items", query)
    item_revenue = _sum(items.now, "revenue")
    costed = _sum(items.now, "costed_revenue")
    cost = _sum(items.now, "cost")
    cost_coverage = costed / item_revenue if item_revenue else 0.0
    profit_ok = bool(item_revenue) and cost_coverage >= PROFIT_GUARD_COVERAGE
    # Profit counts only sales whose cost is known, so it is never overstated
    # by sales that would carry an unknown cost.
    gross = costed - cost if profit_ok else None
    prev_gross = None
    if items.before is not None and _sum(items.before, "revenue"):
        before_rev = _sum(items.before, "revenue")
        before_costed = _sum(items.before, "costed_revenue")
        if before_costed / before_rev >= PROFIT_GUARD_COVERAGE:
            prev_gross = before_costed - _sum(items.before, "cost")

    # --- sales ------------------------------------------------------------------
    if not sales.now and not facts.rows("sales"):
        out.append(Section("sales", "Sales", "", missing=f"Add your {w.orders} to see sales."))
    else:
        change = Metric("r", "", revenue, previous=prev_revenue).change
        if orders:
            verdict = f"{money(revenue, cur)} from {plural(orders, w.order, w.orders)}"
            words = change_words(change, against)
            verdict += f", {words}." if words else "."
        else:
            verdict = f"No {w.orders} in {query.period.label}."
        lost = [r for r in sales.now if not r.get("counted")]
        lost_value = _sum(lost, "amount")
        lost_orders = _sum(lost, "orders")
        grain, points = trend(revenue_rows, lambda r: float(r.get("amount") or 0), query)
        statuses: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
        for r in sales.now:
            key = r.get("status") or "Not given"
            statuses[key][0] += r.get("orders") or 0
            statuses[key][1] += r.get("amount") or 0
        status_rows = [
            {
                "label": k,
                "orders": v[0],
                "amount": round(v[1], 2),
                "counted": "Yes" if counted(k if k != "Not given" else "") else "No",
            }
            for k, v in sorted(statuses.items(), key=lambda kv: -kv[1][0])
        ]
        section = Section(
            "sales",
            "Sales",
            verdict,
            tone=_tone(change),
            metrics=[
                Metric("revenue", "Sales", revenue, "money", prev_revenue),
                Metric("orders", w.orders.capitalize(), orders, "count", prev_orders),
                Metric(
                    "average_order_value",
                    f"Average {w.order}",
                    aov,
                    "money",
                    prev_aov,
                    unavailable="" if aov is not None else f"No {w.orders} in this period.",
                ),
                Metric(
                    "not_counted",
                    "Cancelled or refunded",
                    lost_orders,
                    "count",
                    direction="down_good",
                    note=f"worth {money(lost_value, cur)}, not counted as sales"
                    if lost_orders
                    else "",
                ),
            ],
            series=[
                Series("revenue_trend", "Sales over time", "money", points, grain),
                Series(
                    "orders_trend",
                    f"{w.orders.capitalize()} over time",
                    "count",
                    trend(revenue_rows, lambda r: float(r.get("orders") or 0), query)[1],
                    grain,
                ),
            ],
            tables=[
                _split_table("by_channel", "Sales by channel", revenue_rows, "channel", w),
                _split_table("by_payment", "Sales by payment method", revenue_rows, "payment", w),
                _weekday_table(revenue_rows, w),
                DetailTable(
                    "status",
                    f"{w.orders.capitalize()} by status",
                    [
                        ("label", "Status", "text"),
                        ("orders", w.orders.capitalize(), "count"),
                        ("amount", "Value", "money"),
                        ("counted", "Counted as sales", "text"),
                    ],
                    status_rows,
                    note="Cancelled, refunded, void and failed "
                    f"{w.orders} are not counted as sales.",
                ),
            ],
        )
        section.tables = [t for t in section.tables if t.rows]
        out.append(section)

    # --- products ---------------------------------------------------------------
    out.append(_products(facts, items, query, ctx, schema, item_revenue))

    # --- customers --------------------------------------------------------------
    out.append(_customers(facts, query, ctx, schema))

    # --- outlets ----------------------------------------------------------------
    out.append(_outlets(facts, sales, query, ctx, schema))

    # --- expenses and profit ----------------------------------------------------
    out.append(
        _profit(
            facts,
            query,
            ctx,
            schema,
            revenue=revenue,
            item_revenue=item_revenue,
            cost=cost,
            costed=costed,
            cost_coverage=cost_coverage,
            gross=gross,
            prev_gross=prev_gross,
        )
    )
    return out


def _tone(change: float | None, good_when_up: bool = True) -> Any:
    if change is None or abs(change) < 0.02:
        return "neutral"
    return "good" if (change > 0) == good_when_up else "bad"


def _split_table(
    key: str, title: str, rows: list[dict[str, Any]], dim: str, w: Words
) -> DetailTable:
    totals: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
    for r in rows:
        name = r.get(dim) or "Not given"
        totals[name][0] += r.get("orders") or 0
        totals[name][1] += r.get("amount") or 0
    whole = sum(v[1] for v in totals.values()) or 1
    if len(totals) <= 1 and "Not given" in totals:
        return DetailTable(key, title, [], [])
    return DetailTable(
        key,
        title,
        [
            ("label", dim.capitalize(), "text"),
            ("amount", "Sales", "money"),
            ("share", "Share", "percent"),
            ("orders", w.orders.capitalize(), "count"),
            ("average", f"Average {w.order}", "money"),
        ],
        [
            {
                "label": k,
                "amount": round(v[1], 2),
                "share": v[1] / whole,
                "orders": v[0],
                "average": round(v[1] / v[0], 2) if v[0] else None,
            }
            for k, v in sorted(totals.items(), key=lambda kv: -kv[1][1])
        ],
    )


_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _weekday_table(rows: list[dict[str, Any]], w: Words) -> DetailTable:
    totals: dict[int, list[float]] = defaultdict(lambda: [0, 0.0])
    days: dict[int, set[dt.date]] = defaultdict(set)
    for r in rows:
        day = r.get("day")
        if isinstance(day, dt.date):
            totals[day.weekday()][0] += r.get("orders") or 0
            totals[day.weekday()][1] += r.get("amount") or 0
            days[day.weekday()].add(day)
    return DetailTable(
        "by_weekday",
        "Average sales by day of the week",
        [
            ("label", "Day", "text"),
            ("amount", "Average sales", "money"),
            ("orders", f"Average {w.orders}", "number"),
        ],
        [
            {
                "label": _WEEKDAYS[d],
                "amount": round(totals[d][1] / len(days[d]), 2),
                "orders": round(totals[d][0] / len(days[d]), 1),
            }
            for d in range(7)
            if days[d]
        ],
    )


def _products(
    facts: FactReader,
    items: _Window,
    query: ReportQuery,
    ctx: ProcessContext,
    schema: CommerceSchema,
    item_revenue: float,
) -> Section:
    w = schema.words
    title = w.products.capitalize()
    if not facts.rows("items"):
        return Section(
            "products",
            title,
            "",
            missing=f"Add the {w.products} on each {w.order} to see what sells best.",
        )
    catalogue = {r["product"]: r for r in facts.rows("products")}
    now: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in items.now:
        now[r["product"]][0] += r.get("quantity") or 0
        now[r["product"]][1] += r.get("revenue") or 0
    before: dict[str, float] = defaultdict(float)
    for r in items.before or []:
        before[r["product"]] += r.get("revenue") or 0
    if not now:
        return Section("products", title, f"No {w.products} sold in {query.period.label}.")

    def name(pid: str) -> str:
        return str(catalogue.get(pid, {}).get("name") or pid)

    def category(pid: str) -> str:
        return str(catalogue.get(pid, {}).get("category") or "")

    whole = item_revenue or 1
    ranked = sorted(now.items(), key=lambda kv: -kv[1][1])
    rows = [
        {
            "label": name(pid),
            "category": category(pid),
            "quantity": round(v[0], 2),
            "revenue": round(v[1], 2),
            "share": v[1] / whole,
            "change": ((v[1] - before[pid]) / before[pid]) if before.get(pid) else None,
        }
        for pid, v in ranked
    ]
    columns = [
        ("label", w.product.capitalize(), "text"),
        ("category", "Category", "text"),
        ("quantity", "Sold", "number"),
        ("revenue", "Sales", "money"),
        ("share", "Share of sales", "percent"),
    ]
    if items.before is not None:
        columns.append(("change", f"Change on {query.previous.label}", "change"))  # type: ignore[union-attr]
    unsold = [
        {"label": r["name"], "category": r.get("category") or ""}
        for pid, r in catalogue.items()
        if pid not in now
    ]
    lowest = [r for r in reversed(rows)][:5]
    top = ranked[0]
    verdict = (
        f"{name(top[0])} brought in the most, {percent(top[1][1] / whole)} of {w.product} sales."
    )
    categories: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for pid, v in now.items():
        categories[category(pid) or "No category"][0] += v[0]
        categories[category(pid) or "No category"][1] += v[1]
    for pid, value in before.items():
        categories[category(pid) or "No category"][2] += value
    if len(categories) > 1:
        best = max(categories.items(), key=lambda kv: kv[1][1])
        verdict += f" {best[0]} made {percent(best[1][1] / whole)}."
    tables = [
        DetailTable("best", f"Best-selling {w.products}", columns, rows[:TOP_N]),
        DetailTable(
            "lowest",
            f"Lowest-selling {w.products}",
            columns,
            lowest,
            note=f"Among {w.products} that sold at least once in this period.",
        ),
        DetailTable(
            "categories",
            "Sales by category",
            [
                ("label", "Category", "text"),
                ("revenue", "Sales", "money"),
                ("share", "Share", "percent"),
                ("quantity", "Sold", "number"),
            ]
            + ([("change", "Change", "change")] if items.before is not None else []),
            [
                {
                    "label": k,
                    "revenue": round(v[1], 2),
                    "share": v[1] / whole,
                    "quantity": round(v[0], 2),
                    "change": (v[1] - v[2]) / v[2] if v[2] else None,
                }
                for k, v in sorted(categories.items(), key=lambda kv: -kv[1][1])
            ],
        ),
        DetailTable("all", f"Every {w.product}", columns, rows),
    ]
    if unsold:
        tables.insert(
            2,
            DetailTable(
                "unsold",
                f"{w.products.capitalize()} with no sales",
                [("label", w.product.capitalize(), "text"), ("category", "Category", "text")],
                unsold,
            ),
        )
    notes = []
    if unsold:
        notes.append(f"{plural(len(unsold), w.product, w.products)} didn't sell at all.")
    grain, points = trend(items.now, lambda r: float(r.get("revenue") or 0), query)
    return Section(
        "products",
        title,
        verdict,
        metrics=[
            Metric("products_sold", f"{w.products.capitalize()} sold", len(now), "count"),
            Metric("units_sold", "Units sold", sum(v[0] for v in now.values()), "number"),
            Metric(
                "top_product_share",
                f"Top {w.product}'s share",
                top[1][1] / whole,
                "percent",
                direction="neutral",
                note=name(top[0]),
            ),
        ],
        tables=[t for t in tables if t.rows],
        series=[Series("item_trend", f"{w.product.capitalize()} sales", "money", points, grain)],
        notes=notes,
    )


def _customers(
    facts: FactReader, query: ReportQuery, ctx: ProcessContext, schema: CommerceSchema
) -> Section:
    w = schema.words
    every = _only(facts.rows("customers"), query.filters)
    if not every:
        return Section(
            "customers", "Customers", "", missing=f"Add your {w.orders} to see customers."
        )
    first: dict[str, dt.date] = {}
    for r in every:
        cid, day = r.get("customer"), r.get("day")
        if cid and isinstance(day, dt.date) and (cid not in first or day < first[cid]):
            first[cid] = day
    p = query.period
    now = [r for r in every if p.contains(r.get("day"))]
    known = [r for r in now if r.get("customer")]
    walk_ins = [r for r in now if not r.get("customer")]
    if not known:
        share = 1.0 if walk_ins else 0.0
        return Section(
            "customers",
            "Customers",
            f"None of your {w.orders} name a customer, so there's nothing to say about "
            "repeat customers yet.",
            metrics=[
                Metric("walk_in_share", f"{w.walk_in.capitalize()} {w.orders}", share, "percent")
            ],
            missing="" if walk_ins else f"No {w.orders} in this period.",
        )
    spend: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
    for r in known:
        spend[r["customer"]][0] += r.get("orders") or 0
        spend[r["customer"]][1] += r.get("amount") or 0
    new = [c for c in spend if p.contains(first.get(c))]
    returning = len(spend) - len(new)
    total_orders = _sum(now, "orders")
    walk_share = _sum(walk_ins, "orders") / total_orders if total_orders else 0.0
    prev_count = None
    if query.previous is not None:
        q = query.previous
        prev_count = len(
            {r["customer"] for r in every if r.get("customer") and q.contains(r.get("day"))}
        )
    names = _names(facts, "customer_names", "customer")
    frequency = sum(v[0] for v in spend.values()) / len(spend)
    average_spend = sum(v[1] for v in spend.values()) / len(spend)
    top = sorted(spend.items(), key=lambda kv: -kv[1][1])[:TOP_N]
    buckets = Counter(
        "1" if v[0] == 1 else "2-3" if v[0] <= 3 else "4-9" if v[0] <= 9 else "10+"
        for v in spend.values()
    )
    verdict = (
        f"{plural(len(spend), 'known customer')} bought, {len(new):,} of them new."
        if new
        else f"{plural(len(spend), 'known customer')} bought, all of them returning."
    )
    if walk_ins:
        verdict += f" {w.walk_in.capitalize()}s made {percent(walk_share)} of {w.orders}."
    return Section(
        "customers",
        "Customers",
        verdict,
        series=_customer_trends(known, first, query),
        metrics=[
            Metric("customers", "Customers", len(spend), "count", prev_count),
            Metric("new_customers", "New", len(new), "count"),
            Metric("returning_customers", "Returning", returning, "count"),
            Metric(
                "orders_per_customer",
                f"{w.orders.capitalize()} per customer",
                round(frequency, 2),
                "number",
            ),
            Metric("spend_per_customer", "Spend per customer", average_spend, "money"),
            Metric(
                "walk_in_share",
                f"{w.walk_in.capitalize()} {w.orders}",
                walk_share,
                "percent",
                direction="neutral",
                note=f"{w.orders} with no customer named",
            ),
        ],
        tables=[
            DetailTable(
                "top",
                "Highest-value customers",
                [
                    ("label", "Customer", "text"),
                    ("amount", "Spent", "money"),
                    ("orders", w.orders.capitalize(), "count"),
                    ("first", "First seen", "date"),
                ],
                [
                    {
                        "label": names.get(c, c),
                        "amount": round(v[1], 2),
                        "orders": v[0],
                        "first": first[c].isoformat() if c in first else None,
                    }
                    for c, v in top
                ],
            ),
            DetailTable(
                "frequency",
                "How often customers came back",
                [
                    ("label", f"{w.orders.capitalize()} in the period", "text"),
                    ("customers", "Customers", "count"),
                ],
                [
                    {"label": k, "customers": buckets[k]}
                    for k in ("1", "2-3", "4-9", "10+")
                    if buckets[k]
                ],
            ),
        ],
        notes=[
            f"“New” means their first {w.order} in your data falls in this period. "
            f"{w.walk_in.capitalize()} {w.orders} have no customer, so they're not in these counts."
        ],
        tone="neutral",
    )


def _customer_trends(
    known: list[dict[str, Any]], first: Mapping[str, dt.date], query: ReportQuery
) -> list[Series]:
    """Named customers per day, week or month, and how many of them were new."""
    grain = granularity(query.period)
    seen: set[tuple[str, str]] = set()
    each: list[dict[str, Any]] = []
    new = [{"day": day} for day in first.values() if query.period.contains(day)]
    for r in known:
        day = r.get("day")
        if not isinstance(day, dt.date):
            continue
        key = (bucket_of(day, grain, query.week_start), r["customer"])
        if key in seen:
            continue
        seen.add(key)
        each.append(r)
    _, points = trend(each, lambda r: 1.0, query)
    _, new_points = trend(new, lambda r: 1.0, query)
    return [
        Series("customers_trend", "Customers over time", "count", points, grain),
        Series("new_customers_trend", "New customers over time", "count", new_points, grain),
    ]


def _outlets(
    facts: FactReader,
    sales: _Window,
    query: ReportQuery,
    ctx: ProcessContext,
    schema: CommerceSchema,
) -> Section:
    w = schema.words
    cur = ctx.currency
    title = w.outlets.capitalize()
    names = _names(facts, "outlets", "outlet")
    rows = [r for r in sales.now if r.get("counted")]
    totals: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
    for r in rows:
        totals[r.get("outlet") or ""][0] += r.get("orders") or 0
        totals[r.get("outlet") or ""][1] += r.get("amount") or 0
    totals.pop("", None)
    if query.filters.get("outlet"):
        return Section("outlets", title, "", missing=f"Showing one {w.outlet}.")
    # The data wins over the profile: an owner who said "one" but uploads
    # several outlets still gets the comparison.
    if len(totals) < 2:
        return Section(
            "outlets",
            title,
            "",
            missing=f"Comparisons appear when you have more than one {w.outlet}.",
        )
    before: dict[str, float] = defaultdict(float)
    for r in sales.before or []:
        if r.get("counted"):
            before[r.get("outlet") or ""] += r.get("amount") or 0
    whole = sum(v[1] for v in totals.values()) or 1
    ranked = sorted(totals.items(), key=lambda kv: -kv[1][1])
    leader = ranked[0]
    verdict = (
        f"{names.get(leader[0], leader[0])} led with {percent(leader[1][1] / whole)} of sales."
    )
    growth = {k: (v[1] - before[k]) / before[k] for k, v in totals.items() if before.get(k)}
    if len(growth) > 1:
        fastest = max(growth.items(), key=lambda kv: kv[1])
        if fastest[1] > 0.005:
            verdict += (
                f" {names.get(fastest[0], fastest[0])} grew fastest ({fastest[1] * 100:+.0f}%)."
            )
    columns = [
        ("label", w.outlet.capitalize(), "text"),
        ("amount", "Sales", "money"),
        ("share", "Share", "percent"),
        ("orders", w.orders.capitalize(), "count"),
        ("average", f"Average {w.order}", "money"),
    ]
    if sales.before is not None:
        columns.append(("change", f"Change on {query.previous.label}", "change"))  # type: ignore[union-attr]
    return Section(
        "outlets",
        title,
        verdict,
        metrics=[
            Metric(
                f"outlet_{i}",
                names.get(k, k),
                v[1],
                "money",
                before.get(k) if sales.before is not None else None,
                note=f"{plural(v[0], w.order, w.orders)}, average {money(v[1] / v[0], cur)}"
                if v[0]
                else "",
            )
            for i, (k, v) in enumerate(ranked[:6])
        ],
        tables=[
            DetailTable(
                "compare",
                f"{w.outlets.capitalize()} compared",
                columns,
                [
                    {
                        "label": names.get(k, k),
                        "amount": round(v[1], 2),
                        "share": v[1] / whole,
                        "orders": v[0],
                        "average": round(v[1] / v[0], 2) if v[0] else None,
                        "change": growth.get(k),
                        # Not a column: lets a dashboard click filter to this outlet.
                        "outlet": k,
                    }
                    for k, v in ranked
                ],
            )
        ],
    )


def _profit(
    facts: FactReader,
    query: ReportQuery,
    ctx: ProcessContext,
    schema: CommerceSchema,
    *,
    revenue: float,
    item_revenue: float,
    cost: float,
    costed: float,
    cost_coverage: float,
    gross: float | None,
    prev_gross: float | None,
) -> Section:
    w = schema.words
    cur = ctx.currency
    have_expenses = bool(facts.rows("expenses"))
    expenses = _window(facts, "expenses", query)
    if query.filters.get("outlet"):
        # Business-wide costs (no outlet) can't be split, so they're left out.
        shared = [
            r
            for r in facts.rows("expenses", query.period.start, query.period.end)
            if not r.get("outlet")
        ]
    else:
        shared = []
    spent = _sum(expenses.now, "amount")
    prev_spent = _sum(expenses.before, "amount") if expenses.before is not None else None
    stock_spend = _sum(
        (r for r in expenses.now if _STOCK_EXPENSE.search(r.get("category") or "")), "amount"
    )
    running = spent - stock_spend

    metrics: list[Metric] = []
    notes: list[str] = []
    if not item_revenue:
        reason = f"We need the {w.products} on each {w.order} with their costs to work out profit."
    elif gross is None:
        reason = (
            f"Costs are known for {percent(cost_coverage)} of {w.product} sales; we need at least "
            f"{percent(PROFIT_GUARD_COVERAGE)}. Add the missing unit costs to see profit."
        )
    else:
        reason = ""
    margin = gross / costed if gross is not None and costed else None
    if gross is not None and cost_coverage < 0.9995:
        notes.append(
            f"Profit is based on the {percent(cost_coverage)} of {w.product} sales whose cost "
            f"we know ({money(costed, cur)}). Add the missing costs to include the rest."
        )
    metrics.append(
        Metric(
            "gross_profit",
            "Gross profit",
            gross,
            "money",
            prev_gross,
            unavailable=reason,
            note=f"{percent(margin)} margin" if margin is not None else "",
        )
    )
    metrics.append(
        Metric(
            "gross_margin",
            "Gross margin",
            margin,
            "percent",
            unavailable=reason,
            direction="up_good",
        )
    )
    operating = None
    if gross is not None and have_expenses:
        operating = gross - running
        metrics.append(
            Metric(
                "operating_profit",
                "Profit after running costs",
                operating,
                "money",
                note=f"{percent(operating / item_revenue)} of {w.product} sales"
                if item_revenue
                else "",
            )
        )
    elif have_expenses:
        metrics.append(
            Metric(
                "operating_profit",
                "Profit after running costs",
                None,
                "money",
                unavailable=reason or "Needs gross profit first.",
            )
        )
    if have_expenses:
        metrics.append(
            Metric("expenses", "Expenses", spent, "money", prev_spent, direction="down_good")
        )
        if revenue:
            metrics.append(
                Metric(
                    "expense_ratio",
                    "Expenses as a share of sales",
                    spent / revenue,
                    "percent",
                    direction="down_good",
                )
            )
    if stock_spend and gross is not None:
        notes.append(
            f"{money(stock_spend, cur)} of expenses look like stock purchases. They're already "
            "in the cost of what you sold, so profit after running costs doesn't count them again."
        )
    if shared:
        notes.append(
            f"{money(_sum(shared, 'amount'), cur)} of expenses aren't tied to one {w.outlet}, so "
            f"they're not included while one {w.outlet} is selected."
        )
    if item_revenue and abs(item_revenue - revenue) > 0.01 * max(revenue, 1):
        notes.append(
            f"Profit is worked out from {w.product} sales ({money(item_revenue, cur)}), which can "
            f"differ from {w.order} totals ({money(revenue, cur)}), for example because of "
            "delivery fees or service charges."
        )
    notes.append("Revenue is never shown as profit. Profit needs the cost of what you sold.")

    tone: Any
    if gross is not None and operating is not None:
        verdict = (
            f"You kept {money(operating, cur)} after {money(cost, cur)} of {w.product} costs and "
            f"{money(running, cur)} of running costs."
        )
        tone = "good" if operating > 0 else "bad"
    elif gross is not None:
        verdict = f"Gross profit was {money(gross, cur)}, a {percent(margin or 0)} margin."
        tone = "good" if gross > 0 else "bad"
    else:
        verdict = f"Profit isn't shown yet. {reason}"
        tone = "warning"
        if have_expenses:
            verdict += f" Expenses were {money(spent, cur)}."

    categories: dict[str, float] = defaultdict(float)
    before_categories: dict[str, float] = defaultdict(float)
    for r in expenses.now:
        categories[r.get("category") or "Other"] += r.get("amount") or 0
    for r in expenses.before or []:
        before_categories[r.get("category") or "Other"] += r.get("amount") or 0
    tables = []
    if categories:
        tables.append(
            DetailTable(
                "expense_categories",
                "Expenses by category",
                [
                    ("label", "Category", "text"),
                    ("amount", "Spent", "money"),
                    ("share", "Share", "percent"),
                ]
                + ([("change", "Change", "change")] if expenses.before is not None else []),
                [
                    {
                        "label": k,
                        "amount": round(v, 2),
                        "share": v / spent if spent else 0,
                        "change": (v - before_categories[k]) / before_categories[k]
                        if before_categories.get(k)
                        else None,
                    }
                    for k, v in sorted(categories.items(), key=lambda kv: -kv[1])
                ],
            )
        )
    missing_cost = [
        {"label": r["name"], "category": r.get("category") or ""}
        for r in facts.rows("products")
        if not r.get("has_cost")
    ]
    if missing_cost and gross is None:
        tables.append(
            DetailTable(
                "missing_costs",
                f"{w.products.capitalize()} without a cost",
                [("label", w.product.capitalize(), "text"), ("category", "Category", "text")],
                missing_cost,
                note="Add a unit cost for these to unlock profit.",
            )
        )
    series = []
    if have_expenses:
        grain, points = trend(expenses.now, lambda r: float(r.get("amount") or 0), query)
        series.append(Series("expense_trend", "Expenses over time", "money", points, grain))
        sales_rows = [r for r in _window(facts, "sales", query).now if r.get("counted")]
        _, sales_points = trend(sales_rows, lambda r: float(r.get("amount") or 0), query)
        series.append(Series("revenue_vs_expenses", "Sales", "money", sales_points, grain))
    return Section(
        "profit",
        "Profit and expenses",
        verdict,
        tone=tone,
        metrics=metrics,
        tables=tables,
        series=series,
        notes=notes,
    )


def filter_options(
    facts: FactReader, schema: CommerceSchema, ctx: ProcessContext | None = None
) -> list[FilterOption]:
    if ctx is not None:
        schema = with_terms(schema, ctx)
    names = _names(facts, "outlets", "outlet")
    seen = sorted({str(r["outlet"]) for r in facts.rows("sales") if r.get("outlet")})
    if len(seen) < 2:
        return []
    return [
        FilterOption(
            "outlet",
            schema.words.outlet.capitalize(),
            tuple((o, names.get(o, o)) for o in seen),
        )
    ]


DEFINITIONS = {
    "revenue": "Sales: the total of {orders} that went through. Cancelled, refunded, void and "
    "failed {orders} are not counted.",
    "orders": "{Orders}: how many {orders} went through in the period.",
    "average_order_value": "Average {order}: sales divided by the number of {orders}.",
    "not_counted": "Cancelled or refunded: {orders} whose status says they didn't go through.",
    "products_sold": "{Products} sold: how many different {products} sold at least once.",
    "units_sold": "Units sold: the total quantity on every {order} line.",
    "customers": "Customers: people named on at least one {order} in the period.",
    "new_customers": "New customers: their first {order} in your data is in this period.",
    "returning_customers": "Returning customers: they had ordered before this period.",
    "orders_per_customer": "{Orders} per customer: {orders} by named customers divided by "
    "the number of those customers.",
    "spend_per_customer": "Spend per customer: sales to named customers divided by their number.",
    "walk_in_share": "{Walk_in} {orders}: the share of {orders} with no customer named.",
    "gross_profit": "Gross profit: {product} sales minus what those {products} cost you. Shown "
    "only when costs are known for at least 95% of {product} sales.",
    "gross_margin": "Gross margin: gross profit as a share of {product} sales.",
    "operating_profit": "Profit after running costs: gross profit minus expenses, leaving out "
    "expenses that are stock purchases (already counted in the cost of what you sold).",
    "expenses": "Expenses: everything in your expenses file for the period.",
    "expense_ratio": "Expenses as a share of sales: expenses divided by sales.",
}


def definitions(schema: CommerceSchema) -> dict[str, str]:
    w = schema.words
    values = {
        "order": w.order,
        "orders": w.orders,
        "Orders": w.orders.capitalize(),
        "product": w.product,
        "products": w.products,
        "Products": w.products.capitalize(),
        "Walk_in": w.walk_in.capitalize(),
    }
    return {k: v.format(**values) for k, v in DEFINITIONS.items()}


# --- dashboards -------------------------------------------------------------------


def dashboard_pages(
    schema: CommerceSchema,
    ctx: ProcessContext,
    *,
    items_title: str = "",
    customers_title: str = "Customers",
) -> list[DashboardPage]:
    """The pages every selling business gets, in the business's words.
    Widgets the data can't fill are dropped when the report is built."""
    s = with_terms(schema, ctx)
    w = s.words
    orders, products, outlet = w.orders.capitalize(), w.products.capitalize(), w.outlet
    many_places = ctx.answer("locations", "") != "one"
    overview = [
        Widget("kpi", "sales.revenue", span=3),
        Widget("kpi", "sales.orders", span=3),
        Widget("kpi", "sales.average_order_value", span=3),
        Widget("kpi", "profit.gross_profit", span=3),
        Widget("trend", "sales.revenue_trend", "Sales over time", span=7),
        Widget("columns", "sales.orders_trend", f"{orders} over time", span=5),
        Widget("ranking", "products.best", f"Top {w.products}", "revenue", span=4),
        Widget("donut", "products.categories", "Sales by category", "revenue", span=4),
        Widget("donut", "sales.by_payment", "How customers paid", "amount", span=4),
        Widget(
            "ranking",
            "outlets.compare",
            f"Sales by {outlet}",
            "amount",
            span=6,
            filter="outlet",
        ),
        Widget("columns", "sales.by_weekday", "Busiest days of the week", "amount", span=6),
    ]
    performance = [
        Widget("kpi", "sales.revenue", span=3),
        Widget("kpi", "sales.orders", span=3),
        Widget("kpi", "sales.average_order_value", span=3),
        Widget("kpi", "sales.not_counted", span=3),
        Widget(
            "table",
            "outlets.compare",
            f"{w.outlets.capitalize()} compared",
            "amount",
            span=12,
            filter="outlet",
        ),
        Widget("columns", "sales.by_weekday", "Busiest days of the week", "amount", span=7),
        Widget("donut", "sales.by_channel", "Sales by channel", "amount", span=5),
        Widget("table", "sales.status", f"{orders} by status", span=12),
    ]
    customers = [
        Widget("kpi", "customers.customers", span=3),
        Widget("kpi", "customers.new_customers", span=3),
        Widget("kpi", "customers.returning_customers", span=3),
        Widget("kpi", "customers.spend_per_customer", span=3),
        Widget("columns", "customers.customers_trend", "Customers over time", span=7),
        Widget(
            "split",
            title="New and returning",
            refs=("customers.new_customers", "customers.returning_customers"),
            span=5,
        ),
        Widget("ranking", "customers.top", "Highest-value customers", "amount", span=6),
        Widget(
            "columns", "customers.frequency", "How often customers came back", "customers", span=6
        ),
    ]
    items = [
        Widget("kpi", "products.products_sold", span=4),
        Widget("kpi", "products.units_sold", span=4),
        Widget("kpi", "products.top_product_share", span=4),
        Widget(
            "ranking",
            title=f"{products} ranked",
            value="revenue",
            refs=("products.best", "products.lowest"),
            toggles=("Best sellers", "Lowest sellers"),
            span=7,
            highlight="category",
            full="products.all",
        ),
        Widget(
            "donut",
            "products.categories",
            "Sales by category",
            "revenue",
            span=5,
            highlight="category",
        ),
        Widget("trend", "products.item_trend", f"{w.product.capitalize()} sales", span=12),
        Widget(
            "table", "products.all", f"Every {w.product}", "revenue", span=12, highlight="category"
        ),
        Widget("table", "products.unsold", f"{products} with no sales", span=12),
    ]
    profit = [
        Widget("kpi", "profit.gross_profit", span=3),
        Widget("kpi", "profit.gross_margin", span=3),
        Widget("kpi", "profit.operating_profit", span=3),
        Widget("kpi", "profit.expenses", span=3),
        Widget("trend", "profit.expense_trend", "Expenses over time", span=7),
        Widget("donut", "profit.expense_categories", "Where the money went", "amount", span=5),
        Widget("table", "profit.missing_costs", f"{products} without a cost", span=12),
    ]
    return [
        DashboardPage("overview", "Sales overview", "sales", "sales", tuple(overview)),
        DashboardPage(
            "performance",
            "Performance",
            "performance",
            "outlets" if many_places else "sales",
            tuple(performance),
            fallback_section="sales",
        ),
        DashboardPage("customers", customers_title, "customers", "customers", tuple(customers)),
        DashboardPage("items", items_title or products, "items", "products", tuple(items)),
        DashboardPage("profit", "Profit and costs", "profit", "profit", tuple(profit)),
    ]
