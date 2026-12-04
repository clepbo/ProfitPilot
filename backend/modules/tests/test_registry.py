from dataclasses import dataclass

import pytest

from modules import base


def test_restaurant_module_is_registered() -> None:
    restaurant = base.get("restaurant")
    assert restaurant.name == "Restaurant Intelligence"
    assert restaurant in base.all_modules()


def test_register_rejects_objects_missing_the_contract() -> None:
    with pytest.raises(TypeError):
        base.register(object())  # type: ignore[arg-type]


def test_register_rejects_duplicate_keys() -> None:
    @dataclass(frozen=True)
    class Impostor:
        key: str = "restaurant"
        name: str = "Fake"
        version: str = "9"

        def dataset_tables(self) -> tuple[base.TableSpec, ...]:
            return ()

    with pytest.raises(ValueError, match="already registered"):
        base.register(Impostor())
