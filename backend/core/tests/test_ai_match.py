"""AI-assisted matching: Claude's answer is checked, limited to real keys,
and only fills what our rules left unsure or missing. The API is mocked."""

from __future__ import annotations

from typing import Any
from unittest import mock

from core.validation import ai_match, mapping
from modules.restaurant.module import module as restaurant


def _sheet(name: str, columns: list[str], rows: list[list[Any]]) -> mapping.Sheet:
    return mapping.Sheet(
        file_id="f1",
        file_name="sales.xlsx",
        name=name,
        row_count=len(rows),
        columns=[{"name": c, "type": "text"} for c in columns],
        preview=rows,
        detected=None,
        header_row=1,
    )


SHEETS = [
    _sheet("Sheet1", ["Txn", "When", "Branch", "Paid"], [["R1", "2026-01-02", "OUT-1", 5000]]),
    _sheet("Notes", ["Note"], [["hello"]]),
]


def _answer() -> dict[str, Any]:
    return {
        "sheets": [
            {
                "sheet": 0,
                "table": "orders",
                "columns": [
                    {"column": 0, "field": "order_id"},
                    {"column": 1, "field": "order_datetime"},
                    {"column": 2, "field": "outlet_id"},
                    {"column": 3, "field": "order_id"},  # used twice: dropped
                    {"column": 9, "field": "net_amount"},  # no such column: dropped
                ],
            },
            {"sheet": 1, "table": "", "columns": [{"column": 0, "field": "made_up"}]},
            {"sheet": 7, "table": "orders", "columns": []},  # no such sheet: dropped
        ]
    }


def test_answer_is_limited_to_real_sheets_tables_and_fields() -> None:
    with mock.patch.object(ai_match, "_ask", return_value=_answer()) as ask:
        hint = ai_match.suggest(restaurant, SHEETS, [{}, {}], "upload-1")
        again = ai_match.suggest(restaurant, SHEETS, [{}, {}], "upload-1")
    assert ask.call_count == 1  # cached for the same upload and files
    assert hint == again
    assert hint[0] == {
        "table": "orders",
        "columns": {"Txn": "order_id", "When": "order_datetime", "Branch": "outlet_id"},
    }
    assert hint[1] == {"table": None, "columns": {}}
    assert 7 not in hint


def test_a_failed_call_falls_back_to_our_rules() -> None:
    with mock.patch.object(ai_match, "_ask", return_value=None):
        assert ai_match.suggest(restaurant, SHEETS, [{}, {}], "upload-2") == {}


def test_merge_fills_unsure_sheets_and_keeps_confirmed_ones() -> None:
    entries = mapping.suggest(restaurant, SHEETS, None, {})
    assert entries[0]["table"] is None
    hint = {0: {"table": "orders", "columns": {"Txn": "order_id", "When": "order_datetime"}}}
    merged = ai_match.merge(restaurant, entries, hint)
    assert merged[0]["table"] == "orders" and merged[0]["source"] == "ai"
    assert merged[0]["columns"]["Txn"] == "order_id"

    # A sheet a person confirmed keeps its table; only missing required fields are filled.
    mine = [
        {
            **merged[0],
            "level": "high",
            "source": "current",
            "columns": {"Txn": "order_id", "When": None, "Branch": None, "Paid": None},
        }
    ]
    other = {0: {"table": "orders", "columns": {"When": "order_datetime", "Paid": "order_id"}}}
    kept = ai_match.merge(restaurant, mine, other)
    assert kept[0]["source"] == "current"
    assert kept[0]["columns"] == {
        "Txn": "order_id",
        "When": "order_datetime",
        "Branch": None,
        "Paid": None,
    }
    assert ai_match.merge(restaurant, mine, {0: {"table": "products", "columns": {}}}) == mine


def test_payload_sends_only_names_and_a_few_short_samples() -> None:
    samples = [{"Txn": ["R1", "R2", "R3", "R4"], "Paid": ["x" * 100]}, {}]
    payload = ai_match._payload(restaurant, SHEETS, samples)
    assert '"R4"' not in payload and "x" * 41 not in payload
    assert "sales.xlsx" not in payload  # file names aren't needed
