"""What the PDF and the workbook share: colours, number formatting, the
coverage sentence and the file name."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from modules.processing import _SYMBOLS, money

# Brand (emerald) and text inks, matching the web app.
BRAND = "#059669"
BRAND_DARK = "#065f46"
BRAND_LIGHT = "#ecfdf5"
INK = "#191919"
INK_MUTED = "#5f6368"
LINE = "#e5e7eb"
SURFACE_MUTED = "#f6f7f9"

# Categorical palette (validated light-mode order, fixed, never cycled).
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")

# Each section keeps one accent colour across the PDF and the workbook.
SECTION_ACCENT = {
    "sales": "#257de0",
    "products": "#f47230",
    "customers": "#6a4ce2",
    "outlets": "#00b894",
    "profit": "#008a17",
    "inventory": "#ee7fac",
}
DEFAULT_ACCENT = BRAND

# Status colours: (strong ink, soft fill).
TONE = {
    "good": ("#047857", "#ecfdf5"),
    "bad": ("#b91c1c", "#fef2f2"),
    "warning": ("#b45309", "#fffbeb"),
    "neutral": ("#374151", "#f3f4f6"),
}


def accent(section_key: str) -> str:
    return SECTION_ACCENT.get(section_key, DEFAULT_ACCENT)


def symbol(currency: str) -> str:
    return _SYMBOLS.get(currency, f"{currency} ")


def fmt(value: Any, unit: str, currency: str, short: bool = False) -> str:
    """The web app's formatValue, in Python."""
    if value is None or value == "":
        return "—"
    if isinstance(value, str):
        if unit == "date":
            return fmt_date(value)
        return value
    if isinstance(value, bool):
        return "Yes" if value else "No"
    number = float(value)
    if unit == "money":
        if short:
            return money(number, currency)
        sign = "-" if number < 0 else ""
        return f"{sign}{symbol(currency)}{abs(number):,.0f}"
    if unit == "percent":
        digits = 1 if 0 < number < 0.1 else 0
        return f"{number * 100:.{digits}f}%"
    if unit == "change":
        rounded = round(number * 100)
        return "No change" if rounded == 0 else f"{rounded:+d}%"
    if unit == "count":
        return f"{round(number):,}"
    if unit == "number":
        return f"{number:,.2f}".rstrip("0").rstrip(".")
    return str(value)


def fmt_date(iso: str) -> str:
    try:
        day = dt.date.fromisoformat(iso[:10])
    except ValueError:
        return iso
    return f"{day.day} {day.strftime('%b %Y')}"


def point_label(x: str, granularity: str) -> str:
    try:
        if granularity == "month":
            return dt.date.fromisoformat(f"{x}-01").strftime("%b %y")
        day = dt.date.fromisoformat(x)
    except ValueError:
        return x
    return f"{day.day} {day.strftime('%b')}"


def coverage_line(coverage: dict[str, Any], currency: str) -> str:
    what = str(coverage.get("label") or "data").lower()
    left = int(coverage.get("rows_left_out") or 0)
    undated = int(coverage.get("undated_rows_left_out") or 0)
    if not left and not undated:
        return f"Based on all of your {what} for this period."
    share = float(coverage.get("share_used") or 0)
    text = f"Based on {fmt(share, 'percent', currency)} of your {what} by value."
    if left:
        worth = money(float(coverage.get("value_left_out") or 0), currency)
        text += (
            f" {left:,} {'row' if left == 1 else 'rows'} worth {worth} "
            f"{'was' if left == 1 else 'were'} left out because "
            f"{'it needs' if left == 1 else 'they need'} fixing."
        )
    if undated:
        text += (
            f" {undated:,} more {'row has' if undated == 1 else 'rows have'} a date we couldn't "
            f"read, so {'it isn' if undated == 1 else 'they aren'}'t in any period."
        )
    return text


def headline(report: dict[str, Any]) -> list[dict[str, Any]]:
    """The key figures shown first, as on the Reports page."""
    picks = (
        ("sales", "revenue"),
        ("sales", "orders"),
        ("profit", "gross_profit"),
        ("profit", "operating_profit"),
    )
    by_key = {s["key"]: s for s in report["sections"]}
    out = []
    for section, metric in picks:
        found = next(
            (m for m in by_key.get(section, {}).get("metrics", []) if m["key"] == metric), None
        )
        if found is not None:
            out.append(found)
    return out


def change_tone(metric: dict[str, Any]) -> str:
    change = metric.get("change")
    if change is None or abs(change) < 0.005 or metric.get("direction") == "neutral":
        return "neutral"
    up_good = metric.get("direction") != "down_good"
    return "good" if (change > 0) == up_good else "bad"


def filename(business_name: str, report: dict[str, Any], extension: str) -> str:
    """e.g. "Mama-Put-Kitchen-November-2026.pdf"; safe for a download header."""
    raw = f"{business_name} {report['period']['label']}"
    slug = re.sub(r"[^A-Za-z0-9]+", "-", raw).strip("-")[:80] or "report"
    return f"{slug}.{extension}"
