import { describe, expect, it } from "vitest";
import type { EditorRow } from "@/lib/api";
import {
  cellText,
  isRemoved,
  setCell,
  setRemoved,
  shown,
  toChanges,
  type Pending,
} from "./editing";

const row: EditorRow = {
  file_id: "f1",
  sheet: "Orders",
  row: 3,
  where: "Row 3",
  table: "orders",
  values: { order_id: "A-2", total: 2500, order_datetime: null },
  problems: [{ field: "order_datetime", message: "Date is empty.", suggestion: "Fill it in." }],
  edited: [],
  removed: false,
};

describe("editing", () => {
  it("shows cells as text", () => {
    expect(cellText(null)).toBe("");
    expect(cellText(2500)).toBe("2500");
    expect(cellText(true)).toBe("TRUE");
  });

  it("keeps typed changes and drops ones typed back", () => {
    let pending: Pending = {};
    pending = setCell(pending, row, "order_datetime", "2026-06-03");
    expect(shown(pending, row, "order_datetime")).toBe("2026-06-03");
    pending = setCell(pending, row, "total", "3000");
    expect(toChanges(pending)).toEqual([
      {
        file_id: "f1",
        sheet: "Orders",
        row: 3,
        values: { order_datetime: "2026-06-03", total: "3000" },
      },
    ]);
    pending = setCell(pending, row, "total", "2500");
    pending = setCell(pending, row, "order_datetime", "");
    expect(pending).toEqual({});
  });

  it("removes rows and brings them back", () => {
    let pending = setRemoved({}, row, true);
    expect(isRemoved(pending, row)).toBe(true);
    expect(toChanges(pending)).toEqual([{ file_id: "f1", sheet: "Orders", row: 3, removed: true }]);
    pending = setRemoved(pending, row, false);
    expect(pending).toEqual({});
    const gone = { ...row, removed: true };
    expect(toChanges(setRemoved({}, gone, false))[0]?.removed).toBe(false);
  });
});
