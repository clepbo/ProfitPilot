from __future__ import annotations

from unittest import mock

import pytest
from django.core import mail

from core.accounts import emails
from core.accounts.ratelimit import client_ip

CONTEXT = {
    "link": "https://app.example.com/x?token=abc",
    "name": "Ada",
    "ttl_hours": 24,
    "ttl_minutes": 30,
    "minutes": 15,
    "new_email": "n@example.com",
    "inviter_name": "Ada",
    "business_name": "Acme",
    "ttl_days": 7,
}


@pytest.mark.parametrize("template", sorted(emails.TEMPLATES))
def test_every_template_renders_text_and_html(template: str) -> None:
    subject, text, html = emails.render(template, CONTEXT)
    assert subject and "\n" not in subject
    assert text.strip()
    assert html.lstrip().startswith("<!doctype html>")


def test_html_is_escaped_and_subject_cannot_inject_headers() -> None:
    subject, _text, html = emails.render(
        "invite",
        {**CONTEXT, "business_name": "<script>x</script>\r\nBcc: evil@example.com"},
    )
    assert "<script>" not in html
    assert "\n" not in subject and "\r" not in subject


def test_unknown_template_refused() -> None:
    with pytest.raises(ValueError):
        emails.render("../../secrets", {})


def test_links_use_configured_frontend_url(settings: object) -> None:
    settings.FRONTEND_URL = "https://app.example.com"  # type: ignore[attr-defined]
    assert emails.frontend_link("/verify-email", fragment={"token": "a b"}) == (
        "https://app.example.com/verify-email#token=a+b"
    )


def test_celery_delivery(settings: object) -> None:
    settings.EMAIL_DELIVERY = "celery"  # type: ignore[attr-defined]
    emails.send("a@example.com", "deletion_requested", {})
    assert mail.outbox[0].to == ["a@example.com"]
    assert "<!doctype html>" in str(mail.outbox[0].message())


def test_failed_inline_delivery_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    with (
        mock.patch("core.accounts.emails.EmailMultiAlternatives.send", side_effect=TimeoutError),
        caplog.at_level("ERROR", logger="profitpilot.security"),
    ):
        emails.send("a@example.com", "deletion_requested", {})
    assert "delivery failed" in caplog.text
    assert "a@example.com" not in caplog.text


def test_client_ip_trusts_only_configured_proxies(rf: object, settings: object) -> None:
    request = rf.get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 1.1.1.1, 2.2.2.2", REMOTE_ADDR="9.9.9.9")  # type: ignore[attr-defined]
    settings.TRUSTED_PROXY_HOPS = 0  # type: ignore[attr-defined]
    assert client_ip(request) == "9.9.9.9"
    settings.TRUSTED_PROXY_HOPS = 2  # type: ignore[attr-defined]
    assert client_ip(request) == "1.1.1.1"
