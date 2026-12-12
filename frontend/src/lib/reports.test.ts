import {
  type Coverage,
  type Report,
  coverageLine,
  exportUrl,
  formatValue,
  pointLabel,
  shiftAnchor,
  shortMoney,
} from "./reports";

const full: Coverage = {
  label: "Sales",
  rows_used: 100,
  rows_left_out: 0,
  value_used: 1000,
  value_left_out: 0,
  share_used: 1,
  undated_rows_left_out: 0,
  undated_value_left_out: 0,
  automatic: false,
  rows_left_out_total: 0,
  duplicates: 0,
  merged_categories: 0,
  missing_tables: [],
};

describe("coverageLine", () => {
  it("says all data was used when nothing was left out", () => {
    expect(coverageLine(full, "NGN")).toBe("Based on all of your sales for this period.");
  });

  it("names the rows and money left out", () => {
    const line = coverageLine(
      {
        ...full,
        rows_left_out: 3,
        value_left_out: 350_000,
        share_used: 0.985,
        undated_rows_left_out: 1,
      },
      "NGN",
    );
    expect(line).toContain("98.5% of your sales by value");
    expect(line).toContain("3 rows worth ₦350k were left out");
    expect(line).toContain("1 more row has a date we couldn't read");
  });
});

describe("formatting", () => {
  it("shortens money", () => {
    expect(shortMoney(33_300_000, "NGN")).toBe("₦33.3M");
    expect(shortMoney(-1500, "USD")).toBe("-$1,500");
  });

  it("formats values by unit", () => {
    expect(formatValue(null, "money", "NGN")).toBe("—");
    expect(formatValue(0.125, "change", "NGN")).toBe("+13%");
    expect(formatValue(1234.4, "count", "NGN")).toBe("1,234");
    expect(formatValue(-0.001, "change", "NGN")).toBe("No change");
  });

  it("labels months", () => {
    expect(pointLabel("2026-11", "month")).toBe("Nov 26");
  });
});

describe("shiftAnchor", () => {
  it("moves by whole periods", () => {
    const month = { kind: "month" as const, start: "2026-11-01", end: "2026-11-30", label: "" };
    expect(shiftAnchor(month, -1)).toBe("2026-10-01");
    const week = { kind: "week" as const, start: "2026-11-02", end: "2026-11-08", label: "" };
    expect(shiftAnchor(week, 1)).toBe("2026-11-09");
  });
});

describe("exportUrl", () => {
  const report = (period: Report["period"], filters: Record<string, string> = {}) =>
    ({ run: { id: "run-1" }, period, filters }) as unknown as Report;

  it("exports the run, period and outlet on screen", () => {
    const url = exportUrl(
      "biz",
      report(
        { kind: "month", start: "2026-11-01", end: "2026-11-30", label: "November 2026" },
        { outlet: "OUT 1" },
      ),
      "pdf",
    );
    expect(url).toBe(
      "/api/b/biz/reports/run-1/export?period=month&anchor=2026-11-01&outlet=OUT+1&format=pdf",
    );
  });

  it("keeps custom ranges and all time", () => {
    const custom = report({ kind: "custom", start: "2026-11-01", end: "2026-11-07", label: "" });
    expect(exportUrl("biz", custom, "xlsx")).toContain(
      "period=custom&start=2026-11-01&end=2026-11-07&format=xlsx",
    );
    const all = report({ kind: "all", start: "2026-06-01", end: "2026-11-30", label: "" });
    expect(exportUrl("biz", all, "xlsx")).toContain("period=all&format=xlsx");
  });
});
