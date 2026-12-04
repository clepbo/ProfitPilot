"use client";

import { useState } from "react";
import type { CellValue, Inspection, InspectedSheet } from "@/lib/api";
import { TONE_CLASSES } from "./labels";

const TYPE_LABELS: Record<string, string> = {
  number: "Number",
  date: "Date",
  text: "Text",
  bool: "Yes/no",
  mixed: "Mixed",
  empty: "Empty",
};

function cell(value: CellValue): string {
  if (value === null) return "";
  if (typeof value === "boolean") return value ? "TRUE" : "FALSE";
  return String(value);
}

/** Sheets of one file: columns, row counts, the guessed table and the
 * first rows. Values are rendered as plain text, never as HTML. */
export function SheetPreview({ inspection }: { inspection: Inspection }) {
  const sheets = inspection.sheets;
  const [active, setActive] = useState(() =>
    Math.max(
      0,
      sheets.findIndex((s) => s.detected),
    ),
  );
  const sheet = sheets[active] ?? sheets[0];
  if (!sheet) return <p className="text-sm text-fg-muted">This file has no sheets.</p>;

  return (
    <div className="flex flex-col gap-4">
      {sheets.length > 1 ? (
        <div role="tablist" aria-label="Sheets" className="-mx-1 flex flex-wrap gap-1.5">
          {sheets.map((s, index) => (
            <button
              key={s.name}
              role="tab"
              type="button"
              aria-selected={index === active}
              onClick={() => setActive(index)}
              className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                index === active
                  ? "border-brand-500 bg-brand-50 text-brand-800 dark:bg-brand-900/30 dark:text-brand-100"
                  : "border-line text-fg-muted hover:border-line-strong hover:text-fg"
              }`}
            >
              {s.name}
              <span className="ml-1.5 text-fg-muted">{s.row_count.toLocaleString()}</span>
            </button>
          ))}
        </div>
      ) : null}
      <SheetDetails sheet={sheet} inspection={inspection} />
    </div>
  );
}

function SheetDetails({ sheet, inspection }: { sheet: InspectedSheet; inspection: Inspection }) {
  const detected = sheet.detected;
  return (
    <div role="tabpanel" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
        <span>
          <span className="font-semibold">{sheet.row_count.toLocaleString()}</span>{" "}
          <span className="text-fg-muted">rows</span>
        </span>
        <span>
          <span className="font-semibold">{sheet.columns.length}</span>{" "}
          <span className="text-fg-muted">columns</span>
        </span>
        {sheet.header_row ? (
          <span className="text-fg-muted">Headers on row {sheet.header_row}</span>
        ) : null}
        {inspection.format === "csv" ? (
          <span className="text-fg-muted">
            CSV, {inspection.delimiter} separated, {inspection.encoding}
          </span>
        ) : null}
        {sheet.hidden ? (
          <span className="badge bg-surface-muted text-fg-muted">Hidden sheet</span>
        ) : null}
      </div>

      {detected ? (
        <div className="rounded-lg border border-line bg-surface-muted/50 px-4 py-3 text-sm">
          <p>
            Looks like <span className="font-semibold">{detected.label}</span>{" "}
            <span
              className={`badge ml-1 ${TONE_CLASSES[detected.level === "high" ? "ok" : "busy"]}`}
            >
              {detected.level === "high" ? "Strong match" : "Possible match"}
            </span>
          </p>
          <p className="mt-1 text-fg-muted">
            {Object.keys(detected.matched_columns).length} of {sheet.columns.length} columns
            recognised.
            {detected.missing_required.length > 0
              ? ` Missing required: ${detected.missing_required.join(", ")}.`
              : ""}
            {detected.unmatched_columns.length > 0
              ? ` Not recognised: ${detected.unmatched_columns.slice(0, 6).join(", ")}${detected.unmatched_columns.length > 6 ? "…" : ""}.`
              : ""}{" "}
            You&apos;ll confirm this when mapping columns.
          </p>
        </div>
      ) : sheet.row_count > 0 ? (
        <p className="rounded-lg border border-line px-4 py-3 text-sm text-fg-muted">
          We couldn&apos;t tell which table this sheet holds. You can choose it, or skip the sheet,
          when mapping columns.
        </p>
      ) : null}

      {sheet.notes.length > 0 ? (
        <ul className="list-disc pl-5 text-sm text-fg-muted">
          {sheet.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      ) : null}

      {sheet.columns.length > 0 ? (
        <div className="overflow-hidden rounded-lg border border-line">
          <div className="max-h-[28rem] overflow-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="sticky top-0 z-10 bg-surface-muted">
                <tr>
                  <th scope="col" className="border-b border-line px-3 py-2 text-fg-muted">
                    #
                  </th>
                  {sheet.columns.map((c) => (
                    <th
                      key={c.name}
                      scope="col"
                      className="border-b border-line px-3 py-2 align-bottom whitespace-nowrap"
                    >
                      <span className="block font-semibold">{c.name}</span>
                      <span className="block font-normal text-fg-muted">
                        {TYPE_LABELS[c.type] ?? c.type}
                        {c.blank > 0 ? ` · ${c.blank.toLocaleString()} blank` : ""}
                        {detected && Object.hasOwn(detected.matched_columns, c.name)
                          ? ` → ${detected.matched_columns[c.name]}`
                          : ""}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sheet.preview.map((row, r) => (
                  <tr key={r} className="odd:bg-surface even:bg-surface-muted/40">
                    <td className="px-3 py-1.5 text-fg-muted tabular-nums">{r + 1}</td>
                    {sheet.columns.map((c, i) => (
                      <td
                        key={c.name}
                        className="max-w-[16rem] truncate px-3 py-1.5 whitespace-nowrap"
                        title={cell(row[i] ?? null)}
                      >
                        {cell(row[i] ?? null)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {sheet.row_count > sheet.preview.length ? (
            <p className="border-t border-line px-3 py-2 text-xs text-fg-muted">
              Showing the first {sheet.preview.length} of {sheet.row_count.toLocaleString()} rows.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
