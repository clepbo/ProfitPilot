"""Dashboards (M6): interactive pages built from a report's sections.

A dashboard never computes a number of its own. Each page is a layout that
points at figures the report already holds (`Section` metrics, series and
tables), so the dashboard and the report always agree. Modules choose the
pages for their industry and the owner's answers (an optional `dashboards(ctx)` method);
`resolve` drops what the data can't fill, so an owner never sees an empty chart.

A widget's `ref` is "<section>.<key>", where key names a metric, a series or
a table of that section.

Widget kinds:
    kpi      a metric as a big number with its change
    trend    a series over time (area line; click a point to zoom into it)
    columns  a series or table as vertical bars (e.g. sales by weekday)
    ranking  a table as ranked horizontal bars, best first
    donut    a table's split (shares of a whole), at most five slices + "Other"
    table    a table as a sortable ranking
    split    two or more metrics of one unit as a donut (e.g. new vs returning)

`value` names the table column a chart draws (e.g. "amount"). `filter` names
the report filter a click on a bar sets (e.g. "outlet"); the table rows then
carry that filter's value under the same key. `highlight` names a text column
the page can be narrowed by on click (e.g. "category"), within this page only;
`full` names the complete table a short ranking draws from while narrowed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from modules.processing import Section

WidgetKind = Literal["kpi", "trend", "columns", "ranking", "donut", "table", "split"]
# How wide a widget is on a 12-column grid at desktop widths.
Span = Literal[3, 4, 5, 6, 7, 8, 12]


@dataclass(frozen=True)
class Widget:
    kind: WidgetKind
    ref: str = ""
    title: str = ""
    value: str = ""
    span: Span = 6
    # Instead of `ref`: tables the reader toggles between ("Best", "Lowest"),
    # labelled by `toggles` in the same order; or the metrics of a "split".
    refs: tuple[str, ...] = ()
    toggles: tuple[str, ...] = ()
    filter: str = ""
    highlight: str = ""
    # The complete table to rank from while the page is narrowed by
    # `highlight` (a top-ten table may hold none of the picked category).
    full: str = ""


@dataclass(frozen=True)
class DashboardPage:
    key: str
    title: str
    # Icon name the frontend knows (sales, performance, customers, items, profit, stock).
    icon: str
    # The section whose verdict heads the page.
    section: str
    widgets: tuple[Widget, ...]
    # Heads the page instead when `section` has nothing to say (e.g. one outlet).
    fallback_section: str = ""
    # Shown in place of the page when nothing on it can be drawn.
    description: str = ""


@dataclass
class _Lookup:
    metrics: dict[str, Any] = field(default_factory=dict)
    series: dict[str, Any] = field(default_factory=dict)
    tables: dict[str, Any] = field(default_factory=dict)
    sections: dict[str, Section] = field(default_factory=dict)


def _lookup(sections: Iterable[Section]) -> _Lookup:
    found = _Lookup()
    for s in sections:
        found.sections[s.key] = s
        if s.missing:
            continue
        for m in s.metrics:
            found.metrics[f"{s.key}.{m.key}"] = m
        for series in s.series:
            if any(y for _, y in series.points):
                found.series[f"{s.key}.{series.key}"] = series
        for t in s.tables:
            if t.rows:
                found.tables[f"{s.key}.{t.key}"] = t
    return found


def _usable(widget: Widget, found: _Lookup) -> Widget | None:
    """The widget with only the refs the data can fill, or None."""
    if widget.kind == "kpi":
        return widget if widget.ref in found.metrics else None
    if widget.kind == "split":
        metrics = [found.metrics.get(r) for r in widget.refs]
        kept = [m for m in metrics if m is not None and m.value is not None]
        if len(kept) < 2 or not sum(m.value for m in kept):
            return None
        return widget
    if widget.kind == "trend":
        return widget if widget.ref in found.series else None
    if widget.kind == "columns" and widget.ref in found.series:
        return widget
    if widget.refs:
        # Alternatives the reader toggles between: keep those with data.
        pairs = [
            (r, t) for r, t in zip(widget.refs, widget.toggles, strict=True) if r in found.tables
        ]
        if not pairs:
            return None
        return replace(widget, refs=tuple(r for r, _ in pairs), toggles=tuple(t for _, t in pairs))
    table = found.tables.get(widget.ref)
    if table is None:
        return None
    if widget.kind == "donut" and len(table.rows) < 2:
        return None
    return widget


def resolve(pages: Iterable[DashboardPage], sections: Iterable[Section]) -> list[dict[str, Any]]:
    """The pages as JSON, keeping only widgets the report can fill. A page
    with nothing to draw stays, with its section's "missing" message, so the
    owner learns what to add."""
    found = _lookup(sections)
    out: list[dict[str, Any]] = []
    for page in pages:
        widgets = [w for w in (_usable(w, found) for w in page.widgets) if w is not None]
        section = found.sections.get(page.section)
        if (section is None or section.missing) and page.fallback_section:
            section = found.sections.get(page.fallback_section) or section
        missing = ""
        if not widgets:
            missing = (section.missing if section else "") or page.description
            if not missing:
                continue
        out.append(
            {
                "key": page.key,
                "title": page.title,
                "icon": page.icon,
                "section": section.key if section else page.section,
                "verdict": section.verdict if section and not section.missing else "",
                "tone": section.tone if section else "neutral",
                "missing": missing,
                "widgets": [_widget_json(w) for w in widgets],
            }
        )
    return out


def _widget_json(w: Widget) -> dict[str, Any]:
    return {
        "kind": w.kind,
        "ref": w.ref,
        "refs": list(w.refs),
        "toggles": list(w.toggles),
        "title": w.title,
        "value": w.value,
        "span": w.span,
        "filter": w.filter,
        "highlight": w.highlight,
        "full": w.full,
    }


def default_pages(sections: Iterable[Section]) -> list[DashboardPage]:
    """For a module without its own layout: a page per section, with its
    figures as tiles, its first trend and its tables."""
    pages = []
    for s in sections:
        widgets: list[Widget] = [Widget("kpi", f"{s.key}.{m.key}", span=3) for m in s.metrics[:4]]
        widgets += [Widget("trend", f"{s.key}.{x.key}", x.title, span=12) for x in s.series[:1]]
        widgets += [Widget("table", f"{s.key}.{t.key}", t.title, span=12) for t in s.tables]
        pages.append(DashboardPage(s.key, s.title, "sales", s.key, tuple(widgets)))
    return pages
