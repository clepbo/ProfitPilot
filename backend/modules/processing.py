"""The processing half of the industry module contract (M5, issue #35).

The platform (core/processing) cleans an upload with the validation engine,
hands the module a `Dataset` and stores the `facts` the module returns: small
pre-aggregated rows, one per day and dimension (outlet, product, ...). Reports
are computed from those facts for any period, so changing the period or a
filter never reprocesses the files.

A module implements `ProcessingModule` alongside `modules.base.IndustryModule`:

    process(dataset, ctx) -> ProcessOutput          pure: clean tables in, facts out
    report(facts, query, ctx) -> list[Section]      pure: facts for a period in, sections out
    metric_definitions() -> dict[str, str]          plain-language definitions
    faq(sections, query, ctx) -> list[Faq]          optional: owner questions, answered

Optional: `dashboards(ctx) -> list[DashboardPage]` lays out the interactive
pages for the industry (M6, modules/dashboards.py). Without it, every section
becomes a page of its own.

Nothing here knows about any industry. Rules that apply to every module:
  - Never present revenue as profit. Profit figures need cost data for at
    least PROFIT_GUARD_COVERAGE of revenue; below that they are unavailable,
    with the reason (`Metric.unavailable`).
  - No invented insights: verdicts only restate numbers computed here.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

# Profit and margins need cost data for at least this share of revenue
# (confirmed by the owner 2026-12-04).
PROFIT_GUARD_COVERAGE = 0.95

Unit = Literal["money", "count", "percent", "number", "days"]
# Whether a rise is good news, for wording and colour.
Direction = Literal["up_good", "down_good", "neutral"]
Grain = Literal["day", "week", "month"]


@dataclass(frozen=True)
class Table:
    """One cleaned table: parsed values per row, keyed by field. Numbers are
    floats, dates and datetimes are `datetime`, ids and categories are text.
    Fields that weren't mapped are missing from `fields` and from every row."""

    key: str
    fields: frozenset[str]
    rows: tuple[dict[str, Any], ...]
    # Rows left out because they need correction (their readable values).
    left_out: tuple[dict[str, Any], ...] = ()

    def has(self, *names: str) -> bool:
        return all(n in self.fields for n in names)


@dataclass(frozen=True)
class Dataset:
    tables: Mapping[str, Table]

    def get(self, key: str) -> Table | None:
        return self.tables.get(key)

    def has(self, key: str, *names: str) -> bool:
        table = self.tables.get(key)
        return table is not None and table.has(*names)


@dataclass(frozen=True)
class ProcessContext:
    """The business, as the module needs it. `profile` holds the owner's
    onboarding answers with defaults filled in (core profile_answers), keyed
    by question key, e.g. {"locations": "few", "channels": ["in_person"]}."""

    currency: str
    timezone: str
    industry: str = ""
    profile: Mapping[str, Any] = field(default_factory=dict)
    # The business's words: {"item": "menu item", "location": "outlet", ...}.
    terms: Mapping[str, str] = field(default_factory=dict)

    def answer(self, key: str, default: Any = None) -> Any:
        value = self.profile.get(key)
        return default if value in (None, "", [], ()) else value


@dataclass
class ProcessOutput:
    """`facts`: kind -> rows. Every row has "day" (a `date`, or None for
    undated facts such as a stock count without a date); every other value
    must be JSON-safe text, number, bool or None. `meta` is small and JSON-safe
    (e.g. cost coverage notes) and is stored on the report run."""

    facts: dict[str, list[dict[str, Any]]]
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Period:
    start: dt.date
    end: dt.date  # inclusive
    kind: str
    label: str

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def contains(self, day: dt.date | None) -> bool:
        return day is not None and self.start <= day <= self.end


@dataclass(frozen=True)
class ReportQuery:
    period: Period
    # The period before, of the same kind, when the data covers it.
    previous: Period | None = None
    # e.g. {"outlet": "OUT-01"}; keys come from the module's filter options.
    filters: Mapping[str, str] = field(default_factory=dict)
    # First and last day with data, for wording ("since June").
    data_start: dt.date | None = None
    data_end: dt.date | None = None
    # Weeks start on this weekday (0 Monday ... 6 Sunday), for weekly trends.
    week_start: int = 0


class FactReader(Protocol):
    def rows(
        self, kind: str, start: dt.date | None = None, end: dt.date | None = None
    ) -> list[dict[str, Any]]:
        """Facts of one kind, with "day" as a date. With start/end, only
        dated rows in that inclusive range; without, every row."""
        ...


@dataclass
class Metric:
    key: str
    label: str
    value: float | None
    unit: Unit = "number"
    previous: float | None = None
    direction: Direction = "up_good"
    # Unavailable figures keep value None and say why in plain words.
    unavailable: str = ""
    # A short plain note shown under the figure (e.g. "from 1,980 orders").
    note: str = ""

    @property
    def change(self) -> float | None:
        before = self.previous
        if self.value is None or not before:
            return None
        return (self.value - before) / abs(before)

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["change"] = self.change
        return data


@dataclass
class DetailTable:
    key: str
    title: str
    # (key, label, unit) per column; unit "text" for labels.
    columns: list[tuple[str, str, str]]
    rows: list[dict[str, Any]]
    note: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "columns": [{"key": k, "label": label, "unit": u} for k, label, u in self.columns],
            "rows": self.rows,
            "note": self.note,
        }


@dataclass
class Series:
    """A trend: points of (label, value), oldest first."""

    key: str
    title: str
    unit: Unit
    points: list[tuple[str, float]]
    granularity: Grain = "day"

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "unit": self.unit,
            "granularity": self.granularity,
            "points": [{"x": x, "y": y} for x, y in self.points],
        }


@dataclass
class Section:
    """One reporting category (sales, products, ...). `verdict` is the one
    plain sentence a busy owner reads; everything else sits behind
    "See details". `tone` colours the verdict."""

    key: str
    title: str
    verdict: str
    metrics: list[Metric] = field(default_factory=list)
    tables: list[DetailTable] = field(default_factory=list)
    series: list[Series] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tone: Literal["good", "bad", "neutral", "warning"] = "neutral"
    # The section can't be shown with this data, e.g. no expenses sheet.
    missing: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "verdict": self.verdict,
            "tone": self.tone,
            "missing": self.missing,
            "metrics": [m.to_json() for m in self.metrics],
            "tables": [t.to_json() for t in self.tables],
            "series": [s.to_json() for s in self.series],
            "notes": self.notes,
        }


@dataclass(frozen=True)
class Faq:
    """A question an owner might ask, answered in plain words from the
    report's own numbers (modules/faq.py). `topic` is the section it is
    about, so the answer can link to it."""

    key: str
    question: str
    answer: str
    topic: str = ""

    def to_json(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class FilterOption:
    key: str  # e.g. "outlet"
    label: str  # e.g. "Outlet"
    options: tuple[tuple[str, str], ...]  # (value, label)


@runtime_checkable
class ProcessingModule(Protocol):
    def process(self, dataset: Dataset, ctx: ProcessContext) -> ProcessOutput: ...

    def report(
        self, facts: FactReader, query: ReportQuery, ctx: ProcessContext
    ) -> list[Section]: ...

    def filter_options(self, facts: FactReader, ctx: ProcessContext) -> list[FilterOption]: ...

    def metric_definitions(self) -> dict[str, str]: ...


# Optional: a module may also answer owner questions from its sections,
#   faq(sections, query, ctx) -> list[Faq]
# (see modules/faq.py). Modules without it simply have no questions.


def as_day(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return None


def total(rows: Iterable[Mapping[str, Any]], key: str) -> float:
    return float(sum(r.get(key) or 0 for r in rows))


_SYMBOLS = {
    "NGN": "₦",
    "USD": "$",
    "GBP": "£",
    "EUR": "€",
    "GHS": "GH₵",
    "KES": "KSh ",
    "ZAR": "R",
    "INR": "₹",
    "JPY": "¥",
    "CAD": "CA$",
    "AUD": "A$",
}


def money(value: float, currency: str) -> str:
    """Short money for a sentence: ₦48.2M, ₦950k, ₦1,250."""
    symbol = _SYMBOLS.get(currency, f"{currency} ")
    sign = "-" if value < 0 else ""
    amount = abs(value)
    if amount >= 1e9:
        text = f"{amount / 1e9:.1f}B"
    elif amount >= 1e6:
        text = f"{amount / 1e6:.1f}M"
    elif amount >= 1e4:
        text = f"{amount / 1e3:.0f}k"
    else:
        text = f"{amount:,.0f}"
    return f"{sign}{symbol}{text.replace('.0M', 'M').replace('.0B', 'B')}"


def percent(share: float, digits: int = 0) -> str:
    value = share * 100
    if 0 < value < 1 and digits == 0:
        return "under 1%"
    return f"{value:.{digits}f}%"


def change_words(change: float | None, against: str) -> str:
    """ "up 12% on October", "down 3% on the week before", "about the same as ..." """
    if change is None:
        return ""
    if abs(change) < 0.005:
        return f"about the same as {against}"
    word = "up" if change > 0 else "down"
    return f"{word} {abs(change) * 100:.0f}% on {against}"


def plural(n: float, word: str, many: str | None = None) -> str:
    count = round(n)
    return f"{count:,} {word if count == 1 else (many or word + 's')}"


class MemoryFacts:
    """A FactReader over facts held in memory (tests, previews)."""

    def __init__(self, facts: Mapping[str, list[dict[str, Any]]]) -> None:
        self.facts = facts

    def rows(
        self, kind: str, start: dt.date | None = None, end: dt.date | None = None
    ) -> list[dict[str, Any]]:
        rows = self.facts.get(kind, [])
        if start is None and end is None:
            return list(rows)
        return [
            r
            for r in rows
            if isinstance(r.get("day"), dt.date)
            and (start is None or r["day"] >= start)
            and (end is None or r["day"] <= end)
        ]
