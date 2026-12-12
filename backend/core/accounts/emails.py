"""Transactional email: verification, password reset, invites and notices.

Each email has three templates in core/templates/emails/: <name>_subject.txt,
<name>.txt and <name>.html. Django templates escape HTML by default, and the
subject is flattened to one line so no header can be injected.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlencode

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from core.accounts import ratelimit

logger = logging.getLogger("profitpilot.security")

TEMPLATES = frozenset(
    {
        "verify_email",
        "already_registered",
        "password_reset",
        "password_changed",
        "change_email",
        "email_changed",
        "account_locked",
        "deletion_requested",
        "invite",
    }
)


def frontend_link(path: str, *, fragment: dict[str, str] | None = None) -> str:
    """A link into the web app. Secrets go in the #fragment, which browsers
    never send to any server, so tokens stay out of access logs and
    Referer headers."""
    suffix = f"#{urlencode(fragment)}" if fragment else ""
    return f"{settings.FRONTEND_URL}{path}{suffix}"


def _single_line(value: str) -> str:
    return " ".join(value.replace("\r", " ").replace("\n", " ").split())


def render(template: str, context: dict[str, Any]) -> tuple[str, str, str]:
    if template not in TEMPLATES:
        raise ValueError(f"Unknown email template {template!r}")
    ctx = {"product_name": "ProfitPilot", "frontend_url": settings.FRONTEND_URL, **context}
    subject = _single_line(render_to_string(f"emails/{template}_subject.txt", ctx))
    text = render_to_string(f"emails/{template}.txt", ctx)
    html = render_to_string(f"emails/{template}.html", ctx)
    return subject, text, html


def deliver(to: str, subject: str, text: str, html: str) -> None:
    message = EmailMultiAlternatives(
        subject=_single_line(subject),
        body=text,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to],
    )
    message.attach_alternative(html, "text/html")
    message.send(fail_silently=False)


def send(to: str, template: str, context: dict[str, Any]) -> bool:
    """Render and send one email, inline or through the worker.

    A failed inline send is logged and swallowed: the caller's action (sign-up,
    reset request, ...) has already happened, the person can ask for the email
    again, and a 500 here would also reveal which addresses exist. The global
    hourly cap protects the provider quota from abuse.

    Returns True when the email was handed to the provider (or queued for the
    worker), False when it was not, so a caller can offer another way."""
    if not ratelimit.email_quota_available():
        logger.error("email not sent: EMAIL_HOURLY_LIMIT reached (template=%s)", template)
        return False
    subject, text, html = render(template, context)
    if settings.EMAIL_DELIVERY == "celery":
        from core.tasks import send_email

        send_email.delay(to, subject, text, html)
        return True
    try:
        deliver(to, subject, text, html)
    except Exception:
        # The recipient is left out of the log on purpose (personal data).
        logger.exception("email not sent: delivery failed (template=%s)", template)
        return False
    return True
