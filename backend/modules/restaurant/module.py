"""Restaurant Intelligence: the first industry module (PRD section 4)."""

from __future__ import annotations

from dataclasses import dataclass

from modules.base import FieldSpec, TableSpec


def f(key: str, label: str, *synonyms: str, required: bool = False) -> FieldSpec:
    return FieldSpec(key=key, label=label, required=required, synonyms=synonyms)


# Tables and the column names restaurants commonly use for each field. Used
# in M3 to guess which sheet is which table; M4 (#28) adds types and
# relationships for validation.
TABLES: tuple[TableSpec, ...] = (
    TableSpec(
        "outlets",
        "Outlets",
        "Branches or locations",
        ("outlets", "branches", "locations", "stores", "sites"),
        (
            f("outlet_id", "Outlet ID", "branch_id", "location_id", "store_id", required=True),
            f("outlet_name", "Outlet name", "branch_name", "location_name", "store_name"),
            f("city", "City", "town", "area"),
            f("opened_date", "Opened date", "open_date", "opening_date"),
        ),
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
            f("category", "Category", "menu_category", "item_category", "group"),
            f("unit_price", "Selling price", "price", "selling_price", "menu_price", required=True),
            f("unit_cost", "Unit cost", "cost", "cost_price", "food_cost"),
            f("status", "Status", "active", "availability"),
        ),
    ),
    TableSpec(
        "customers",
        "Customers",
        "People who order",
        ("customers", "clients", "guests", "members"),
        (
            f("customer_id", "Customer ID", "client_id", "guest_id", "member_id", required=True),
            f("customer_name", "Customer name", "name", "client_name", "guest_name"),
            f("phone", "Phone", "phone_number", "mobile", "telephone"),
            f("signup_date", "Sign-up date", "join_date", "registered", "created"),
            f("home_outlet_id", "Home outlet", "outlet_id", "branch_id"),
            f("acquisition_channel", "Acquisition channel", "source", "channel"),
        ),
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
            ),
            f("outlet_id", "Outlet ID", "branch_id", "location_id", "store_id", required=True),
            f("customer_id", "Customer ID", "client_id", "guest_id"),
            f("channel", "Channel", "order_type", "sales_channel", "order_channel"),
            f("order_status", "Status", "status", "state"),
            f("payment_method", "Payment method", "payment_type", "tender", "payment"),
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
            ),
        ),
    ),
    TableSpec(
        "order_items",
        "Order items",
        "The products on each order",
        ("order_items", "order_lines", "line_items", "sales_items", "order_details"),
        (
            f("order_item_id", "Line ID", "line_id", "order_line_id", "item_line_id"),
            f("order_id", "Order ID", "transaction_id", "receipt_no", required=True),
            f("product_id", "Product ID", "item_code", "item_id", "sku", required=True),
            f("quantity", "Quantity", "qty", "units", "count", required=True),
            f("unit_price", "Unit price", "price", "selling_price"),
            f("discount", "Discount", "discount_amount"),
            f("line_total", "Line total", "amount", "total", "line_amount"),
        ),
    ),
    TableSpec(
        "expenses",
        "Expenses",
        "Operating costs such as rent, salaries and utilities",
        ("expenses", "costs", "overheads", "opex", "spend"),
        (
            f("expense_id", "Expense ID", "id", "voucher_no"),
            f("expense_date", "Date", "date", "paid_date", "transaction_date", required=True),
            f("outlet_id", "Outlet ID", "branch_id", "location_id"),
            f("expense_category", "Category", "category", "type", "expense_type", required=True),
            f("description", "Description", "details", "narration", "memo"),
            f("amount", "Amount", "cost", "value", "total", required=True),
            f("payment_method", "Payment method", "payment_type"),
        ),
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
            ),
            f(
                "ingredient_name",
                "Ingredient name",
                "name",
                "material_name",
                "item_name",
                required=True,
            ),
            f("unit", "Unit", "uom", "unit_of_measure"),
            f("standard_cost", "Standard cost", "unit_cost", "cost"),
        ),
    ),
    TableSpec(
        "recipes",
        "Recipes",
        "How much of each ingredient goes into a product",
        ("recipes", "bill_of_materials", "bom", "recipe_lines"),
        (
            f("recipe_line_id", "Recipe line ID", "line_id", "id"),
            f("product_id", "Product ID", "item_code", "menu_item_id", required=True),
            f("ingredient_id", "Ingredient ID", "material_id", required=True),
            f(
                "quantity_per_serving",
                "Quantity per serving",
                "quantity",
                "qty",
                "qty_per_portion",
                required=True,
            ),
        ),
    ),
    TableSpec(
        "purchases",
        "Purchases",
        "Stock bought from suppliers",
        ("purchases", "procurement", "supplies", "purchase_orders", "buying"),
        (
            f("purchase_id", "Purchase ID", "po_number", "invoice_no", "id"),
            f("purchase_date", "Date", "date", "invoice_date", required=True),
            f("outlet_id", "Outlet ID", "branch_id", "location_id"),
            f("supplier", "Supplier", "vendor", "supplier_name"),
            f("ingredient_id", "Ingredient ID", "material_id", "item_id", required=True),
            f("quantity", "Quantity", "qty", required=True),
            f("unit", "Unit", "uom"),
            f("unit_cost", "Unit cost", "price", "cost"),
            f("total_cost", "Total cost", "amount", "total", "value"),
        ),
    ),
    TableSpec(
        "stock_movements",
        "Stock movements",
        "Stock in, out, waste and transfers",
        ("stock_movements", "movements", "stock_moves", "inventory_movements", "stock_log"),
        (
            f("movement_id", "Movement ID", "id", "reference_id"),
            f("movement_date", "Date", "date", required=True),
            f("outlet_id", "Outlet ID", "branch_id", "location_id"),
            f("ingredient_id", "Ingredient ID", "material_id", "item_id", required=True),
            f("movement_type", "Movement type", "type", "reason", required=True),
            f("quantity", "Quantity", "qty", required=True),
            f("reference", "Reference", "ref", "notes"),
        ),
    ),
    TableSpec(
        "inventory",
        "Inventory counts",
        "Stock on hand at a point in time",
        ("inventory", "stock", "stock_count", "stock_take", "stocktake", "inventory_count"),
        (
            f("snapshot_date", "Count date", "date", "count_date", "stock_date", required=True),
            f("outlet_id", "Outlet ID", "branch_id", "location_id"),
            f("ingredient_id", "Ingredient ID", "material_id", "item_id", required=True),
            f("system_quantity", "System quantity", "expected_quantity", "book_quantity"),
            f("counted_quantity", "Counted quantity", "actual_quantity", "physical_count"),
            f("unit", "Unit", "uom"),
            f("reorder_level", "Reorder level", "min_stock", "par_level"),
        ),
    ),
)


@dataclass(frozen=True)
class RestaurantModule:
    key: str = "restaurant"
    name: str = "Restaurant Intelligence"
    version: str = "0.1.0"

    def dataset_tables(self) -> tuple[TableSpec, ...]:
        return TABLES


module = RestaurantModule()
