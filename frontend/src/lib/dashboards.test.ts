import { drillQuery, narrow, niceTicks, slices, sortRows } from "./dashboards";

describe("slices", () => {
  const rows = [
    { label: "Card", amount: 500 },
    { label: "Cash", amount: 300 },
    { label: "Transfer", amount: 100 },
    { label: "POS", amount: 50 },
    { label: "Voucher", amount: 30 },
    { label: "Crypto", amount: 20 },
    { label: "Nothing", amount: 0 },
  ];

  it("keeps the biggest four and folds the rest into Other", () => {
    const out = slices(rows, "amount");
    expect(out.total).toBe(1000);
    expect(out.slices.map((s) => s.label)).toEqual([
      "Card",
      "Cash",
      "Transfer",
      "POS",
      "Other (2)",
    ]);
    expect(out.slices[4]).toMatchObject({ value: 50, colour: null });
  });

  it("colours by name, not by rank", () => {
    const a = slices(
      [
        { label: "Cash", amount: 9 },
        { label: "Card", amount: 1 },
      ],
      "amount",
    );
    const b = slices(
      [
        { label: "Cash", amount: 1 },
        { label: "Card", amount: 9 },
      ],
      "amount",
    );
    const colour = (s: typeof a, name: string) => s.slices.find((x) => x.label === name)?.colour;
    expect(colour(a, "Cash")).toBe(colour(b, "Cash"));
    expect(colour(a, "Card")).toBe(0);
  });
});

describe("drillQuery", () => {
  it("opens the month, week or day that was clicked and keeps other filters", () => {
    expect(drillQuery("2026-11", "month", { period: "year", outlet: "O1" })).toEqual({
      period: "month",
      anchor: "2026-11-01",
      outlet: "O1",
      start: undefined,
      end: undefined,
    });
    expect(drillQuery("2026-11-02", "week", {})?.period).toBe("week");
    expect(drillQuery("nonsense", "day", {})).toBeNull();
  });
});

describe("narrow", () => {
  const rows = [
    { label: "Jollof", category: "Mains" },
    { label: "Chapman", category: "Drinks" },
  ];
  it("keeps the rows of the picked category", () => {
    expect(narrow(rows, "category", { column: "category", value: "Drinks" })).toEqual([rows[1]]);
  });
  it("leaves tables without that column alone", () => {
    const other = [{ label: "Mains", revenue: 5 }];
    expect(narrow(other, "category", { column: "category", value: "Drinks" })).toEqual(other);
    expect(narrow(rows, "category", null)).toEqual(rows);
  });
});

describe("sortRows", () => {
  it("sorts numbers and keeps blanks last", () => {
    const rows = [{ v: 2 }, { v: null }, { v: 9 }];
    expect(sortRows(rows, "v", true).map((r) => r.v)).toEqual([9, 2, null]);
  });
});

describe("niceTicks", () => {
  it("rounds the axis to friendly steps", () => {
    expect(niceTicks(870)).toEqual([0, 250, 500, 750, 1000]);
    expect(niceTicks(0)).toEqual([0]);
  });
});
