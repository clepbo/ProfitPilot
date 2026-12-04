"""Helpers for upload tests: an in-memory S3 (moto) and the browser's side
of an upload (start, PUT the bytes, complete)."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import boto3
import pytest
from django.test import Client
from moto import mock_aws

from core.tests.workspace_helpers import call

FIXTURES = Path(__file__).resolve().parents[2] / "modules" / "restaurant" / "tests" / "fixtures"
BUCKET = "pp-test-bucket"


@pytest.fixture
def s3(settings: Any) -> Iterator[Any]:
    settings.STORAGE_ENDPOINT_URL = None
    settings.STORAGE_PUBLIC_ENDPOINT_URL = None
    settings.STORAGE_REGION = "us-east-1"
    settings.STORAGE_BUCKET = BUCKET
    settings.STORAGE_ACCESS_KEY_ID = "test"
    settings.STORAGE_SECRET_ACCESS_KEY = "test"
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield client


def keys(s3: Any) -> list[str]:
    return [o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])]


Capture = Callable[..., Any]


def start(
    client: Client, bid: str, uid: str, name: str, size: int, replaces: str | None = None
) -> Any:
    body: dict[str, Any] = {"name": name, "size": size}
    if replaces:
        body["replaces"] = replaces
    return call(client, "POST", f"/b/{bid}/uploads/{uid}/files", body)


def put_and_complete(
    client: Client,
    s3: Any,
    capture: Capture,
    bid: str,
    uid: str,
    name: str,
    data: bytes,
    replaces: str | None = None,
) -> tuple[str, Any]:
    """Do what the browser does. Returns (file id, complete response)."""
    started = start(client, bid, uid, name, len(data), replaces)
    assert started.status_code == 201, started.content
    file_id = started.json()["file"]["id"]
    key = next(k for k in keys_for(started) if k)
    s3.put_object(Bucket=BUCKET, Key=key, Body=data)
    with capture(execute=True):
        done = call(client, "POST", f"/b/{bid}/uploads/{uid}/files/{file_id}/complete")
    return file_id, done


def keys_for(started: Any) -> list[str]:
    from urllib.parse import unquote, urlparse

    url = started.json()["upload"]["url"]
    path = unquote(urlparse(url).path).lstrip("/")
    return [path.removeprefix(f"{BUCKET}/")]


def new_upload(client: Client, bid: str) -> str:
    response = call(client, "POST", f"/b/{bid}/uploads")
    assert response.status_code == 201, response.content
    return str(response.json()["id"])


def fixture_bytes(name: str = "restaurant_sample_clean.xlsx") -> bytes:
    return (FIXTURES / name).read_bytes()


def xlsx_bytes(rows: list[list[Any]], title: str = "Sheet1") -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = title
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def rezip(data: bytes, extra: dict[str, bytes], replace: dict[str, bytes] | None = None) -> bytes:
    """Copy a workbook's zip, replacing or adding parts."""
    replace = replace or {}
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as src,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst,
    ):
        for info in src.infolist():
            dst.writestr(info.filename, replace.get(info.filename, src.read(info.filename)))
        for name, content in extra.items():
            dst.writestr(name, content)
    return out.getvalue()
