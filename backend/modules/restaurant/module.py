"""Restaurant Intelligence: the first industry module (PRD section 4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from modules import commerce, faq
from modules.base import FieldSpec, Industry, ProfileQuestion, TableSpec
from modules.dashboards import DashboardPage, Widget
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
from modules.restaurant import inventory


def f(key: str, label: str, *synonyms: str, **spec: Any) -> FieldSpec:
    return FieldSpec(key=key, label=label, synonyms=synonyms, **spec)


ID: dict[str, Any] = {"type": "id"}
MONEY: dict[str, Any] = {"type": "number", "min_value": 0}
DRINKS = ("drinks", "drink", "beverages", "beverage", "soft drinks", "soft drink")
OUTLET_REF: dict[str, Any] = {"type": "id", "references": "outlets.outlet_id"}
INGREDIENT_REF: dict[str, Any] = {"type": "id", "references": "ingredients.ingredient_id"}


# Tables, the column names restaurants commonly use for each field (M3 uses
# them to guess which sheet is which table), and the types, required fields
# and relationships that validation checks (M4, issue #28).
TABLES: tuple[TableSpec, ...] = (
    TableSpec(
        "outlets",
        "Outlets",
        "Branches or locations",
        ("outlets", "branches", "locations", "stores", "sites"),
        (
            f(
                "outlet_id",
                "Outlet ID",
                "branch_id",
                "location_id",
                "store_id",
                required=True,
                **ID,
            ),
            f("outlet_name", "Outlet name", "branch_name", "location_name", "store_name"),
            f("city", "City", "town", "area"),
            f("opened_date", "Opened date", "open_date", "opening_date", type="date"),
        ),
        unique=("outlet_id",),
        locations=True,
    ),
    TableSpec(
        "products",
        "Products",
        "Menu items and their prices",
        ("products", "menu", "menu_items", "items", "dishes"),
        (
            f(
                "product_id",
                "Product ID",
                "item_code",
                "item_id",
                "sku",
                "menu_item_id",
                required=True,
                **ID,
            ),
            f(
                "product_name",
                "Product name",
                "item_name",
                "item",
                "dish",
                "menu_item",
                required=True,
            ),
            f(
                "category",
                "Category",
                "menu_category",
                "item_category",
                "group",
                type="category",
                equivalents=(DRINKS,),
            ),
            f(
                "unit_price",
                "Selling price",
                "price",
                "selling_price",
                "menu_price",
                required=True,
                **MONEY,
            ),
            f(
                "unit_cost",
                "Unit cost",
                "cost",
                "cost_price",
                "food_cost",
                blank_warning=(
                    "No unit cost, so profit for this product can't be calculated. "
                    "Without cost data for at least 95% of revenue, profit figures are "
                    "shown as unavailable."
                ),
                **MONEY,
            ),
            f("status", "Status", "active", "availability", type="category"),
        ),
        required=True,
        unique=("product_id",),
    ),
    TableSpec(
        "customers",
        "Customers",
        "People who order",
        ("customers", "clients", "guests", "members"),
        (
            f(
                "customer_id",
                "Customer ID",
                "client_id",
                "guest_id",
                "member_id",
                required=True,
                **ID,
            ),
            f("customer_name", "Customer name", "name", "client_name", "guest_name"),
            f("phone", "Phone", "phone_number", "mobile", "telephone"),
            f("signup_date", "Sign-up date", "join_date", "registered", "created", type="date"),
            f(
                "home_outlet_id",
                "Home outlet",
                "outlet_id",
                "branch_id",
                reference_severity="warning",
                **OUTLET_REF,
            ),
            f(
                "acquisition_channel",
                "Acquisition channel",
                "source",
                "channel",
                type="category",
            ),
        ),
        unique=("customer_id",),
    ),
    TableSpec(
        "orders",
        "Orders",
        "One row per order or receipt",
        ("orders", "sales", "transactions", "receipts", "tickets", "bills"),
        (
            f(
                "order_id",
                "Order ID",
                "transaction_id",
                "receipt_no",
                "receipt_id",
                "ticket_id",
                "bill_no",
                required=True,
                **ID,
            ),
            f(
                "order_datetime",
                "Order date and time",
                "order_date",
                "transaction_date",
                "date",
                "datetime",
                "sale_date",
                "timestamp",
                required=True,
                type="datetime",
            ),
            f(
                "outlet_id",
                "Outlet ID",
                "branch_id",
                "location_id",
                "store_id",
                required=True,
                **OUTLET_REF,
            ),
            f(
                "customer_id",
                "Customer ID",
                "client_id",
                "guest_id",
                type="id",
                references="customers.customer_id",
                reference_severity="warning",
                blank_note="have no customer ID and are counted as anonymous walk-ins",
            ),
            f(
                "channel",
                "Channel",
                "order_type",
                "sales_channel",
                "order_channel",
                type="category",
            ),
            f("order_status", "Status", "status", "state", type="category"),
            f(
                "payment_method",
                "Payment method",
                "payment_type",
                "tender",
                "payment",
                type="category",
            ),
            f(
                "order_total",
                "Order total",
                "sales_amount",
                "total",
                "amount",
                "net_sales",
                "gross_sales",
                "total_amount",
                required=True,
                **MONEY,
            ),
        ),
        required=True,
        unique=("order_id",),
        measure="order_total",
        slices=("outlet_id", "order_datetime"),
    ),
    TableSpec(
        "order_items",
        "Order items",
        "The products on each order",
        ("order_items", "order_lines", "line_items", "sales_items", "order_details"),
        (
            f("order_item_id", "Line ID", "line_id", "order_line_id", "item_line_id", **ID),
            f(
                "order_id",
                "Order ID",
                "transaction_id",
                "receipt_no",
                required=True,
                type="id",
                references="orders.order_id",
            ),
            f(
                "product_id",
                "Product ID",
                "item_code",
                "item_id",
                "sku",
                required=True,
                type="id",
                references="products.product_id",
            ),
            f(
                "quantity",
                "Quantity",
                "qty",
                "units",
                "count",
                required=True,
                type="number",
                positive=True,
            ),
            f("unit_price", "Unit price", "price", "selling_price", **MONEY),
            f("discount", "Discount", "discount_amount", **MONEY),
            f("line_total", "Line total", "amount", "total", "line_amount", **MONEY),
        ),
        required=True,
        unique=("order_item_id",),
    ),
    TableSpec(
        "expenses",
        "Expenses",
        "Operating costs such as rent, salaries and utilities",
        ("expenses", "costs", "overheads", "opex", "spend"),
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
            f("outlet_id", "Outlet ID", "branch_id", "location_id", **OUTLET_REF),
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
    ),
    TableSpec(
        "ingredients",
        "Ingredients",
        "Raw materials used in recipes",
        ("ingredients", "raw_materials", "stock_items", "materials"),
        (
            f(
                "ingredient_id",
                "Ingredient ID",
                "material_id",
                "stock_item_id",
                "sku",
                required=True,
                **ID,
            ),
            f(
                "ingredient_name",
                "Ingredient name",
                "name",
                "material_name",
                "item_name",
                required=True,
            ),
            f("unit", "Unit", "uom", "unit_of_measure", type="category"),
            f("standard_cost", "Standard cost", "unit_cost", "cost", **MONEY),
        ),
        unique=("ingredient_id",),
    ),
    TableSpec(
        "recipes",
        "Recipes",
        "How much of each ingredient goes into a product",
        ("recipes", "bill_of_materials", "bom", "recipe_lines"),
        (
            f("recipe_line_id", "Recipe ID", "line_id", "id", "recipe_id", **ID),
            f(
                "product_id",
                "Product ID",
                "item_code",
                "menu_item_id",
                required=True,
                type="id",
                references="products.product_id",
            ),
            f("ingredient_id", "Ingredient ID", "material_id", required=True, **INGREDIENT_REF),
            f(
                "quantity_per_serving",
                "Quantity per serving",
                "quantity",
                "qty",
                "qty_per_portion",
                required=True,
                type="number",
                positive=True,
            ),
        ),
        # A recipe ID is shared by its lines, so a line is a product + ingredient.
        unique=("product_id", "ingredient_id"),
    ),
    TableSpec(
        "purchases",
        "Purchases",
        "Stock bought from suppliers",
        ("purchases", "procurement", "supplies", "purchase_orders", "buying"),
        (
            f("purchase_id", "Purchase ID", "po_number", "invoice_no", "id", **ID),
            f("purchase_date", "Date", "date", "invoice_date", required=True, type="date"),
            f("outlet_id", "Outlet ID", "branch_id", "location_id", **OUTLET_REF),
            f("supplier", "Supplier", "vendor", "supplier_name"),
            f(
                "ingredient_id",
                "Ingredient ID",
                "material_id",
                "item_id",
                required=True,
                **INGREDIENT_REF,
            ),
            f("quantity", "Quantity", "qty", required=True, type="number", positive=True),
            f("unit", "Unit", "uom", type="category"),
            f("unit_cost", "Unit cost", "price", "cost", **MONEY),
            f("total_cost", "Total cost", "amount", "total", "value", **MONEY),
        ),
        unique=("purchase_id",),
    ),
    TableSpec(
        "stock_movements",
        "Stock movements",
        "Stock in, out, waste and transfers",
        ("stock_movements", "movements", "stock_moves", "inventory_movements", "stock_log"),
        (
            f("movement_id", "Movement ID", "id", "reference_id", **ID),
            f("movement_date", "Date", "date", required=True, type="date"),
            f("outlet_id", "Outlet ID", "branch_id", "location_id", **OUTLET_REF),
            f(
                "ingredient_id",
                "Ingredient ID",
                "material_id",
                "item_id",
                required=True,
                **INGREDIENT_REF,
            ),
            f(
                "movement_type",
                "Movement type",
                "type",
                "reason",
                required=True,
                type="category",
            ),
            # Negative for stock going out, so any number is allowed.
            f("quantity", "Quantity", "qty", required=True, type="number"),
            f("reference", "Reference", "ref", "notes"),
        ),
        unique=("movement_id",),
    ),
    TableSpec(
        "inventory",
        "Inventory counts",
        "Stock on hand at a point in time",
        ("inventory", "stock", "stock_count", "stock_take", "stocktake", "inventory_count"),
        (
            f(
                "snapshot_date",
                "Count date",
                "date",
                "count_date",
                "stock_date",
                required=True,
                type="date",
            ),
            f("outlet_id", "Outlet ID", "branch_id", "location_id", **OUTLET_REF),
            f(
                "ingredient_id",
                "Ingredient ID",
                "material_id",
                "item_id",
                required=True,
                **INGREDIENT_REF,
            ),
            f(
                "system_quantity",
                "System quantity",
                "expected_quantity",
                "book_quantity",
                type="number",
            ),
            f(
                "counted_quantity",
                "Counted quantity",
                "actual_quantity",
                "physical_count",
                type="number",
                min_value=0,
                blank_warning=(
                    "No counted quantity, so the stock discrepancy for this item can't be "
                    "calculated."
                ),
            ),
            f("unit", "Unit", "uom", type="category"),
            f("reorder_level", "Reorder level", "min_stock", "par_level", **MONEY),
        ),
        unique=("snapshot_date", "outlet_id", "ingredient_id"),
    ),
)


INDUSTRIES: tuple[Industry, ...] = (
    Industry(
        "restaurant",
        "Restaurant, café or food",
        "Restaurant, café, bar, fast food, catering",
        "restaurant",
        terms=(
            ("item", "menu item"),
            ("items", "menu items"),
            ("location", "outlet"),
            ("locations", "outlets"),
        ),
        options=(
            (
                "channels",
                (
                    ("in_person", "Dine-in"),
                    ("delivery", "Takeaway or delivery"),
                    ("online", "Online orders"),
                    ("b2b", "Catering and events"),
                ),
            ),
            (
                "cost_types",
                (
                    ("stock", "Ingredients"),
                    ("staff", "Staff"),
                    ("rent", "Rent"),
                    ("utilities", "Gas and power"),
                    ("delivery", "Delivery"),
                    ("marketing", "Marketing"),
                ),
            ),
        ),
        order=10,
        icon="food",
    ),
)


QUESTIONS: tuple[ProfileQuestion, ...] = (
    ProfileQuestion(
        "cost_source",
        "How should we work out what each dish costs you?",
        help="Used for gross profit. Pick recipes if your menu costs are out of date.",
        type="choice",
        options=(
            ("auto", "Use the menu cost, or the recipe when there's no cost"),
            ("products", "Only the cost on the menu"),
            ("recipes", "Only the recipes and ingredient prices"),
        ),
        default="auto",
    ),
    *commerce.TAX_QUESTIONS,
)

STOCK_PAGE = DashboardPage(
    "stock",
    "Stock",
    "stock",
    "inventory",
    (
        Widget("kpi", "inventory.purchases", span=3),
        Widget("kpi", "inventory.stock_used", span=3),
        Widget("kpi", "inventory.waste", span=3),
        Widget("kpi", "inventory.low_stock", span=3),
        Widget("columns", "inventory.purchase_trend", "Stock bought over time", span=7),
        Widget("ranking", "inventory.suppliers", "Spend by supplier", "amount", span=5),
        Widget("table", "inventory.low_stock", "Running low", span=12),
        Widget("table", "inventory.usage", "What was used and wasted", "waste_value", span=12),
        Widget("table", "inventory.differences", "Counts that didn't match", "value", span=12),
    ),
)

SCHEMA = commerce.CommerceSchema(words=commerce.Words(product="menu item", products="menu items"))


def unit_costs(dataset: Dataset, ctx: ProcessContext) -> dict[str, float] | None:
    """What one serving of each dish costs. The owner can say where costs
    come from ("cost_source"); by default a product's own unit cost wins and
    its recipe fills the gaps."""
    source = ctx.answer("cost_source", "auto")
    recipes = inventory.recipe_costs(dataset)
    if source == "recipes":
        return recipes
    products = dataset.get("products")
    own = {
        str(r.get("product_id")).strip(): float(r["unit_cost"])
        for r in (products.rows if products is not None else ())
        if isinstance(r.get("unit_cost"), int | float) and r.get("product_id") is not None
    }
    if source == "products":
        return own
    return {**recipes, **own}


@dataclass(frozen=True)
class RestaurantModule:
    key: str = "restaurant"
    name: str = "Restaurant Intelligence"
    # 0.3.0: processing and metrics (M5).
    version: str = "0.3.0"
    industries: tuple[Industry, ...] = INDUSTRIES

    def dataset_tables(self) -> tuple[TableSpec, ...]:
        return TABLES

    def profile_questions(self) -> tuple[ProfileQuestion, ...]:
        return QUESTIONS

    def process(self, dataset: Dataset, ctx: ProcessContext) -> ProcessOutput:
        costs = unit_costs(dataset, ctx)
        facts, meta = commerce.process(dataset, ctx, SCHEMA, unit_costs=costs)
        facts.update(inventory.process(dataset))
        meta["cost_source"] = ctx.answer("cost_source", "auto")
        return ProcessOutput(facts=facts, meta=meta)

    def report(self, facts: FactReader, query: ReportQuery, ctx: ProcessContext) -> list[Section]:
        return [*commerce.sections(facts, query, ctx, SCHEMA), inventory.section(facts, query, ctx)]

    def filter_options(self, facts: FactReader, ctx: ProcessContext) -> list[FilterOption]:
        return commerce.filter_options(facts, SCHEMA, ctx)

    def metric_definitions(self) -> dict[str, str]:
        return {**commerce.definitions(SCHEMA), **inventory.DEFINITIONS}

    def faq(self, sections: list[Section], query: ReportQuery, ctx: ProcessContext) -> list[Faq]:
        words = commerce.with_terms(SCHEMA, ctx).words
        return faq.build((*faq.COMMERCE_ASKERS, *inventory.FAQ_ASKERS), sections, query, ctx, words)

    def dashboards(self, ctx: ProcessContext) -> list[DashboardPage]:
        pages = commerce.dashboard_pages(SCHEMA, ctx, items_title="Menu")
        return [*pages, STOCK_PAGE]


module = RestaurantModule()
