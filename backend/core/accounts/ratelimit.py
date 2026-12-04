"""Fixed-window rate limits and login lockout, kept in the shared cache.

Identifiers (emails, IPs) are hashed before they become cache keys, so Redis
never holds personal data in clear.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest


@dataclass(frozen=True)
class Rule:
    name: str
    limit: int
    window_seconds: int


# Per-IP limits are generous because several people can share one address
# (an office, a mobile carrier). Per-account limits are the tight ones.
LOGIN_PER_IP = Rule("login-ip", 30, 15 * 60)
REGISTER_PER_IP = Rule("register-ip", 10, 60 * 60)
RESET_PER_IP = Rule("reset-ip", 10, 60 * 60)
RESET_PER_EMAIL = Rule("reset-email", 3, 60 * 60)
RESEND_PER_USER = Rule("resend-user", 3, 60 * 60)
VERIFY_PER_IP = Rule("verify-ip", 30, 15 * 60)
SETTINGS_PER_USER = Rule("settings-user", 10, 60 * 60)
CREATE_BUSINESS_PER_USER = Rule("create-business-user", 10, 60 * 60)
INVITES_PER_BUSINESS = Rule("invites-business", 30, 60 * 60)
# Across all of a user's businesses, so creating many businesses doesn't
# multiply how many invitation emails one account can send.
INVITES_PER_USER = Rule("invites-user", 50, 60 * 60)
LOGIN_FAILURES = Rule("login-fail", 0, 15 * 60)  # limit comes from settings


class RateLimited(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__("rate limited")
        self.retry_after = retry_after


def _key(rule_name: str, ident: str) -> str:
    return f"rl:{rule_name}:{hashlib.sha256(ident.encode()).hexdigest()[:32]}"


def client_ip(request: HttpRequest) -> str:
    """The caller's IP. Trusts X-Forwarded-For only as far as TRUSTED_PROXY_HOPS
    proxies we run ourselves; the left-most entries are client-controlled."""
    remote = str(request.META.get("REMOTE_ADDR", ""))
    hops = settings.TRUSTED_PROXY_HOPS
    forwarded = str(request.META.get("HTTP_X_FORWARDED_FOR", ""))
    if hops <= 0 or not forwarded:
        return remote
    addresses = [a.strip() for a in forwarded.split(",") if a.strip()]
    if not addresses:
        return remote
    return str(addresses[-min(hops, len(addresses))])


def hit(rule: Rule, ident: str) -> None:
    """Count one attempt; raise RateLimited once the window's limit is passed."""
    key = _key(rule.name, ident)
    cache.add(key, 0, rule.window_seconds)
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, rule.window_seconds)
        count = 1
    if count > rule.limit:
        raise RateLimited(rule.window_seconds)


# --- Login lockout -----------------------------------------------------------


def check_not_locked(email: str) -> None:
    if cache.get(_key("lock", email)):
        raise RateLimited(settings.LOGIN_LOCKOUT_SECONDS)


def record_login_failure(email: str) -> bool:
    """Count a failed password for this email (existing or not, so lockouts
    don't reveal which emails have accounts). Returns True when this failure
    triggers a lockout."""
    key = _key(LOGIN_FAILURES.name, email)
    cache.add(key, 0, LOGIN_FAILURES.window_seconds)
    try:
        failures = cache.incr(key)
    except ValueError:
        cache.set(key, 1, LOGIN_FAILURES.window_seconds)
        failures = 1
    if failures >= settings.LOGIN_FAILURES_BEFORE_LOCKOUT:
        cache.set(_key("lock", email), 1, settings.LOGIN_LOCKOUT_SECONDS)
        cache.delete(key)
        return True
    return False


def clear_login_failures(email: str, *, unlock: bool = False) -> None:
    cache.delete(_key(LOGIN_FAILURES.name, email))
    if unlock:
        cache.delete(_key("lock", email))


def email_quota_available() -> bool:
    """Global hourly email budget (see EMAIL_HOURLY_LIMIT)."""
    try:
        hit(Rule("email-global", settings.EMAIL_HOURLY_LIMIT, 60 * 60), "all")
    except RateLimited:
        return False
    return True
