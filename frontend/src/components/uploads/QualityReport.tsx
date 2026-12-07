"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  validation as api,
  type IssueFilters,
  type IssueGroup,
  type QualitySummary,
  type Validation,
  type ValidationIssue,
} from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { Panel } from "../ui/PageHeader";
import { TONE_CLASSES } from "./labels";
import { SEVERITY_LABEL } from "./mapping";

const POLL_MS = 2000;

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
              Change mapping
            </Link>
          </div>
        </div>
      </Panel>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      {error ? <Notice tone="error">{error}</Notice> : null}
      <SummaryPanel summary={summary} mappingLink={mappingLink} editable={!state.confirmed_at} />
      <ActionsPanel
        groups={summary.groups}
        onShow={(group) => setFilters({ table: group.table, code: group.code, field: group.field })}
      />
      <ConfirmPanel
        state={state}
        summary={summary}
        onConfirm={(exclude) => void act(() => api.confirm(businessId, uploadId, exclude))}
      />
      <IssuesPanel
        businessId={businessId}
        uploadId={uploadId}
        runId={state.run_id}
        summary={summary}
        filters={filters}
        onFilters={setFilters}
      />
    </div>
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

function SummaryPanel({
  summary,
  mappingLink,
  editable,
}: {
  summary: QualitySummary;
  mappingLink: string;
  editable: boolean;
}) {
  const { totals } = summary;
  const unmatched = summary.tables.filter((t) => t.unmatched_columns.length);
  return (
    <Panel
      title="Data quality"
      description="What we found when we checked every row. Nothing in your files was changed or removed."
      actions={
        editable ? (
          <Link href={mappingLink} className="btn btn-secondary btn-sm">
            Change mapping
          </Link>
        ) : undefined
      }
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

function ActionsPanel({
  groups,
  onShow,
}: {
  groups: IssueGroup[];
  onShow: (group: IssueGroup) => void;
}) {
  if (!groups.length)
    return (
      <Panel title="Recommended actions">
        <Notice tone="success">No problems found. Your data is ready.</Notice>
      </Panel>
    );
  return (
    <Panel
      title="Recommended actions"
      description="Most important first. Fix them in your file and upload it again with Replace, or continue if they're acceptable."
    >
      <ul className="-my-3 divide-y divide-line">
        {groups.map((g) => (
          <li
            key={`${g.table}:${g.field}:${g.code}`}
            className="flex flex-wrap items-start gap-3 py-3 text-sm"
          >
            <SeverityBadge severity={g.severity} />
            <span className="min-w-0 flex-1">
              <span className="block font-medium">{g.action}</span>
              <span className="block text-fg-muted">
                {g.table_label}
                {g.field_label ? ` · ${g.field_label}` : ""} ·{" "}
                {g.samples.length
                  ? `${g.count.toLocaleString()} ${g.count === 1 ? "row" : "rows"}, e.g. ${g.samples
                      .map((s) => `${s.sheet} row ${s.row}`)
                      .join(", ")}`
                  : `${g.count.toLocaleString()} ${g.count === 1 ? "column" : "columns"}`}
              </span>
            </span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => onShow(g)}>
              Show
            </button>
          </li>
        ))}
      </ul>
    </Panel>
  );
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

function ConfirmPanel({
  state,
  summary,
  onConfirm,
}: {
  state: Validation;
  summary: QualitySummary;
  onConfirm: (excludeErrorRows: boolean) => void;
}) {
  const [exclude, setExclude] = useState(false);
  const { errors, warnings, received } = summary.totals;

  if (state.confirmed_at)
    return (
      <Notice tone="success">
        Confirmed{state.confirmed_by_name ? ` by ${state.confirmed_by_name}` : ""} on{" "}
        {new Date(state.confirmed_at).toLocaleString()}.{" "}
        {state.exclude_error_rows
          ? `${errors.toLocaleString()} rows that need correction will be left out of the reports. `
          : ""}
        The data is ready for processing.
      </Notice>
    );
  if (state.stage !== "validated") return null;

  const canContinue = !errors || exclude;
  return (
    <Panel title="Continue">
      <div className="flex flex-col gap-4 text-sm">
        {errors ? (
          <>
            <p>
              <span className="font-semibold text-red-600 dark:text-red-300">
                {errors.toLocaleString()} {errors === 1 ? "row needs" : "rows need"} correction.
              </span>{" "}
              The best fix is to correct your file and upload it again with Replace (above); we
              check it again automatically once you confirm the mapping.
            </p>
            <label className="flex items-start gap-2.5">
              <input
                type="checkbox"
                className="mt-0.5 h-4 w-4 accent-brand-600"
                checked={exclude}
                onChange={(e) => setExclude(e.target.checked)}
              />
              <span>
                Leave out the {errors.toLocaleString()} {errors === 1 ? "row" : "rows"} that need
                correction and continue with the other {(received - errors).toLocaleString()}. This
                is recorded and shown with your reports.
              </span>
            </label>
          </>
        ) : (
          <p>
            {warnings
              ? `${warnings.toLocaleString()} ${warnings === 1 ? "row has" : "rows have"} warnings. Check them above; if they're acceptable, continue.`
              : "Every row passed the checks."}
          </p>
        )}
        <div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!canContinue}
            onClick={() => onConfirm(exclude)}
          >
            {warnings ? "Accept warnings and continue" : "Continue"}
          </button>
        </div>
      </div>
    </Panel>
  );
}
