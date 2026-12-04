"""Accounts API, mounted at /api/auth.

Responses never reveal whether an email has an account: registration and
password reset answer the same way either way, and failed sign-ins share one
message. Every state-changing endpoint is CSRF-protected and rate limited.
"""

from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.middleware.csrf import get_token
from django.utils import timezone
from ninja import Router, Status
from ninja.errors import HttpError

from core.accounts import emails, ratelimit, tokens
from core.accounts.schemas import (
    ChangeEmailIn,
    ChangePasswordIn,
    CsrfOut,
    EmailIn,
    LoginIn,
    MessageOut,
    PasswordConfirmIn,
    RegisterIn,
    ResetConfirmIn,
    TokenIn,
    UserOut,
)
from core.accounts.security import enforce_csrf, signed_in, verified_user
from core.models import User
from core.workspaces import audit, tenancy

router = Router(tags=["auth"])
security_log = logging.getLogger("profitpilot.security")

Purpose = tokens.Purpose
INVALID_LINK = "This link is invalid or has expired. Please request a new one."


def _log(event: str, request: HttpRequest, user: User | None = None) -> None:
    security_log.info(
        "%s user=%s ip=%s", event, user.pk if user else "-", ratelimit.client_ip(request)
    )


def _check_password_rules(password: str, user: User) -> None:
    try:
        validate_password(password, user=user)
    except ValidationError as exc:
        raise HttpError(400, " ".join(exc.messages)) from exc


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.pk,
        email=user.email,
        full_name=user.full_name,
        email_verified=user.email_verified,
        deletion_requested_at=user.deletion_requested_at,
    )


def _send_verification(user: User) -> None:
    raw = tokens.issue(user, Purpose.VERIFY_EMAIL)
    emails.send(
        user.email,
        "verify_email",
        {
            "name": user.full_name,
            "link": emails.frontend_link("/verify-email", fragment={"token": raw}),
            "ttl_hours": settings.EMAIL_VERIFICATION_TTL_HOURS,
        },
    )


def _send_password_changed(user: User) -> None:
    emails.send(user.email, "password_changed", {"link": emails.frontend_link("/forgot-password")})


def _require_current_password(request: HttpRequest, user: User, password: str) -> None:
    ratelimit.check_not_locked(user.email)
    if not user.check_password(password):
        # Counts toward the same lockout as sign-in, so a hijacked session
        # cannot be used to guess the password.
        ratelimit.record_login_failure(user.email)
        _log("settings.wrong_password", request, user)
        raise HttpError(400, "Your current password is incorrect.")


# --- CSRF ---------------------------------------------------------------------


@router.get("/csrf", response=CsrfOut, auth=None)
def csrf(request: HttpRequest) -> CsrfOut:
    """Sets the CSRF cookie and returns the token to send as X-CSRFToken."""
    return CsrfOut(csrf_token=get_token(request))


# --- Registration and verification --------------------------------------------


@router.post("/register", response={202: MessageOut}, auth=None)
def register(request: HttpRequest, payload: RegisterIn) -> Status[MessageOut]:
    enforce_csrf(request)
    ratelimit.hit(ratelimit.REGISTER_PER_IP, ratelimit.client_ip(request))
    # Password rules are checked first and the same way for every email, so
    # the response never hints whether an account exists.
    candidate = User(email=payload.email, full_name=payload.full_name)
    _check_password_rules(payload.password, candidate)

    existing = User.objects.filter(email=payload.email).first()
    if existing is None:
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    payload.email, payload.password, full_name=payload.full_name
                )
        except IntegrityError:
            existing = User.objects.filter(email=payload.email).first()
        else:
            _send_verification(user)
            _log("register", request, user)
    if existing is not None:
        make_password(payload.password)  # same work as creating an account
        emails.send(
            existing.email,
            "already_registered",
            {"link": emails.frontend_link("/forgot-password")},
        )
        _log("register.existing_email", request, existing)
    return Status(202, MessageOut(detail="Check your email for a link to confirm your address."))


@router.post("/verify-email", response=MessageOut, auth=None)
def verify_email(request: HttpRequest, payload: TokenIn) -> MessageOut:
    """Confirms a sign-up address or a new address from an email change."""
    enforce_csrf(request)
    ratelimit.hit(ratelimit.VERIFY_PER_IP, ratelimit.client_ip(request))
    pending = tokens.peek(payload.token, [Purpose.VERIFY_EMAIL, Purpose.CHANGE_EMAIL])
    if pending is None:
        raise HttpError(400, INVALID_LINK)
    if pending.purpose == Purpose.CHANGE_EMAIL and (
        User.objects.filter(email=pending.new_email).exclude(pk=pending.user_id).exists()
    ):
        raise HttpError(400, "That email address is already in use.")

    with transaction.atomic():
        token = tokens.consume(payload.token, [pending.purpose])
        if token is None:
            raise HttpError(400, INVALID_LINK)
        user = token.user
        now = timezone.now()
        if token.purpose == Purpose.VERIFY_EMAIL:
            if user.email_verified_at is None:
                user.email_verified_at = now
                user.save(update_fields=["email_verified_at"])
            _log("email.verified", request, user)
            return MessageOut(detail="Your email is confirmed. You can now sign in.")

        old_email = user.email
        user.email = token.new_email
        user.email_verified_at = now
        try:
            user.save(update_fields=["email", "email_verified_at"])
        except IntegrityError as exc:
            raise HttpError(400, "That email address is already in use.") from exc
        # Reset links sent to the old address must stop working.
        tokens.invalidate(user, [Purpose.RESET_PASSWORD, Purpose.CHANGE_EMAIL])
    emails.send(old_email, "email_changed", {"new_email": user.email})
    _log("email.changed", request, user)
    return MessageOut(detail="Your new email is confirmed. Use it next time you sign in.")


@router.post("/verify-email/resend", response={202: MessageOut}, auth=signed_in)
def resend_verification(request: HttpRequest) -> Status[MessageOut]:
    user: User = request.auth  # type: ignore[attr-defined]
    if user.email_verified:
        return Status(202, MessageOut(detail="Your email is already confirmed."))
    ratelimit.hit(ratelimit.RESEND_PER_USER, str(user.pk))
    _send_verification(user)
    return Status(202, MessageOut(detail="We sent a new confirmation link."))


# --- Sign in and out ----------------------------------------------------------


@router.post("/login", response=UserOut, auth=None)
def login_view(request: HttpRequest, payload: LoginIn) -> UserOut:
    enforce_csrf(request)
    ratelimit.hit(ratelimit.LOGIN_PER_IP, ratelimit.client_ip(request))
    ratelimit.check_not_locked(payload.email)

    user: Any = authenticate(request, username=payload.email, password=payload.password)
    if user is None:
        if ratelimit.record_login_failure(payload.email):
            locked = User.objects.filter(email=payload.email, is_active=True).first()
            if locked is not None:
                emails.send(
                    locked.email,
                    "account_locked",
                    {
                        "minutes": settings.LOGIN_LOCKOUT_SECONDS // 60,
                        "link": emails.frontend_link("/forgot-password"),
                    },
                )
            _log("login.locked", request, locked)
        _log("login.failed", request)
        raise HttpError(401, "Email or password is incorrect.")

    ratelimit.clear_login_failures(payload.email)
    # login() rotates the session key and the CSRF token (no session fixation).
    login(request, user)
    _log("login", request, user)
    with tenancy.scope(user_id=user.pk):
        audit.record(audit.Action.LOGIN, actor_id=user.pk)
    return _user_out(user)


@router.post("/logout", response={204: None}, auth=signed_in)
def logout_view(request: HttpRequest) -> Status[None]:
    user: User = request.auth  # type: ignore[attr-defined]
    # Deletes the server-side session, so a copied cookie stops working.
    logout(request)
    _log("logout", request, user)
    with tenancy.scope(user_id=user.pk):
        audit.record(audit.Action.LOGOUT, actor_id=user.pk)
    return Status(204, None)


@router.get("/me", response=UserOut, auth=signed_in)
def me(request: HttpRequest) -> UserOut:
    return _user_out(request.auth)  # type: ignore[attr-defined]


# --- Password reset -------------------------------------------------------------


@router.post("/password-reset", response={202: MessageOut}, auth=None)
def password_reset(request: HttpRequest, payload: EmailIn) -> Status[MessageOut]:
    enforce_csrf(request)
    ratelimit.hit(ratelimit.RESET_PER_IP, ratelimit.client_ip(request))
    ratelimit.hit(ratelimit.RESET_PER_EMAIL, payload.email)
    user = User.objects.filter(email=payload.email, is_active=True).first()
    if user is not None:
        raw = tokens.issue(user, Purpose.RESET_PASSWORD)
        emails.send(
            user.email,
            "password_reset",
            {
                "link": emails.frontend_link("/reset-password", fragment={"token": raw}),
                "ttl_minutes": settings.PASSWORD_RESET_TTL_MINUTES,
            },
        )
        _log("password_reset.requested", request, user)
    return Status(
        202,
        MessageOut(detail="If an account uses that email, we sent a link to reset the password."),
    )


@router.post("/password-reset/confirm", response=MessageOut, auth=None)
def password_reset_confirm(request: HttpRequest, payload: ResetConfirmIn) -> MessageOut:
    enforce_csrf(request)
    ratelimit.hit(ratelimit.VERIFY_PER_IP, ratelimit.client_ip(request))
    pending = tokens.peek(payload.token, [Purpose.RESET_PASSWORD])
    if pending is None or not pending.user.is_active:
        raise HttpError(400, INVALID_LINK)
    # Validate before spending the link, so a weak password doesn't burn it.
    _check_password_rules(payload.password, pending.user)

    with transaction.atomic():
        token = tokens.consume(payload.token, [Purpose.RESET_PASSWORD])
        if token is None:
            raise HttpError(400, INVALID_LINK)
        user = token.user
        user.set_password(payload.password)
        # The link proved the user controls this inbox.
        if user.email_verified_at is None:
            user.email_verified_at = timezone.now()
        # A new password hash invalidates every existing session of this user.
        user.save(update_fields=["password", "email_verified_at"])
    # A pending email change could have been started by someone who had the
    # old password; it must not survive the reset.
    tokens.invalidate(user, [Purpose.RESET_PASSWORD, Purpose.CHANGE_EMAIL])
    ratelimit.clear_login_failures(user.email, unlock=True)
    _send_password_changed(user)
    _log("password_reset.completed", request, user)
    return MessageOut(detail="Your password was changed. You can now sign in.")


# --- Account settings ---------------------------------------------------------


@router.post("/account/password", response=MessageOut, auth=verified_user)
def change_password(request: HttpRequest, payload: ChangePasswordIn) -> MessageOut:
    user: User = request.auth  # type: ignore[attr-defined]
    ratelimit.hit(ratelimit.SETTINGS_PER_USER, str(user.pk))
    _require_current_password(request, user, payload.current_password)
    _check_password_rules(payload.new_password, user)
    user.set_password(payload.new_password)
    user.save(update_fields=["password"])
    # Keep this session; every other session is signed out by the new hash.
    update_session_auth_hash(request, user)
    tokens.invalidate(user, [Purpose.RESET_PASSWORD, Purpose.CHANGE_EMAIL])
    _send_password_changed(user)
    _log("password.changed", request, user)
    return MessageOut(detail="Your password was changed. Other devices were signed out.")


@router.post("/account/email", response={202: MessageOut}, auth=verified_user)
def change_email(request: HttpRequest, payload: ChangeEmailIn) -> Status[MessageOut]:
    user: User = request.auth  # type: ignore[attr-defined]
    ratelimit.hit(ratelimit.SETTINGS_PER_USER, str(user.pk))
    _require_current_password(request, user, payload.current_password)
    if payload.new_email == user.email:
        raise HttpError(400, "That is already your email address.")
    # If another account owns the address, nothing is sent, but the answer is
    # the same, so this can't be used to discover who has an account.
    if not User.objects.filter(email=payload.new_email).exists():
        raw = tokens.issue(user, Purpose.CHANGE_EMAIL, new_email=payload.new_email)
        emails.send(
            payload.new_email,
            "change_email",
            {
                "link": emails.frontend_link("/verify-email", fragment={"token": raw}),
                "ttl_hours": settings.EMAIL_CHANGE_TTL_HOURS,
            },
        )
    _log("email.change_requested", request, user)
    return Status(
        202,
        MessageOut(
            detail="Check your new inbox for a confirmation link. "
            "Your email changes once you open it."
        ),
    )


@router.post("/account/deletion", response={202: MessageOut}, auth=verified_user)
def request_deletion(request: HttpRequest, payload: PasswordConfirmIn) -> Status[MessageOut]:
    user: User = request.auth  # type: ignore[attr-defined]
    ratelimit.hit(ratelimit.SETTINGS_PER_USER, str(user.pk))
    _require_current_password(request, user, payload.current_password)
    if user.deletion_requested_at is None:
        user.deletion_requested_at = timezone.now()
        user.save(update_fields=["deletion_requested_at"])
        emails.send(user.email, "deletion_requested", {})
        _log("account.deletion_requested", request, user)
    return Status(
        202,
        MessageOut(detail="We received your request. Your account will be deleted within 30 days."),
    )
