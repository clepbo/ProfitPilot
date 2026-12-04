import uuid
from urllib.parse import parse_qs, urlparse

import pytest

from core import storage

A = uuid.UUID("11111111-1111-1111-1111-111111111111")
B = uuid.UUID("22222222-2222-2222-2222-222222222222")


def test_keys_live_under_the_business_prefix() -> None:
    assert storage.business_key(A, "uploads", "file.xlsx") == f"businesses/{A}/uploads/file.xlsx"


@pytest.mark.parametrize("part", ["..", ".", "a/b", "", "x\\y", "a b"])
def test_unsafe_key_parts_are_refused(part: str) -> None:
    with pytest.raises(storage.StorageKeyError):
        storage.business_key(A, part)


def test_signed_url_is_short_lived_and_scoped() -> None:
    key = storage.business_key(A, "exports", "report.pdf")
    url = storage.signed_download_url(A, key, filename='Q1 "report".pdf')
    query = parse_qs(urlparse(url).query)
    assert int(query["X-Amz-Expires"][0]) <= 300
    assert f"businesses/{A}/exports/report.pdf" in urlparse(url).path


@pytest.mark.parametrize(
    "key",
    [f"businesses/{B}/exports/report.pdf", f"businesses/{A}/../{B}/x.pdf", "other/x.pdf"],
)
def test_signing_refuses_keys_of_another_business(key: str) -> None:
    with pytest.raises(storage.StorageKeyError):
        storage.signed_download_url(A, key)
