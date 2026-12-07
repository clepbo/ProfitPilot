"""Guess which of a module's tables each sheet holds (issue #26).

Names are compared after normalising ("Transaction Date", "transaction_date"
and "TransactionDate" are the same). A sheet scores on its own name and on
how many of the table's columns it has, with required columns counting
double. The guess is only a suggestion: the user confirms or changes it in
the mapping step (M4), and nothing is processed before that.
"""

from __future__ import annotations

import re
from typing import Any

from modules.base import IndustryModule, TableSpec

MIN_CONFIDENCE = 0.35
HIGH_CONFIDENCE = 0.75


def normalize(name: str) -> str:
    """Lower-case letters and digits only, with a trailing plural 's' dropped."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    key = re.sub(r"[^a-z0-9]", "", spaced.lower())
    return key[:-1] if len(key) > 3 and key.endswith("s") and not key.endswith("ss") else key


def _match_columns(table: TableSpec, columns: list[str]) -> dict[str, str]:
    """Map each column header to a field of the table, when one fits."""
    by_name = {normalize(c): c for c in columns}
    matched: dict[str, str] = {}
    for spec in table.fields:
        for candidate in (spec.key, spec.label, *spec.synonyms):
            column = by_name.get(normalize(candidate))
            if column is not None and column not in matched:
                matched[column] = spec.key
                break
    return matched


def name_matches(table: TableSpec, sheet_name: str) -> bool:
    """The sheet (or CSV file) is named like the table, e.g. "Order items"."""
    sheet = normalize(sheet_name)
    return sheet in {normalize(n) for n in (table.key, table.label, *table.synonyms)}


def _score(table: TableSpec, sheet_name: str, columns: list[str]) -> tuple[float, dict[str, str]]:
    matched = _match_columns(table, columns)
    weights = {f.key: (2 if f.required else 1) for f in table.fields}
    total = sum(weights.values()) or 1
    got = sum(weights[field] for field in matched.values())
    column_score = got / total
    sheet = normalize(sheet_name)
    names = {normalize(n) for n in (table.key, table.label, *table.synonyms)}
    name_score = 1.0 if sheet in names else 0.5 if any(n and n in sheet for n in names) else 0.0
    return 0.7 * column_score + 0.3 * name_score, matched


def detect_table(module: IndustryModule, sheet: dict[str, Any]) -> dict[str, Any] | None:
    """The best-fitting table for one inspected sheet, or None."""
    columns = [c["name"] for c in sheet.get("columns", [])]
    if not columns or not sheet.get("row_count"):
        return None
    best: tuple[float, TableSpec, dict[str, str]] | None = None
    for table in module.dataset_tables():
        score, matched = _score(table, sheet["name"], columns)
        if best is None or score > best[0]:
            best = (score, table, matched)
    if best is None or best[0] < MIN_CONFIDENCE:
        return None
    score, table, matched = best
    required = [f.key for f in table.fields if f.required]
    return {
        "table": table.key,
        "label": table.label,
        "confidence": round(score, 2),
        "level": "high" if score >= HIGH_CONFIDENCE else "medium",
        "matched_columns": matched,
        "missing_required": [k for k in required if k not in matched.values()],
        "unmatched_columns": [c for c in columns if c not in matched],
    }


def annotate(module: IndustryModule, inspection: dict[str, Any]) -> dict[str, Any]:
    """Add a `detected` guess to every sheet of an inspection result."""
    for sheet in inspection.get("sheets", []):
        sheet["detected"] = detect_table(module, sheet)
    inspection["module"] = module.key
    return inspection
