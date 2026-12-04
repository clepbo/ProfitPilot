from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from ninja import Schema
from pydantic import Field


class FileStartIn(Schema):
    name: str = Field(min_length=1, max_length=1000)
    size: int = Field(gt=0, le=10 * 1024 * 1024 * 1024)
    # Set to replace an existing file of the same upload once this one arrives.
    replaces: uuid.UUID | None = None


class JobOut(Schema):
    id: uuid.UUID
    status: str
    progress: int
    step: str
    error: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class SheetSummaryOut(Schema):
    name: str
    hidden: bool
    row_count: int
    column_count: int
    detected_table: str | None
    detected_label: str | None
    detected_level: str | None


class FileOut(Schema):
    id: uuid.UUID
    name: str
    kind: str
    size_bytes: int
    status: str
    error: str
    created_at: datetime
    uploaded_at: datetime | None
    inspected_at: datetime | None
    replaces: uuid.UUID | None
    can_retry: bool
    job: JobOut | None
    sheets: list[SheetSummaryOut]


class SignedUploadOut(Schema):
    method: str
    url: str
    headers: dict[str, str]
    expires_in: int


class FileStartOut(Schema):
    file: FileOut
    upload: SignedUploadOut


class StorageOut(Schema):
    used_bytes: int
    limit_bytes: int
    max_file_bytes: int
    max_files_per_upload: int


class UploadOut(Schema):
    id: uuid.UUID
    module_key: str
    stage: str
    editable: bool
    created_at: datetime
    updated_at: datetime
    created_by_name: str
    file_count: int
    total_bytes: int
    files: list[FileOut]


class UploadDetailOut(UploadOut):
    storage: StorageOut


class UploadListOut(Schema):
    uploads: list[UploadOut]
    storage: StorageOut


class InspectionOut(Schema):
    file: FileOut
    inspection: dict[str, Any] | None
