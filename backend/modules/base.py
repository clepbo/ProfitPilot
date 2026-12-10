"""The contract every industry module implements, and the registry."""

from dataclasses import dataclass, field, replace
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
    # This table lists the business's locations (outlets, shops, branches).
    # Fields that reference it are relaxed for single-location businesses.
    locations: bool = False

    def get_field(self, key: str) -> FieldSpec | None:
        return next((f for f in self.fields if f.key == key), None)


# --- Business profile (onboarding) ---------------------------------------------
#
# When a business is created the owner says what kind of business it is and
# answers a few plain questions about how it runs. The industry picks the
# module that reads its data; the answers are stored on Business.profile and
# read through core.profiles.profile_answers(), which fills in defaults.

QuestionType = Literal["choice", "multi", "number", "boolean", "text"]
AskAt = Literal["onboarding", "later"]


@dataclass(frozen=True)
class ProfileQuestion:
    """One question about how a business operates. `ask_at="onboarding"`
    questions are shown while setting up; "later" ones keep their default
    until the data shows they matter (or the owner opens settings)."""

    key: str
    label: str
    help: str = ""
    type: QuestionType = "choice"
    options: tuple[tuple[str, str], ...] = ()
    default: str | float | bool | tuple[str, ...] | None = None
    required: bool = False
    ask_at: AskAt = "later"

    def __post_init__(self) -> None:
        if self.type in ("choice", "multi") and not self.options:
            raise ValueError(f"Question {self.key!r} needs options")


@dataclass(frozen=True)
class Industry:
    """An industry an owner can pick during onboarding. Several industries
    can share one module (cafés and bars both use the restaurant module).
    `options` narrow or relabel the platform questions for this industry:
    {"channels": (("in_person", "Dine-in"), ...)}."""

    key: str
    label: str
    description: str
    module_key: str
    # Words the interface uses for this business: an "item" is a menu item,
    # a product or a service; a "location" is an outlet, a shop or a branch.
    terms: tuple[tuple[str, str], ...] = ()
    options: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()
    order: int = 100
    # A generic picture for the picker: food, shop, truck, tools, bed,
    # factory or other. The interface maps it to an icon.
    icon: str = "other"


DEFAULT_TERMS: dict[str, str] = {
    "item": "product",
    "items": "products",
    "location": "location",
    "locations": "locations",
}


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


# The module every industry without its own module uses.
FALLBACK_MODULE = "general"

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


def module_industries(module: IndustryModule) -> tuple[Industry, ...]:
    return tuple(getattr(module, "industries", ()) or ())


def module_questions(module: IndustryModule) -> tuple[ProfileQuestion, ...]:
    """The module's own profile questions (optional hook)."""
    hook = getattr(module, "profile_questions", None)
    return tuple(hook()) if callable(hook) else ()


def industries() -> list[Industry]:
    """Every industry an owner can pick, in display order."""
    found = [i for m in _registry.values() for i in module_industries(m)]
    return sorted(found, key=lambda i: (i.order, i.label))


def get_industry(key: str) -> Industry | None:
    return next((i for i in industries() if i.key == key), None)


def module_for_industry(key: str) -> IndustryModule:
    """The module that reads data for an industry. Unknown or blank
    industries use the general module, so any business can upload."""
    industry = get_industry(key)
    if industry is not None and industry.module_key in _registry:
        return _registry[industry.module_key]
    if FALLBACK_MODULE in _registry:
        return _registry[FALLBACK_MODULE]
    return all_modules()[0]


SINGLE_LOCATION_NOTE = "have no location and are counted at your one location"


def adapt_tables(
    tables: tuple[TableSpec, ...], answers: dict[str, object]
) -> tuple[TableSpec, ...]:
    """The tables as they apply to one business. A single-location business
    doesn't need a location column, so location references stop being
    required and blanks are counted at its one location."""
    if answers.get("locations") != "one":
        return tables
    location_tables = {t.key for t in tables if t.locations}
    if not location_tables:
        return tables

    def relax(spec: FieldSpec) -> FieldSpec:
        if spec.references.partition(".")[0] not in location_tables:
            return spec
        return replace(spec, required=False, blank_note=spec.blank_note or SINGLE_LOCATION_NOTE)

    return tuple(
        t if t.locations else replace(t, fields=tuple(relax(f) for f in t.fields)) for t in tables
    )


@dataclass(frozen=True)
class ProfiledModule:
    """A module seen through one business's profile answers. It implements
    IndustryModule, so platform code uses it like the module itself; every
    other attribute (processing hooks, questions) passes through."""

    module: IndustryModule
    answers: tuple[tuple[str, object], ...]
    industry: str = ""

    @property
    def key(self) -> str:
        return self.module.key

    @property
    def name(self) -> str:
        return self.module.name

    @property
    def version(self) -> str:
        return self.module.version

    def dataset_tables(self) -> tuple[TableSpec, ...]:
        return adapt_tables(self.module.dataset_tables(), dict(self.answers))

    def __getattr__(self, attr: str) -> object:
        return getattr(self.module, attr)
