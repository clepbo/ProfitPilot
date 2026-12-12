"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  editor,
  type EditorField,
  type EditorOverview,
  type EditorPage,
  type EditorRow,
  type EditorSheet,
  type EditorView,
} from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { ArrowLeftIcon, CheckIcon } from "../ui/icons";
import { PageHeader } from "../ui/PageHeader";
import { useWorkspace } from "../workspace/WorkspaceShell";
import {
  isRemoved,
  plural,
  rowKey,
  setCell,
  setRemoved,
  shown,
  toChanges,
  type Pending,
} from "./editing";

const POLL_MS = 2000;
const sheetId = (s: { file_id: string; sheet: string }) => `${s.file_id}|${s.sheet}`;

const PLACEHOLDER: Partial<Record<EditorField["type"], string>> = {
  date: "2026-06-30",
  datetime: "2026-06-30 18:30",
  number: "0",
};

/**
 * The in-app editor: fix the rows the data check can't use, or adjust any
 * row, like in a spreadsheet. Changes go into the reports after a save; the
 * uploaded file stays as it was, and the data with the changes can be
 * downloaded to keep.
 */
export function DataEditor() {
  const { business, can } = useWorkspace();
  const { uploadId } = useParams<{ uploadId: string }>();
  const back = `/b/${business.id}/data/${uploadId}`;
  const [overview, setOverview] = useState<EditorOverview | null>(null);
  const [view, setView] = useState<EditorView>("fix");
  const [sheet, setSheet] = useState("");
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [data, setData] = useState<EditorPage | null>(null);
  const [loading, setLoading] = useState(false);
  const [pending, setPending] = useState<Pending>({});
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [saving, setSaving] = useState(false);

  const loadOverview = useCallback(async () => {
    const result = await editor.overview(business.id, uploadId);
    if (!result.ok) {
      setError(result.error);
      return null;
    }
    setOverview(result.data);
    return result.data;
  }, [business.id, uploadId]);

  useEffect(() => {
    // Fetch on mount; setState follows the await.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadOverview().then((o) => {
      if (o && o.rows_to_fix === 0) setView("all");
    });
  }, [loadOverview]);

  const sheets = useMemo(() => overview?.sheets ?? [], [overview]);
  // "Your changes" opens on a sheet that has some, unless one was picked.
  const chosen =
    sheets.find((s) => sheetId(s) === sheet) ??
    (view === "changed" ? sheets.find((s) => s.changed_rows > 0) : undefined) ??
    sheets[0];
  const busy = Boolean(overview && (overview.checking || overview.stage === "processed"));

  const fileId = chosen?.file_id;
  const sheetName = chosen?.sheet;
  const ready = overview !== null;
  const loadRows = useCallback(async () => {
    if (!ready || !fileId) return;
    setLoading(true);
    const result = await editor.rows(business.id, uploadId, {
      view,
      page,
      ...(view === "fix" ? {} : { file_id: fileId, sheet: sheetName, q: query }),
    });
    setLoading(false);
    if (result.ok) setData(result.data);
    else setError(result.error);
  }, [business.id, uploadId, view, page, query, fileId, sheetName, ready]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadRows();
  }, [loadRows]);

  // After a save the data is checked again; follow it, then show the new state.
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(() => {
      void loadOverview().then((o) => {
        if (o && !o.checking && o.stage !== "processed") void loadRows();
      });
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [busy, loadOverview, loadRows]);

  const changes = Object.keys(pending).length;
  useEffect(() => {
    if (!changes) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [changes]);

  const groups = useMemo(() => {
    const rows = data?.rows ?? [];
    const order: string[] = [];
    const byKey: Record<string, EditorRow[]> = {};
    for (const row of rows) {
      const key = sheetId(row);
      if (!byKey[key]) {
        byKey[key] = [];
        order.push(key);
      }
      byKey[key].push(row);
    }
    return order
      .map((key) => ({ sheet: sheets.find((s) => sheetId(s) === key), rows: byKey[key] }))
      .filter((g): g is { sheet: EditorSheet; rows: EditorRow[] } => Boolean(g.sheet));
  }, [data, sheets]);

  function switchTo(next: () => void) {
    if (
      changes &&
      !window.confirm("You have changes that aren't saved. Leave them and switch anyway?")
    )
      return;
    setPending({});
    setSaved("");
    next();
  }

  async function save() {
    setSaving(true);
    setError("");
    const result = await editor.save(business.id, uploadId, toChanges(pending));
    setSaving(false);
    if (!result.ok) return setError(result.error);
    setPending({});
    // The data is checked again from now; don't show the old state meanwhile.
    setOverview((o) => (o ? { ...o, checking: true } : o));
    const { edited, removed, undone } = result.data;
    const parts = [
      edited ? `${plural(edited, "row")} changed` : "",
      removed ? `${plural(removed, "row")} removed` : "",
      undone ? `${plural(undone, "change")} taken back` : "",
    ].filter(Boolean);
    setSaved(`Saved: ${parts.join(", ") || "no changes"}.`);
    await loadOverview();
  }

  async function undoAll() {
    if (
      !window.confirm(
        "Take back every change you made here? Your data goes back to how you uploaded it.",
      )
    )
      return;
    setError("");
    const result = await editor.undoAll(business.id, uploadId);
    if (!result.ok) return setError(result.error);
    setPending({});
    setOverview((o) => (o ? { ...o, checking: true } : o));
    setSaved("All your changes were taken back.");
    await loadOverview();
  }

  if (!can("manage_datasets"))
    return <Notice tone="info">Only Owners and Analysts can see and change data.</Notice>;
  if (!overview)
    return error ? (
      <Notice tone="error">{error}</Notice>
    ) : (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        <Spinner /> Loading your data…
      </p>
    );

  const editable = overview.can_edit && !busy;
  const ownChanges = overview.edited_rows + overview.removed_rows;
  const tabs: { key: EditorView; label: string }[] = [
    ...(overview.rows_to_fix || view === "fix"
      ? [{ key: "fix" as const, label: `Needs fixing (${overview.rows_to_fix.toLocaleString()})` }]
      : []),
    { key: "all", label: "All rows" },
    ...(ownChanges || view === "changed"
      ? [{ key: "changed" as const, label: `Your changes (${ownChanges.toLocaleString()})` }]
      : []),
  ];

  return (
    <div className="max-w-6xl pb-24">
      <Link href={back} className="link mb-4 inline-flex items-center gap-1 text-sm">
        <ArrowLeftIcon width={16} height={16} /> Back to your upload
      </Link>
      <PageHeader
        title="Fix and edit your data"
        description="Change any cell like in a spreadsheet, then save. Your reports update by themselves. The file you uploaded isn't changed."
        actions={
          <>
            {ownChanges && editable ? (
              <button type="button" className="btn btn-ghost" onClick={() => void undoAll()}>
                Undo all my changes
              </button>
            ) : null}
            <a
              className="btn btn-secondary"
              href={editor.downloadUrl(business.id, uploadId)}
              download
            >
              Download my data
            </a>
          </>
        }
      />

      <div className="flex flex-col gap-4">
        {busy ? (
          <Notice tone="info">
            <span className="inline-flex items-center gap-2">
              <Spinner /> We&apos;re checking your changes and updating your reports. This takes a
              few seconds.
            </span>
          </Notice>
        ) : null}
        {!busy && !overview.can_edit ? (
          <Notice tone="info">{overview.blocked_reason}</Notice>
        ) : null}
        {saved && !busy ? (
          <Notice tone="success">
            {saved}{" "}
            {overview.rows_to_fix
              ? `${plural(overview.rows_to_fix, "row")} still ${overview.rows_to_fix === 1 ? "needs" : "need"} fixing.`
              : "Every row can be used now."}{" "}
            {overview.stage === "validated" ? (
              <>
                That&apos;s more than before (a removed row can leave rows that point to it without
                a match), so your reports wait for you.{" "}
                <Link href={back} className="link font-medium">
                  Review and continue
                </Link>
              </>
            ) : (
              <Link href={back} className="link font-medium">
                See your upload
              </Link>
            )}
          </Notice>
        ) : null}
        {error ? <Notice tone="error">{error}</Notice> : null}
      </div>

      {busy ? null : (
        <div className="mt-4 flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex rounded-lg border border-line p-0.5" role="tablist">
              {tabs.map((t) => (
                <button
                  key={t.key}
                  type="button"
                  role="tab"
                  aria-selected={view === t.key}
                  className={`rounded-md px-3 py-1.5 text-sm font-medium ${
                    view === t.key ? "bg-brand-600 text-white" : "text-fg-muted hover:text-fg"
                  }`}
                  onClick={() =>
                    switchTo(() => {
                      setView(t.key);
                      setPage(1);
                    })
                  }
                >
                  {t.label}
                </button>
              ))}
            </div>
            {view !== "fix" && sheets.length > 1 ? (
              <select
                className="input w-auto"
                aria-label="Sheet"
                value={chosen ? sheetId(chosen) : ""}
                onChange={(e) =>
                  switchTo(() => {
                    setSheet(e.target.value);
                    setPage(1);
                  })
                }
              >
                {sheets.map((s) => (
                  <option key={sheetId(s)} value={sheetId(s)}>
                    {s.table_label === s.sheet ? s.sheet : `${s.table_label}: ${s.sheet}`}
                    {s.corrections ? " (your corrections)" : ""}
                    {s.changed_rows ? ` · ${plural(s.changed_rows, "change")}` : ""}
                  </option>
                ))}
              </select>
            ) : null}
            {view === "all" ? (
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  switchTo(() => {
                    setQuery(search.trim());
                    setPage(1);
                  });
                }}
              >
                <input
                  className="input w-56"
                  type="search"
                  placeholder="Find a value"
                  aria-label="Find a value"
                  value={search}
                  maxLength={100}
                  onChange={(e) => setSearch(e.target.value)}
                />
                <button type="submit" className="btn btn-secondary">
                  Find
                </button>
              </form>
            ) : null}
            {loading ? <Spinner /> : null}
          </div>

          {data && data.rows.length === 0 && !loading ? (
            <div className="card px-5 py-8 text-center text-sm text-fg-muted">
              {view === "fix" ? (
                <span className="inline-flex items-center gap-2 font-medium text-fg">
                  <CheckIcon width={16} height={16} strokeWidth={3} /> Nothing needs fixing. Every
                  row can be used.
                </span>
              ) : view === "changed" ? (
                "You haven't changed anything in this sheet yet."
              ) : query ? (
                `No rows contain “${query}”.`
              ) : (
                "This sheet has no rows."
              )}
            </div>
          ) : null}

          {view === "fix" && data?.rows.length ? (
            <p className="text-sm text-fg-muted">
              Red cells are the problem. Point at one to see what&apos;s wrong. Fix it, or remove
              the row if it shouldn&apos;t be there (a total line, a test sale).
              {!data.listed_all
                ? ` This list holds the first ${overview.rows_to_fix_listed.toLocaleString()}; fix these and save to see the rest.`
                : ""}
            </p>
          ) : null}

          {groups.map((g) => (
            <SheetTable
              key={sheetId(g.sheet)}
              sheet={g.sheet}
              rows={g.rows}
              showTitle={view === "fix"}
              pending={pending}
              editable={editable}
              onCell={(row, field, text) => setPending((p) => setCell(p, row, field, text))}
              onRemoved={(row, removed) => setPending((p) => setRemoved(p, row, removed))}
            />
          ))}

          {data && data.pages > 1 ? (
            <div className="flex items-center justify-between text-sm text-fg-muted">
              <span>
                Page {data.page} of {data.pages} · {plural(data.total, "row")}
              </span>
              <span className="flex gap-2">
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={data.page <= 1}
                  onClick={() => switchTo(() => setPage(data.page - 1))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={data.page >= data.pages}
                  onClick={() => switchTo(() => setPage(data.page + 1))}
                >
                  Next
                </button>
              </span>
            </div>
          ) : null}
        </div>
      )}

      {changes ? (
        <div className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-surface/95 px-4 py-3 shadow-lg backdrop-blur">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3">
            <span className="flex-1 text-sm">
              <span className="font-medium">{plural(changes, "row")} changed.</span>{" "}
              <span className="text-fg-muted">Save to check them and update your reports.</span>
            </span>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setPending({})}
              disabled={saving}
            >
              Discard
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void save()}
              disabled={saving || !editable}
            >
              {saving ? <Spinner /> : null} Save changes
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function SheetTable({
  sheet,
  rows,
  showTitle,
  pending,
  editable,
  onCell,
  onRemoved,
}: {
  sheet: EditorSheet;
  rows: EditorRow[];
  showTitle: boolean;
  pending: Pending;
  editable: boolean;
  onCell: (row: EditorRow, field: string, text: string) => void;
  onRemoved: (row: EditorRow, removed: boolean) => void;
}) {
  return (
    <section className="card overflow-hidden">
      {showTitle ? (
        <h2 className="border-b border-line px-4 py-3 text-sm font-semibold">
          {sheet.table_label}{" "}
          <span className="font-normal text-fg-muted">
            · {sheet.file_name} / {sheet.sheet}
          </span>
        </h2>
      ) : null}
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="bg-surface-muted text-left text-xs text-fg-muted">
              <th className="sticky left-0 z-10 bg-surface-muted px-3 py-2 font-medium">Row</th>
              {sheet.fields.map((f) => (
                <th key={f.key} className="min-w-36 px-2 py-2 font-medium whitespace-nowrap">
                  {f.label}
                  {f.required ? <span className="text-red-600"> *</span> : null}
                </th>
              ))}
              <th className="px-3 py-2">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const removed = isRemoved(pending, row);
              const typed = pending[rowKey(row)]?.values ?? {};
              const problems = Object.fromEntries(
                row.problems.map((p) => [p.field, `${p.message} ${p.suggestion}`]),
              );
              return (
                <tr
                  key={rowKey(row)}
                  className={`border-t border-line align-top ${removed ? "opacity-50" : ""}`}
                >
                  <td className="sticky left-0 z-10 bg-surface px-3 py-2 whitespace-nowrap">
                    <span className={removed ? "line-through" : ""}>
                      {showTitle ? `Row ${row.row.toLocaleString()}` : row.where}
                    </span>
                    {row.problems.length && !removed ? (
                      <span className="block w-40 text-xs sm:w-52 whitespace-normal text-red-700 dark:text-red-300">
                        {row.problems[0]?.message}
                        {row.problems.length > 1 ? ` (+${row.problems.length - 1} more)` : ""}
                      </span>
                    ) : null}
                    {removed ? <span className="block text-xs">Removed</span> : null}
                  </td>
                  {sheet.fields.map((f) => {
                    const problem = problems[f.key];
                    const changed = f.key in typed || row.edited.includes(f.key);
                    const fixedNow = problem && f.key in typed;
                    return (
                      <td key={f.key} className="px-1 py-1">
                        <input
                          className={`w-full min-w-32 rounded-md border px-2 py-1.5 text-sm outline-none placeholder:opacity-0 focus:border-brand-500 focus:ring-2 focus:placeholder:opacity-60 focus:ring-brand-500/30 disabled:cursor-not-allowed ${
                            problem && !fixedNow && !removed
                              ? "border-red-400 bg-red-50 dark:border-red-700 dark:bg-red-950/40"
                              : changed
                                ? "border-amber-300 bg-amber-50 dark:border-amber-700 dark:bg-amber-950/30"
                                : "border-transparent bg-transparent hover:border-line"
                          }`}
                          value={shown(pending, row, f.key)}
                          placeholder={PLACEHOLDER[f.type] ?? ""}
                          title={problem && !fixedNow ? problem : undefined}
                          aria-label={`${f.label}, row ${row.row}`}
                          aria-invalid={Boolean(problem && !fixedNow) || undefined}
                          disabled={!editable || removed}
                          maxLength={500}
                          inputMode={f.type === "number" ? "decimal" : undefined}
                          onChange={(e) => onCell(row, f.key, e.target.value)}
                        />
                      </td>
                    );
                  })}
                  <td className="px-3 py-1.5 whitespace-nowrap">
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={!editable}
                      onClick={() => onRemoved(row, !removed)}
                    >
                      {removed ? "Bring back" : "Remove row"}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
