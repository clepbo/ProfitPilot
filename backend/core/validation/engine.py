"""The validation checks (issue #31), run over mapped sheets.

Every problem becomes an Issue with its row, field, severity, a message and
a suggested fix (issue #32). Rows are tagged valid, warning or error from
their issues. Nothing is removed, changed or written back: the source file
stays exactly as uploaded, and processing (M5) works from the same rules.

Checks, all driven by the module's TableSpec/FieldSpec:
  missing_value          a required field is blank                      error
  missing_optional       an optional field that matters is blank        warning
  invalid_number         not a number                                   error
  number_reformatted     a number typed as text with "₦", "," etc.      warning
  not_positive           zero or negative where it must be above zero   error
  below_minimum          below the field's minimum (e.g. negative)      error
  invalid_date           not a real date                                error
  ambiguous_dates        dates like 03/04/2026 read as day/month        warning (column)
  duplicate_row          an exact copy of an earlier row                warning
  duplicate_key          an ID used by an earlier, different row        error
  inconsistent_category  spelling variants of one category              warning
  missing_reference      points to a row that isn't in the other table  per field
  unexpected_column      a column that isn't mapped to any field        warning (column)
"""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from core.validation import values
from modules.base import FieldSpec, IndustryModule, Severity, TableSpec

# Issues kept per table, field and check. The counts in the summary are
# always complete; past this many only the count is stored, which keeps a
# badly broken file from writing hundreds of thousands of rows.
MAX_STORED_PER_GROUP = 200
SAMPLE_ROWS = 5
# Rows needing correction kept, with their values, for the "rows to fix"
# workbook. Past this many the workbook says it holds the first ones only.
MAX_FIX_ROWS = 5000
# A slice (an outlet, a month) smaller than this share of the total value is
# too small to judge on its own.
MIN_SLICE_SHARE = 0.01


@dataclass
class SheetInput:
    file_id: str
    file_name: str
    sheet: str
    table: TableSpec
    # Source column -> field key, for the columns the person mapped.
    columns: dict[str, str]
    # Columns present in the sheet but not mapped to any field.
    unmapped: list[str]
    # (row number, values in the order of `columns`)
    rows: Iterable[tuple[int, list[Any]]]
    # A corrected "rows to fix" sheet: each row ends with a reference
    # ("file id|sheet|row") to the row it replaces.
    fixes: bool = False
    # Changes made in the app's editor (RowEdit), by row number: new text
    # for some fields ("" empties the cell), and rows taken out entirely.
    edits: dict[int, dict[str, Any]] = field(default_factory=dict)
    removed: frozenset[int] = frozenset()


@dataclass
class Issue:
    table: str
    file_id: str
    sheet: str
    row: int | None
    column: str
    field: str
    severity: Severity
    code: str
    message: str
    suggestion: str
    value: str = ""


@dataclass(slots=True)
class _Record:
    sheet: int  # index into the table's sheets
    row: int
    raw: dict[str, Any]
    parsed: dict[str, Any] = field(default_factory=dict)
    severity: str = "valid"
    # An exact copy of an earlier row: reported, counted once (M5 skips it).
    duplicate: bool = False
    # (field, column, message, suggestion) of each error, for the fix workbook.
    problems: list[tuple[str, str, str, str]] | None = None


@dataclass
class _Table:
    spec: TableSpec
    sheets: list[SheetInput] = field(default_factory=list)
    records: list[_Record] = field(default_factory=list)
    mapped: set[str] = field(default_factory=set)


@dataclass
class Result:
    summary: dict[str, Any]
    issues: list[Issue]
    # Rows needing correction with their values (see fix_rows()).
    fix: dict[str, Any] = field(default_factory=dict)


class _Collector:
    def __init__(self) -> None:
        self.issues: list[Issue] = []
        self.groups: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add(self, issue: Issue, record: _Record | None = None, *, action: str) -> None:
        key = (issue.table, issue.field, issue.code)
        group = self.groups.get(key)
        if group is None:
            group = self.groups[key] = {
                "table": issue.table,
                "field": issue.field,
                "code": issue.code,
                "severity": issue.severity,
                "count": 0,
                "action": action,
                # The first problem's wording, for a short explanation.
                "message": issue.message,
                "samples": [],
            }
        group["count"] += 1
        if issue.row is not None and len(group["samples"]) < SAMPLE_ROWS:
            group["samples"].append({"sheet": issue.sheet, "row": issue.row})
        if group["count"] <= MAX_STORED_PER_GROUP:
            self.issues.append(issue)
        if record is not None:
            if issue.severity == "error":
                record.severity = "error"
                if record.problems is None:
                    record.problems = []
                record.problems.append((issue.field, issue.column, issue.message, issue.suggestion))
            elif record.severity == "valid":
                record.severity = "warning"


def _plural(n: int, word: str, plural: str | None = None) -> str:
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


class _Validator:
    def __init__(self, module: IndustryModule, sheets: list[SheetInput]) -> None:
        self.module = module
        self.specs = {t.key: t for t in module.dataset_tables()}
        self.tables: dict[str, _Table] = {}
        for sheet in sheets:
            table = self.tables.setdefault(sheet.table.key, _Table(sheet.table))
            table.sheets.append(sheet)
            table.mapped.update(sheet.columns.values())
        self.out = _Collector()
        self.notes: list[str] = []
        self.unchecked: list[str] = []
        # Spelling variants of one category, which the person can choose to
        # treat as one at the confirm step.
        self.category_groups: list[dict[str, Any]] = []
        # Rows replaced by corrected rows from a "rows to fix" sheet.
        self.corrected = 0
        # Rows changed, and rows taken out, in the app's editor.
        self.edited = 0
        self.removed = 0

    # --- helpers ----------------------------------------------------------------

    def _issue(
        self,
        table: _Table,
        record: _Record | None,
        spec: FieldSpec | None,
        severity: Severity,
        code: str,
        message: str,
        suggestion: str,
        action: str,
        *,
        value: Any = None,
        sheet: SheetInput | None = None,
        column: str = "",
    ) -> None:
        source = sheet or (table.sheets[record.sheet] if record is not None else table.sheets[0])
        if not column and spec is not None:
            column = next((c for c, f in source.columns.items() if f == spec.key), "")
        self.out.add(
            Issue(
                table=table.spec.key,
                file_id=source.file_id,
                sheet=source.sheet,
                row=record.row if record is not None else None,
                column=column,
                field=spec.key if spec is not None else "",
                severity=severity,
                code=code,
                message=message,
                suggestion=suggestion,
                value=values.short(value),
            ),
            record,
            action=action,
        )

    def _where(self, table: _Table, record: _Record, other: _Record) -> str:
        if other.sheet == record.sheet:
            return f"row {other.row:,}"
        return f"row {other.row:,} of {table.sheets[other.sheet].sheet}"

    # --- reading and per-cell checks --------------------------------------------

    def read(self) -> None:
        for table in self.tables.values():
            replaced: set[tuple[str, str, int]] = set()
            for index, sheet in enumerate(table.sheets):
                fields = list(sheet.columns.values())
                for row, cells in sheet.rows:
                    if sheet.fixes:
                        ref = _ref(cells[len(fields)] if len(cells) > len(fields) else None)
                        if ref is not None:
                            replaced.add(ref)
                    if row in sheet.removed:
                        self.removed += 1
                        continue
                    raw = dict(zip(fields, cells[: len(fields)], strict=False))
                    change = sheet.edits.get(row)
                    if change:
                        raw.update(_edited(change, fields))
                        self.edited += 1
                    table.records.append(_Record(index, row, raw))
                if sheet.fixes:
                    continue  # its extra columns are ours: where, what to fix, the ref
                for column in sheet.unmapped:
                    self._issue(
                        table,
                        None,
                        None,
                        "warning",
                        "unexpected_column",
                        f"Column “{column}” isn't one of the {table.spec.label} fields, so it "
                        "isn't used.",
                        "Map it to a field if it holds one, or leave it: it's ignored.",
                        "Check the columns we don't use. Map them if they hold a field we need.",
                        sheet=sheet,
                        column=column,
                    )
            if replaced:
                kept = [
                    r
                    for r in table.records
                    if table.sheets[r.sheet].fixes
                    or (table.sheets[r.sheet].file_id, table.sheets[r.sheet].sheet, r.row)
                    not in replaced
                ]
                self.corrected += len(table.records) - len(kept)
                table.records = kept

    def check_cells(self) -> None:
        for table in self.tables.values():
            for spec in table.spec.fields:
                if spec.key not in table.mapped:
                    continue
                orders = self._date_orders(table, spec)
                blanks = 0
                has_field = [spec.key in s.columns.values() for s in table.sheets]
                for record in table.records:
                    if not has_field[record.sheet]:
                        continue
                    raw = record.raw.get(spec.key)
                    if values.is_blank(raw):
                        blanks += 1
                        self._blank(table, record, spec)
                        continue
                    record.parsed[spec.key] = self._parse(
                        table, record, spec, raw, orders.get(record.sheet, "dmy")
                    )
                if spec.blank_note and blanks:
                    self.notes.append(
                        f"{table.spec.label}: {_plural(blanks, 'row')} {spec.blank_note}. "
                        "That's fine."
                    )

    def _date_orders(self, table: _Table, spec: FieldSpec) -> dict[int, values.DateOrder]:
        """Per sheet: whether text dates in this column are day/month or
        month/day. Day first unless the column can only be month first."""
        if spec.type not in {"date", "datetime"}:
            return {}
        hints: dict[int, Counter[str]] = defaultdict(Counter)
        ambiguous: Counter[int] = Counter()
        for record in table.records:
            raw = record.raw.get(spec.key)
            hint = values.date_order_hint(raw)
            if hint:
                hints[record.sheet][hint] += 1
            elif values.is_ambiguous_date_text(raw):
                ambiguous[record.sheet] += 1
        orders: dict[int, values.DateOrder] = {}
        for index, sheet in enumerate(table.sheets):
            counts = hints.get(index, Counter())
            order: values.DateOrder = "mdy" if counts["mdy"] and not counts["dmy"] else "dmy"
            orders[index] = order
            if ambiguous[index] and not counts:
                reading = "day/month/year" if order == "dmy" else "month/day/year"
                self._issue(
                    table,
                    None,
                    spec,
                    "warning",
                    "ambiguous_dates",
                    f"{_plural(ambiguous[index], 'date')} such as 03/04/2026 could be read "
                    f"either way. We read them as {reading}.",
                    "If that's wrong, save the dates in the file as real dates or as "
                    "year-month-day (2026-04-03).",
                    "Check that dates written like 03/04/2026 were read the right way round.",
                    sheet=sheet,
                )
        return orders

    def _blank(self, table: _Table, record: _Record, spec: FieldSpec) -> None:
        if spec.required:
            self._issue(
                table,
                record,
                spec,
                "error",
                "missing_value",
                f"{spec.label} is empty.",
                f"Fill in the {spec.label.lower()}, or leave this row out.",
                f"Fill in the missing {spec.label.lower()} values.",
            )
        elif spec.blank_warning:
            self._issue(
                table,
                record,
                spec,
                "warning",
                "missing_optional",
                spec.blank_warning,
                f"Add the {spec.label.lower()} if you have it.",
                f"Add the missing {spec.label.lower()} values if you have them.",
            )

    def _parse(
        self,
        table: _Table,
        record: _Record,
        spec: FieldSpec,
        raw: Any,
        order: values.DateOrder,
    ) -> Any:
        label = spec.label
        if spec.type in {"id", "category", "text"}:
            return values.as_text(raw)
        if spec.type == "number":
            number, status = values.parse_number(raw)
            if number is None:
                self._issue(
                    table,
                    record,
                    spec,
                    "error",
                    "invalid_number",
                    f"{label} “{values.short(raw)}” isn't a number.",
                    f"Enter the {label.lower()} as a number, such as 2 or 1500.",
                    f"Correct {label.lower()} values that aren't numbers.",
                    value=raw,
                )
                return None
            if status == "reformatted":
                self._issue(
                    table,
                    record,
                    spec,
                    "warning",
                    "number_reformatted",
                    f"{label} “{values.short(raw)}” was typed as text. We read it as "
                    f"{number:,.10g}; your file isn't changed.",
                    "Store it as a plain number, without currency signs or spaces.",
                    f"Check {label.lower()} values typed as text, such as “₦350,000”.",
                    value=raw,
                )
            if spec.positive and number <= 0:
                self._issue(
                    table,
                    record,
                    spec,
                    "error",
                    "not_positive",
                    f"{label} must be more than 0, but it is {number:,.10g}.",
                    f"Correct the {label.lower()}, or leave this row out.",
                    f"Correct {label.lower()} values that are zero or negative.",
                    value=raw,
                )
            elif spec.min_value is not None and number < spec.min_value:
                minimum = "negative" if spec.min_value == 0 else f"below {spec.min_value:,.10g}"
                self._issue(
                    table,
                    record,
                    spec,
                    "error",
                    "below_minimum",
                    f"{label} can't be {minimum}, but it is {number:,.10g}.",
                    f"Correct the {label.lower()}. Record refunds or returns separately.",
                    f"Correct {label.lower()} values that are {minimum}.",
                    value=raw,
                )
            return number
        parsed, _status = values.parse_date(raw, order)
        if parsed is None:
            self._issue(
                table,
                record,
                spec,
                "error",
                "invalid_date",
                f"{label} “{values.short(raw)}” isn't a date we can read.",
                "Enter a real date, such as 2026-06-30 or 30/06/2026.",
                f"Correct {label.lower()} values that aren't real dates.",
                value=raw,
            )
            return None
        if spec.type == "date":
            return dt.datetime(parsed.year, parsed.month, parsed.day)
        return parsed

    # --- checks across rows -----------------------------------------------------

    def check_duplicates(self) -> None:
        for table in self.tables.values():
            seen: dict[tuple[Any, ...], _Record] = {}
            fields = sorted(table.mapped)
            exact: set[int] = set()
            for record in table.records:
                signature = tuple(
                    "" if values.is_blank(record.raw.get(f)) else values.as_text(record.raw.get(f))
                    for f in fields
                )
                first = seen.get(signature)
                if first is None:
                    seen[signature] = record
                    continue
                exact.add(id(record))
                record.duplicate = True
                self._issue(
                    table,
                    record,
                    None,
                    "warning",
                    "duplicate_row",
                    f"This row is an exact copy of {self._where(table, record, first)}.",
                    "Remove the copy from your file. Until then it's counted only once.",
                    "Remove rows that are exact copies. Each is counted only once.",
                )
            keys = [k for k in table.spec.unique if k in table.mapped]
            if not keys or len(keys) < len(table.spec.unique):
                continue
            specs = [table.spec.get_field(k) for k in keys]
            label = " + ".join(s.label for s in specs if s is not None)
            owners: dict[tuple[str, ...], _Record] = {}
            for record in table.records:
                if id(record) in exact:
                    continue
                parts = [record.raw.get(k) for k in keys]
                if any(values.is_blank(p) for p in parts):
                    continue
                key = tuple(values.as_text(p) for p in parts)
                first = owners.get(key)
                if first is None:
                    owners[key] = record
                    continue
                self._issue(
                    table,
                    record,
                    specs[0],
                    "error",
                    "duplicate_key",
                    f"{label} “{' / '.join(key)}” is also used on "
                    f"{self._where(table, record, first)}, with different values.",
                    "Give each row its own ID, or remove the row that's wrong.",
                    f"Make every {label} unique.",
                    value=" / ".join(key),
                )

    def check_categories(self) -> None:
        for table in self.tables.values():
            for spec in table.spec.fields:
                if spec.type != "category" or spec.key not in table.mapped:
                    continue
                aliases = {
                    values.category_key(name): values.category_key(group[0])
                    for group in spec.equivalents
                    for name in group
                }
                spellings: dict[str, Counter[str]] = defaultdict(Counter)
                for record in table.records:
                    raw = record.raw.get(spec.key)
                    if values.is_blank(raw):
                        continue
                    text = str(raw) if not isinstance(raw, float) else values.as_text(raw)
                    key = values.category_key(text)
                    spellings[aliases.get(key, key)][text] += 1
                preferred: dict[str, str] = {}
                for key, counts in spellings.items():
                    if len(counts) < 2:
                        continue
                    preferred[key] = max(
                        counts,
                        key=lambda s, c=counts: (  # type: ignore[misc]
                            s == s.strip() and s[:1].isupper(),
                            c[s],
                            s,
                        ),
                    )
                if not preferred:
                    continue
                for key, spelling in preferred.items():
                    self.category_groups.append(
                        {
                            "id": f"{table.spec.key}.{spec.key}.{key}",
                            "table": table.spec.key,
                            "table_label": table.spec.label,
                            "field": spec.key,
                            "field_label": spec.label,
                            "preferred": spelling,
                            "variants": [
                                {"text": text, "count": count}
                                for text, count in spellings[key].most_common()
                            ],
                        }
                    )
                for record in table.records:
                    raw = record.raw.get(spec.key)
                    if values.is_blank(raw):
                        continue
                    text = str(raw) if not isinstance(raw, float) else values.as_text(raw)
                    key = values.category_key(text)
                    group = aliases.get(key, key)
                    best = preferred.get(group)
                    if best is None or text == best:
                        continue
                    others = ", ".join(f"“{s}”" for s in spellings[group] if s != text)
                    self._issue(
                        table,
                        record,
                        spec,
                        "warning",
                        "inconsistent_category",
                        f"{spec.label} “{text}” looks like the same as {others}.",
                        f"Use one spelling, such as “{best}”, so they're counted together.",
                        f"Use one spelling for each {spec.label.lower()}, for example “{best}”.",
                        value=text,
                    )

    def check_references(self) -> None:
        keys: dict[tuple[str, str], set[str]] = {}
        for table in self.tables.values():
            for spec in table.spec.fields:
                if not spec.references or spec.key not in table.mapped:
                    continue
                target_table, _, target_field = spec.references.partition(".")
                target = self.tables.get(target_table)
                target_spec = self.specs.get(target_table)
                target_label = target_spec.label if target_spec else target_table
                if target is None or target_field not in target.mapped:
                    self.unchecked.append(
                        f"{table.spec.label} → {target_label}: not checked, because no sheet "
                        f"is mapped as {target_label}."
                    )
                    continue
                known = keys.get((target_table, target_field))
                if known is None:
                    known = {
                        values.as_text(r.raw[target_field])
                        for r in target.records
                        if not values.is_blank(r.raw.get(target_field))
                    }
                    keys[(target_table, target_field)] = known
                for record in table.records:
                    raw = record.raw.get(spec.key)
                    if values.is_blank(raw):
                        continue
                    text = values.as_text(raw)
                    if text in known:
                        continue
                    self._issue(
                        table,
                        record,
                        spec,
                        spec.reference_severity,
                        "missing_reference",
                        f"{spec.label} “{values.short(text)}” isn't in {target_label}.",
                        f"Add it to {target_label}, or correct the {spec.label.lower()}.",
                        f"Fix {spec.label.lower()} values that aren't in {target_label}.",
                        value=text,
                    )

    # --- summary -----------------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        tables = []
        totals = {"received": 0, "valid": 0, "warnings": 0, "errors": 0}
        for spec in self.module.dataset_tables():
            table = self.tables.get(spec.key)
            if table is None:
                continue
            counts = Counter(r.severity for r in table.records)
            per_sheet = Counter((r.sheet, r.severity) for r in table.records)
            for name, value in (
                ("received", len(table.records)),
                ("valid", counts["valid"]),
                ("warnings", counts["warning"]),
                ("errors", counts["error"]),
            ):
                totals[name] += value
            row: dict[str, Any] = {
                "table": spec.key,
                "label": spec.label,
                "sheets": [
                    {
                        "file_id": s.file_id,
                        "file_name": s.file_name,
                        "sheet": s.sheet,
                        "errors": per_sheet[(i, "error")],
                        "warnings": per_sheet[(i, "warning")],
                    }
                    for i, s in enumerate(table.sheets)
                ],
                "received": len(table.records),
                "valid": counts["valid"],
                "warnings": counts["warning"],
                "errors": counts["error"],
                "unmatched_columns": [c for s in table.sheets for c in s.unmapped],
                "unmapped_fields": [
                    {"key": f.key, "label": f.label}
                    for f in spec.fields
                    if f.key not in table.mapped
                ],
            }
            tables.append(row)
        labels = {t.key: t.label for t in self.module.dataset_tables()}
        field_labels = {
            (t.key, f.key): f.label for t in self.module.dataset_tables() for f in t.fields
        }
        groups = sorted(
            self.out.groups.values(),
            key=lambda g: (g["severity"] != "error", -g["count"], g["table"], g["code"]),
        )
        for group in groups:
            group["table_label"] = labels.get(group["table"], group["table"])
            group["field_label"] = field_labels.get((group["table"], group["field"]), "")
            group["stored"] = min(group["count"], MAX_STORED_PER_GROUP)
        return {
            "module": self.module.key,
            "module_version": self.module.version,
            "totals": totals,
            "tables": tables,
            "missing_tables": [
                {"table": t.key, "label": t.label, "description": t.description}
                for t in self.module.dataset_tables()
                if t.key not in self.tables
            ],
            "groups": groups,
            "notes": self.notes,
            "unchecked": sorted(set(self.unchecked)),
            "category_groups": self.category_groups,
            "impact": self.impact(),
            "corrected": self.corrected,
            "edited": self.edited,
            "removed": self.removed,
        }

    def impact(self) -> dict[str, Any] | None:
        """What the rows needing correction are worth, measured by the
        module's money field: overall and in the worst slice (an outlet, a
        month). A small row count can still be a big share of sales."""
        for spec in self.module.dataset_tables():
            table = self.tables.get(spec.key)
            if not spec.measure or table is None or spec.measure not in table.mapped:
                continue
            measure = spec.get_field(spec.measure)
            total = left_out = 0.0
            unknown = 0
            slices: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
            keys = [k for k in spec.slices if k in table.mapped]
            for record in table.records:
                value = record.parsed.get(spec.measure)
                bad = record.severity == "error"
                if not isinstance(value, int | float) or not math.isfinite(value):
                    unknown += bad
                    continue
                total += value
                left_out += value if bad else 0.0
                for key in keys:
                    part = _slice_value(record.parsed.get(key))
                    if part is None:
                        continue
                    bucket = slices[(key, part)]
                    bucket[0] += value
                    bucket[1] += value if bad else 0.0
            worst: dict[str, Any] | None = None
            for (key, part), (whole, lost) in slices.items():
                if not lost or not total or whole < total * MIN_SLICE_SHARE:
                    continue
                share = lost / whole
                if worst is None or share > worst["share"]:
                    slice_spec = spec.get_field(key)
                    worst = {
                        "field": key,
                        "field_label": slice_spec.label if slice_spec else key,
                        "value": part,
                        "total": whole,
                        "left_out": lost,
                        "share": share,
                    }
            return {
                "table": spec.key,
                "table_label": spec.label,
                "field": spec.measure,
                "field_label": measure.label if measure else spec.measure,
                "total": total,
                "left_out": left_out,
                "share": left_out / total if total else 0.0,
                # Rows left out whose amount we couldn't read, so aren't counted.
                "unknown_rows": unknown,
                "worst_slice": worst,
            }
        return None

    def fix_rows(self) -> dict[str, Any]:
        """Every row needing correction, with its mapped values and what's
        wrong, for the "rows to fix" workbook (first MAX_FIX_ROWS)."""
        tables = []
        kept = 0
        total = 0
        for spec in self.module.dataset_tables():
            table = self.tables.get(spec.key)
            if table is None:
                continue
            bad = [r for r in table.records if r.severity == "error"]
            total += len(bad)
            if not bad:
                continue
            fields = [f for f in spec.fields if f.key in table.mapped]
            rows = []
            for record in bad[: max(0, MAX_FIX_ROWS - kept)]:
                sheet = table.sheets[record.sheet]
                rows.append(
                    {
                        "file_id": sheet.file_id,
                        "file_name": sheet.file_name,
                        "sheet": sheet.sheet,
                        "row": record.row,
                        "values": {f.key: _jsonable(record.raw.get(f.key)) for f in fields},
                        "problems": [
                            {"field": f, "column": c, "message": m, "suggestion": sg}
                            for f, c, m, sg in record.problems or []
                        ],
                    }
                )
            kept += len(rows)
            tables.append(
                {
                    "table": spec.key,
                    "label": spec.label,
                    "fields": [{"key": f.key, "label": f.label} for f in fields],
                    "rows": rows,
                }
            )
        return {"tables": tables, "total": total, "kept": kept}


def _ref(value: Any) -> tuple[str, str, int] | None:
    """ "file id|sheet|row" from a corrected sheet, or None if it isn't one."""
    if not isinstance(value, str) or value.count("|") < 2:
        return None
    text = value.lstrip("'")  # a formula-neutralised cell
    file_id, rest = text.split("|", 1)
    sheet, _, row = rest.rpartition("|")
    try:
        return file_id, sheet, int(row)
    except ValueError:
        return None


def _edited(change: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    """The editor's text for the mapped fields of a row; "" is an emptied cell."""
    return {
        key: (None if values.is_blank(text) else text)
        for key, text in change.items()
        if key in fields and (text is None or isinstance(text, str))
    }


def _slice_value(value: Any) -> str | None:
    """Which slice a value falls in: dates by month, other values as text."""
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime | dt.date):
        return value.strftime("%Y-%m")
    return str(value)


def _jsonable(value: Any) -> Any:
    """A cell value that survives JSON; dates are tagged so they can be
    written back as dates."""
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return {"date": value.isoformat()}
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, bool | int | float | str):
        return value
    return str(value)


def _run(module: IndustryModule, sheets: list[SheetInput]) -> _Validator:
    validator = _Validator(module, sheets)
    validator.read()
    validator.check_cells()
    validator.check_duplicates()
    validator.check_categories()
    validator.check_references()
    return validator


def validate(module: IndustryModule, sheets: list[SheetInput]) -> Result:
    validator = _run(module, sheets)
    return Result(
        summary=validator.summary(), issues=validator.out.issues, fix=validator.fix_rows()
    )


@dataclass
class CleanTable:
    """One table as processing (M5) sees it: the parsed values of every row
    that is kept, in file order."""

    key: str
    # Mapped field keys. A field that isn't mapped is absent from every row.
    fields: frozenset[str]
    rows: list[dict[str, Any]]
    # Rows with errors that were left out, with their parsed values (a value
    # that couldn't be read is missing), so their worth can be reported.
    left_out: list[dict[str, Any]]
    received: int
    duplicates: int


@dataclass
class Cleaned:
    result: Result
    tables: dict[str, CleanTable]


def clean(module: IndustryModule, sheets: list[SheetInput]) -> Cleaned:
    """Validate exactly as the data check did, then keep what processing
    uses: rows without errors, each exact duplicate once. Because it is the
    same engine, the rows left out and the parsed values (e.g. "₦350,000" ->
    350000, day-first text dates) match what the person saw and confirmed.
    Corrected rows from a "rows to fix" sheet already replace their originals."""
    validator = _run(module, sheets)
    tables: dict[str, CleanTable] = {}
    for key, table in validator.tables.items():
        kept: list[dict[str, Any]] = []
        bad: list[dict[str, Any]] = []
        duplicates = 0
        for record in table.records:
            if record.severity == "error":
                bad.append(record.parsed)
            elif record.duplicate:
                duplicates += 1
            else:
                kept.append(record.parsed)
        tables[key] = CleanTable(
            key=key,
            fields=frozenset(table.mapped),
            rows=kept,
            left_out=bad,
            received=len(table.records),
            duplicates=duplicates,
        )
    result = Result(summary=validator.summary(), issues=[], fix={})
    return Cleaned(result=result, tables=tables)
