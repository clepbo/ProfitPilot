from django.apps import AppConfig


class GeneralConfig(AppConfig):
    name = "modules.general"
    label = "general"
    verbose_name = "General business"

    def ready(self) -> None:
        from modules import base
        from modules.general.module import module

        base.register(module)
