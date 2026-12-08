import type { MappingEntry, SchemaTable } from "@/lib/api";
import {
  answerField,
  columnFlags,
  guessField,
  mappingProblems,
  questions,
  withTable,
} from "./mapping";

const tables: SchemaTable[] = [
  {
    key: "orders",
    label: "Orders",
    description: "",
    required: true,
    fields: [
      { key: "order_id", label: "Order ID", required: true, type: "id", synonyms: ["receipt_no"] },
      {
        key: "order_total",
        label: "Order total",
        required: true,
        type: "number",
        synonyms: ["sales_amount", "total"],
      },
      { key: "channel", label: "Channel", required: false, type: "category", synonyms: [] },
    ],
  },
  {
    key: "products",
    label: "Products",
    description: "",
    required: false,
    fields: [{ key: "product_id", label: "Product ID", required: true, type: "id", synonyms: [] }],
  },
];

function entry(table: string | null, columns: Record<string, string | null>): MappingEntry {
  return { file_id: "f", sheet: "Sheet1", table, columns };
}

describe("mappingProblems", () => {
  it("needs every required table and field", () => {
    expect(mappingProblems(tables, [entry(null, { A: null })]).map((p) => p.table)).toEqual([
      "orders",
    ]);
    const found = mappingProblems(tables, [entry("orders", { A: "order_id", B: null })]);
    expect(found.map((p) => p.field)).toEqual(["order_total"]);
  });

  it("refuses one field on two columns", () => {
    const found = mappingProblems(tables, [
      entry("orders", { A: "order_id", B: "order_total", C: "order_total" }),
    ]);
    expect(found).toHaveLength(1);
    expect(found[0]?.message).toMatch(/more than one column \(B, C\)/);
  });

  it("passes a complete mapping", () => {
    expect(mappingProblems(tables, [entry("orders", { A: "order_id", B: "order_total" })])).toEqual(
      [],
    );
  });
});

describe("guessField and withTable", () => {
  it("matches names and synonyms however they are written", () => {
    const orders = tables[0]!;
    expect(guessField("Receipt No", orders)).toBe("order_id");
    expect(guessField("SalesAmount", orders)).toBe("order_total");
    expect(guessField("Notes", orders)).toBeNull();
  });

  it("re-guesses columns for a new table without choosing a field twice", () => {
    const next = withTable(
      entry(null, { Total: null, Sales_Amount: null, X: "product_id" }),
      tables[0],
      guessField,
    );
    expect(next.table).toBe("orders");
    expect(next.columns).toEqual({ Total: "order_total", Sales_Amount: null, X: null });
    expect(withTable(next, undefined, guessField).columns).toEqual({
      Total: null,
      Sales_Amount: null,
      X: null,
    });
  });
});

describe("questions", () => {
  it("asks for a missing table first, offering unused sheets", () => {
    const list = questions(tables, [entry(null, { A: null })]);
    expect(list).toHaveLength(1);
    expect(list[0]).toMatchObject({ kind: "table", sheets: [0] });
  });
  it("asks which column holds a missing field, then is satisfied by the answer", () => {
    const start = [entry("orders", { Receipt: null, Amount: "order_total" })];
    const [q] = questions(tables, start);
    expect(q).toMatchObject({ kind: "field", entry: 0, columns: ["Receipt", "Amount"] });
    const answered = [answerField(start[0]!, "order_id", "Receipt")];
    expect(questions(tables, answered)).toEqual([]);
  });
  it("offers only the doubled columns when a field is picked twice", () => {
    const [q] = questions(tables, [
      entry("orders", { A: "order_id", B: "order_id", C: "order_total" }),
    ]);
    expect(q).toMatchObject({ kind: "field", columns: ["A", "B"] });
  });
});

describe("columnFlags", () => {
  it("flags gaps and values of the wrong kind before the check", () => {
    const sheet = {
      file_id: "f",
      sheet: "Sheet1",
      file_name: "Sales.xlsx",
      row_count: 10,
      columns: [
        { name: "Receipt", type: "text", filled: 8, blank: 2, samples: [] },
        { name: "Amount", type: "mixed", filled: 10, blank: 0, samples: [] },
        { name: "Channel", type: "empty", filled: 0, blank: 10, samples: [] },
        { name: "Notes", type: "text", filled: 3, blank: 7, samples: [] },
      ],
    };
    const flags = columnFlags(
      sheet,
      entry("orders", {
        Receipt: "order_id",
        Amount: "order_total",
        Channel: "channel",
        Notes: null,
      }),
      tables[0]!,
    );
    expect(flags).toEqual([
      "Order ID: 2 rows have no value, so they can't be used.",
      "Order total: some values in “Amount” don't look like numbers.",
      "Channel (column “Channel”) is empty.",
    ]);
  });
});
