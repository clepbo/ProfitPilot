"""Restaurant Intelligence: the first industry module (PRD section 4)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RestaurantModule:
    key: str = "restaurant"
    name: str = "Restaurant Intelligence"
    version: str = "0.1.0"


module = RestaurantModule()
