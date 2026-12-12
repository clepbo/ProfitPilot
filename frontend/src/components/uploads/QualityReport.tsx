"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  validation as api,
  type CategoryGroup,
  type IssueFilters,
  type QualitySummary,
  type Validation,
  type ValidationIssue,
} from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { CheckIcon } from "../ui/icons";
import { Panel } from "../ui/PageHeader";
import { TONE_CLASSES } from "./labels";
import { SEVERITY_LABEL } from "./mapping";
import { buildCards, handled, impactText, percent } from "./quality";
import { useWorkspace } from "../workspace/WorkspaceShell";

const POLL_MS = 2000;
const PREVIEW_ROWS = 8;

/**
 * The data check of an upload: progress while it runs, then the
 * data-quality summary (issue #33), the row-level issues (#32) and the
 * confirm step (#34).
 */
export function QualityReport({
  businessId,
  uploadId,
  onStageChange,
}: {
  businessId: string;
  uploadId: string;
  onStageChange: () => void;
}) {
  const [state, setState] = useState<Validation | null>(null);
  const [error, setError] = useState("");
  const [filters, setFilters] = useState<IssueFilters>({});

  const load = useCallback(async () => {
    const result = await api.get(businessId, uploadId);
    if (result.ok) setState(result.data);
    else setError(result.error);
    return result.ok ? result.data : null;
  }, [businessId, uploadId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const running = state?.job?.status === "queued" || state?.job?.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      void load().then((next) => {
        if (next && next.job?.status !== "queued" && next.job?.status !== "running")
          onStageChange();
      });
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, load, onStageChange]);

  async function act(action: () => Promise<{ ok: boolean; error?: string }>) {
    setError("");
    const result = await action();
    if (!result.ok) setError(result.error ?? "Something went wrong.");
    await load();
    onStageChange();
  }

  if (!state)
    return error ? (
      <Notice tone="error">{error}</Notice>
    ) : (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        <Spinner /> Loading the data check…
      </p>
    );

  const mappingLink = `/b/${businessId}/data/${uploadId}/mapping`;
  const summary = state.summary;

  if (!summary) {
    const job = state.job;
    return (
      <Panel title="Checking your data">
        <div className="flex flex-col gap-3 text-sm">
          {error ? <Notice tone="error">{error}</Notice> : null}
          {job?.status === "failed" ? (
            <Notice tone="error">{job.error || "The data check failed."}</Notice>
          ) : (
            <>
              <div
                className="h-1.5 overflow-hidden rounded-full bg-surface-muted"
                role="progressbar"
                aria-label="Checking your data"
                aria-valuenow={job?.progress ?? 0}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <div
                  className="h-full rounded-full bg-brand-500 transition-all"
                  style={{ width: `${job?.progress ?? 0}%` }}
                />
              </div>
              <span className="flex items-center gap-2 text-fg-muted">
                <Spinner className="h-3.5 w-3.5" />
                {job?.status === "running" ? job.step || "Working…" : "Waiting to start…"}
              </span>
            </>
          )}
          <div className="flex gap-2">
            {state.can_retry ? (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void act(() => api.retry(businessId, uploadId))}
              >
                Try again
              </button>
            ) : null}
            <Link href={mappingLink} className="btn btn-secondary btn-sm">
              Change column matches
            </Link>
          </div>
        </div>
      </Panel>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      {error ? <Notice tone="error">{error}</Notice> : null}
      <DataCheck
        businessId={businessId}
        uploadId={uploadId}
        state={state}
        summary={summary}
        mappingLink={mappingLink}
        onConfirm={(exclude, merges) =>
          void act(() => api.confirm(businessId, uploadId, exclude, merges))
        }
      />
      <details className="group">
        <summary className="cursor-pointer text-sm font-medium text-fg-muted hover:text-fg">
          See full details: every table, column and row we checked
        </summary>
        <div className="mt-4 flex flex-col gap-6">
          <SummaryPanel summary={summary} />
          <IssuesPanel
            businessId={businessId}
            uploadId={uploadId}
            runId={state.run_id}
            summary={summary}
            filters={filters}
            onFilters={setFilters}
          />
        </div>
      </details>
    </div>
  );
}

function DataCheck({
  businessId,
  uploadId,
  state,
  summary,
  mappingLink,
  onConfirm,
}: {
  businessId: string;
  uploadId: string;
  state: Validation;
  summary: QualitySummary;
  mappingLink: string;
  onConfirm: (excludeErrorRows: boolean, mergeCategories: string[]) => void;
}) {
  const { business } = useWorkspace();
  const { cards, more } = buildCards(summary);
  const done = handled(summary);
  const impact = impactText(summary.impact, business.currency);
  const fixUrl = api.rowsToFixUrl(businessId, uploadId);
  const editUrl = `/b/${businessId}/data/${uploadId}/edit`;
  const [merge, setMerge] = useState<Record<string, boolean>>({});
  const { errors, received } = summary.totals;
  const confirmed = Boolean(state.confirmed_at);
  const ready = cards.length === 0;
  const merges = (summary.category_groups ?? [])
    .filter((g) => merge[g.id] ?? true)
    .map((g) => g.id);

  return (
    <section id="data-check" className="card scroll-mt-6 overflow-hidden">
      <div className="flex flex-wrap items-start gap-4 px-5 py-5 sm:px-6">
        <span
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full ${
            ready || confirmed
              ? "bg-brand-600 text-white"
              : "bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-200"
          }`}
          aria-hidden="true"
        >
          {ready || confirmed ? (
            <CheckIcon width={20} height={20} strokeWidth={3} />
          ) : (
            <span className="text-lg font-bold">!</span>
          )}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-lg font-semibold">
            {confirmed
              ? "Your data is ready"
              : ready
                ? "Your data is ready"
                : `Almost ready: ${cards.length + more} ${cards.length + more === 1 ? "thing" : "things"} to look at`}
          </h2>
          <p className="text-sm text-fg-muted">
            We checked {received.toLocaleString()} records. Your files weren&apos;t changed.
          </p>
        </div>
        {!confirmed ? (
          <Link href={mappingLink} className="link text-sm">
            Change column matches
          </Link>
        ) : null}
      </div>

      {confirmed ? (
        <Outcome
          state={state}
          errors={errors}
          received={received}
          impact={impact}
          fixUrl={fixUrl}
          editUrl={editUrl}
        />
      ) : null}

      {cards.length && !confirmed ? (
        <ul className="flex flex-col gap-3 border-t border-line px-5 py-5 sm:px-6">
          {cards.map((card) => (
            <li key={card.key} className="rounded-xl border border-line px-4 py-3 text-sm">
              {card.kind === "categories" ? (
                <CategoryCard
                  group={card.group}
                  checked={merge[card.group.id] ?? true}
                  disabled={confirmed}
                  onChange={(value) => setMerge((m) => ({ ...m, [card.group.id]: value }))}
                />
              ) : (
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">
                      <span
                        className={`mr-2 inline-block h-2 w-2 rounded-full align-middle ${
                          card.kind === "errors" ? "bg-red-500" : "bg-amber-500"
                        }`}
                        aria-hidden="true"
                      />
                      {card.title}
                    </p>
                    <p className="mt-0.5 text-fg-muted">
                      {card.kind === "errors" ? card.reasons.join(" · ") : card.body}
                    </p>
                    <RowsPreview
                      businessId={businessId}
                      uploadId={uploadId}
                      filters={card.download}
                    />
                  </div>
                  <span className="flex flex-wrap gap-1">
                    {card.kind === "errors" ? (
                      <Link className="btn btn-secondary btn-sm" href={editUrl}>
                        Fix them here
                      </Link>
                    ) : null}
                    <a
                      className="btn btn-ghost btn-sm"
                      href={
                        card.kind === "errors"
                          ? fixUrl
                          : api.issuesCsvUrl(businessId, uploadId, card.download)
                      }
                      download
                    >
                      {card.kind === "errors" ? "Download rows to fix" : "Download the rows"}
                    </a>
                  </span>
                </div>
              )}
            </li>
          ))}
          {more ? (
            <li className="text-sm text-fg-muted">
              And {more} more, listed in the full details below.
            </li>
          ) : null}
        </ul>
      ) : null}

      {done.length && !confirmed ? (
        <div className="border-t border-line px-5 py-4 text-sm sm:px-6">
          <p className="text-fg-muted">
            <span className="font-medium text-fg">Handled for you:</span> {done.join("; ")}.
          </p>
        </div>
      ) : null}

      <div className="border-t border-line bg-surface-muted/50 px-5 py-4 sm:px-6">
        {confirmed ? (
          <p className="text-sm text-fg-muted">
            {state.decisions?.auto
              ? "Done for you"
              : `Confirmed${state.confirmed_by_name ? ` by ${state.confirmed_by_name}` : ""}`}{" "}
            on {new Date(state.confirmed_at ?? "").toLocaleString()}. Your reports will use this
            data.
          </p>
        ) : state.stage === "validated" ? (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onConfirm(errors > 0, merges)}
            >
              {errors ? "Leave them out and continue" : "Continue"}
            </button>
            {errors ? (
              <span className="min-w-0 flex-1 text-fg-muted">
                We&apos;ll leave out {errors.toLocaleString()} {errors === 1 ? "row" : "rows"} (
                {percent(errors, received)}
                {impact?.worth ? `, ${impact.worth}` : ""}). Your reports won&apos;t include{" "}
                {errors === 1 ? "it" : "them"}. To fix them, use{" "}
                <Link className="link" href={editUrl}>
                  Fix them here
                </Link>{" "}
                and correct the red cells, or download the rows and add the corrected file with{" "}
                <strong>Add more files</strong>.
                {impact?.warning ? (
                  <span className="mt-1 block text-amber-800 dark:text-amber-200">
                    {impact.warning}
                  </span>
                ) : null}
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}

/** What happened, in one or two lines, once the data is confirmed. */
function Outcome({
  state,
  errors,
  received,
  impact,
  fixUrl,
  editUrl,
}: {
  state: Validation;
  errors: number;
  received: number;
  impact: ReturnType<typeof impactText>;
  fixUrl: string;
  editUrl: string;
}) {
  const merged = state.decisions?.merge_categories ?? [];
  if (!state.exclude_error_rows && merged.length === 0) return null;
  return (
    <div className="flex flex-col gap-2 border-t border-line px-5 py-4 text-sm sm:px-6">
      {state.exclude_error_rows ? (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>
            We left out {errors.toLocaleString()} {errors === 1 ? "row" : "rows"} that couldn&apos;t
            be used ({percent(errors, received)} of your rows
            {impact?.worth ? `, ${impact.worth}` : ""}). Your reports don&apos;t include{" "}
            {errors === 1 ? "it" : "them"} and say so. Fix them here in a few clicks, or add a
            corrected file with <strong>Add more files</strong> and we&apos;ll check again.
          </span>
          <Link className="btn btn-secondary btn-sm" href={editUrl}>
            Fix them here
          </Link>
          <a className="link" href={fixUrl} download>
            Download rows to fix
          </a>
          {impact?.warning ? (
            <span className="block w-full text-amber-800 dark:text-amber-200">
              {impact.warning}
            </span>
          ) : null}
        </p>
      ) : null}
      {merged.map((m) => (
        <p key={m.id} className="text-fg-muted">
          Treated {m.from.map((f) => `“${f}”`).join(" and ")} as “{m.into}”.
        </p>
      ))}
    </div>
  );
}

function CategoryCard({
  group,
  checked,
  disabled,
  onChange,
}: {
  group: CategoryGroup;
  checked: boolean;
  disabled: boolean;
  onChange: (value: boolean) => void;
}) {
  const others = group.variants.filter((v) => v.text !== group.preferred).map((v) => v.text);
  return (
    <label className="flex items-start gap-3">
      <input
        type="checkbox"
        className="mt-1 h-4 w-4 accent-brand-600"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="min-w-0">
        <span className="block font-medium">
          Treat {others.map((o) => `“${o}”`).join(" and ")} as “{group.preferred}”
        </span>
        <span className="block text-fg-muted">
          They look like the same {group.field_label.toLowerCase()} in{" "}
          {group.table_label.toLowerCase()}, spelled differently. Untick to keep them separate.
        </span>
      </span>
    </label>
  );
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: string }) {
  return (
    <div className="rounded-xl border border-line px-4 py-3">
      <div className={`text-2xl font-semibold tabular-nums ${tone ?? ""}`}>
        {value.toLocaleString()}
      </div>
      <div className="text-sm text-fg-muted">{label}</div>
    </div>
  );
}

function SummaryPanel({ summary }: { summary: QualitySummary }) {
  const { totals } = summary;
  const unmatched = summary.tables.filter((t) => t.unmatched_columns.length);
  return (
    <Panel
      title="Data quality"
      description="What we found when we checked every row. Nothing in your files was changed or removed."
    >
      <div className="flex flex-col gap-6">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Records received" value={totals.received} />
          <Stat label="Valid" value={totals.valid} tone="text-brand-700 dark:text-brand-300" />
          <Stat
            label="With warnings"
            value={totals.warnings}
            tone={totals.warnings ? "text-amber-600 dark:text-amber-300" : ""}
          />
          <Stat
            label="Need correction"
            value={totals.errors}
            tone={totals.errors ? "text-red-600 dark:text-red-300" : ""}
          />
        </div>

        <div className="-mx-5 overflow-x-auto sm:-mx-6">
          <table className="w-full min-w-[560px] text-left text-sm">
            <thead className="border-b border-line text-xs text-fg-muted">
              <tr>
                <th scope="col" className="px-5 py-2 font-medium sm:px-6">
                  Table
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  From
                </th>
                {["Received", "Valid", "Warnings", "Need correction"].map((h) => (
                  <th key={h} scope="col" className="px-3 py-2 text-right font-medium last:pr-5">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {summary.tables.map((t) => (
                <tr key={t.table}>
                  <td className="px-5 py-2 font-medium sm:px-6">{t.label}</td>
                  <td className="px-3 py-2 text-fg-muted">
                    {t.sheets.map((s) => s.sheet).join(", ")}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {t.received.toLocaleString()}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{t.valid.toLocaleString()}</td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {t.warnings.toLocaleString()}
                  </td>
                  <td
                    className={`px-3 py-2 pr-5 text-right tabular-nums sm:pr-6 ${t.errors ? "font-semibold text-red-600 dark:text-red-300" : ""}`}
                  >
                    {t.errors.toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="grid gap-6 md:grid-cols-2">
          <div className="text-sm">
            <h3 className="mb-2 font-medium">Missing or unmatched fields</h3>
            <ul className="flex flex-col gap-1.5 text-fg-muted">
              {unmatched.map((t) => (
                <li key={t.table}>
                  {t.label}: column{t.unmatched_columns.length === 1 ? "" : "s"}{" "}
                  {t.unmatched_columns.map((c) => `“${c}”`).join(", ")} not used
                </li>
              ))}
              {summary.tables
                .filter((t) => t.unmapped_fields.length)
                .map((t) => (
                  <li key={`${t.table}-fields`}>
                    {t.label}: no {t.unmapped_fields.map((f) => f.label.toLowerCase()).join(", ")}
                  </li>
                ))}
              {summary.missing_tables.length ? (
                <li>
                  Not uploaded (optional): {summary.missing_tables.map((t) => t.label).join(", ")}
                </li>
              ) : null}
              {!unmatched.length &&
              !summary.missing_tables.length &&
              !summary.tables.some((t) => t.unmapped_fields.length) ? (
                <li>Every column and field is matched.</li>
              ) : null}
            </ul>
          </div>
          {summary.notes.length || summary.unchecked.length ? (
            <div className="text-sm">
              <h3 className="mb-2 font-medium">Good to know</h3>
              <ul className="flex flex-col gap-1.5 text-fg-muted">
                {[...summary.notes, ...summary.unchecked].map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      </div>
    </Panel>
  );
}

function SeverityBadge({ severity }: { severity: "error" | "warning" }) {
  const tone =
    severity === "error"
      ? TONE_CLASSES.error
      : "bg-amber-50 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200";
  return <span className={`badge shrink-0 ${tone}`}>{SEVERITY_LABEL[severity]}</span>;
}

function IssuesPanel({
  businessId,
  uploadId,
  runId,
  summary,
  filters,
  onFilters,
}: {
  businessId: string;
  uploadId: string;
  runId: string | null;
  summary: QualitySummary;
  filters: IssueFilters;
  onFilters: (filters: IssueFilters) => void;
}) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{
    issues: ValidationIssue[];
    total: number;
    pages: number;
  } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPage(1);
  }, [filters]);

  useEffect(() => {
    let cancelled = false;
    void api.issues(businessId, uploadId, filters, page).then((result) => {
      if (cancelled) return;
      if (result.ok) setData(result.data);
      else setError(result.error);
    });
    return () => {
      cancelled = true;
    };
  }, [businessId, uploadId, runId, filters, page]);

  if (!summary.groups.length) return null;
  const capped = summary.groups.filter((g) => g.count > g.stored);
  const filtered = Boolean(filters.table || filters.severity || filters.code);

  return (
    <Panel
      title="Issues by row"
      description="Each problem with where to find it in your file and how to fix it."
    >
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label className="sr-only" htmlFor="issue-severity">
            Severity
          </label>
          <select
            id="issue-severity"
            className="input w-auto py-1.5"
            value={filters.severity ?? ""}
            onChange={(e) => onFilters({ ...filters, severity: e.target.value || undefined })}
          >
            <option value="">All issues</option>
            <option value="error">Needs correction</option>
            <option value="warning">Warnings</option>
          </select>
          <label className="sr-only" htmlFor="issue-table">
            Table
          </label>
          <select
            id="issue-table"
            className="input w-auto py-1.5"
            value={filters.table ?? ""}
            onChange={(e) =>
              onFilters({ severity: filters.severity, table: e.target.value || undefined })
            }
          >
            <option value="">All tables</option>
            {summary.tables.map((t) => (
              <option key={t.table} value={t.table}>
                {t.label}
              </option>
            ))}
          </select>
          {filtered ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => onFilters({})}>
              Clear filters
            </button>
          ) : null}
          {data ? (
            <span className="ml-auto text-fg-muted">
              {data.total.toLocaleString()} {data.total === 1 ? "issue" : "issues"}
            </span>
          ) : null}
        </div>
        {error ? <Notice tone="error">{error}</Notice> : null}
        {data ? (
          <div className="-mx-5 overflow-x-auto sm:-mx-6">
            <table className="w-full min-w-[720px] text-left text-sm">
              <thead className="border-b border-line text-xs text-fg-muted">
                <tr>
                  <th scope="col" className="px-5 py-2 font-medium sm:px-6">
                    Where
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    Problem
                  </th>
                  <th scope="col" className="px-5 py-2 font-medium sm:px-6">
                    Suggested fix
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line align-top">
                {data.issues.map((i) => (
                  <tr key={i.id}>
                    <td className="whitespace-nowrap px-5 py-2.5 sm:px-6">
                      <span className="block font-medium">
                        {i.sheet}
                        {i.row ? `, row ${i.row.toLocaleString()}` : ""}
                      </span>
                      <span className="block text-xs text-fg-muted">{i.column}</span>
                    </td>
                    <td className="px-3 py-2.5">
                      <span className="flex flex-col items-start gap-1">
                        <SeverityBadge severity={i.severity} />
                        <span>{i.message}</span>
                      </span>
                    </td>
                    <td className="px-5 py-2.5 text-fg-muted sm:px-6">{i.suggestion}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="flex items-center gap-2 text-sm text-fg-muted">
            <Spinner /> Loading issues…
          </p>
        )}
        {data && data.pages > 1 ? (
          <div className="flex items-center justify-end gap-2 text-sm">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
            >
              Previous
            </button>
            <span className="text-fg-muted">
              Page {page} of {data.pages}
            </span>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={page >= data.pages}
              onClick={() => setPage(page + 1)}
            >
              Next
            </button>
          </div>
        ) : null}
        {capped.length ? (
          <p className="text-xs text-fg-muted">
            For very common problems we list the first {capped[0]?.stored} rows; the counts above
            include every row.
          </p>
        ) : null}
      </div>
    </Panel>
  );
}

/** The first few problem rows of a card, shown in place. */
function RowsPreview({
  businessId,
  uploadId,
  filters,
}: {
  businessId: string;
  uploadId: string;
  filters: IssueFilters;
}) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<ValidationIssue[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (!next || rows) return;
    const result = await api.issues(businessId, uploadId, filters);
    if (result.ok) {
      setRows(result.data.issues.slice(0, PREVIEW_ROWS));
      setTotal(result.data.total);
    } else setError(result.error);
  }

  return (
    <div className="mt-1.5">
      <button
        type="button"
        className="link text-sm"
        aria-expanded={open}
        onClick={() => void toggle()}
      >
        {open ? "Hide rows" : "See which rows"}
      </button>
      {open ? (
        error ? (
          <p className="mt-2 text-red-700 dark:text-red-300">{error}</p>
        ) : !rows ? (
          <p className="mt-2 flex items-center gap-2 text-fg-muted">
            <Spinner className="h-3.5 w-3.5" /> Loading…
          </p>
        ) : (
          <div className="mt-2 overflow-x-auto rounded-lg border border-line">
            <table className="w-full min-w-[560px] text-left text-xs">
              <thead className="border-b border-line text-fg-muted">
                <tr>
                  <th scope="col" className="px-3 py-1.5 font-medium">
                    Where
                  </th>
                  <th scope="col" className="px-3 py-1.5 font-medium">
                    Column
                  </th>
                  <th scope="col" className="px-3 py-1.5 font-medium">
                    Value
                  </th>
                  <th scope="col" className="px-3 py-1.5 font-medium">
                    What&apos;s wrong
                  </th>
                  <th scope="col" className="px-3 py-1.5 font-medium">
                    How to fix
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.map((issue) => (
                  <tr key={issue.id}>
                    <td className="whitespace-nowrap px-3 py-1.5">
                      {issue.sheet}
                      {issue.row !== null ? `, row ${issue.row.toLocaleString()}` : ""}
                    </td>
                    <td className="px-3 py-1.5">{issue.column}</td>
                    <td className="max-w-[140px] truncate px-3 py-1.5 font-mono">{issue.value}</td>
                    <td className="px-3 py-1.5">{issue.message}</td>
                    <td className="px-3 py-1.5 text-fg-muted">{issue.suggestion}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {total > rows.length ? (
              <p className="border-t border-line px-3 py-1.5 text-fg-muted">
                Showing {rows.length} of {total.toLocaleString()}. The download has them all.
              </p>
            ) : null}
          </div>
        )
      ) : null}
    </div>
  );
}
