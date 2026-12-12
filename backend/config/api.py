"""Root API. Each platform area and industry module adds its own router here."""

import logging

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from ninja import NinjaAPI

from core.accounts.api import router as accounts_router
from core.accounts.ratelimit import RateLimited, client_ip
from core.api import router as core_router
from core.processing.api import router as processing_router
from core.uploads.api import router as uploads_router
from core.validation.api import router as validation_router
from core.validation.editor_api import router as editor_router
from core.workspaces.api import router as workspaces_router

api = NinjaAPI(
    title="ProfitPilot API",
    version="0.1.0",
    # Interactive docs are only exposed outside production.
    docs_url="/docs" if settings.API_DOCS_ENABLED else None,
)
api.add_router("/", core_router)
api.add_router("/auth", accounts_router)
api.add_router("/", workspaces_router)
api.add_router("/", uploads_router)
api.add_router("/", validation_router)
api.add_router("/", editor_router)
api.add_router("/", processing_router)


security_log = logging.getLogger("profitpilot.security")


@api.exception_handler(RateLimited)
def rate_limited(request: HttpRequest, exc: RateLimited) -> HttpResponse:
    security_log.warning("rate_limited path=%s ip=%s", request.path, client_ip(request))
    response = api.create_response(
        request,
        {"detail": "Too many attempts. Please wait a few minutes and try again."},
        status=429,
    )
    response["Retry-After"] = str(exc.retry_after)
    return response
