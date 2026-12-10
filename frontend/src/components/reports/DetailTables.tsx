"use client";

import { useState } from "react";
import { formatValue, type DetailTable } from "@/lib/reports";

const FIRST_ROWS = 10;

/** The tables behind "See details": plain, scrollable, numbers right-aligned. */
export function DetailTables({ tables, currency }: { tables: DetailTable[]; currency: string }) {
  if (!tables.length) return null;
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      {tables.map((table) => (
        <OneTable key={table.key} table={table} currency={currency} />
      ))}
    </div>
  );
}

function OneTable({ table, currency }: { table: DetailTable; currency: string }) {
  const [all, setAll] = useState(false);
  const rows = all ? table.rows : table.rows.slice(0, FIRST_ROWS);
  return (
    <div className="min-w-0">
      <h3 className="text-sm font-medium">{table.title}</h3>
      {table.note ? <p className="mt-0.5 text-xs text-fg-muted">{table.note}</p> : null}
      <div className="mt-2 overflow-x-auto rounded-lg border border-line">
        <table className="w-full text-left text-sm">
          <thead className="bg-surface-muted text-xs text-fg-muted">
            <tr>
              {table.columns.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  className={`whitespace-nowrap px-3 py-2 font-medium ${
                    c.unit === "text" || c.unit === "date" ? "" : "text-right"
                  }`}
                >
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i} className="border-t border-line">
                {table.columns.map((c) => (
                  <td
                    key={c.key}
                    className={`px-3 py-2 ${
                      c.unit === "text" || c.unit === "date" ? "" : "text-right tabular-nums"
                    } ${c.unit === "change" ? changeColour(row[c.key]) : ""}`}
                  >
                    {formatValue(row[c.key], c.unit, currency)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.rows.length > FIRST_ROWS ? (
        <button type="button" className="link mt-2 text-sm" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${table.rows.length}`}
        </button>
      ) : null}
    </div>
  );
}

function changeColour(value: unknown): string {
  if (typeof value !== "number" || Math.abs(value) < 0.005) return "text-fg-muted";
  return value > 0 ? "text-brand-700 dark:text-brand-300" : "text-red-700 dark:text-red-300";
}
