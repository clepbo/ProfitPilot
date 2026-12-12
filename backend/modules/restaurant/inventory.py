"""Inventory and procurement (PRD 4.1 F) and recipe costing for restaurants."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from modules.commerce import trend
from modules.processing import (
    Dataset,
    DetailTable,
    FactReader,
    Faq,
    Metric,
    ProcessContext,
    ReportQuery,
    Section,
    Series,
    as_day,
    money,
    plural,
)

_WASTE = re.compile(r"wast|spoil|expir|damag|throw|bin|loss|lost", re.I)
_USE = re.compile(r"consum|usage|use|sale|sold|product|issue|kitchen", re.I)
_IN = re.compile(r"purchas|receiv|deliver|restock|stock in|goods in|in$", re.I)
_TRANSFER = re.compile(r"transfer|move", re.I)


def movement_kind(label: str, quantity: float) -> str:
    """What a stock movement means, from its type text (and its sign)."""
    if _WASTE.search(label):
        return "waste"
    if _TRANSFER.search(label):
        return "transfer"
    if _IN.search(label):
        return "in"
    if _USE.search(label):
        return "use"
    return "adjustment" if label else ("in" if quantity > 0 else "use")


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def recipe_costs(dataset: Dataset) -> dict[str, float]:
    """Cost of one serving of each product from its recipe, when every
    ingredient in it has a standard cost."""
    recipes, ingredients = dataset.get("recipes"), dataset.get("ingredients")
    if recipes is None or ingredients is None or not ingredients.has("standard_cost"):
        return {}
    price = {
        _text(r.get("ingredient_id")): c
        for r in ingredients.rows
        if (c := _num(r.get("standard_cost"))) is not None
    }
    totals: dict[str, float] = defaultdict(float)
    incomplete: set[str] = set()
    for row in recipes.rows:
        product = _text(row.get("product_id"))
        ingredient = _text(row.get("ingredient_id"))
        quantity = _num(row.get("quantity_per_serving"))
        if ingredient not in price or quantity is None:
            incomplete.add(product)
            continue
        totals[product] += quantity * price[ingredient]
    return {p: round(c, 4) for p, c in totals.items() if p not in incomplete}


def process(dataset: Dataset) -> dict[str, list[dict[str, Any]]]:
    facts: dict[str, list[dict[str, Any]]] = {}
    ingredients = dataset.get("ingredients")
    if ingredients is not None:
        facts["ingredients"] = [
            {
                "day": None,
                "ingredient": iid,
                "name": _text(r.get("ingredient_name")) or iid,
                "unit": _text(r.get("unit")),
                "cost": _num(r.get("standard_cost")),
            }
            for r in ingredients.rows
            if (iid := _text(r.get("ingredient_id")))
        ]
    moves = dataset.get("stock_movements")
    if moves is not None:
        grouped: dict[tuple[Any, ...], float] = defaultdict(float)
        for r in moves.rows:
            day = as_day(r.get("movement_date"))
            quantity = _num(r.get("quantity"))
            if day is None or quantity is None:
                continue
            label = _text(r.get("movement_type"))
            key = (day, _text(r.get("outlet_id")), _text(r.get("ingredient_id")), label)
            grouped[key] += quantity
        facts["stock_moves"] = [
            {
                "day": k[0],
                "outlet": k[1],
                "ingredient": k[2],
                "type": k[3],
                "kind": movement_kind(k[3], q),
                "quantity": round(q, 4),
            }
            for k, q in grouped.items()
        ]
    purchases = dataset.get("purchases")
    if purchases is not None:
        bought: dict[tuple[Any, ...], list[float]] = defaultdict(lambda: [0.0, 0.0, 0])
        for r in purchases.rows:
            day = as_day(r.get("purchase_date"))
            quantity = _num(r.get("quantity")) or 0.0
            total = _num(r.get("total_cost"))
            if total is None and (unit := _num(r.get("unit_cost"))) is not None:
                total = unit * quantity
            if day is None:
                continue
            key = (
                day,
                _text(r.get("outlet_id")),
                _text(r.get("ingredient_id")),
                _text(r.get("supplier")),
            )
            bought[key][0] += quantity
            bought[key][1] += total or 0.0
            bought[key][2] += 1
        facts["purchases"] = [
            {
                "day": k[0],
                "outlet": k[1],
                "ingredient": k[2],
                "supplier": k[3],
                "quantity": round(v[0], 4),
                "amount": round(v[1], 4),
                "count": v[2],
            }
            for k, v in bought.items()
        ]
    counts = dataset.get("inventory")
    if counts is not None:
        facts["stock_counts"] = [
            {
                "day": day,
                "outlet": _text(r.get("outlet_id")),
                "ingredient": _text(r.get("ingredient_id")),
                "system": _num(r.get("system_quantity")),
                "counted": _num(r.get("counted_quantity")),
                "reorder": _num(r.get("reorder_level")),
            }
            for r in counts.rows
            if (day := as_day(r.get("snapshot_date"))) is not None
        ]
    return facts


def section(facts: FactReader, query: ReportQuery, ctx: ProcessContext) -> Section:
    cur = ctx.currency
    title = "Stock and purchases"
    if not any(facts.rows(k) for k in ("stock_moves", "purchases", "stock_counts")):
        return Section(
            "inventory",
            title,
            "",
            missing="Add purchases, stock movements or stock counts to see your stock.",
        )
    outlet = query.filters.get("outlet")
    p = query.period

    def only(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [r for r in rows if not outlet or r.get("outlet") == outlet]

    info = {r["ingredient"]: r for r in facts.rows("ingredients")}

    def name(iid: str) -> str:
        return str(info.get(iid, {}).get("name") or iid)

    def unit(iid: str) -> str:
        return str(info.get(iid, {}).get("unit") or "")

    def value(iid: str, quantity: float) -> float | None:
        cost = info.get(iid, {}).get("cost")
        return quantity * cost if isinstance(cost, int | float) else None

    purchases = only(facts.rows("purchases", p.start, p.end))
    spend = sum(r.get("amount") or 0 for r in purchases)
    prev_spend = None
    if query.previous is not None:
        q = query.previous
        prev_spend = sum(
            r.get("amount") or 0 for r in only(facts.rows("purchases", q.start, q.end))
        )
    moves = only(facts.rows("stock_moves", p.start, p.end))
    used: dict[str, float] = defaultdict(float)
    wasted: dict[str, float] = defaultdict(float)
    for r in moves:
        quantity = abs(r.get("quantity") or 0)
        if r.get("kind") == "use":
            used[r["ingredient"]] += quantity
        elif r.get("kind") == "waste":
            wasted[r["ingredient"]] += quantity
    waste_value = sum(v for i, q in wasted.items() if (v := value(i, q)) is not None)
    use_value = sum(v for i, q in used.items() if (v := value(i, q)) is not None)

    # The latest count on or before the end of the period, per outlet and item.
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for r in only(facts.rows("stock_counts", None, p.end)):
        key = (r.get("outlet") or "", r["ingredient"])
        if key not in latest or r["day"] > latest[key]["day"]:
            latest[key] = r
    low = []
    gaps = []
    gap_value = 0.0
    unknown_counts = 0
    for (out, iid), r in latest.items():
        level = r.get("counted") if r.get("counted") is not None else r.get("system")
        if level is not None and r.get("reorder") is not None and level <= r["reorder"]:
            low.append(
                {
                    "label": name(iid),
                    "outlet": out,
                    "level": level,
                    "reorder": r["reorder"],
                    "unit": unit(iid),
                    "counted_on": r["day"].isoformat(),
                }
            )
        if r.get("counted") is None:
            unknown_counts += 1
        elif r.get("system") is not None:
            diff = r["counted"] - r["system"]
            if abs(diff) > 1e-9:
                worth = value(iid, diff)
                gap_value += worth or 0
                gaps.append(
                    {
                        "label": name(iid),
                        "outlet": out,
                        "system": r["system"],
                        "counted": r["counted"],
                        "difference": round(diff, 3),
                        "value": round(worth, 2) if worth is not None else None,
                    }
                )
    gaps.sort(key=lambda g: g["value"] if g["value"] is not None else 0)
    outlet_names = {r["outlet"]: r.get("name") or r["outlet"] for r in facts.rows("outlets")}
    for row in low + gaps:
        row["outlet"] = outlet_names.get(row["outlet"], row["outlet"])

    parts = []
    if purchases or facts.rows("purchases"):
        parts.append(f"{money(spend, cur)} spent on stock")
    if wasted:
        parts.append(f"{money(waste_value, cur)} wasted")
    verdict = (", ".join(parts) + ".") if parts else ""
    if verdict:
        verdict = verdict[0].upper() + verdict[1:]
    if low:
        verdict += f" {plural(len(low), 'item')} at or below reorder level."
    elif latest:
        verdict += " Nothing is below its reorder level."
    suppliers: dict[str, float] = defaultdict(float)
    for r in purchases:
        suppliers[r.get("supplier") or "Not given"] += r.get("amount") or 0
    grain, points = trend(purchases, lambda r: float(r.get("amount") or 0), query)
    notes = []
    if unknown_counts:
        notes.append(
            f"{plural(unknown_counts, 'stock count')} had no counted quantity, so the "
            "difference for those items can't be worked out."
        )
    if latest:
        notes.append("Stock levels use the latest count on or before the end of the period.")
    return Section(
        "inventory",
        title,
        verdict.strip(),
        tone="warning" if low else "neutral",
        metrics=[
            Metric("purchases", "Stock bought", spend, "money", prev_spend, direction="neutral"),
            Metric("stock_used", "Stock used", use_value, "money", direction="neutral"),
            Metric("waste", "Wasted", waste_value, "money", direction="down_good"),
            Metric("low_stock", "Low on stock", len(low), "count", direction="down_good"),
            Metric(
                "count_difference",
                "Count differences",
                gap_value,
                "money",
                direction="neutral",
                note="counted minus expected, at standard cost",
            ),
        ],
        series=[Series("purchase_trend", "Stock bought over time", "money", points, grain)]
        if purchases
        else [],
        tables=[
            t
            for t in (
                DetailTable(
                    "low_stock",
                    "Running low",
                    [
                        ("label", "Item", "text"),
                        ("outlet", "Outlet", "text"),
                        ("level", "In stock", "number"),
                        ("reorder", "Reorder level", "number"),
                        ("unit", "Unit", "text"),
                        ("counted_on", "Counted on", "date"),
                    ],
                    low,
                ),
                DetailTable(
                    "differences",
                    "Stock count differences",
                    [
                        ("label", "Item", "text"),
                        ("outlet", "Outlet", "text"),
                        ("system", "Expected", "number"),
                        ("counted", "Counted", "number"),
                        ("difference", "Difference", "number"),
                        ("value", "Value", "money"),
                    ],
                    gaps,
                ),
                DetailTable(
                    "usage",
                    "Stock used and wasted",
                    [
                        ("label", "Item", "text"),
                        ("used", "Used", "number"),
                        ("wasted", "Wasted", "number"),
                        ("unit", "Unit", "text"),
                        ("waste_value", "Waste value", "money"),
                    ],
                    sorted(
                        (
                            {
                                "label": name(i),
                                "used": round(used.get(i, 0), 3),
                                "wasted": round(wasted.get(i, 0), 3),
                                "unit": unit(i),
                                "waste_value": value(i, wasted.get(i, 0)),
                            }
                            for i in set(used) | set(wasted)
                        ),
                        key=lambda r: -(r["waste_value"] or 0),
                    ),
                ),
                DetailTable(
                    "suppliers",
                    "Purchases by supplier",
                    [("label", "Supplier", "text"), ("amount", "Spent", "money")],
                    [
                        {"label": k, "amount": round(v, 2)}
                        for k, v in sorted(suppliers.items(), key=lambda kv: -kv[1])
                    ],
                ),
            )
            if t.rows
        ],
        notes=notes,
    )


DEFINITIONS = {
    "purchases": "Stock bought: the total cost of purchases in the period.",
    "stock_used": "Stock used: stock movements marked as consumption or usage, valued at each "
    "ingredient's standard cost.",
    "waste": "Wasted: stock movements marked as waste, spoilage or expiry, at standard cost.",
    "low_stock": "Low on stock: items whose latest count is at or below their reorder level.",
    "count_difference": "Count differences: counted quantity minus the expected (system) "
    "quantity at the latest count, valued at standard cost. Negative means stock is missing.",
}


# --- owner questions (modules/faq.py) -----------------------------------------------


def _faq_waste(a: Any) -> Faq | None:
    m = a.metric("inventory", "waste")
    usage = a.table("inventory", "usage")
    if m is None or not m.value:
        return None
    answer = f"You wasted {money(m.value, a.cur)} of stock in {a.period}."
    worst = [r for r in (usage.rows if usage else []) if r.get("waste_value")][:3]
    if worst:
        answer += (
            " Most of it was "
            + ", ".join(f"{r['label']} ({money(r['waste_value'], a.cur)})" for r in worst)
            + "."
        )
    return Faq("waste", "How much stock am I wasting?", answer, "inventory")


def _faq_low(a: Any) -> Faq | None:
    t = a.table("inventory", "low_stock")
    if a.section("inventory") is None or a.metric("inventory", "low_stock") is None:
        return None
    if t is None:
        return Faq(
            "low_stock",
            "Is anything about to run out?",
            "No. Nothing is at or below its reorder level at the latest count.",
            "inventory",
        )
    names = ", ".join(str(r["label"]) for r in t.rows[:4])
    return Faq(
        "low_stock",
        "Is anything about to run out?",
        f"{plural(len(t.rows), 'item')} at or below the reorder level: {names}"
        + (" and more." if len(t.rows) > 4 else "."),
        "inventory",
    )


def _faq_suppliers(a: Any) -> Faq | None:
    t = a.table("inventory", "suppliers")
    if t is None:
        return None
    top = t.rows[0]
    return Faq(
        "suppliers",
        "Which supplier do I spend the most with?",
        f"{top['label']}: {money(top['amount'], a.cur)} in {a.period}.",
        "inventory",
    )


FAQ_ASKERS = (_faq_waste, _faq_low, _faq_suppliers)
