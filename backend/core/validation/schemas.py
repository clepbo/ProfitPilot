from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from ninja import Schema
from pydantic import Field

from core.uploads.schemas import JobOut


class SheetMappingIn(Schema):
    file_id: uuid.UUID
    sheet: str = Field(max_length=255)
    table: str | None = Field(default=None, max_length=64)
    columns: dict[str, str | None] = Field(default_factory=dict, max_length=500)


class MappingIn(Schema):
    sheets: list[SheetMappingIn] = Field(max_length=1000)


class MappingOut(Schema):
    can_edit: bool
    recognised: bool
    tables: list[dict[str, Any]]
    sheets: list[dict[str, Any]]
    entries: list[dict[str, Any]]
    problems: list[dict[str, Any]]
    # After a data check: per sheet, rows needing correction and warnings.
    checks: list[dict[str, Any]] = Field(default_factory=list)


class ValidationOut(Schema):
    stage: str
    run_id: uuid.UUID | None
    job: JobOut | None
    can_retry: bool
    summary: dict[str, Any] | None
    created_at: datetime | None
    finished_at: datetime | None
    confirmed_at: datetime | None
    confirmed_by_name: str
    exclude_error_rows: bool
    decisions: dict[str, Any]


class IssueOut(Schema):
    id: int
    table: str
    sheet: str
    row: int | None
    column: str
    field: str
    severity: str
    code: str
    message: str
    suggestion: str
    value: str


class IssuePageOut(Schema):
    issues: list[IssueOut]
    total: int
    page: int
    pages: int


class ConfirmIn(Schema):
    exclude_error_rows: bool = False
    # Category groups (summary["category_groups"][].id) to treat as one.
    merge_categories: list[str] = Field(default_factory=list, max_length=200)
