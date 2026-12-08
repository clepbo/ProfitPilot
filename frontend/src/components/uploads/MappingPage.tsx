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
  type SchemaField,
  type SchemaTable,
  type SheetCheck,
} from "@/lib/api";
import { CheckIcon } from "../ui/icons";
import { Notice, Spinner } from "../auth/ui";
import { PageHeader, Panel } from "../ui/PageHeader";
import { useWorkspace } from "../workspace/WorkspaceShell";
import { TONE_CLASSES } from "./labels";
import { columnFlags, guessField, mappingProblems, withTable } from "./mapping";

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

  const used = new Set(entries.map((e) => e.table).filter(Boolean));
  const missingTables = view.tables.filter((t) => t.required && !used.has(t.key));
  // Sheets are split once, from what we suggested, so they don't jump around
  // while the person edits them.
  const attention = view.entries
    .filter(
      (e) =>
        (e.table && e.level !== "high") ||
        view.problems.some((p) => p.sheet === e.sheet && p.file_id === e.file_id),
    )
    .map(sheetKey);
  const confident = view.entries.map(sheetKey).filter((k) => !attention.includes(k));
  const showFile = new Set(view.sheets.map((s) => s.file_id)).size > 1;

  const order = [...attention, ...confident];
  const rows = order
    .map((key) => entries.findIndex((e) => sheetKey(e) === key))
    .filter((index) => index >= 0);

  return (
    <div className="max-w-5xl pb-28">
      <PageHeader
        title="Match your columns"
        description={
          attention.length
            ? "We matched most of it. Answer the questions below and we'll check your data."
            : "Everything is matched. Have a look, then we'll check your data."
        }
        actions={
          <Link href={back} className="btn btn-secondary">
            Back
          </Link>
        }
      />
      {!view.can_edit ? (
        <div className="mb-6">
          <Notice tone="info">
            This can&apos;t be changed now: the data was already confirmed, or files are still being
            read.
          </Notice>
        </div>
      ) : null}

      <div className="flex flex-col gap-6">
        {missingTables.length ? (
          <Notice tone="error">
            We couldn&apos;t find your{" "}
            {missingTables.map((t) => t.label.toLowerCase()).join(" or ")}.{" "}
            {entries.some((e) => !e.table)
              ? "If a sheet below has them, pick it in its list. Otherwise go back and add the file that has them."
              : "Go back and add the file that has them with Add more files."}
          </Notice>
        ) : null}

        <Panel title="Your sheets">
          <ul className="-my-4 divide-y divide-line">
            {rows.map((index) => {
              const entry = entries[index];
              if (!entry) return null;
              const sheet = view.sheets.find(
                (x) => x.file_id === entry.file_id && x.sheet === entry.sheet,
              );
              if (!sheet) return null;
              return (
                <SheetRow
                  key={sheetKey(entry)}
                  check={view.checks?.find(
                    (c) => c.file_id === entry.file_id && c.sheet === entry.sheet,
                  )}
                  dataCheck={`${back}#data-check`}
                  fixUrl={validation.rowsToFixUrl(business.id, uploadId)}
                  sheet={sheet}
                  entry={entry}
                  unsure={attention.includes(sheetKey(entry))}
                  tables={view.tables}
                  disabled={!view.can_edit}
                  showFile={showFile}
                  onChange={(next) => update(index, next)}
                />
              );
            })}
          </ul>
        </Panel>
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

function sheetKey(entry: MappingEntry): string {
  return `${entry.file_id}:${entry.sheet}`;
}

/** One column question: which column holds a field we need. */
function Question({
  sheet,
  entry,
  field,
  choices,
  disabled,
  onChange,
}: {
  sheet: MappingSheet;
  entry: MappingEntry;
  field: SchemaField;
  choices: string[];
  disabled: boolean;
  onChange: (entry: MappingEntry) => void;
}) {
  const id = `q-${entry.file_id}-${entry.sheet}-${field.key}`;
  // Answered questions disappear (the sheet shows "Matched"), so this
  // control always starts empty.
  return (
    <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:gap-4">
      <label htmlFor={id} className="text-sm font-medium sm:w-72">
        {choices.length < sheet.columns.length
          ? `${field.label} is picked twice. Which column is it?`
          : `Which column has the ${field.label}?`}
      </label>
      <select
        id={id}
        className="input py-1.5 sm:max-w-md"
        value=""
        disabled={disabled}
        onChange={(e) => {
          const columns = { ...entry.columns };
          for (const [name, value] of Object.entries(columns))
            if (value === field.key) columns[name] = null;
          if (e.target.value) columns[e.target.value] = field.key;
          onChange({ ...entry, columns });
        }}
      >
        <option value="">Choose a column</option>
        {sheet.columns
          .filter((c) => choices.includes(c.name))
          .map((c) => {
            const samples = c.samples.map(sample).filter(Boolean).slice(0, 2).join(", ");
            return (
              <option key={c.name} value={c.name}>
                {c.name}
                {samples ? ` (e.g. ${samples})` : ""}
              </option>
            );
          })}
      </select>
    </div>
  );
}

function SheetRow({
  check,
  dataCheck,
  fixUrl,
  sheet,
  entry,
  unsure,
  tables,
  disabled,
  showFile,
  onChange,
}: {
  check?: SheetCheck;
  dataCheck: string;
  fixUrl: string;
  sheet: MappingSheet;
  entry: MappingEntry;
  unsure: boolean;
  tables: SchemaTable[];
  disabled: boolean;
  showFile: boolean;
  onChange: (entry: MappingEntry) => void;
}) {
  const [open, setOpen] = useState(false);
  const table = tables.find((t) => t.key === entry.table);
  const selectId = `table-${entry.file_id}-${entry.sheet}`;
  const questions = table
    ? mappingProblems([table], [entry]).flatMap((p) => {
        const field = table.fields.find((f) => f.key === p.field);
        if (!field) return [];
        const picked = Object.entries(entry.columns)
          .filter(([, value]) => value === field.key)
          .map(([name]) => name);
        return [{ field, choices: picked.length > 1 ? picked : sheet.columns.map((c) => c.name) }];
      })
    : [];
  const matched = Object.values(entry.columns).filter(Boolean).length;
  // Once the data is checked, what it found; before that, hints from the columns.
  const checked = table && check && check.table === table.key ? check : undefined;
  const flags = table && !checked ? columnFlags(sheet, entry, table) : [];

  return (
    <li className="flex flex-col gap-3 py-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="min-w-0 flex-1">
          <span className="block font-medium">{entry.sheet}</span>
          <span className="block text-sm text-fg-muted">
            {showFile ? `${sheet.file_name} · ` : ""}
            {sheet.row_count.toLocaleString()} rows
            {table ? (
              <>
                {" · "}
                <button
                  type="button"
                  className="link"
                  aria-expanded={open}
                  onClick={() => setOpen((v) => !v)}
                >
                  {open ? "Hide columns" : `See ${matched} matched columns`}
                </button>
              </>
            ) : null}
          </span>
        </span>
        {!table ? (
          <span className={`badge ${TONE_CLASSES.neutral}`}>Not used</span>
        ) : questions.length ? (
          <span className="badge bg-amber-50 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
            {questions.length === 1 ? "1 question" : `${questions.length} questions`}
          </span>
        ) : checked?.errors ? (
          <span className="badge bg-red-50 text-red-700 dark:bg-red-950/50 dark:text-red-200">
            {checked.errors.toLocaleString()} {checked.errors === 1 ? "row" : "rows"} to fix
          </span>
        ) : flags.length ? (
          <span className="badge bg-amber-50 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
            {flags.length === 1 ? "1 thing to check" : `${flags.length} things to check`}
          </span>
        ) : (
          <span className={`badge ${TONE_CLASSES.ok}`}>
            <CheckIcon width={12} height={12} strokeWidth={3} /> Matched
          </span>
        )}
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
            </option>
          ))}
        </select>
      </div>

      {checked?.errors ? (
        <p className="flex flex-wrap gap-x-3 gap-y-1 rounded-lg bg-red-50 px-4 py-2.5 text-sm text-red-800 dark:bg-red-950/40 dark:text-red-200">
          <span>
            {checked.errors.toLocaleString()} {checked.errors === 1 ? "row" : "rows"} in this sheet
            can&apos;t be used as {checked.errors === 1 ? "it is" : "they are"}. Reports leave{" "}
            {checked.errors === 1 ? "it" : "them"} out until fixed.
          </span>
          <Link className="link" href={dataCheck}>
            See which rows
          </Link>
          <a className="link" href={fixUrl} download>
            Download rows to fix
          </a>
        </p>
      ) : flags.length ? (
        <div className="rounded-lg bg-amber-50 px-4 py-2.5 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
          <p className="font-medium">Worth a look before we check:</p>
          <ul className="mt-1 list-disc pl-5">
            {flags.slice(0, 4).map((flag) => (
              <li key={flag}>{flag}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {table && sheet.columns.some((c) => c.name === "ProfitPilot ref") ? (
        <p className="text-sm text-fg-muted">
          Your corrected {table.label.toLowerCase()}. They replace the rows they fix.
        </p>
      ) : null}

      {table && unsure && !questions.length ? (
        <p className="text-sm text-fg-muted">
          We think this is your {table.label.toLowerCase()}. Change it above if not.
        </p>
      ) : null}

      {questions.length ? (
        <div className="flex flex-col gap-3 rounded-lg bg-surface-muted px-4 py-3">
          {questions.map((q) => (
            <Question
              key={q.field.key}
              sheet={sheet}
              entry={entry}
              field={q.field}
              choices={q.choices}
              disabled={disabled}
              onChange={onChange}
            />
          ))}
        </div>
      ) : null}

      {table && open ? (
        <ColumnTable
          sheet={sheet}
          entry={entry}
          table={table}
          disabled={disabled}
          onChange={onChange}
        />
      ) : null}
    </li>
  );
}

function ColumnTable({
  sheet,
  entry,
  table,
  disabled,
  onChange,
}: {
  sheet: MappingSheet;
  entry: MappingEntry;
  table: SchemaTable;
  disabled: boolean;
  onChange: (entry: MappingEntry) => void;
}) {
  const chosen = new Set(Object.values(entry.columns).filter(Boolean));
  const base = `col-${entry.file_id}-${entry.sheet}`;
  return (
    <div className="mt-3 overflow-x-auto rounded-lg border border-line">
      <table className="w-full min-w-[520px] text-left text-sm">
        <thead className="border-b border-line text-xs text-fg-muted">
          <tr>
            <th scope="col" className="px-4 py-2 font-medium">
              Your column
            </th>
            <th scope="col" className="px-3 py-2 font-medium">
              Example
            </th>
            <th scope="col" className="px-4 py-2 font-medium">
              We use it as
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {sheet.columns.map((column) => {
            const value = entry.columns[column.name] ?? "";
            const id = `${base}-${column.name}`;
            return (
              <tr key={column.name}>
                <td className="px-4 py-2 font-medium">
                  <label htmlFor={id}>{column.name}</label>
                </td>
                <td className="max-w-[200px] truncate px-3 py-2 text-fg-muted">
                  {column.samples.map(sample).find(Boolean) ?? ""}
                </td>
                <td className="px-4 py-1.5">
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
                    <option value="">Not needed</option>
                    {table.fields.map((f) => (
                      <option key={f.key} value={f.key}>
                        {f.label}
                        {chosen.has(f.key) && f.key !== value ? " (already picked)" : ""}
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
  );
}
