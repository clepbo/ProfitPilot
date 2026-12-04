"""The contract every industry module implements, and the registry."""

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class FieldSpec:
    """One column a module's table expects. `synonyms` are other headers that
    businesses commonly use for it (e.g. "Transaction_Date" for "order_datetime")."""

    key: str
    label: str
    required: bool = False
    synonyms: tuple[str, ...] = ()


@dataclass(frozen=True)
class TableSpec:
    """One table of a module's dataset, e.g. "orders". `synonyms` are sheet or
    file names that usually hold it."""

    key: str
    label: str
    description: str = ""
    synonyms: tuple[str, ...] = ()
    fields: tuple[FieldSpec, ...] = field(default_factory=tuple)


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
        The platform uses them to guess which sheet holds which table."""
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
