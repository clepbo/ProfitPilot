import { fireEvent, render, screen } from "@testing-library/react";
import { formatBytes, type Inspection } from "@/lib/api";
import { precheck } from "./labels";
import { SheetPreview } from "./SheetPreview";
import { StageTracker } from "./StageTracker";

function file(name: string, size: number): File {
  const f = new File(["x"], name);
  Object.defineProperty(f, "size", { value: size });
  return f;
}

describe("precheck", () => {
  const max = 50 * 1024 * 1024;
  it("accepts xlsx and csv within the limit", () => {
    expect(precheck(file("Sales.XLSX", 10), max)).toBeNull();
    expect(precheck(file("orders.csv", 10), max)).toBeNull();
  });
  it("explains what to do with other types", () => {
    expect(precheck(file("old.xls", 10), max)).toMatch(/save it as an Excel Workbook/);
    expect(precheck(file("notes.pdf", 10), max)).toMatch(/only Excel workbooks/);
  });
  it("refuses empty and oversize files", () => {
    expect(precheck(file("a.csv", 0), max)).toMatch(/empty/);
    expect(precheck(file("a.csv", max + 1), max)).toMatch(/50 MB limit/);
  });
});

describe("formatBytes", () => {
  it("uses readable units", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(50 * 1024 * 1024)).toBe("50 MB");
  });
});

describe("StageTracker", () => {
  it("shows three plain steps with the current one marked", () => {
    render(<StageTracker stage="uploaded" />);
    expect(screen.getByText("Add your files").closest("li")).toHaveAttribute(
      "aria-current",
      "step",
    );
  });
  it("moves to checking once the files are added", () => {
    render(<StageTracker stage="inspected" />);
    expect(screen.getByText("Check your data").closest("li")).toHaveAttribute(
      "aria-current",
      "step",
    );
    expect(screen.getByText("Add your files").closest("li")).not.toHaveAttribute("aria-current");
  });
});

const inspection: Inspection = {
  format: "xlsx",
  sheets: [
    {
      name: "README",
      hidden: false,
      header_row: 1,
      columns: [{ name: "Note", type: "text", filled: 1, blank: 0 }],
      row_count: 1,
      blank_rows: 0,
      preview: [["hello"]],
      notes: [],
      detected: null,
    },
    {
      name: "Orders",
      hidden: false,
      header_row: 1,
      columns: [
        { name: "Transaction_Date", type: "date", filled: 2, blank: 0 },
        { name: "constructor", type: "text", filled: 2, blank: 0 },
      ],
      row_count: 120,
      blank_rows: 0,
      preview: [
        ["2026-01-01", "<img src=x onerror=alert(1)>"],
        ["2026-01-02", null],
      ],
      notes: ["1 empty row(s) are not counted."],
      detected: {
        table: "orders",
        label: "Orders",
        confidence: 0.9,
        level: "high",
        matched_columns: { Transaction_Date: "order_datetime" },
        missing_required: ["order_total"],
        unmatched_columns: ["constructor"],
      },
    },
  ],
};

describe("SheetPreview", () => {
  it("opens on a detected sheet and shows the guess and the rows as text", () => {
    const { container } = render(<SheetPreview inspection={inspection} />);
    expect(screen.getByText("Strong match")).toBeInTheDocument();
    expect(screen.getByText(/Missing required: order_total/)).toBeInTheDocument();
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(/Showing the first 2 of 120 rows/)).toBeInTheDocument();
    expect(screen.getByText(/→ order_datetime/)).toBeInTheDocument();
  });

  it("switches sheets", () => {
    render(<SheetPreview inspection={inspection} />);
    fireEvent.click(screen.getByRole("tab", { name: /README/ }));
    expect(screen.getByText("hello")).toBeInTheDocument();
    expect(screen.getByText(/couldn.t tell which table/)).toBeInTheDocument();
  });
});
