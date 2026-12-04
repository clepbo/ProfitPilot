"""Root API. Each platform area and industry module adds its own router here."""

from django.conf import settings
from ninja import NinjaAPI

from core.api import router as core_router

api = NinjaAPI(
    title="ProfitPilot API",
    version="0.1.0",
    # Interactive docs are only exposed outside production.
    docs_url="/docs" if settings.API_DOCS_ENABLED else None,
)
api.add_router("/", core_router)
