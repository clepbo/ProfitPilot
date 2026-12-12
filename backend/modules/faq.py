"""Questions an owner asks about their business, answered from the report.

Every answer restates numbers already in the report's sections, so nothing
here computes a new figure or guesses: if the data can't answer a question,
the question is either left out or answered with what's needed to answer it.

A module builds its list from `Asker`s: small functions that read the
sections (by section, metric and table key) and return one `Faq` or None.
`commerce_askers` covers any business that sells things to customers; an
industry adds its own (restaurant stock, for example).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from modules.processing import (
    DetailTable,
    Faq,
    Metric,
    ProcessContext,
    ReportQuery,
    Section,
    Series,
    money,
    percent,
    plural,
)


@dataclass(frozen=True)
class Ask:
    """What an asker reads: the sections by key, the period and the
    business's words ("menu item", "outlet")."""

    sections: dict[str, Section]
    query: ReportQuery
    ctx: ProcessContext
    words: Any  # commerce.Words, or any object with the same attributes

    @property
    def cur(self) -> str:
        return self.ctx.currency

    @property
    def period(self) -> str:
        return self.query.period.label

    @property
    def against(self) -> str:
        return self.query.previous.label if self.query.previous else ""

    def section(self, key: str) -> Section | None:
        s = self.sections.get(key)
        return s if s is not None and not s.missing else None

    def metric(self, section: str, key: str) -> Metric | None:
        s = self.sections.get(section)
        if s is None:
            return None
        return next((m for m in s.metrics if m.key == key), None)

    def value(self, section: str, key: str) -> float | None:
        m = self.metric(section, key)
        return m.value if m is not None else None

    def table(self, section: str, key: str) -> DetailTable | None:
        s = self.sections.get(section)
        if s is None:
            return None
        t = next((t for t in s.tables if t.key == key), None)
        return t if t is not None and t.rows else None

    def series(self, section: str, key: str) -> Series | None:
        s = self.sections.get(section)
        if s is None:
            return None
        found = next((x for x in s.series if x.key == key), None)
        return found if found is not None and found.points else None


Asker = Callable[[Ask], Faq | None]


def build(
    askers: Sequence[Asker],
    sections: Sequence[Section],
    query: ReportQuery,
    ctx: ProcessContext,
    words: Any,
) -> list[Faq]:
    ask = Ask({s.key: s for s in sections}, query, ctx, words)
    out: list[Faq] = []
    for asker in askers:
        item = asker(ask)
        if item is not None:
            out.append(item)
    return out


# --- wording helpers ----------------------------------------------------------------


def _change(m: Metric | None, against: str) -> str:
    """ ", up 12% on October" or "" """
    if m is None or m.change is None or not against:
        return ""
    if abs(m.change) < 0.005:
        return f", about the same as {against}"
    word = "up" if m.change > 0 else "down"
    return f", {word} {abs(m.change) * 100:.0f}% on {against}"


def _bucket_label(x: str, grain: str) -> str:
    """'2026-10-14' -> '14 Oct 2026', '2026-10' -> 'October 2026'."""
    import datetime as dt

    try:
        if grain == "month":
            return dt.date.fromisoformat(f"{x}-01").strftime("%B %Y")
        day = dt.date.fromisoformat(x)
    except ValueError:
        return x
    text = f"{day.day} {day.strftime('%b %Y')}"
    return f"the week of {text}" if grain == "week" else text


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


# --- commerce questions -------------------------------------------------------------


def sales_total(a: Ask) -> Faq | None:
    m = a.metric("sales", "revenue")
    orders = a.value("sales", "orders")
    if a.section("sales") is None or m is None or m.value is None:
        return None
    answer = f"You sold {money(m.value, a.cur)} in {a.period}"
    if orders:
        answer += f" across {plural(orders, a.words.order, a.words.orders)}"
    answer += _change(m, a.against) + "."
    return Faq("sales_total", f"How much did I sell in {a.period}?", answer, "sales")


def profit(a: Ask) -> Faq | None:
    gross = a.metric("profit", "gross_profit")
    if gross is None:
        return None
    question = "Am I making a profit?"
    if gross.value is None:
        return Faq("profit", question, f"We can't tell yet. {gross.unavailable}", "profit")
    operating = a.metric("profit", "operating_profit")
    margin = a.value("profit", "gross_margin")
    if operating is not None and operating.value is not None:
        verdict = "Yes" if operating.value > 0 else "Not in this period"
        answer = (
            f"{verdict}. After the cost of what you sold and your running costs you kept "
            f"{money(operating.value, a.cur)} in {a.period}"
        )
        if margin is not None:
            answer += f". Before running costs, your gross margin was {percent(margin)}"
        return Faq("profit", question, answer + ".", "profit")
    verdict = "Yes, before running costs" if gross.value > 0 else "Not in this period"
    answer = f"{verdict}. Gross profit was {money(gross.value, a.cur)}"
    if margin is not None:
        answer += f", a {percent(margin)} margin"
    answer += _change(gross, a.against)
    answer += ". Add your expenses to see what's left after running costs."
    return Faq("profit", question, answer, "profit")


def best_seller(a: Ask) -> Faq | None:
    t = a.table("products", "best")
    if t is None:
        return None
    w = a.words
    top = t.rows[0]
    answer = (
        f"{top['label']} brought in the most: {money(top['revenue'], a.cur)}, "
        f"{percent(top['share'])} of {w.product} sales."
    )
    if len(t.rows) >= 3:
        answer += f" Next were {t.rows[1]['label']} and {t.rows[2]['label']}."
    return Faq("best_seller", f"What is my best-selling {w.product}?", answer, "products")


def slow_sellers(a: Ask) -> Faq | None:
    low = a.table("products", "lowest")
    unsold = a.table("products", "unsold")
    if low is None and unsold is None:
        return None
    w = a.words
    parts = []
    if low is not None:
        names = ", ".join(f"{r['label']} ({money(r['revenue'], a.cur)})" for r in low.rows[:3])
        parts.append(f"The lowest sellers were {names}.")
    if unsold is not None:
        n = len(unsold.rows)
        sample = ", ".join(str(r["label"]) for r in unsold.rows[:3])
        parts.append(
            f"{plural(n, w.product, w.products)} didn't sell at all"
            + (f", including {sample}." if n > 3 else f": {sample}.")
        )
    return Faq(
        "slow_sellers",
        f"Which {w.products} aren't pulling their weight?",
        " ".join(parts),
        "products",
    )


def top_category(a: Ask) -> Faq | None:
    t = a.table("products", "categories")
    if t is None or len(t.rows) < 2:
        return None
    top, last = t.rows[0], t.rows[-1]
    return Faq(
        "top_category",
        "Which category earns the most?",
        f"{top['label']} made {money(top['revenue'], a.cur)}, {percent(top['share'])} of sales. "
        f"{last['label']} made the least, {money(last['revenue'], a.cur)}.",
        "products",
    )


def busiest_day(a: Ask) -> Faq | None:
    t = a.table("sales", "by_weekday")
    if t is None or len(t.rows) < 2:
        return None
    ranked = sorted(t.rows, key=lambda r: -(r["amount"] or 0))
    best, worst = ranked[0], ranked[-1]
    answer = (
        f"{best['label']} is your busiest day, averaging {money(best['amount'], a.cur)}. "
        f"{worst['label']} is the quietest, averaging {money(worst['amount'], a.cur)}."
    )
    if worst["amount"] and best["amount"] and best["amount"] >= 1.5 * worst["amount"]:
        answer += (
            f" A {best['label']} brings in about {best['amount'] / worst['amount']:.1f} times "
            f"a {worst['label']}, worth knowing for staffing and stock."
        )
    return Faq("busiest_day", "Which days of the week are busiest?", answer, "sales")


def peak(a: Ask) -> Faq | None:
    s = a.series("sales", "revenue_trend")
    if s is None or len(s.points) < 3:
        return None
    best = max(s.points, key=lambda p: p[1])
    worst = min(s.points, key=lambda p: p[1])
    if best[1] <= 0:
        return None
    unit = {"day": "day", "week": "week", "month": "month"}[s.granularity]
    return Faq(
        "peak",
        f"When did I sell the most in {a.period}?",
        f"Your best {unit} was {_bucket_label(best[0], s.granularity)} with "
        f"{money(best[1], a.cur)}. The slowest was {_bucket_label(worst[0], s.granularity)} "
        f"with {money(worst[1], a.cur)}.",
        "sales",
    )


def basket(a: Ask) -> Faq | None:
    m = a.metric("sales", "average_order_value")
    if m is None or m.value is None:
        return None
    w = a.words
    return Faq(
        "basket",
        f"How much does a typical {w.order} bring in?",
        f"The average {w.order} was {money(m.value, a.cur)}{_change(m, a.against)}.",
        "sales",
    )


def channels(a: Ask) -> Faq | None:
    t = a.table("sales", "by_channel")
    pay = a.table("sales", "by_payment")
    if t is None and pay is None:
        return None
    parts = []
    if t is not None:
        top = t.rows[0]
        parts.append(f"{top['label']} brought {percent(top['share'])} of sales")
        if len(t.rows) > 1:
            parts[-1] += f", then {t.rows[1]['label']} with {percent(t.rows[1]['share'])}"
    if pay is not None:
        top = pay.rows[0]
        parts.append(f"{top['label']} was the most used way to pay ({percent(top['share'])})")
    return Faq(
        "channels",
        "Where do my sales come from, and how do people pay?",
        _cap(". ".join(parts)) + ".",
        "sales",
    )


def lost_sales(a: Ask) -> Faq | None:
    m = a.metric("sales", "not_counted")
    if m is None or not m.value:
        return None
    w = a.words
    return Faq(
        "lost_sales",
        f"How many {w.orders} were cancelled or refunded?",
        f"{plural(m.value, w.order, w.orders)} were cancelled, refunded or failed"
        + (f", {m.note}" if m.note else "")
        + ".",
        "sales",
    )


def customers_return(a: Ask) -> Faq | None:
    if a.section("customers") is None:
        return None
    total = a.value("customers", "customers")
    returning = a.value("customers", "returning_customers")
    new = a.value("customers", "new_customers")
    freq = a.value("customers", "orders_per_customer")
    if not total or returning is None:
        return None
    answer = (
        f"{plural(total, 'known customer')} bought in {a.period}: "
        f"{returning:,.0f} had bought before and {new or 0:,.0f} were new "
        f"({percent(returning / total)} returning)."
    )
    if freq:
        answer += f" On average each came {freq:.1f} times."
    return Faq("customers_return", "Are my customers coming back?", answer, "customers")


def best_customers(a: Ask) -> Faq | None:
    t = a.table("customers", "top")
    if t is None:
        return None
    top = t.rows[0]
    w = a.words
    answer = (
        f"{top['label']} spent the most: {money(top['amount'], a.cur)} over "
        f"{plural(top['orders'], w.order, w.orders)}."
    )
    spend = a.value("customers", "spend_per_customer")
    if spend:
        answer += f" A typical known customer spent {money(spend, a.cur)}."
    return Faq("best_customers", "Who are my best customers?", answer, "customers")


def best_outlet(a: Ask) -> Faq | None:
    t = a.table("outlets", "compare")
    if t is None or len(t.rows) < 2:
        return None
    w = a.words
    top, last = t.rows[0], t.rows[-1]
    answer = (
        f"{top['label']} sold the most, {money(top['amount'], a.cur)} "
        f"({percent(top['share'])} of sales). {last['label']} sold the least, "
        f"{money(last['amount'], a.cur)}."
    )
    growing = [r for r in t.rows if isinstance(r.get("change"), int | float)]
    if growing:
        fastest = max(growing, key=lambda r: r["change"])
        if fastest["change"] > 0.005:
            answer += f" {fastest['label']} grew fastest, {fastest['change'] * 100:+.0f}%."
    return Faq("best_outlet", f"Which {w.outlet} is doing best?", answer, "outlets")


def spending(a: Ask) -> Faq | None:
    t = a.table("profit", "expense_categories")
    spent = a.metric("profit", "expenses")
    if t is None or spent is None or spent.value is None:
        return None
    top = t.rows[:3]
    names = ", ".join(f"{r['label']} ({money(r['amount'], a.cur)})" for r in top)
    answer = (
        f"You spent {money(spent.value, a.cur)}{_change(spent, a.against)}. "
        f"The biggest costs were {names}."
    )
    ratio = a.value("profit", "expense_ratio")
    if ratio is not None:
        answer += f" Expenses came to {percent(ratio)} of sales."
    return Faq("spending", "Where is my money going?", answer, "profit")


def missing_costs(a: Ask) -> Faq | None:
    t = a.table("profit", "missing_costs")
    if t is None:
        return None
    w = a.words
    sample = ", ".join(str(r["label"]) for r in t.rows[:3])
    return Faq(
        "missing_costs",
        "What do I need to add to see my profit?",
        f"A unit cost for {plural(len(t.rows), w.product, w.products)}, such as {sample}. "
        "Add them to your file and upload it again.",
        "profit",
    )


COMMERCE_ASKERS: tuple[Asker, ...] = (
    sales_total,
    profit,
    best_seller,
    slow_sellers,
    top_category,
    busiest_day,
    peak,
    basket,
    channels,
    lost_sales,
    customers_return,
    best_customers,
    best_outlet,
    spending,
    missing_costs,
)
