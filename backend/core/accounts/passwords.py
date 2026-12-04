"""Breached-password check against Have I Been Pwned's range API.

Uses k-anonymity: only the first five hex characters of the password's SHA-1
hash are sent; the API returns every suffix with that prefix and the match is
done here. The password itself never leaves the server.
"""

from __future__ import annotations

import hashlib
import logging
import urllib.request
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError

logger = logging.getLogger("profitpilot.security")

RANGE_URL = "https://api.pwnedpasswords.com/range/"
TIMEOUT_SECONDS = 3


def breach_count(password: str) -> int | None:
    """How often the password appears in known breaches, or None if the
    service could not be reached."""
    digest = hashlib.sha1(password.encode(), usedforsecurity=False).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    request = urllib.request.Request(  # noqa: S310 - fixed https URL
        RANGE_URL + prefix,
        headers={"Add-Padding": "true", "User-Agent": "ProfitPilot-password-check"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            body = response.read().decode()
    except OSError:
        logger.warning("breached-password check unavailable; password accepted unchecked")
        return None
    for line in body.splitlines():
        candidate, _, count = line.partition(":")
        if candidate.strip() == suffix:
            # Padding entries have a count of 0 and are not real matches.
            return int(count or 0)
    return 0


class BreachedPasswordValidator:
    """Django password validator. Fails open (accepts the password, logs a
    warning) if the service is down, so an outage cannot block every sign-up;
    the other validators still apply."""

    def validate(self, password: str, user: Any = None) -> None:
        if not settings.PWNED_PASSWORDS_ENABLED:
            return
        if (breach_count(password) or 0) > 0:
            raise ValidationError(
                "This password has appeared in a data breach. Please choose a different one.",
                code="password_breached",
            )

    def get_help_text(self) -> str:
        return "Your password must not appear in known data breaches."
