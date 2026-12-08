import type { IssueGroup, QualitySummary } from "@/lib/api";
import { buildCards, handled, impactText, noun, percent, reason, sliceName } from "./quality";

function group(partial: Partial<IssueGroup>): IssueGroup {
  return {
    table: "orders",
    table_label: "Orders",
    field: "outlet_id",
    field_label: "Outlet ID",
    code: "missing_value",
    severity: "error",
    count: 12,
    stored: 12,
    action: "Fill in the missing outlet ID values.",
    message: "Outlet ID is empty.",
    samples: [],
    ...partial,
  };
}

const summary: QualitySummary = {
  module: "restaurant",
  module_version: "0.2.0",
  totals: { received: 1000, valid: 960, warnings: 20, errors: 20 },
  tables: [
    {
      table: "orders",
      label: "Orders",
      sheets: [],
      received: 900,
      valid: 865,
      warnings: 15,
      errors: 20,
      unmatched_columns: [],
      unmapped_fields: [],
    },
    {
      table: "expenses",
      label: "Expenses",
      sheets: [],
      received: 100,
      valid: 95,
      warnings: 5,
      errors: 0,
      unmatched_columns: ["Approved_By"],
      unmapped_fields: [],
    },
  ],
  missing_tables: [],
  groups: [
    group({}),
    group({
      field: "order_datetime",
      field_label: "Order date and time",
      code: "invalid_date",
      count: 8,
    }),
    group({ field: "", field_label: "", code: "duplicate_row", severity: "warning", count: 15 }),
    group({
      table: "expenses",
      table_label: "Expenses",
      field: "amount",
      field_label: "Amount",
      code: "number_reformatted",
      severity: "warning",
      count: 3,
    }),
    group({
      table: "products",
      table_label: "Products",
      field: "unit_cost",
      field_label: "Unit cost",
      code: "missing_optional",
      severity: "warning",
      count: 4,
      message: "No unit cost, so profit for this product can't be calculated.",
    }),
  ],
  notes: [],
  unchecked: [],
  category_groups: [
    {
      id: "products.category.drink",
      table: "products",
      table_label: "Products",
      field: "category",
      field_label: "Category",
      preferred: "Drinks",
      variants: [
        { text: "drinks", count: 3 },
        { text: "Drinks", count: 2 },
      ],
    },
  ],
};

describe("data check cards", () => {
  it("leads with rows that can't be used, in plain words", () => {
    const { cards } = buildCards(summary);
    expect(cards[0]).toMatchObject({
      kind: "errors",
      title: "20 orders can't be used as they are",
      reasons: ["12 with no outlet ID", "8 with a date we can't read"],
      download: { table: "orders", severity: "error" },
    });
    expect(cards.map((c) => c.kind)).toEqual(["errors", "categories", "warning"]);
    expect(cards[2]).toMatchObject({ title: "4 products have no unit cost" });
  });

  it("reports what was handled instead of asking", () => {
    expect(handled(summary)).toEqual([
      "15 repeated orders counted once",
      "3 amounts typed as text (like “₦350,000”) read as numbers",
      "1 column we don't need ignored (Approved_By)",
    ]);
  });

  it("is ready when nothing needs a look", () => {
    const clean = { ...summary, groups: [], category_groups: [], tables: [] };
    expect(buildCards(clean).cards).toEqual([]);
  });
});

describe("wording helpers", () => {
  it("handles singular, reasons and percentages", () => {
    expect(noun("Orders", 1)).toBe("order");
    expect(noun("Order items", 2)).toBe("order items");
    expect(reason(group({ code: "missing_reference", field_label: "Product ID", count: 4 }))).toBe(
      "4 with an unknown product ID",
    );
    expect(percent(40, 48705)).toBe("less than 0.1%");
    expect(percent(100, 48705)).toBe("0.2%");
    expect(percent(1, 48705)).toBe("less than 0.1%");
    expect(percent(25, 100)).toBe("25%");
  });
});

describe("impactText", () => {
  const impact = {
    table: "orders",
    table_label: "Orders",
    field: "order_total",
    field_label: "Order total",
    total: 400_000_000,
    left_out: 1_200_000,
    share: 0.003,
    unknown_rows: 0,
    worst_slice: null,
  };

  it("says what the left-out rows are worth", () => {
    const text = impactText(impact, "NGN");
    expect(text?.worth).toMatch(/^worth .*1\.2M, 0\.3% of your sales$/);
    expect(text?.warning).toBe("");
  });

  it("calls out a month or outlet that loses a lot", () => {
    const month = impactText(
      {
        ...impact,
        worst_slice: {
          field: "order_datetime",
          field_label: "Order date and time",
          value: "2026-03",
          total: 10_000_000,
          left_out: 1_000_000,
          share: 0.1,
        },
      },
      "NGN",
    );
    expect(month?.warning).toBe(
      "Most of it is in March 2026: 10% of its sales, so its figures would look lower than they were.",
    );
    expect(
      sliceName({
        field: "outlet_id",
        field_label: "Outlet ID",
        value: "OUT-1",
        total: 1,
        left_out: 1,
        share: 1,
      }),
    ).toBe("outlet OUT-1");
  });

  it("says nothing when nothing is left out", () => {
    expect(impactText({ ...impact, left_out: 0 }, "NGN")).toBeNull();
    expect(impactText(null, "NGN")).toBeNull();
  });
});
