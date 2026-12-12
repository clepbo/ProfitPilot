"""The report as a colourful, printable PDF (issues #52, #53).

Laid out for a busy owner: a cover band, the key figures as tiles, each
section's one-line verdict, then per section its figures, a trend chart, a
share chart and the main tables, and finally questions answered from the
data, what else could be shown, and how each figure is worked out.

All text that comes from the business's data (names, categories) is escaped
before it reaches ReportLab's markup parser.
"""

from __future__ import annotations

import datetime as dt
import io
import os
from functools import cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import reportlab
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from core.exports import common

PAGE_W, PAGE_H = A4
MARGIN = 16 * mm
CONTENT_W = PAGE_W - 2 * MARGIN
TABLE_ROWS = 10
TABLES_PER_SECTION = 3

# Fonts with the currency signs owners use (₦, ₵, ₹...). DejaVu ships with the
# image (fonts-dejavu-core); Vera, bundled with ReportLab, is the fallback.
_FONT_DIRS = (
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/dejavu",
    "/usr/local/share/fonts",
)


@cache
def _fonts() -> tuple[str, str, frozenset[int]]:
    """Register the report fonts once; returns (regular, bold, codepoints)."""
    pairs: list[tuple[Path, Path]] = [
        (Path(d) / "DejaVuSans.ttf", Path(d) / "DejaVuSans-Bold.ttf") for d in _FONT_DIRS
    ]
    bundled = Path(os.path.dirname(reportlab.__file__)) / "fonts"
    pairs.append((bundled / "Vera.ttf", bundled / "VeraBd.ttf"))
    for regular, bold in pairs:
        if regular.exists() and bold.exists():
            font = TTFont("PP", str(regular))
            pdfmetrics.registerFont(font)
            pdfmetrics.registerFont(TTFont("PP-Bold", str(bold)))
            pdfmetrics.registerFontFamily("PP", normal="PP", bold="PP-Bold")
            return "PP", "PP-Bold", frozenset(font.face.charToGlyph)
    return "Helvetica", "Helvetica-Bold", frozenset(range(32, 256))


def _c(hex_value: str) -> colors.Color:
    return colors.HexColor(hex_value)


class _Text:
    """Makes text safe for the page: characters the font can't draw (a
    currency sign) become the currency code, and markup is escaped."""

    def __init__(self, currency: str) -> None:
        self.regular, self.bold, self.glyphs = _fonts()
        self.sign = common.symbol(currency)
        self.code = f"{currency} "

    def plain(self, text: Any) -> str:
        value = "" if text is None else str(text)
        if self.sign and any(ord(ch) not in self.glyphs for ch in self.sign.strip()):
            value = value.replace(self.sign, self.code)
        return "".join(ch if ord(ch) in self.glyphs or ch in "\n\t" else "?" for ch in value)

    def __call__(self, text: Any) -> str:
        return escape(self.plain(text))


def _styles(t: _Text) -> dict[str, ParagraphStyle]:
    base = ParagraphStyle(
        "base", fontName=t.regular, fontSize=9.5, leading=13.5, textColor=_c(common.INK)
    )
    return {
        "base": base,
        "muted": ParagraphStyle("muted", parent=base, textColor=_c(common.INK_MUTED), fontSize=8.5),
        "small": ParagraphStyle(
            "small", parent=base, fontSize=8, leading=10.5, textColor=_c(common.INK_MUTED)
        ),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.5, leading=11),
        "cell_head": ParagraphStyle(
            "cell_head",
            parent=base,
            fontName=t.bold,
            fontSize=8.5,
            leading=11,
            textColor=colors.white,
        ),
        "h1": ParagraphStyle(
            "h1", parent=base, fontName=t.bold, fontSize=22, leading=27, textColor=colors.white
        ),
        "cover": ParagraphStyle(
            "cover", parent=base, fontSize=11, leading=15, textColor=_c("#d1fae5")
        ),
        "h2": ParagraphStyle(
            "h2", parent=base, fontName=t.bold, fontSize=14, leading=18, textColor=colors.white
        ),
        "h3": ParagraphStyle("h3", parent=base, fontName=t.bold, fontSize=10.5, leading=14),
        "verdict": ParagraphStyle("verdict", parent=base, fontName=t.bold, fontSize=11, leading=15),
        "tile_label": ParagraphStyle(
            "tile_label", parent=base, fontSize=8, leading=10, textColor=_c(common.INK_MUTED)
        ),
        "tile_value": ParagraphStyle(
            "tile_value", parent=base, fontName=t.bold, fontSize=15, leading=19
        ),
        "q": ParagraphStyle("q", parent=base, fontName=t.bold, fontSize=10, leading=14),
        "a": ParagraphStyle("a", parent=base, alignment=TA_LEFT),
    }


class _Band(Flowable):
    """A coloured heading band with a title, for each section."""

    def __init__(self, title: str, colour: str, t: _Text, height: float = 9 * mm) -> None:
        super().__init__()
        self.title, self.colour, self.t, self.height = title, colour, t, height
        self.width = CONTENT_W

    def wrap(self, aw: float, ah: float) -> tuple[float, float]:
        return self.width, self.height

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(_c(self.colour))
        c.roundRect(0, 0, self.width, self.height, 2.5 * mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont(self.t.bold, 12.5)
        c.drawString(4 * mm, self.height / 2 - 4.3, self.t.plain(self.title))


def _metric_tile(m: dict[str, Any], report: dict[str, Any], st: dict[str, Any], t: _Text) -> Any:
    cur = report["currency"]
    rows: list[list[Any]] = [[Paragraph(t(m["label"]), st["tile_label"])]]
    if m.get("value") is None:
        rows.append([Paragraph("Not yet", st["tile_value"])])
        rows.append([Paragraph(t(m.get("unavailable") or ""), st["small"])])
    else:
        rows.append([Paragraph(t(common.fmt(m["value"], m["unit"], cur, True)), st["tile_value"])])
        bits = []
        if m.get("change") is not None and report.get("previous"):
            ink, _ = common.TONE[common.change_tone(m)]
            arrow = "▲" if m["change"] > 0.005 else "▼" if m["change"] < -0.005 else ""
            if arrow and ord(arrow) not in t.glyphs:
                arrow = ""
            bits.append(
                f'<font color="{ink}"><b>{arrow} {t(common.fmt(m["change"], "change", cur))}'
                f"</b></font> vs {t(report['previous']['label'])}"
            )
        if m.get("note"):
            bits.append(t(m["note"]))
        rows.append([Paragraph(" · ".join(bits) or " ", st["small"])])
    return rows


def _tiles(
    metrics: list[dict[str, Any]],
    report: dict[str, Any],
    st: dict[str, Any],
    t: _Text,
    per_row: int,
    colour: str,
) -> Table:
    width = CONTENT_W / per_row
    cells: list[Any] = []
    for m in metrics:
        inner = Table(_metric_tile(m, report, st, t), colWidths=[width - 6 * mm])
        inner.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]
            )
        )
        cells.append(inner)
    while len(cells) % per_row:
        cells.append("")
    grid = [cells[i : i + per_row] for i in range(0, len(cells), per_row)]
    table = Table(grid, colWidths=[width] * per_row)
    style: list[Any] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm),
    ]
    for i in range(len(metrics)):
        r, col = divmod(i, per_row)
        style += [
            ("BACKGROUND", (col, r), (col, r), _c(common.SURFACE_MUTED)),
            ("LINEBEFORE", (col, r), (col, r), 2.2, _c(colour)),
            ("LINEAFTER", (col, r), (col, r), 2.5, colors.white),
            ("LINEBELOW", (col, r), (col, r), 2.5, colors.white),
        ]
    table.setStyle(TableStyle(style))
    return table


def _trend_chart(series: dict[str, Any], colour: str, cur: str, t: _Text) -> Drawing | None:
    points = series.get("points") or []
    if len(points) < 2:
        return None
    height = 52 * mm
    d = Drawing(CONTENT_W, height)
    d.add(String(0, height - 9, t.plain(series["title"]), fontName=t.bold, fontSize=9.5))
    chart: Any = VerticalBarChart()
    chart.x, chart.y = 16 * mm, 10 * mm
    chart.width, chart.height = CONTENT_W - 18 * mm, height - 24 * mm
    values = [float(p["y"]) for p in points]
    chart.data = [values]
    chart.bars[0].fillColor = _c(colour)
    chart.bars[0].strokeColor = None
    chart.barSpacing = 0.6
    chart.groupSpacing = 1.5 if len(points) > 20 else 4
    chart.valueAxis.valueMin = min(0.0, min(values))
    chart.valueAxis.visibleGrid = True
    chart.valueAxis.gridStrokeColor = _c(common.LINE)
    chart.valueAxis.gridStrokeWidth = 0.4
    chart.valueAxis.strokeColor = None
    chart.valueAxis.labels.fontName = t.regular
    chart.valueAxis.labels.fontSize = 7
    chart.valueAxis.labels.fillColor = _c(common.INK_MUTED)
    unit = series.get("unit", "money")
    chart.valueAxis.labelTextFormat = lambda v: t.plain(common.fmt(v, unit, cur, True))
    step = max(1, len(points) // 12)
    chart.categoryAxis.categoryNames = [
        common.point_label(p["x"], series.get("granularity", "day")) if i % step == 0 else ""
        for i, p in enumerate(points)
    ]
    chart.categoryAxis.labels.fontName = t.regular
    chart.categoryAxis.labels.fontSize = 6.5
    chart.categoryAxis.labels.fillColor = _c(common.INK_MUTED)
    chart.categoryAxis.strokeColor = _c(common.LINE)
    chart.categoryAxis.visibleTicks = False
    d.add(chart)
    return d


def _share_chart(table: dict[str, Any], cur: str, t: _Text) -> Drawing | None:
    """Horizontal bars for a table that splits a whole (channels, categories),
    one fixed colour per row, labelled with its value and share."""
    columns = {c["key"]: c for c in table["columns"]}
    if "share" not in columns or "label" not in columns:
        return None
    value_key = next((k for k in ("amount", "revenue") if k in columns), None)
    rows = [r for r in table["rows"] if isinstance(r.get("share"), int | float)][:8]
    if len(rows) < 2 or value_key is None:
        return None
    bar_h = 6.5 * mm
    height = len(rows) * bar_h + 14 * mm
    d = Drawing(CONTENT_W, height)
    d.add(String(0, height - 9, t.plain(table["title"]), fontName=t.bold, fontSize=9.5))
    label_w = 42 * mm
    bar_w = CONTENT_W - label_w - 40 * mm
    top = max(float(r["share"]) for r in rows) or 1
    for i, r in enumerate(rows):
        y = height - 16 * mm - i * bar_h
        name = t.plain(r["label"])
        if len(name) > 28:
            name = name[:27] + "…" if ord("…") in t.glyphs else name[:27] + "."
        d.add(String(0, y + 2, name, fontName=t.regular, fontSize=8, fillColor=_c(common.INK)))
        w = max(1.5, bar_w * float(r["share"]) / top)
        bar = Rect(label_w, y, w, bar_h - 2.2 * mm)
        bar.fillColor = _c(common.SERIES[i])
        bar.strokeColor = None
        d.add(bar)
        text = (
            f"{common.fmt(r[value_key], 'money', cur, True)}  "
            f"({common.fmt(r['share'], 'percent', cur)})"
        )
        d.add(
            String(
                label_w + w + 2 * mm,
                y + 2,
                t.plain(text),
                fontName=t.regular,
                fontSize=7.5,
                fillColor=_c(common.INK_MUTED),
            )
        )
    return d


def _detail_table(
    table: dict[str, Any], colour: str, cur: str, st: dict[str, Any], t: _Text
) -> list[Any]:
    columns = table["columns"][:6]
    rows = table["rows"][:TABLE_ROWS]
    if not rows or not columns:
        return []
    head = [Paragraph(t(c["label"]), st["cell_head"]) for c in columns]
    body = []
    for r in rows:
        line = []
        for c in columns:
            value = r.get(c["key"])
            text = t(common.fmt(value, c["unit"], cur))
            if c["unit"] == "change" and isinstance(value, int | float) and round(value * 100):
                ink = common.TONE["good" if value > 0 else "bad"][0]
                text = f'<font color="{ink}">{text}</font>'
            line.append(Paragraph(text, st["cell"]))
        body.append(line)
    first = CONTENT_W * (0.34 if len(columns) > 2 else 0.6)
    rest = (CONTENT_W - first) / max(1, len(columns) - 1)
    grid = Table([head, *body], colWidths=[first] + [rest] * (len(columns) - 1), repeatRows=1)
    style: list[Any] = [
        ("BACKGROUND", (0, 0), (-1, 0), _c(colour)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, _c(common.LINE)),
    ]
    for i in range(1, len(body) + 1):
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (-1, i), _c(common.SURFACE_MUTED)))
    grid.setStyle(TableStyle(style))
    out: list[Any] = [Paragraph(t(table["title"]), st["h3"]), Spacer(1, 1.5 * mm), grid]
    more = len(table["rows"]) - len(rows)
    notes = []
    if more > 0:
        notes.append(f"{more:,} more in the Excel export.")
    if table.get("note"):
        notes.append(str(table["note"]))
    if notes:
        out += [Spacer(1, 1 * mm), Paragraph(t(" ".join(notes)), st["small"])]
    return [KeepTogether(out[:3]), *out[3:], Spacer(1, 4 * mm)]


def _verdict_box(text: str, tone: str, st: dict[str, Any], t: _Text) -> Table:
    ink, fill = common.TONE.get(tone, common.TONE["neutral"])
    box = Table([[Paragraph(t(text), st["verdict"])]], colWidths=[CONTENT_W])
    box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), _c(fill)),
                ("LINEBEFORE", (0, 0), (0, -1), 3, _c(ink)),
                ("LEFTPADDING", (0, 0), (-1, -1), 4 * mm),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5 * mm),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5 * mm),
            ]
        )
    )
    return box


def _section(
    section: dict[str, Any], report: dict[str, Any], st: dict[str, Any], t: _Text
) -> list[Any]:
    cur = report["currency"]
    colour = common.accent(section["key"])
    out: list[Any] = [CondPageBreak(70 * mm), _Band(section["title"], colour, t), Spacer(1, 3 * mm)]
    if section.get("verdict"):
        out += [_verdict_box(section["verdict"], section.get("tone", "neutral"), st, t)]
        out.append(Spacer(1, 3 * mm))
    if section.get("metrics"):
        out += [_tiles(section["metrics"][:6], report, st, t, 3, colour), Spacer(1, 3 * mm)]
    for series in section.get("series", [])[:1]:
        chart = _trend_chart(series, colour, cur, t)
        if chart is not None:
            out += [chart, Spacer(1, 3 * mm)]
    shares = next(
        (c for c in (_share_chart(tb, cur, t) for tb in section.get("tables", [])) if c), None
    )
    if shares is not None:
        out += [shares, Spacer(1, 3 * mm)]
    for table in section.get("tables", [])[:TABLES_PER_SECTION]:
        out += _detail_table(table, colour, cur, st, t)
    for note in section.get("notes", []):
        out.append(Paragraph("• " + t(note), st["small"]))
    out.append(Spacer(1, 6 * mm))
    return out


def _cover(report: dict[str, Any], business_name: str, st: dict[str, Any], t: _Text) -> Table:
    period = report["period"]["label"]
    lines = [
        Paragraph(t(business_name), st["h1"]),
        Spacer(1, 2 * mm),
        Paragraph(f"Business report · <b>{t(period)}</b>", st["cover"]),
    ]
    if report.get("previous"):
        lines.append(Paragraph(f"Compared with {t(report['previous']['label'])}", st["cover"]))
    generated = dt.datetime.now(dt.UTC).strftime("%d %b %Y, %H:%M UTC")
    lines.append(Paragraph(f"Generated {t(generated)} by ProfitPilot", st["cover"]))
    band = Table([[lines]], colWidths=[CONTENT_W])
    band.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), _c(common.BRAND_DARK)),
                ("LINEBELOW", (0, 0), (-1, -1), 4, _c(common.BRAND)),
                ("LEFTPADDING", (0, 0), (-1, -1), 7 * mm),
                ("TOPPADDING", (0, 0), (-1, -1), 7 * mm),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7 * mm),
            ]
        )
    )
    return band


def _summary(report: dict[str, Any], st: dict[str, Any], t: _Text) -> list[Any]:
    rows = []
    style: list[Any] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, _c(common.LINE)),
    ]
    shown = [s for s in report["sections"] if not s.get("missing") and s.get("verdict")]
    for i, s in enumerate(shown):
        colour = common.accent(s["key"])
        rows.append(
            [
                Paragraph(f'<font color="{colour}"><b>{t(s["title"])}</b></font>', st["base"]),
                Paragraph(t(s["verdict"]), st["base"]),
            ]
        )
        style.append(("LINEBEFORE", (0, i), (0, i), 3, _c(colour)))
    if not rows:
        return []
    table = Table(rows, colWidths=[40 * mm, CONTENT_W - 40 * mm])
    table.setStyle(TableStyle(style))
    return [Paragraph("In one line", st["h3"]), Spacer(1, 2 * mm), table, Spacer(1, 6 * mm)]


def _faq(report: dict[str, Any], st: dict[str, Any], t: _Text) -> list[Any]:
    items = report.get("faq") or []
    if not items:
        return []
    out: list[Any] = [
        CondPageBreak(60 * mm),
        _Band("Questions you might ask", common.BRAND, t),
        Spacer(1, 2 * mm),
        Paragraph("Answered from your own numbers for this period.", st["muted"]),
        Spacer(1, 3 * mm),
    ]
    for i, item in enumerate(items, 1):
        colour = common.accent(item.get("topic", ""))
        block = Table(
            [
                [Paragraph(f"{i}. {t(item['question'])}", st["q"])],
                [Paragraph(t(item["answer"]), st["a"])],
            ],
            colWidths=[CONTENT_W],
        )
        block.setStyle(
            TableStyle(
                [
                    ("LINEBEFORE", (0, 0), (0, -1), 2.5, _c(colour)),
                    ("BACKGROUND", (0, 0), (-1, -1), _c(common.SURFACE_MUTED)),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4 * mm),
                    ("TOPPADDING", (0, 0), (-1, 0), 2.5 * mm),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 2.5 * mm),
                ]
            )
        )
        out += [KeepTogether([block]), Spacer(1, 2.5 * mm)]
    return out


def _closing(report: dict[str, Any], st: dict[str, Any], t: _Text) -> list[Any]:
    out: list[Any] = []
    missing = [s for s in report["sections"] if s.get("missing")]
    if missing:
        out += [Spacer(1, 4 * mm), Paragraph("More you can see", st["h3"]), Spacer(1, 1.5 * mm)]
        out += [
            Paragraph(f"<b>{t(s['title'])}.</b> {t(s['missing'])}", st["base"]) for s in missing
        ]
    keys = {m["key"] for s in report["sections"] for m in s.get("metrics", [])}
    definitions = [v for k, v in report.get("definitions", {}).items() if k in keys]
    if definitions:
        out += [
            CondPageBreak(40 * mm),
            Spacer(1, 5 * mm),
            Paragraph("How these figures are worked out", st["h3"]),
            Spacer(1, 1.5 * mm),
        ]
        out += [Paragraph("• " + t(d), st["small"]) for d in definitions]
    run = report["run"]
    out += [
        Spacer(1, 5 * mm),
        Paragraph(
            t(
                f"From your data processed on {common.fmt_date(run['finished_at'] or '')} "
                f"({run['module_name']} {run['module_version']}). Your data runs from "
                f"{common.fmt_date(run['data_start'] or '')} to "
                f"{common.fmt_date(run['data_end'] or '')}. Revenue is never shown as profit."
            ),
            st["small"],
        ),
    ]
    return out


def render(report: dict[str, Any], business_name: str) -> bytes:
    t = _Text(report["currency"])
    st = _styles(t)
    buffer = io.BytesIO()
    footer_text = t.plain(f"{business_name} · {report['period']['label']}")

    def on_page(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFillColor(_c(common.BRAND))
        canvas.rect(0, PAGE_H - 4, PAGE_W, 4, stroke=0, fill=1)
        canvas.setFont(t.regular, 7.5)
        canvas.setFillColor(_c(common.INK_MUTED))
        canvas.drawString(MARGIN, 9 * mm, footer_text)
        canvas.drawRightString(PAGE_W - MARGIN, 9 * mm, f"ProfitPilot · page {doc.page}")
        canvas.restoreState()

    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN + 4 * mm,
        title=t.plain(f"{business_name} report, {report['period']['label']}"),
        author="ProfitPilot",
        creator="ProfitPilot",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body")
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=on_page)])

    partial = report["coverage"].get("rows_left_out") or report["coverage"].get(
        "undated_rows_left_out"
    )
    story: list[Any] = [_cover(report, business_name, st, t), Spacer(1, 5 * mm)]
    story.append(
        _verdict_box(
            common.coverage_line(report["coverage"], report["currency"]),
            "warning" if partial else "neutral",
            {**st, "verdict": st["base"]},
            t,
        )
    )
    story += [Paragraph(t(n), st["small"]) for n in report.get("notes", [])]
    story.append(Spacer(1, 5 * mm))
    figures = common.headline(report)
    if figures:
        story += [
            Paragraph("At a glance", st["h3"]),
            Spacer(1, 2 * mm),
            _tiles(figures, report, st, t, min(4, len(figures)), common.BRAND),
            Spacer(1, 6 * mm),
        ]
    story += _summary(report, st, t)
    for section in report["sections"]:
        if not section.get("missing"):
            story += _section(section, report, st, t)
    story += _faq(report, st, t)
    story += _closing(report, st, t)
    doc.build(story)
    return buffer.getvalue()
