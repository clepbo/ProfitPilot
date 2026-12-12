"""General business: the module every industry without its own module uses.

It reads the data almost any business keeps: sales, the products or services
it sells, and its expenses. Locations and customers are optional. Field keys
match the shared metrics (sales, product, profit guard) so the same engine
code serves shops, wholesalers, service businesses and anyone else.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from modules import commerce, faq
from modules.base import FieldSpec, Industry, ProfileQuestion, TableSpec
from modules.dashboards import DashboardPage
from modules.processing import (
    Dataset,
    FactReader,
    Faq,
    FilterOption,
    ProcessContext,
    ProcessOutput,
    ReportQuery,
    Section,
)


def f(key: str, label: str, *synonyms: str, **spec: Any) -> FieldSpec:
    return FieldSpec(key=key, label=label, synonyms=synonyms, **spec)


ID: dict[str, Any] = {"type": "id"}
MONEY: dict[str, Any] = {"type": "number", "min_value": 0}
LOCATION_REF: dict[str, Any] = {
    "type": "id",
    "references": "locations.location_id",
    "reference_severity": "warning",
}
ITEM_REF: dict[str, Any] = {
    "type": "id",
    "references": "items.item_id",
    "reference_severity": "warning",
}
LOCATION_SYNONYMS = ("outlet_id", "branch_id", "store_id", "shop_id", "site_id", "branch", "store")

TABLES: tuple[TableSpec, ...] = (
    TableSpec(
        "sales",
        "Sales",
        "One row per sale, receipt or invoice line",
        ("sales", "orders", "transactions", "receipts", "invoices", "bills", "tickets"),
        (
            f(
                "sale_id",
                "Sale or receipt number",
                "order_id",
                "transaction_id",
                "receipt_no",
                "receipt_id",
                "invoice_no",
                "invoice_id",
                "bill_no",
                **ID,
            ),
            f(
                "sale_date",
                "Date",
                "date",
                "order_date",
                "transaction_date",
                "invoice_date",
                "sale_datetime",
                "datetime",
                "timestamp",
                required=True,
                type="datetime",
            ),
            f("location_id", "Location", "location", *LOCATION_SYNONYMS, **LOCATION_REF),
            f("customer_id", "Customer", "customer", "client_id", "client", type="id"),
            f("item_id", "Product or service", "product_id", "sku", "item_code", **ITEM_REF),
            f("item_name", "Product or service name", "product_name", "item", "product", "service"),
            f("quantity", "Quantity", "qty", "units", type="number", min_value=0),
            f(
                "channel",
                "Sales channel",
                "sales_channel",
                "order_type",
                "order_channel",
                "source",
                type="category",
            ),
            f("payment_method", "Payment method", "payment_type", "tender", type="category"),
            f(
                "amount",
                "Sale amount",
                "total",
                "sales_amount",
                "net_sales",
                "gross_sales",
                "total_amount",
                "line_total",
                "revenue",
                "value",
                required=True,
                **MONEY,
            ),
        ),
        required=True,
        measure="amount",
        slices=("location_id", "sale_date"),
    ),
    TableSpec(
        "items",
        "Products and services",
        "What you sell, with prices and costs",
        ("items", "products", "services", "catalogue", "catalog", "price_list", "menu", "stock"),
        (
            f(
                "item_id",
                "Product ID",
                "product_id",
                "sku",
                "item_code",
                "code",
                required=True,
                **ID,
            ),
            f(
                "item_name",
                "Name",
                "product_name",
                "service_name",
                "item",
                "product",
                "name",
                required=True,
            ),
            f("category", "Category", "product_category", "group", "type", type="category"),
            f("unit_price", "Selling price", "price", "selling_price", "rate", **MONEY),
            f(
                "unit_cost",
                "Unit cost",
                "cost",
                "cost_price",
                "purchase_price",
                "buying_price",
                blank_warning=(
                    "No unit cost, so profit for this item can't be calculated. Without "
                    "cost data for at least 95% of revenue, profit figures are shown as "
                    "unavailable."
                ),
                **MONEY,
            ),
        ),
        unique=("item_id",),
    ),
    TableSpec(
        "expenses",
        "Expenses",
        "Running costs such as rent, salaries and utilities",
        ("expenses", "costs", "overheads", "opex", "spend", "spending"),
        (
            f("expense_id", "Expense ID", "id", "voucher_no", **ID),
            f(
                "expense_date",
                "Date",
                "date",
                "paid_date",
                "transaction_date",
                required=True,
                type="date",
            ),
            f("location_id", "Location", "location", *LOCATION_SYNONYMS, **LOCATION_REF),
            f(
                "expense_category",
                "Category",
                "category",
                "type",
                "expense_type",
                required=True,
                type="category",
            ),
            f("description", "Description", "details", "narration", "memo"),
            f("amount", "Amount", "cost", "value", "total", required=True, **MONEY),
            f("payment_method", "Payment method", "payment_type", type="category"),
        ),
        unique=("expense_id",),
        measure="amount",
        slices=("location_id", "expense_date"),
    ),
    TableSpec(
        "locations",
        "Locations",
        "Shops, branches or sites",
        ("locations", "branches", "outlets", "stores", "shops", "sites"),
        (
            f("location_id", "Location ID", *LOCATION_SYNONYMS, required=True, **ID),
            f("location_name", "Name", "branch_name", "store_name", "outlet_name", "name"),
            f("city", "City", "town", "area"),
        ),
        unique=("location_id",),
        locations=True,
    ),
)

SERVICES_TERMS = (
    ("item", "service"),
    ("items", "services"),
    ("location", "branch"),
    ("locations", "branches"),
)

INDUSTRIES: tuple[Industry, ...] = (
    Industry(
        "retail",
        "Shop or retail",
        "Supermarket, pharmacy, fashion, electronics",
        "general",
        terms=(("location", "shop"), ("locations", "shops")),
        order=20,
        icon="shop",
    ),
    Industry(
        "wholesale",
        "Wholesale or distribution",
        "Selling in bulk to shops and other businesses",
        "general",
        terms=(("location", "warehouse"), ("locations", "warehouses")),
        options=(
            (
                "channels",
                (
                    ("b2b", "Orders from shops and businesses"),
                    ("in_person", "Walk-in buyers"),
                    ("delivery", "We deliver"),
                    ("online", "Online"),
                ),
            ),
        ),
        order=30,
        icon="truck",
    ),
    Industry(
        "services",
        "Services",
        "Salon, clinic, repairs, cleaning, agency",
        "general",
        terms=SERVICES_TERMS,
        options=(
            (
                "channels",
                (
                    ("in_person", "At our place"),
                    ("delivery", "At the customer's place"),
                    ("online", "Online or by phone"),
                    ("b2b", "For other businesses"),
                ),
            ),
            (
                "cost_types",
                (
                    ("staff", "Staff"),
                    ("rent", "Rent"),
                    ("stock", "Supplies and materials"),
                    ("utilities", "Power and utilities"),
                    ("delivery", "Transport"),
                    ("marketing", "Marketing"),
                ),
            ),
        ),
        order=40,
        icon="tools",
    ),
    Industry(
        "hospitality",
        "Hotel or guest house",
        "Rooms, short stays, events",
        "general",
        terms=(
            ("item", "service"),
            ("items", "services"),
            ("location", "property"),
            ("locations", "properties"),
        ),
        order=50,
        icon="bed",
    ),
    Industry(
        "manufacturing",
        "Making goods",
        "Bakery, factory, workshop, farm produce",
        "general",
        terms=(("location", "site"), ("locations", "sites")),
        options=(
            (
                "cost_types",
                (
                    ("stock", "Raw materials"),
                    ("staff", "Staff"),
                    ("utilities", "Power and fuel"),
                    ("rent", "Rent"),
                    ("delivery", "Transport"),
                    ("marketing", "Marketing"),
                ),
            ),
        ),
        order=60,
        icon="factory",
    ),
    Industry(
        "other",
        "Something else",
        "Tell us in a few words",
        "general",
        order=90,
        icon="other",
    ),
)


# Where the shared metrics find a general business's data. Each sales row can
# be a whole sale or one line of it (the sale number groups lines), so the
# sales table also gives product figures.
SCHEMA = commerce.CommerceSchema(
    orders="sales",
    order_id="sale_id",
    order_date="sale_date",
    order_total="amount",
    order_status="",
    order_channel="channel",
    order_payment="payment_method",
    order_outlet="location_id",
    order_customer="customer_id",
    items="sales",
    item_product="item_id",
    item_quantity="quantity",
    item_name="item_name",
    products="items",
    product_id="item_id",
    product_name="item_name",
    product_category="category",
    product_price="unit_price",
    product_cost="unit_cost",
    customers="",
    outlets="locations",
    outlet_id="location_id",
    outlet_name="location_name",
    expense_outlet="location_id",
    words=commerce.Words(order="sale", orders="sales", walk_in="unnamed"),
)


# What a business calls the people it sells to, where it isn't "customers".
CUSTOMER_WORDS = {"services": "Clients", "hospitality": "Guests", "wholesale": "Buyers"}


@dataclass(frozen=True)
class GeneralModule:
    key: str = "general"
    name: str = "General business"
    # 0.2.0: processing and metrics (M5).
    version: str = "0.2.0"
    industries: tuple[Industry, ...] = INDUSTRIES

    def dataset_tables(self) -> tuple[TableSpec, ...]:
        return TABLES

    def profile_questions(self) -> tuple[ProfileQuestion, ...]:
        return commerce.TAX_QUESTIONS

    def process(self, dataset: Dataset, ctx: ProcessContext) -> ProcessOutput:
        facts, meta = commerce.process(dataset, ctx, SCHEMA)
        return ProcessOutput(facts=facts, meta=meta)

    def report(self, facts: FactReader, query: ReportQuery, ctx: ProcessContext) -> list[Section]:
        return commerce.sections(facts, query, ctx, SCHEMA)

    def filter_options(self, facts: FactReader, ctx: ProcessContext) -> list[FilterOption]:
        return commerce.filter_options(facts, SCHEMA, ctx)

    def metric_definitions(self) -> dict[str, str]:
        return commerce.definitions(SCHEMA)

    def faq(self, sections: list[Section], query: ReportQuery, ctx: ProcessContext) -> list[Faq]:
        words = commerce.with_terms(SCHEMA, ctx).words
        return faq.build(faq.COMMERCE_ASKERS, sections, query, ctx, words)

    def dashboards(self, ctx: ProcessContext) -> list[DashboardPage]:
        return commerce.dashboard_pages(
            SCHEMA, ctx, customers_title=CUSTOMER_WORDS.get(ctx.industry, "Customers")
        )


module = GeneralModule()
