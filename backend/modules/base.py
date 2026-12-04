"""The contract every industry module implements, and the registry."""

from typing import Protocol, runtime_checkable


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
