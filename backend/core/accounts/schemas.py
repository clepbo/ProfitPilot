from __future__ import annotations

import re
import uuid
from datetime import datetime

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from ninja import Schema
from pydantic import Field, field_validator

from core.models import normalize_email

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# Upper bound on password length: stops multi-megabyte inputs reaching the
# hasher, while allowing long passphrases.
PASSWORD_MAX = 256


def _clean_email(value: str) -> str:
    value = normalize_email(value)
    try:
        validate_email(value)
    except ValidationError as exc:
        raise ValueError("Enter a valid email address.") from exc
    return value


class EmailIn(Schema):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        return _clean_email(value)


class RegisterIn(EmailIn):
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)
    full_name: str = Field(default="", max_length=150)

    @field_validator("full_name")
    @classmethod
    def _name(cls, value: str) -> str:
        # Any script is fine (Ọlá, José, 陈); only control characters are refused.
        if _CONTROL.search(value):
            raise ValueError("Name contains invalid characters.")
        return value.strip()


class LoginIn(EmailIn):
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)


class TokenIn(Schema):
    token: str = Field(min_length=1, max_length=128)


class ResetConfirmIn(TokenIn):
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)


class ChangePasswordIn(Schema):
    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX)
    new_password: str = Field(min_length=1, max_length=PASSWORD_MAX)


class ChangeEmailIn(Schema):
    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX)
    new_email: str = Field(max_length=254)

    @field_validator("new_email")
    @classmethod
    def _email(cls, value: str) -> str:
        return _clean_email(value)


class PasswordConfirmIn(Schema):
    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX)


class UserOut(Schema):
    id: uuid.UUID
    email: str
    full_name: str
    email_verified: bool
    deletion_requested_at: datetime | None


class MessageOut(Schema):
    detail: str


class CsrfOut(Schema):
    csrf_token: str
