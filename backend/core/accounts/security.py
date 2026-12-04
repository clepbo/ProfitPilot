"""Authentication classes and CSRF enforcement for the API.

Django Ninja exempts its views from Django's CSRF middleware and only checks
CSRF for cookie-authenticated operations. Anonymous state-changing endpoints
(login, register, reset) call `enforce_csrf` themselves, which blocks login
CSRF and cross-site form posts.
"""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest
from ninja.errors import HttpError
from ninja.security import SessionAuth
from ninja.utils import check_csrf


def enforce_csrf(request: HttpRequest) -> None:
    if check_csrf(request) is not None:
        raise HttpError(403, "Your session expired. Refresh the page and try again.")


class SignedIn(SessionAuth):
    """Any signed-in, active user. CSRF is checked by the base class for
    state-changing methods."""

    def authenticate(self, request: HttpRequest, key: str | None) -> Any:
        user = request.user
        if user.is_authenticated and user.is_active:
            return user
        return None


class VerifiedUser(SignedIn):
    """Signed in and email verified. Required for anything inside a
    workspace and for account settings."""

    def authenticate(self, request: HttpRequest, key: str | None) -> Any:
        user = super().authenticate(request, key)
        if user is None:
            return None
        if not user.email_verified:
            raise HttpError(403, "Please verify your email address first.")
        return user


signed_in = SignedIn()
verified_user = VerifiedUser()
