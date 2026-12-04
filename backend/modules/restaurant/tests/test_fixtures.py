"""
The synthetic sample workbooks are the test oracle for upload, validation and
processing work in M3 to M5. These tests guard that they stay in the repo and
readable. They contain no real customer data.
"""

from pathlib import Path

import pytest
from openpyxl import load_workbook

FIXTURES = Path(__file__).parent / "fixtures"

RESTAURANT_TABLES = {
    "orders",
    "order_items",
    "products",
    "customers",
    "outlets",
    "expenses",
    "purchases",
    "inventory",
    "stock_movements",
    "recipes",
}


def _sheet_names(name: str) -> set[str]:
    workbook = load_workbook(FIXTURES / name, read_only=True)
    try:
        return {sheet.lower() for sheet in workbook.sheetnames}
    finally:
        workbook.close()


@pytest.mark.parametrize("name", ["restaurant_sample_clean.xlsx", "restaurant_sample_messy.xlsx"])
def test_fixture_workbook_opens(name: str) -> None:
    assert _sheet_names(name), f"{name} has no sheets"


def test_clean_workbook_covers_every_restaurant_table() -> None:
    sheets = _sheet_names("restaurant_sample_clean.xlsx")
    missing = {t for t in RESTAURANT_TABLES if not any(t in s for s in sheets)}
    assert not missing, f"clean workbook is missing tables: {sorted(missing)}"


def test_messy_workbook_documents_its_problems() -> None:
    assert any("readme" in s for s in _sheet_names("restaurant_sample_messy.xlsx"))
