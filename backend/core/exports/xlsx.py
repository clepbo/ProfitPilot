"""The report as an Excel workbook (issue #54).

Sheets: Summary (key figures and each section's verdict), Questions (the
FAQ), one sheet per section with its figures, every table in full and native
Excel charts, and How it's worked out (definitions and coverage).

Numbers are written as numbers with formats, so owners can sum and sort
them. Text from the business's data is always written as text: a value that
starts like a formula (=, +, -, @) is prefixed so Excel never runs it.
"""

from __future__ import annotations

import datetime as dt
import io
import re
from typing import Any, cast

from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.series import SeriesLabel
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from core.exports import common
from core.uploads.safety import neutralize_formula

_BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _hex(colour: str) -> str:
    return colour.lstrip("#").upper()


def _fill(colour: str) -> PatternFill:
    return PatternFill("solid", start_color=_hex(colour), end_color=_hex(colour))


def safe_text(value: Any) -> str:
    """Text as Excel should show it, never as a formula."""
    text: str = neutralize_formula(_CONTROL.sub("", "" if value is None else str(value)))
    return text


def _put(ws: Worksheet, row: int, col: int, value: Any, unit: str, currency: str) -> Cell:
    cell = cast(Cell, ws.cell(row=row, column=col))
    if value is None or value == "":
        cell.value = None
    elif isinstance(value, bool):
        cell.value = "Yes" if value else "No"
    elif isinstance(value, int | float) and unit != "text":
        cell.value = value
        cell.number_format = _number_format(unit, currency)
    elif unit == "date" and isinstance(value, str):
        try:
            cell.value = dt.date.fromisoformat(value[:10])
            cell.number_format = "d mmm yyyy"
        except ValueError:
            cell.value = safe_text(value)
            cell.data_type = "s"
    else:
        cell.value = safe_text(value)
        cell.data_type = "s"
    return cell


def _number_format(unit: str, currency: str) -> str:
    sign = common.symbol(currency).replace('"', "")
    return {
        "money": f'"{sign}"#,##0;-"{sign}"#,##0',
        "percent": "0.0%",
        "change": "+0%;-0%;0%",
        "count": "#,##0",
        "number": "#,##0.##",
        "days": "#,##0",
    }.get(unit, "General")


def _sheet_title(title: str, taken: set[str]) -> str:
    base = _BAD_SHEET_CHARS.sub(" ", title).strip()[:28] or "Sheet"
    name, n = base, 2
    while name.lower() in taken:
        name = f"{base[:25]} {n}"
        n += 1
    taken.add(name.lower())
    return name


THIN = Side(style="thin", color=_hex(common.LINE))


def _banner(ws: Worksheet, title: str, subtitle: str, colour: str, width: int) -> int:
    ws.sheet_view.showGridLines = False
    for col in range(1, width + 1):
        ws.cell(row=1, column=col).fill = _fill(colour)
        ws.cell(row=2, column=col).fill = _fill(colour)
    ws.cell(row=1, column=1, value=safe_text(title)).font = Font(bold=True, size=16, color="FFFFFF")
    ws.cell(row=2, column=1, value=safe_text(subtitle)).font = Font(size=10, color="E6FFFFFF")
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 18
    return 4


def _table(
    ws: Worksheet, row: int, table: dict[str, Any], colour: str, currency: str
) -> tuple[int, int, int]:
    """Writes a titled table; returns (next row, header row, last row)."""
    ws.cell(row=row, column=1, value=safe_text(table["title"])).font = Font(
        bold=True, size=11, color=_hex(colour)
    )
    row += 1
    header = row
    for i, c in enumerate(table["columns"], 1):
        cell = ws.cell(row=row, column=i, value=safe_text(c["label"]))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _fill(colour)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for n, r in enumerate(table["rows"], 1):
        row += 1
        for i, c in enumerate(table["columns"], 1):
            cell = _put(ws, row, i, r.get(c["key"]), c["unit"], currency)
            cell.border = Border(bottom=THIN)
            if n % 2 == 0:
                cell.fill = _fill(common.SURFACE_MUTED)
            value = r.get(c["key"])
            if c["unit"] == "change" and isinstance(value, int | float) and round(value * 100):
                cell.font = Font(color=_hex(common.TONE["good" if value > 0 else "bad"][0]))
    last = row
    if table.get("note"):
        row += 1
        ws.cell(row=row, column=1, value=safe_text(table["note"])).font = Font(
            italic=True, size=9, color=_hex(common.INK_MUTED)
        )
    return row + 2, header, last


def _metrics(
    ws: Worksheet, row: int, metrics: list[dict[str, Any]], report: dict[str, Any], colour: str
) -> int:
    cur = report["currency"]
    compare = report.get("previous")
    heads = ["Figure", "Value"] + ([f"{compare['label']}", "Change"] if compare else []) + ["Note"]
    for i, h in enumerate(heads, 1):
        cell = ws.cell(row=row, column=i, value=safe_text(h))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _fill(colour)
    for m in metrics:
        row += 1
        ws.cell(row=row, column=1, value=safe_text(m["label"])).font = Font(bold=True)
        col = 2
        if m.get("value") is None:
            ws.cell(row=row, column=col, value="Not yet").font = Font(color=_hex(common.INK_MUTED))
        else:
            _put(ws, row, col, m["value"], m["unit"], cur).font = Font(bold=True, size=12)
        if compare:
            _put(ws, row, 3, m.get("previous"), m["unit"], cur)
            change = _put(ws, row, 4, m.get("change"), "change", cur)
            tone = common.change_tone(m)
            if tone != "neutral":
                change.font = Font(bold=True, color=_hex(common.TONE[tone][0]))
            col = 4
        note = m.get("unavailable") or m.get("note") or ""
        ws.cell(row=row, column=col + 1, value=safe_text(note)).font = Font(
            size=9, color=_hex(common.INK_MUTED)
        )
    return row + 2


def _widths(ws: Worksheet, widths: list[int]) -> None:
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _bar_chart(
    ws: Worksheet,
    title: str,
    cats: tuple[int, int, int],
    vals: tuple[int, int, int],
    colour: str,
    anchor: str,
    horizontal: bool = False,
    money_format: str = "",
) -> None:
    """cats/vals: (column, first row, last row)."""
    chart = BarChart()
    chart.type = "bar" if horizontal else "col"
    chart.title = safe_text(title)
    chart.style = 10
    chart.legend = None
    chart.height = 7.5
    chart.width = 18
    data = Reference(ws, min_col=vals[0], min_row=vals[1], max_row=vals[2])
    labels = Reference(ws, min_col=cats[0], min_row=cats[1], max_row=cats[2])
    chart.add_data(data, titles_from_data=False)
    chart.set_categories(labels)
    series = chart.series[0]
    series.tx = SeriesLabel(v=safe_text(title))
    series.graphicalProperties.solidFill = _hex(colour)
    series.graphicalProperties.line.noFill = True
    chart.gapWidth = 40
    if horizontal:
        chart.y_axis.majorGridlines = None
        chart.x_axis.scaling.orientation = "maxMin"
    if money_format:
        chart.y_axis.numFmt = money_format
    chart.y_axis.delete = False
    chart.x_axis.delete = False
    ws.add_chart(chart, anchor)


def _summary(wb: Workbook, report: dict[str, Any], business_name: str) -> None:
    ws = cast(Worksheet, wb.active)
    ws.title = "Summary"
    cur = report["currency"]
    sub = f"Business report · {report['period']['label']}"
    if report.get("previous"):
        sub += f" · compared with {report['previous']['label']}"
    row = _banner(ws, business_name, sub, common.BRAND_DARK, 6)
    generated = dt.datetime.now(dt.UTC).strftime("%d %b %Y, %H:%M UTC")
    ws.cell(row=row, column=1, value=f"Generated {generated} by ProfitPilot").font = Font(
        size=9, color=_hex(common.INK_MUTED)
    )
    row += 1
    coverage = ws.cell(
        row=row, column=1, value=safe_text(common.coverage_line(report["coverage"], cur))
    )
    partial = report["coverage"].get("rows_left_out") or report["coverage"].get(
        "undated_rows_left_out"
    )
    coverage.font = Font(size=10, color=_hex(common.TONE["warning" if partial else "neutral"][0]))
    for note in report.get("notes", []):
        row += 1
        ws.cell(row=row, column=1, value=safe_text(note)).font = Font(
            size=9, color=_hex(common.INK_MUTED)
        )
    row += 2

    figures = common.headline(report)
    if figures:
        ws.cell(row=row, column=1, value="At a glance").font = Font(bold=True, size=12)
        row += 1
        for i, m in enumerate(figures):
            col = 1 + i
            label = ws.cell(row=row, column=col, value=safe_text(m["label"]))
            label.font = Font(size=9, color=_hex(common.INK_MUTED))
            label.fill = _fill(common.BRAND_LIGHT)
            if m.get("value") is None:
                value = ws.cell(row=row + 1, column=col, value="Not yet")
                value.font = Font(bold=True, size=14, color=_hex(common.INK_MUTED))
            else:
                value = _put(ws, row + 1, col, m["value"], m["unit"], cur)
                value.font = Font(bold=True, size=16, color=_hex(common.BRAND_DARK))
            value.fill = _fill(common.BRAND_LIGHT)
            chip = ws.cell(row=row + 2, column=col)
            chip.fill = _fill(common.BRAND_LIGHT)
            if m.get("change") is not None and report.get("previous"):
                chip.value = (
                    f"{common.fmt(m['change'], 'change', cur)} vs {report['previous']['label']}"
                )
                tone = common.change_tone(m)
                chip.font = Font(bold=True, size=9, color=_hex(common.TONE[tone][0]))
            elif m.get("value") is None:
                chip.value = safe_text(m.get("unavailable") or "")
                chip.font = Font(size=8, color=_hex(common.INK_MUTED))
                chip.alignment = Alignment(wrap_text=True, vertical="top")
            for r in (row, row + 1, row + 2):
                ws.cell(row=r, column=col).border = Border(
                    left=Side("thick", color=_hex(common.BRAND))
                )
        ws.row_dimensions[row + 1].height = 26
        row += 4

    ws.cell(row=row, column=1, value="In one line").font = Font(bold=True, size=12)
    row += 1
    for s in report["sections"]:
        colour = common.accent(s["key"])
        title = ws.cell(row=row, column=1, value=safe_text(s["title"]))
        title.font = Font(bold=True, color="FFFFFF")
        title.fill = _fill(colour)
        title.alignment = Alignment(vertical="center")
        text = s.get("missing") or s.get("verdict") or ""
        verdict = ws.cell(row=row, column=2, value=safe_text(text))
        tone = "neutral" if s.get("missing") else s.get("tone", "neutral")
        verdict.font = Font(color=_hex(common.TONE[tone][0]), italic=bool(s.get("missing")))
        verdict.fill = _fill(common.TONE[tone][1])
        verdict.alignment = Alignment(wrap_text=True, vertical="center")
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=6)
        ws.row_dimensions[row].height = 32
        row += 1
    _widths(ws, [24, 24, 24, 24, 18, 18])


def _questions(wb: Workbook, report: dict[str, Any]) -> None:
    items = report.get("faq") or []
    if not items:
        return
    ws = wb.create_sheet("Questions")
    row = _banner(
        ws,
        "Questions you might ask",
        f"Answered from your own numbers for {report['period']['label']}",
        common.BRAND,
        3,
    )
    for i, item in enumerate(items, 1):
        colour = common.accent(item.get("topic", ""))
        q = ws.cell(row=row, column=1, value=safe_text(f"{i}. {item['question']}"))
        q.font = Font(bold=True, color=_hex(colour))
        q.alignment = Alignment(wrap_text=True, vertical="top")
        a = ws.cell(row=row, column=2, value=safe_text(item["answer"]))
        a.alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        ws.row_dimensions[row].height = max(30, 15 * (len(item["answer"]) // 80 + 1))
        if i % 2 == 0:
            for col in (1, 2, 3):
                ws.cell(row=row, column=col).fill = _fill(common.SURFACE_MUTED)
        row += 1
    _widths(ws, [42, 60, 40])


def _section_sheet(
    wb: Workbook, section: dict[str, Any], report: dict[str, Any], taken: set[str]
) -> None:
    cur = report["currency"]
    colour = common.accent(section["key"])
    ws = wb.create_sheet(_sheet_title(section["title"], taken))
    ws.sheet_properties.tabColor = _hex(colour)
    row = _banner(ws, section["title"], section.get("verdict") or "", colour, 7)
    money_format = _number_format("money", cur)
    if section.get("metrics"):
        row = _metrics(ws, row, section["metrics"], report, colour)
    charts: list[tuple[str, tuple[int, int, int], tuple[int, int, int], bool]] = []
    for table in section.get("tables", []):
        row, header, last = _table(ws, row, table, colour, cur)
        keys = [c["key"] for c in table["columns"]]
        value_key = next((k for k in ("amount", "revenue") if k in keys), None)
        if "share" in keys and value_key and 2 <= last - header <= 25:
            charts.append(
                (
                    table["title"],
                    (1, header + 1, last),
                    (keys.index(value_key) + 1, header + 1, last),
                    True,
                )
            )
    for series in section.get("series", []):
        points = series.get("points") or []
        if len(points) < 2:
            continue
        ws.cell(row=row, column=1, value=safe_text(series["title"])).font = Font(
            bold=True, size=11, color=_hex(colour)
        )
        row += 1
        header = row
        for i, h in enumerate(("Period", "Value"), 1):
            cell = ws.cell(row=row, column=i, value=h)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = _fill(colour)
        for p in points:
            row += 1
            ws.cell(row=row, column=1, value=common.point_label(p["x"], series["granularity"]))
            _put(ws, row, 2, p["y"], series.get("unit", "money"), cur)
        charts.insert(0, (series["title"], (1, header + 1, row), (2, header + 1, row), False))
        row += 2
    for note in section.get("notes", []):
        ws.cell(row=row, column=1, value=safe_text(note)).font = Font(
            italic=True, size=9, color=_hex(common.INK_MUTED)
        )
        row += 1
    # Charts sit to the right of the tables, stacked.
    for i, (title, cats, vals, horizontal) in enumerate(charts[:3]):
        _bar_chart(
            ws,
            title,
            cats,
            vals,
            colour if not horizontal else common.SERIES[i % len(common.SERIES)],
            f"I{4 + i * 16}",
            horizontal=horizontal,
            money_format=money_format,
        )
    _widths(ws, [30, 16, 16, 16, 16, 16, 16])
    ws.freeze_panes = "A4"


def _how(wb: Workbook, report: dict[str, Any]) -> None:
    ws = wb.create_sheet("How it's worked out")
    row = _banner(
        ws, "How these figures are worked out", "Plain-language definitions", common.BRAND_DARK, 2
    )
    for key, text in report.get("definitions", {}).items():
        ws.cell(row=row, column=1, value=safe_text(key.replace("_", " ").capitalize())).font = Font(
            bold=True
        )
        cell = ws.cell(row=row, column=2, value=safe_text(text))
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        row += 1
    row += 1
    run = report["run"]
    ws.cell(row=row, column=1, value="Data").font = Font(bold=True)
    ws.cell(
        row=row,
        column=2,
        value=safe_text(
            f"Processed {common.fmt_date(run['finished_at'] or '')} with {run['module_name']} "
            f"{run['module_version']}. Data runs from {common.fmt_date(run['data_start'] or '')} "
            f"to {common.fmt_date(run['data_end'] or '')}. Revenue is never shown as profit."
        ),
    ).alignment = Alignment(wrap_text=True)
    _widths(ws, [28, 100])


def render(report: dict[str, Any], business_name: str) -> bytes:
    wb = Workbook()
    _summary(wb, report, business_name)
    _questions(wb, report)
    taken = {"summary", "questions", "how it's worked out"}
    for section in report["sections"]:
        if not section.get("missing"):
            _section_sheet(wb, section, report, taken)
    _how(wb, report)
    wb.properties.title = safe_text(f"{business_name} report, {report['period']['label']}")
    wb.properties.creator = "ProfitPilot"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
