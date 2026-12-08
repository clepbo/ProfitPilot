"""Column mapping (issues #29, #30): which sheet holds which of the module's
tables, and which column holds which field.

A suggestion comes from, in order: the mapping already saved on this upload,
a mapping the business confirmed earlier for a sheet with the same columns
(saved mappings), or the guess made during inspection. Nothing is used
until the person confirms it, and they can't confirm while a required table
or field is unmapped.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from core.uploads.detect import name_matches, normalize
from modules.base import IndustryModule, TableSpec

# The column of a "rows to fix" workbook (fixfile.py) that points each
# corrected row at the row it replaces.
REF_HEADER = "ProfitPilot ref"


class MappingInvalid(ValueError):
    """The request names a sheet, table, column or field that doesn't exist."""


@dataclass(frozen=True)
class Sheet:
    file_id: str
    file_name: str
    name: str
    row_count: int
    columns: list[dict[str, Any]]
    preview: list[list[Any]]
    detected: dict[str, Any] | None
    header_row: int | None

    @property
    def column_names(self) -> list[str]:
        return [c["name"] for c in self.columns]

    @property
    def is_fixes(self) -> bool:
        """A sheet of a "rows to fix" workbook sent back with corrections."""
        return REF_HEADER in self.column_names


def _fixes_entry(
    tables: dict[str, TableSpec], sheet: Sheet
) -> tuple[str | None, dict[str, str | None]]:
    """The table and columns of a corrected "rows to fix" sheet: its tab is
    named after the table and its headers are the field labels."""
    labels = {normalize(c) for c in sheet.column_names}

    def score(spec: TableSpec) -> tuple[bool, int]:
        tab = normalize(sheet.name)
        named = tab == normalize(spec.label) or tab.startswith(normalize(spec.label) + "_")
        return named, sum(normalize(f.label) in labels for f in spec.fields)

    best = max(tables.values(), key=score, default=None)
    if best is None or score(best) == (False, 0):
        return None, {c: None for c in sheet.column_names}
    by_label = {normalize(f.label): f.key for f in best.fields}
    return best.key, {c: by_label.get(normalize(c)) for c in sheet.column_names}


def sheets_of(files: list[Any]) -> list[Sheet]:
    """Every sheet with data in the upload's inspected files."""
    result = []
    for file in files:
        for sheet in (file.inspection or {}).get("sheets", []):
            if not sheet.get("row_count") or not sheet.get("columns"):
                continue
            result.append(
                Sheet(
                    file_id=str(file.id),
                    file_name=file.original_name,
                    name=sheet["name"],
                    row_count=sheet["row_count"],
                    columns=sheet["columns"],
                    preview=sheet.get("preview") or [],
                    detected=sheet.get("detected"),
                    header_row=sheet.get("header_row"),
                )
            )
    return result


def signature(module_key: str, columns: list[str]) -> str:
    """Identifies a sheet layout, whatever the sheet or file is called and
    in whatever order its columns are."""
    names = sorted({normalize(c) for c in columns})
    return hashlib.sha256("\n".join([module_key, *names]).encode()).hexdigest()


def _tables(module: IndustryModule) -> dict[str, TableSpec]:
    return {t.key: t for t in module.dataset_tables()}


def suggest(
    module: IndustryModule,
    sheets: list[Sheet],
    current: dict[str, Any] | None,
    saved: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """One entry per sheet: table, column -> field, and where it came from
    (current, saved, detected or none). `saved` is keyed by signature."""
    tables = _tables(module)
    previous = {(e["file_id"], e["sheet"]): e for e in (current or {}).get("sheets", [])}
    entries = []
    for sheet in sheets:
        names = sheet.column_names
        table: str | None = None
        columns: dict[str, str | None] = {}
        source = "none"
        mine = previous.get((sheet.file_id, sheet.name))
        remembered = saved.get(signature(module.key, names))
        if sheet.is_fixes and mine is None:
            table, columns = _fixes_entry(tables, sheet)
            source = "fixes"
        elif mine is not None and (mine.get("table") is None or mine.get("table") in tables):
            table, source = mine.get("table"), "current"
            columns = {c: f for c, f in (mine.get("columns") or {}).items() if c in names}
        elif remembered is not None and (not remembered["table"] or remembered["table"] in tables):
            table, source = remembered["table"] or None, "saved"
            by_key = remembered.get("columns") or {}
            columns = {c: by_key.get(normalize(c)) for c in names}
        elif sheet.detected and sheet.detected.get("table") in tables:
            table, source = sheet.detected["table"], "detected"
            columns = dict(sheet.detected.get("matched_columns") or {})
        spec = tables.get(table) if table else None
        valid = {f.key for f in spec.fields} if spec else set()
        entries.append(
            {
                "file_id": sheet.file_id,
                "sheet": sheet.name,
                "table": table,
                "columns": {
                    c: (columns.get(c) if columns.get(c) in valid else None) for c in names
                },
                "source": source,
                # How sure the suggestion is: saved/current mappings were
                # confirmed by a person, detected ones carry the guess's level.
                "level": _level(source, sheet, spec),
            }
        )
    return entries


def _level(source: str, sheet: Sheet, spec: TableSpec | None) -> str:
    """How sure a suggestion is. Saved and current mappings were confirmed by
    a person; a detected one is sure when the guess was strong or the sheet
    is named like the table."""
    if source in {"saved", "current"} or (source == "fixes" and spec is not None):
        return "high"
    if source != "detected" or spec is None:
        return "none"
    if (sheet.detected or {}).get("level") == "high" or name_matches(spec, sheet.name):
        return "high"
    return "medium"


def recognised(entries: list[dict[str, Any]], found: list[dict[str, Any]]) -> bool:
    """Whether the suggestion can be offered as a one-click "looks right":
    nothing required is missing and every sheet we use was matched with
    high confidence (or confirmed by a person before)."""
    used = [e for e in entries if e["table"]]
    return not found and bool(used) and all(e.get("level") == "high" for e in used)


def clean(
    module: IndustryModule, sheets: list[Sheet], requested: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The requested mapping, checked against what exists. Sheets left out
    are ignored. Raises MappingInvalid for names that don't exist."""
    tables = _tables(module)
    by_id = {(s.file_id, s.name): s for s in sheets}
    entries: dict[tuple[str, str], dict[str, Any]] = {}
    for item in requested:
        key = (str(item["file_id"]), str(item["sheet"]))
        sheet = by_id.get(key)
        if sheet is None:
            raise MappingInvalid(f"There's no sheet “{item['sheet']}” in this upload.")
        if key in entries:
            raise MappingInvalid(f"Sheet “{sheet.name}” is listed twice.")
        table = item.get("table") or None
        if table is not None and table not in tables:
            raise MappingInvalid(f"“{table}” isn't a table of this module.")
        valid = {f.key for f in tables[table].fields} if table else set()
        names = set(sheet.column_names)
        columns: dict[str, str | None] = {}
        for column, field in (item.get("columns") or {}).items():
            if column not in names:
                raise MappingInvalid(f"Sheet “{sheet.name}” has no column “{column}”.")
            if field is not None and field not in valid:
                raise MappingInvalid(
                    f"“{field}” isn't a field of the table chosen for “{sheet.name}”."
                )
            columns[column] = field if table else None
        entries[key] = {
            "file_id": sheet.file_id,
            "sheet": sheet.name,
            "table": table,
            "columns": {c: columns.get(c) for c in sheet.column_names},
        }
    return [
        entries.get(
            (s.file_id, s.name),
            {
                "file_id": s.file_id,
                "sheet": s.name,
                "table": None,
                "columns": dict.fromkeys(s.column_names),
            },
        )
        for s in sheets
    ]


def problems(
    module: IndustryModule, sheets: list[Sheet], entries: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """What stops the mapping from being confirmed, in plain language."""
    tables = _tables(module)
    found: list[dict[str, Any]] = []
    used = {e["table"] for e in entries if e["table"]}
    for spec in module.dataset_tables():
        if spec.required and spec.key not in used:
            found.append(
                {
                    "file_id": None,
                    "sheet": None,
                    "table": spec.key,
                    "field": None,
                    "message": f"Choose the sheet that holds {spec.label}. It's required.",
                }
            )
    for entry in entries:
        chosen = tables.get(entry["table"]) if entry["table"] else None
        if chosen is None:
            continue
        mapped: dict[str, list[str]] = {}
        for column, field in entry["columns"].items():
            if field:
                mapped.setdefault(field, []).append(column)
        for field in chosen.fields:
            columns = mapped.get(field.key, [])
            base = {"file_id": entry["file_id"], "sheet": entry["sheet"], "table": chosen.key}
            if field.required and not columns:
                found.append(
                    {
                        **base,
                        "field": field.key,
                        "message": f"{entry['sheet']}: choose the column that holds "
                        f"{field.label}. It's required.",
                    }
                )
            elif len(columns) > 1:
                found.append(
                    {
                        **base,
                        "field": field.key,
                        "message": f"{entry['sheet']}: {field.label} is chosen for more than "
                        f"one column ({', '.join(columns)}). Pick one.",
                    }
                )
    return found


def saved_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """What is remembered for a sheet layout: the table and column -> field
    by normalised column name."""
    return {
        "table": entry["table"] or "",
        "columns": {normalize(c): f for c, f in entry["columns"].items()},
    }
