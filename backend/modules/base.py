"""The contract every industry module implements, and the registry."""

from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

# How a field's values are read and checked during validation (M4):
#   id        identifier text, compared without surrounding spaces
#   text      free text, never checked beyond "required"
#   category  text grouped into categories; spelling variants are reported
#   number    a number; text such as "350,000" or "₦350,000" is read with a notice
#   date      a calendar date (a time of day is allowed and kept)
#   datetime  a date with an optional time of day
FieldType = Literal["id", "text", "category", "number", "date", "datetime"]
Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class FieldSpec:
    """One column a module's table expects. `synonyms` are other headers that
    businesses commonly use for it (e.g. "Transaction_Date" for "order_datetime").

    `required` means the column must be mapped and every row must have a value.
    The other attributes drive the generic validation checks (core/validation).
    """

    key: str
    label: str
    required: bool = False
    synonyms: tuple[str, ...] = ()
    type: FieldType = "text"
    # Smallest allowed value for numbers; `positive` also rules out zero.
    min_value: float | None = None
    positive: bool = False
    # "table.field" this value must exist in, e.g. "orders.order_id".
    references: str = ""
    reference_severity: Severity = "error"
    # A blank optional value is fine; say why it still matters (a warning)...
    blank_warning: str = ""
    # ...or note how blanks are counted (no issue, a line in the summary).
    blank_note: str = ""
    # Category spellings that mean the same thing, e.g. ("drinks", "beverages").
    equivalents: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class TableSpec:
    """One table of a module's dataset, e.g. "orders". `synonyms` are sheet or
    file names that usually hold it."""

    key: str
    label: str
    description: str = ""
    synonyms: tuple[str, ...] = ()
    fields: tuple[FieldSpec, ...] = field(default_factory=tuple)
    # The module can't work without this table, so mapping requires a sheet for it.
    required: bool = False
    # Fields that identify one row; two rows with the same values are duplicates.
    unique: tuple[str, ...] = ()
    # The money field that sizes the business in this table, e.g. the order
    # total. Rows left out are measured by it ("worth ₦1.2M, 0.3% of sales").
    measure: str = ""
    # Fields to check the left-out value per slice (an outlet, a month for
    # dates), so problems bunched in one place aren't hidden by a small total.
    slices: tuple[str, ...] = ()

    def get_field(self, key: str) -> FieldSpec | None:
        return next((f for f in self.fields if f.key == key), None)


@runtime_checkable
class IndustryModule(Protocol):
    @property
    def key(self) -> str:
        """Stable identifier, e.g. "restaurant". Stored on activations and report runs."""
        ...

    @property
    def name(self) -> str:
        """Human-readable name shown in the module picker."""
        ...

    @property
    def version(self) -> str:
        """Bumped whenever calculations change, so every report run is traceable."""
        ...

    def dataset_tables(self) -> tuple[TableSpec, ...]:
        """The tables a business uploads for this module, with column synonyms.
        The platform uses them to guess which sheet holds which table, to build
        the mapping screen and to validate the data."""
        ...


_registry: dict[str, IndustryModule] = {}


def register(module: IndustryModule) -> IndustryModule:
    if not isinstance(module, IndustryModule):
        raise TypeError(f"{module!r} does not implement IndustryModule")
    if module.key in _registry and _registry[module.key] is not module:
        raise ValueError(f"Industry module {module.key!r} is already registered")
    _registry[module.key] = module
    return module


def get(key: str) -> IndustryModule:
    return _registry[key]


def all_modules() -> list[IndustryModule]:
    return sorted(_registry.values(), key=lambda m: m.key)
