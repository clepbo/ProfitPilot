"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import {
  validation,
  type CellValue,
  type MappingEntry,
  type MappingSheet,
  type MappingView,
  type SchemaTable,
} from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { CheckIcon } from "../ui/icons";
import { PageHeader, Panel } from "../ui/PageHeader";
import { useWorkspace } from "../workspace/WorkspaceShell";
import { TONE_CLASSES } from "./labels";
import { guessField, mappingProblems, withTable } from "./mapping";

const SOURCE_LABEL: Record<string, string> = {
  current: "Your mapping",
  saved: "Saved from last time",
  detected: "Suggested",
};

function sample(value: CellValue): string {
  if (value === null) return "";
  if (typeof value === "boolean") return value ? "TRUE" : "FALSE";
  return String(value);
}

/**
 * Guided mapping (issue #29): which sheet is which table, and which column
 * is which field, pre-filled from saved mappings or the detected guess.
 * Continue stays disabled while a required table or field is unmapped; the
 * server checks the same rules again.
 */
export function MappingPage() {
  const { business, can } = useWorkspace();
  const router = useRouter();
  const { uploadId } = useParams<{ uploadId: string }>();
  const [view, setView] = useState<MappingView | null>(null);
  const [entries, setEntries] = useState<MappingEntry[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const back = `/b/${business.id}/data/${uploadId}`;

  useEffect(() => {
    void validation.mapping(business.id, uploadId).then((result) => {
      if (result.ok) {
        setView(result.data);
        setEntries(result.data.entries);
      } else setError(result.error);
    });
  }, [business.id, uploadId]);

  const problems = useMemo(
    () => (view ? mappingProblems(view.tables, entries) : []),
    [view, entries],
  );

  if (!can("manage_datasets"))
    return <Notice tone="info">Only Owners and Analysts can map data.</Notice>;
  if (!view)
    return error ? (
      <Notice tone="error">{error}</Notice>
    ) : (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        <Spinner /> Loading…
      </p>
    );

  function update(index: number, entry: MappingEntry) {
    setEntries((list) => list.map((e, i) => (i === index ? entry : e)));
  }

  async function save() {
    setSaving(true);
    setError("");
    const result = await validation.confirmMapping(business.id, uploadId, entries);
    setSaving(false);
    if (result.ok) router.push(back);
    else setError(result.error);
  }

  const tablesInUse = new Map<string, string[]>();
  for (const e of entries) {
    if (e.table) tablesInUse.set(e.table, [...(tablesInUse.get(e.table) ?? []), e.sheet]);
  }

  return (
    <div className="max-w-6xl pb-28">
      <PageHeader
        title="Match your columns"
        description="Tell us which sheet holds which kind of data, and which column holds each field. We filled in what we could; check it and change anything that's wrong."
        actions={
          <Link href={back} className="btn btn-secondary">
            Back to upload
          </Link>
        }
      />
      {!view.can_edit ? (
        <div className="mb-6">
          <Notice tone="info">
            This mapping can&apos;t be changed now: the data was already confirmed, or files are
            still being read.
          </Notice>
        </div>
      ) : null}

      <div className="flex flex-col gap-6">
        <Panel title="Tables" description="Required tables must come from one of your sheets.">
          <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {view.tables.map((t) => {
              const sheets = tablesInUse.get(t.key);
              return (
                <li key={t.key} className="flex items-start gap-2.5 text-sm">
                  <span
                    className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full ${
                      sheets
                        ? "bg-brand-600 text-white"
                        : t.required
                          ? "border-2 border-red-400"
                          : "border border-line-strong"
                    }`}
                    aria-hidden="true"
                  >
                    {sheets ? <CheckIcon width={12} height={12} strokeWidth={3} /> : null}
                  </span>
                  <span className="min-w-0">
                    <span className="block font-medium">
                      {t.label}
                      {t.required ? <span className="text-red-600"> *</span> : null}
                    </span>
                    <span className="block text-xs text-fg-muted">
                      {sheets
                        ? `From ${sheets.join(", ")}`
                        : t.required
                          ? "Required: not chosen yet"
                          : `Optional · ${t.description}`}
                    </span>
                  </span>
                </li>
              );
            })}
          </ul>
        </Panel>

        {entries.map((entry, index) => {
          const sheet = view.sheets.find(
            (s) => s.file_id === entry.file_id && s.sheet === entry.sheet,
          );
          if (!sheet) return null;
          return (
            <SheetMapping
              key={`${entry.file_id}:${entry.sheet}`}
              sheet={sheet}
              entry={entry}
              tables={view.tables}
              disabled={!view.can_edit}
              showFile={new Set(view.sheets.map((s) => s.file_id)).size > 1}
              onChange={(next) => update(index, next)}
            />
          );
        })}
      </div>

      {view.can_edit ? (
        <div className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-surface/95 backdrop-blur lg:left-64">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-5 py-3 sm:px-8">
            <div className="min-w-0 flex-1 text-sm" aria-live="polite">
              {error ? (
                <span className="text-red-700 dark:text-red-300">{error}</span>
              ) : problems.length ? (
                <details>
                  <summary className="cursor-pointer text-red-700 dark:text-red-300">
                    {problems.length === 1
                      ? "1 thing to fix before you continue"
                      : `${problems.length} things to fix before you continue`}
                  </summary>
                  <ul className="mt-2 list-disc pl-5 text-fg-muted">
                    {problems.slice(0, 8).map((p) => (
                      <li key={`${p.sheet}:${p.table}:${p.field}`}>{p.message}</li>
                    ))}
                  </ul>
                </details>
              ) : (
                <span className="text-fg-muted">
                  Everything required is matched. Next we check the data quality.
                </span>
              )}
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={problems.length > 0 || saving}
              onClick={() => void save()}
            >
              {saving ? <Spinner className="h-4 w-4" /> : null}
              Confirm and check data
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function SheetMapping({
  sheet,
  entry,
  tables,
  disabled,
  showFile,
  onChange,
}: {
  sheet: MappingSheet;
  entry: MappingEntry;
  tables: SchemaTable[];
  disabled: boolean;
  showFile: boolean;
  onChange: (entry: MappingEntry) => void;
}) {
  const table = tables.find((t) => t.key === entry.table);
  const selectId = `table-${entry.file_id}-${entry.sheet}`;
  const chosen = new Set(Object.values(entry.columns).filter(Boolean));
  const missing = table?.fields.filter((f) => f.required && !chosen.has(f.key)) ?? [];
  const source = entry.source ? SOURCE_LABEL[entry.source] : undefined;

  return (
    <Panel
      title={entry.sheet}
      description={`${showFile ? `${sheet.file_name} · ` : ""}${sheet.row_count.toLocaleString()} rows · ${sheet.columns.length} columns`}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          {source && entry.table ? (
            <span className={`badge ${TONE_CLASSES.neutral}`}>{source}</span>
          ) : null}
          <label htmlFor={selectId} className="sr-only">
            What {entry.sheet} holds
          </label>
          <select
            id={selectId}
            className="input w-auto py-1.5"
            value={entry.table ?? ""}
            disabled={disabled}
            onChange={(e) =>
              onChange(
                withTable(
                  entry,
                  tables.find((t) => t.key === e.target.value),
                  guessField,
                ),
              )
            }
          >
            <option value="">Don&apos;t use this sheet</option>
            {tables.map((t) => (
              <option key={t.key} value={t.key}>
                {t.label}
                {t.required ? " (required)" : ""}
              </option>
            ))}
          </select>
        </div>
      }
    >
      {!table ? (
        <p className="text-sm text-fg-muted">
          This sheet won&apos;t be used. Choose a table above if it holds data we need.
        </p>
      ) : (
        <div className="flex flex-col gap-4">
          {missing.length ? (
            <Notice tone="error">
              Choose a column for {missing.map((f) => f.label).join(", ")}.
            </Notice>
          ) : null}
          <div className="-mx-5 overflow-x-auto sm:-mx-6">
            <table className="w-full min-w-[560px] text-left text-sm">
              <thead className="border-b border-line text-xs text-fg-muted">
                <tr>
                  <th scope="col" className="px-5 py-2 font-medium sm:px-6">
                    Your column
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    Sample values
                  </th>
                  <th scope="col" className="px-5 py-2 font-medium sm:px-6">
                    Use it as
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {sheet.columns.map((column) => {
                  const value = entry.columns[column.name] ?? "";
                  const id = `${selectId}-${column.name}`;
                  return (
                    <tr key={column.name}>
                      <td className="px-5 py-2 font-medium sm:px-6">
                        <label htmlFor={id}>{column.name}</label>
                      </td>
                      <td className="max-w-[260px] truncate px-3 py-2 text-fg-muted">
                        {column.samples.map(sample).join(" · ") || "(empty)"}
                      </td>
                      <td className="px-5 py-1.5 sm:px-6">
                        <select
                          id={id}
                          className={`input py-1.5 ${value ? "" : "text-fg-muted"}`}
                          value={value}
                          disabled={disabled}
                          onChange={(e) =>
                            onChange({
                              ...entry,
                              columns: { ...entry.columns, [column.name]: e.target.value || null },
                            })
                          }
                        >
                          <option value="">Don&apos;t use</option>
                          {table.fields.map((f) => (
                            <option key={f.key} value={f.key}>
                              {f.label}
                              {f.required ? " *" : ""}
                              {chosen.has(f.key) && f.key !== value ? " (already chosen)" : ""}
                            </option>
                          ))}
                        </select>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-fg-muted">
            * required. Columns you don&apos;t use are listed in the data-quality summary and
            otherwise ignored. Your file isn&apos;t changed.
          </p>
        </div>
      )}
    </Panel>
  );
}
