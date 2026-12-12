"""Report exports (issues #52-#54) and the questions answered at the end of
each report. Every role that may view reports may export them; another
business's report can't be reached (also covered for every endpoint by
test_isolation.py)."""

from __future__ import annotations

import io
import json
import uuid
from typing import Any

import pytest
from openpyxl import load_workbook

from core.exports import common, pdf, xlsx
from core.models import AuditEvent
from core.tests.processing_helpers import make_run
from core.tests.test_processing import _ready
from core.tests.workspace_helpers import call, invite_and_join, owner_with_business
from core.workspaces import tenancy

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner() -> tuple[Any, dict[str, Any]]:
    _, client, business = owner_with_business(name="Mama Put Kitchen")
    return client, business


def _sheet_text(book: Any) -> str:
    return " ".join(
        str(c.value) for ws in book.worksheets for row in ws.iter_rows() for c in row if c.value
    )


def test_report_ends_with_questions_answered_from_its_own_numbers(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, bid, _ = _ready(owner, s3, django_capture_on_commit_callbacks, settings)
    report = call(client, "GET", f"/b/{bid}/reports/latest").json()
    faq = {q["key"]: q for q in report["faq"]}
    sections = {s["key"]: s for s in report["sections"]}
    revenue = next(m for m in sections["sales"]["metrics"] if m["key"] == "revenue")["value"]
    assert faq["sales_total"]["question"] == "How much did I sell in November 2026?"
    assert common.fmt(revenue, "money", "NGN", True) in faq["sales_total"]["answer"]
    # The messy file lacks costs for some dishes: profit is not guessed.
    assert faq["profit"]["answer"].startswith("We can't tell yet.")
    assert "95%" in faq["profit"]["answer"]
    assert "missing_costs" in faq
    best = next(t for t in sections["products"]["tables"] if t["key"] == "best")["rows"][0]
    assert faq["best_seller"]["answer"].startswith(best["label"])
    assert faq["best_seller"]["question"] == "What is my best-selling menu item?"
    # Restaurant questions come from its module.
    assert {"waste", "low_stock"} <= set(faq)
    assert all(q["topic"] in sections for q in report["faq"])


def test_pdf_and_excel_exports(
    owner: Any, s3: Any, settings: Any, django_capture_on_commit_callbacks: Any
) -> None:
    client, bid, _ = _ready(owner, s3, django_capture_on_commit_callbacks, settings)
    url = f"/b/{bid}/reports/latest/export"

    response = call(client, "GET", f"{url}?period=month&anchor=2026-11-01")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    assert response["Content-Disposition"] == (
        'attachment; filename="Mama-Put-Kitchen-November-2026.pdf"'
    )
    assert response["Cache-Control"] == "no-store"
    assert response.content.startswith(b"%PDF")

    response = call(client, "GET", f"{url}?format=xlsx&period=quarter&anchor=2026-11-01")
    assert response.status_code == 200
    assert response["Content-Disposition"].endswith('Mama-Put-Kitchen-Q4-2026.xlsx"')
    book = load_workbook(io.BytesIO(response.content))
    names = book.sheetnames
    assert names[:2] == ["Summary", "Questions"]
    assert {"Sales", "Menu items", "Customers"} <= set(names)
    assert names[-1] == "How it's worked out"
    summary = book["Summary"]
    assert summary["A1"].value == "Mama Put Kitchen"
    assert "Q4 2026" in summary["A2"].value
    # Numbers stay numbers, so owners can work with them.
    sales = book["Sales"]
    values = [c.value for row in sales.iter_rows(min_row=5, max_row=6) for c in row]
    assert any(isinstance(v, float | int) and v > 1_000_000 for v in values)
    assert sales._charts  # type: ignore[attr-defined]  # native Excel charts

    with tenancy.scope(business_id=uuid.UUID(bid)):
        events = list(
            AuditEvent.objects.filter(action="report.exported").values_list("data", flat=True)
        )
    assert sorted(e["format"] for e in events) == ["pdf", "xlsx"]

    assert call(client, "GET", f"{url}?format=docx").status_code == 422


def test_every_role_can_export_and_outsiders_cannot() -> None:
    _, client, business = owner_with_business()
    bid = business["id"]
    run = make_run(bid)
    _, viewer = invite_and_join(client, bid, "viewer@example.com", "viewer")
    assert call(viewer, "GET", f"/b/{bid}/reports/latest/export").status_code == 200
    ok = call(viewer, "GET", f"/b/{bid}/reports/{run.id}/export?format=xlsx")
    assert ok.status_code == 200
    _, outsider, _ = owner_with_business("other@example.com", "Other Ltd")
    assert call(outsider, "GET", f"/b/{bid}/reports/latest/export").status_code == 404
    assert call(outsider, "GET", f"/b/{bid}/reports/{run.id}/export").status_code == 404


def test_no_report_yet_has_nothing_to_export() -> None:
    _, client, business = owner_with_business()
    response = call(client, "GET", f"/b/{business['id']}/reports/latest/export")
    assert response.status_code == 404


def _hostile_report() -> dict[str, Any]:
    """A report whose names come from a hostile file."""
    evil = '=HYPERLINK("http://evil.test","click")'
    return {
        "run": {
            "id": "r",
            "upload_id": "u",
            "module": "general",
            "module_name": "General",
            "module_version": "1",
            "finished_at": "2026-12-01T00:00:00",
            "data_start": "2026-11-01",
            "data_end": "2026-11-30",
            "dataset_id": "d",
        },
        "currency": "XYZ",
        "period": {"kind": "month", "start": "2026-11-01", "end": "2026-11-30", "label": "Nov"},
        "previous": None,
        "filters": {},
        "filter_options": [],
        "coverage": {"label": "Orders", "rows_left_out": 0, "undated_rows_left_out": 0},
        "notes": ["<b>bold</b> & <font>"],
        "sections": [
            {
                "key": "products",
                "title": "Products",
                "verdict": f"{evil} sold most <script>",
                "tone": "good",
                "missing": "",
                "metrics": [
                    {
                        "key": "x",
                        "label": "<i>x</i>",
                        "value": 1.0,
                        "unit": "money",
                        "previous": None,
                        "change": None,
                        "direction": "up_good",
                        "unavailable": "",
                        "note": "",
                    }
                ],
                "tables": [
                    {
                        "key": "best",
                        "title": "Best",
                        "columns": [
                            {"key": "label", "label": "Product", "unit": "text"},
                            {"key": "revenue", "label": "Sales", "unit": "money"},
                            {"key": "share", "label": "Share", "unit": "percent"},
                        ],
                        "rows": [
                            {"label": evil, "revenue": 10.0, "share": 0.5},
                            {"label": "-2+3", "revenue": 10.0, "share": 0.5},
                        ],
                        "note": "",
                    }
                ],
                "series": [],
                "notes": [],
            }
        ],
        "definitions": {},
        "faq": [{"key": "q", "question": "@SUM(A1)?", "answer": evil, "topic": "products"}],
    }


def test_exports_never_run_or_render_text_from_the_data() -> None:
    report = _hostile_report()
    book = load_workbook(io.BytesIO(xlsx.render(report, "+Acme")))
    texts = [
        c.value
        for ws in book.worksheets
        for row in ws.iter_rows()
        for c in row
        if isinstance(c.value, str)
    ]
    assert texts and not any(t.startswith(("=", "+", "-", "@")) for t in texts)
    assert "'=HYPERLINK" in _sheet_text(book)
    assert book["Summary"]["A1"].value == "'+Acme"
    # Markup in names is shown as text, not interpreted (and doesn't break the PDF).
    assert pdf.render(report, "<Acme & Sons>").startswith(b"%PDF")
    json.dumps(report)  # the fixture itself stays plain data
