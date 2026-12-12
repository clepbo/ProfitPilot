"""Building a report for a period from a run's stored facts."""

from __future__ import annotations

import datetime as dt
from typing import Any

from core.models import Business, ReportFact, ReportRun
from core.processing import coverage, periods
from core.processing.service import context_for, processing_module
from modules import base, dashboards
from modules.processing import FactReader, Faq, ProcessContext, ReportQuery

WEEKDAYS = {"monday": 0, "sunday": 6, "saturday": 5}


class DbFacts(FactReader):
    """Reads a run's facts, each kind and date range once per request."""

    def __init__(self, run: ReportRun) -> None:
        self.run = run
        self._cache: dict[tuple[str, dt.date | None, dt.date | None], list[dict[str, Any]]] = {}
        self._all: dict[str, list[dict[str, Any]]] = {}

    def _kind(self, kind: str) -> list[dict[str, Any]]:
        rows = self._all.get(kind)
        if rows is None:
            rows = [
                {**data, "day": day}
                for day, data in ReportFact.objects.filter(run=self.run, kind=kind)
                .order_by("id")
                .values_list("day", "data")
            ]
            self._all[kind] = rows
        return rows

    def rows(
        self, kind: str, start: dt.date | None = None, end: dt.date | None = None
    ) -> list[dict[str, Any]]:
        key = (kind, start, end)
        found = self._cache.get(key)
        if found is None:
            every = self._kind(kind)
            if start is None and end is None:
                found = every
            else:
                found = [
                    r
                    for r in every
                    if r["day"] is not None
                    and (start is None or r["day"] >= start)
                    and (end is None or r["day"] <= end)
                ]
            self._cache[key] = found
        return found


def week_start(ctx: ProcessContext) -> int:
    return WEEKDAYS.get(str(ctx.answer("week_starts", "monday")).lower(), 0)


def build(
    run: ReportRun,
    business: Business,
    *,
    kind: str | None = None,
    anchor: dt.date | None = None,
    start: dt.date | None = None,
    end: dt.date | None = None,
    filters: dict[str, str] | None = None,
    compare: bool = True,
) -> dict[str, Any]:
    module = base.get(run.module_key)
    processor = processing_module(run.module_key)
    # Wording follows the business's current settings; the numbers are the run's.
    ctx = context_for(business)
    ctx = ProcessContext(
        currency=str(run.parameters.get("currency") or ctx.currency),
        timezone=ctx.timezone,
        industry=ctx.industry,
        profile={**(run.parameters.get("profile") or {}), **dict(ctx.profile)},
        terms=ctx.terms,
    )
    starts = week_start(ctx)
    resolved = periods.resolve(
        kind,
        anchor=anchor,
        start=start,
        end=end,
        data_start=run.data_start,
        data_end=run.data_end,
        week_start=starts,
        compare=compare,
    )
    facts = DbFacts(run)
    options = processor.filter_options(facts, ctx)
    allowed = {o.key: {v for v, _ in o.options} for o in options}
    clean_filters = {k: v for k, v in (filters or {}).items() if k in allowed and v in allowed[k]}
    query = ReportQuery(
        period=resolved.period,
        previous=resolved.previous,
        filters=clean_filters,
        data_start=run.data_start,
        data_end=run.data_end,
        week_start=starts,
    )
    sections = processor.report(facts, query, ctx)
    ask = getattr(processor, "faq", None)
    questions: list[Faq] = ask(sections, query, ctx) if callable(ask) else []
    layout = getattr(processor, "dashboards", None)
    pages = dashboards.resolve(
        layout(ctx) if callable(layout) else dashboards.default_pages(sections), sections
    )
    return {
        "run": {
            "id": str(run.id),
            "upload_id": str(run.upload_id),
            "module": module.key,
            "module_name": module.name,
            "module_version": run.module_version,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "data_start": run.data_start.isoformat() if run.data_start else None,
            "data_end": run.data_end.isoformat() if run.data_end else None,
            "dataset_id": str(run.dataset_id),
        },
        "currency": ctx.currency,
        "period": _period(resolved.period),
        "previous": _period(resolved.previous) if resolved.previous else None,
        "filters": clean_filters,
        "filter_options": [
            {
                "key": o.key,
                "label": o.label,
                "options": [{"value": v, "label": lab} for v, lab in o.options],
            }
            for o in options
        ],
        "coverage": coverage.for_period(run.coverage, facts, resolved.period),
        "notes": [str(n) for n in run.meta.get("notes", []) if isinstance(n, str)],
        "sections": [s.to_json() for s in sections],
        "definitions": processor.metric_definitions(),
        "faq": [q.to_json() for q in questions],
        "dashboards": pages,
    }


def _period(period: Any) -> dict[str, Any]:
    return {
        "kind": period.kind,
        "start": period.start.isoformat(),
        "end": period.end.isoformat(),
        "label": period.label,
    }
