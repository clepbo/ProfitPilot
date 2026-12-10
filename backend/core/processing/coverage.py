"""What a report is based on (the coverage line every report carries).

"Based on 99.8% of your orders by value. 20 orders worth ₦310k were left out
because they need fixing." The numbers come from the same engine run as the
data check, so they match what the person saw when they confirmed.
"""

from __future__ import annotations

from typing import Any

from core.models import ValidationRun
from core.validation.engine import CleanTable
from modules.base import IndustryModule
from modules.processing import FactReader, Period


def summarise(
    module: IndustryModule,
    run: ValidationRun,
    summary: dict[str, Any],
    tables: dict[str, CleanTable],
) -> dict[str, Any]:
    """Coverage of the whole dataset, stored on the report run."""
    received = sum(t.received for t in tables.values())
    left_out = sum(len(t.left_out) for t in tables.values())
    duplicates = sum(t.duplicates for t in tables.values())
    impact = summary.get("impact") or {}
    measure_table = next(
        (s for s in module.dataset_tables() if s.measure and s.key in tables), None
    )
    decisions = run.decisions or {}
    return {
        "rows_received": received,
        "rows_used": received - left_out - duplicates,
        "rows_left_out": left_out,
        "duplicates": duplicates,
        "automatic": bool(decisions.get("auto")),
        "merged_categories": len(decisions.get("merge_categories", []) or []),
        "corrected": int(summary.get("corrected") or 0),
        "measure": {
            "table": measure_table.key,
            "label": measure_table.label,
            "rows": len(tables[measure_table.key].rows) if measure_table else 0,
            "rows_left_out": len(tables[measure_table.key].left_out) if measure_table else 0,
            "total": float(impact.get("total") or 0),
            "left_out": float(impact.get("left_out") or 0),
            "share_left_out": float(impact.get("share") or 0),
        }
        if measure_table
        else None,
        "tables": [
            {
                "table": spec.key,
                "label": spec.label,
                "received": tables[spec.key].received,
                "left_out": len(tables[spec.key].left_out),
                "duplicates": tables[spec.key].duplicates,
            }
            for spec in module.dataset_tables()
            if spec.key in tables
        ],
        "missing_tables": [
            {"table": s.key, "label": s.label, "description": s.description}
            for s in module.dataset_tables()
            if s.key not in tables
        ],
    }


def for_period(stored: dict[str, Any], facts: FactReader, period: Period) -> dict[str, Any]:
    """The coverage line for one period: the measure's value used and left
    out on the period's days, plus left-out rows whose date couldn't be read
    (they may belong to any period)."""
    used = facts.rows("_used", period.start, period.end)
    lost = facts.rows("_left_out", period.start, period.end)
    undated = [r for r in facts.rows("_left_out") if r.get("day") is None]
    value_used = sum(float(r.get("value") or 0) for r in used)
    value_lost = sum(float(r.get("value") or 0) for r in lost)
    whole = value_used + value_lost
    measure = stored.get("measure") or {}
    return {
        "label": measure.get("label", ""),
        "rows_used": int(sum(r.get("rows") or 0 for r in used)),
        "rows_left_out": int(sum(r.get("rows") or 0 for r in lost)),
        "value_used": value_used,
        "value_left_out": value_lost,
        "share_used": value_used / whole if whole else 1.0,
        "undated_rows_left_out": int(sum(r.get("rows") or 0 for r in undated)),
        "undated_value_left_out": sum(float(r.get("value") or 0) for r in undated),
        "automatic": bool(stored.get("automatic")),
        "rows_left_out_total": int(stored.get("rows_left_out") or 0),
        "duplicates": int(stored.get("duplicates") or 0),
        "merged_categories": int(stored.get("merged_categories") or 0),
        "missing_tables": stored.get("missing_tables", []),
    }
