from django.apps import AppConfig


class RestaurantConfig(AppConfig):
    name = "modules.restaurant"
    label = "restaurant"
    verbose_name = "Restaurant Intelligence"

    def ready(self) -> None:
        from modules import base
        from modules.restaurant.module import module

        base.register(module)
