"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  changeTone,
  coverageLine,
  exportUrl,
  formatDate,
  formatValue,
  reports,
  shiftAnchor,
  type Faq,
  type Metric,
  type PeriodKind,
  type Report,
  type ReportQuery,
  type Section,
} from "@/lib/reports";
import { Notice, Spinner } from "../auth/ui";
import { PageHeader } from "../ui/PageHeader";
import {
  ArrowRightIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  DownloadIcon,
  InfoIcon,
  QuestionIcon,
  TrendDownIcon,
  TrendUpIcon,
  UploadIcon,
} from "../ui/icons";
import { useWorkspace } from "../workspace/WorkspaceShell";
import { DetailTables } from "./DetailTables";
import { TrendChart } from "./TrendChart";

const KINDS: { kind: PeriodKind; label: string }[] = [
  { kind: "week", label: "Week" },
  { kind: "month", label: "Month" },
  { kind: "quarter", label: "Quarter" },
  { kind: "year", label: "Year" },
  { kind: "all", label: "All time" },
];

type State =
  | { kind: "loading" }
  | { kind: "none" }
  | { kind: "error"; message: string }
  | { kind: "ready"; report: Report; refreshing: boolean };

export function ReportsPage() {
  const { business, can } = useWorkspace();
  const [query, setQuery] = useState<ReportQuery>({});
  const [state, setState] = useState<State>({ kind: "loading" });

  const load = useCallback(
    async (next: ReportQuery) => {
      setState((s) => (s.kind === "ready" ? { ...s, refreshing: true } : { kind: "loading" }));
      const result = await reports.latest(business.id, next);
      if (result.ok) setState({ kind: "ready", report: result.data, refreshing: false });
      else if (result.status === 404) setState({ kind: "none" });
      else setState({ kind: "error", message: result.error });
    },
    [business.id],
  );

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load(query);
  }, [load, query]);

  if (state.kind === "loading") {
    return (
      <div>
        <PageHeader title="Reports" description={`How ${business.name} is doing`} />
        <div className="flex items-center gap-2 text-fg-muted" role="status">
          <Spinner /> Working out your numbers…
        </div>
      </div>
    );
  }
  if (state.kind === "none") {
    return (
      <div>
        <PageHeader title="Reports" description={`How ${business.name} is doing`} />
        <EmptyReports base={`/b/${business.id}`} canUpload={can("manage_datasets")} />
      </div>
    );
  }
  if (state.kind === "error") {
    return (
      <div>
        <PageHeader title="Reports" />
        <Notice tone="error">{state.message}</Notice>
      </div>
    );
  }

  const { report, refreshing } = state;
  const sections = report.sections.filter((s) => !s.missing);
  const missing = report.sections.filter((s) => s.missing);
  const byKey = Object.fromEntries(report.sections.map((s) => [s.key, s]));

  return (
    <div aria-busy={refreshing}>
      <PageHeader
        title="Reports"
        description={
          <>
            {report.period.label}
            {report.previous ? `, compared with ${report.previous.label}` : ""}
          </>
        }
        actions={<ExportButtons businessId={business.id} report={report} />}
      />
      <PeriodBar report={report} query={query} onChange={setQuery} busy={refreshing} />
      <CoverageBar report={report} base={`/b/${business.id}`} canFix={can("manage_datasets")} />
      {report.notes.length ? (
        <ul className="mb-6 flex flex-col gap-1 text-sm text-fg-muted">
          {report.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      ) : null}

      <Headline report={report} sections={byKey} />

      <div className="mt-8 flex flex-col gap-6">
        {sections.map((section) => (
          <SectionCard key={section.key} section={section} report={report} />
        ))}
      </div>

      <FaqSection faq={report.faq ?? []} />

      {missing.length ? (
        <section className="mt-8" aria-labelledby="more-reports">
          <h2 id="more-reports" className="text-base font-semibold">
            More you can see
          </h2>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">
            {missing.map((s) => (
              <li key={s.key} className="card flex items-start gap-3 p-4 text-sm">
                <InfoIcon className="mt-0.5 shrink-0 text-fg-muted" />
                <span>
                  <span className="font-medium">{s.title}.</span>{" "}
                  <span className="text-fg-muted">{s.missing}</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <p className="mt-10 text-xs text-fg-muted">
        From your data processed on{" "}
        {report.run.finished_at ? formatDate(report.run.finished_at) : "—"} (
        {report.run.module_name} {report.run.module_version}). Your data runs from{" "}
        {report.run.data_start ? formatDate(report.run.data_start) : "—"} to{" "}
        {report.run.data_end ? formatDate(report.run.data_end) : "—"}.
      </p>
    </div>
  );
}

/** Download what's on screen. Plain links: the browser saves the file the
 * API sends, with the session cookie, and nothing is kept in storage. */
function ExportButtons({ businessId, report }: { businessId: string; report: Report }) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label="Download this report">
      <a
        className="btn btn-primary btn-sm"
        href={exportUrl(businessId, report, "pdf")}
        download
        title="A colourful report to print or share"
      >
        <DownloadIcon width={16} height={16} />
        PDF
      </a>
      <a
        className="btn btn-secondary btn-sm"
        href={exportUrl(businessId, report, "xlsx")}
        download
        title="Every table, with charts, to work with in Excel"
      >
        <DownloadIcon width={16} height={16} />
        Excel
      </a>
    </div>
  );
}

const TOPIC_DOT: Record<string, string> = {
  sales: "bg-blue-500",
  products: "bg-orange-500",
  customers: "bg-violet-500",
  outlets: "bg-teal-500",
  profit: "bg-green-600",
  inventory: "bg-pink-400",
};

/** Questions an owner might ask, answered from this report's numbers. */
export function FaqSection({ faq }: { faq: Faq[] }) {
  if (!faq.length) return null;
  return (
    <section className="mt-10" aria-labelledby="report-faq">
      <div className="flex items-center gap-2">
        <QuestionIcon className="text-brand-600 dark:text-brand-400" />
        <h2 id="report-faq" className="text-base font-semibold">
          Questions you might ask
        </h2>
      </div>
      <p className="mt-1 text-sm text-fg-muted">Answered from your own numbers for this period.</p>
      <div className="card mt-4 divide-y divide-line overflow-hidden">
        {faq.map((item, i) => (
          <details key={item.key} className="group" open={i < 3}>
            <summary className="flex cursor-pointer list-none items-center gap-3 px-5 py-3.5 font-medium hover:bg-surface-muted">
              <span
                aria-hidden="true"
                className={`h-2.5 w-2.5 shrink-0 rounded-full ${TOPIC_DOT[item.topic] ?? "bg-brand-500"}`}
              />
              <span className="flex-1">{item.question}</span>
              <ChevronRightIcon
                width={18}
                height={18}
                className="shrink-0 text-fg-muted transition-transform group-open:rotate-90"
              />
            </summary>
            <p className="px-5 pb-4 pl-10 text-sm leading-relaxed text-fg-muted">{item.answer}</p>
          </details>
        ))}
      </div>
    </section>
  );
}

function EmptyReports({ base, canUpload }: { base: string; canUpload: boolean }) {
  return (
    <div className="card flex flex-col items-center gap-4 px-6 py-14 text-center">
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
        <UploadIcon width={24} height={24} />
      </span>
      <div>
        <p className="text-lg font-semibold">No reports yet</p>
        <p className="mt-1 max-w-md text-sm text-fg-muted">
          {canUpload
            ? "Drop in your sales file and we'll work out your sales, best sellers and profit."
            : "Reports appear here once an Owner or Analyst uploads your data."}
        </p>
      </div>
      {canUpload ? (
        <Link href={`${base}/data`} className="btn btn-primary">
          Upload your data
          <ArrowRightIcon width={18} height={18} />
        </Link>
      ) : null}
    </div>
  );
}

export function PeriodBar({
  report,
  query,
  onChange,
  busy,
}: {
  report: Report;
  query: ReportQuery;
  onChange: (q: ReportQuery) => void;
  busy: boolean;
}) {
  const period = report.period;
  const first = report.run.data_start ?? period.start;
  const last = report.run.data_end ?? period.end;
  const canMove = period.kind !== "all" && period.kind !== "custom";
  const back = canMove ? shiftAnchor(period, -1) : "";
  const forward = canMove ? shiftAnchor(period, 1) : "";
  const outlet = report.filter_options.find((f) => f.key === "outlet");
  return (
    <div className="mb-4 flex flex-wrap items-center gap-3">
      <div
        role="group"
        aria-label="Period"
        className="inline-flex rounded-lg border border-line bg-surface p-0.5 shadow-[var(--shadow-card)]"
      >
        {KINDS.map(({ kind, label }) => {
          const active = period.kind === kind;
          return (
            <button
              key={kind}
              type="button"
              aria-pressed={active}
              onClick={() => onChange({ ...query, period: kind, anchor: undefined })}
              className={`min-h-9 rounded-md px-3 text-sm font-medium transition-colors ${
                active ? "bg-brand-600 text-white" : "text-fg-muted hover:text-fg"
              }`}
            >
              {label}
            </button>
          );
        })}
      </div>
      {canMove ? (
        <div className="inline-flex items-center gap-1">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            aria-label={`Earlier ${period.kind}`}
            disabled={busy || period.start <= first}
            onClick={() => onChange({ ...query, period: period.kind, anchor: back })}
          >
            <ChevronLeftIcon width={18} height={18} />
          </button>
          <span className="min-w-36 text-center text-sm font-medium">{period.label}</span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            aria-label={`Later ${period.kind}`}
            disabled={busy || period.end >= last}
            onClick={() => onChange({ ...query, period: period.kind, anchor: forward })}
          >
            <ChevronRightIcon width={18} height={18} />
          </button>
        </div>
      ) : null}
      {outlet ? (
        <label className="ml-auto inline-flex items-center gap-2 text-sm">
          <span className="text-fg-muted">{outlet.label}</span>
          <select
            className="input min-h-9 w-auto py-1"
            value={query.outlet ?? ""}
            onChange={(e) => onChange({ ...query, outlet: e.target.value || undefined })}
          >
            <option value="">All</option>
            {outlet.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      {busy ? <Spinner /> : null}
    </div>
  );
}

export function CoverageBar({
  report,
  base,
  canFix,
}: {
  report: Report;
  base: string;
  canFix: boolean;
}) {
  const c = report.coverage;
  const partial = c.rows_left_out > 0 || c.undated_rows_left_out > 0;
  return (
    <div
      className={`mb-6 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border px-3.5 py-2.5 text-sm ${
        partial
          ? "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-100"
          : "border-line bg-surface-muted text-fg-muted"
      }`}
      role="note"
    >
      <span>{coverageLine(c, report.currency)}</span>
      {partial && c.automatic ? (
        <span className="text-xs opacity-80">
          We left them out for you because they were a small share.
        </span>
      ) : null}
      {partial && canFix ? (
        <Link
          href={`${base}/data/${report.run.upload_id}/edit`}
          className="link ml-auto font-medium"
        >
          Fix them
        </Link>
      ) : null}
    </div>
  );
}

const HEADLINE: [string, string][] = [
  ["sales", "revenue"],
  ["sales", "orders"],
  ["profit", "gross_profit"],
  ["profit", "operating_profit"],
];

export function Headline({
  report,
  sections,
}: {
  report: Report;
  sections: Record<string, Section>;
}) {
  const picked = HEADLINE.map(([s, m]) => sections[s]?.metrics.find((x) => x.key === m)).filter(
    (m): m is Metric => Boolean(m),
  );
  if (!picked.length) return null;
  return (
    <section aria-label="Key figures" className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
      {picked.map((m) => (
        <MetricTile key={m.key} metric={m} report={report} large />
      ))}
    </section>
  );
}

export function MetricTile({
  metric,
  report,
  large = false,
}: {
  metric: Metric;
  report: Report;
  large?: boolean;
}) {
  const tone = changeTone(metric);
  const unavailable = metric.value === null;
  return (
    <div className={`card ${large ? "p-5" : "p-4"}`}>
      <p className="text-sm font-medium text-fg-muted">{metric.label}</p>
      {unavailable ? (
        <>
          <p className={`${large ? "mt-3 text-2xl" : "mt-2 text-lg"} font-semibold text-fg-muted`}>
            Not yet
          </p>
          <p className="mt-1.5 text-xs text-fg-muted">{metric.unavailable}</p>
        </>
      ) : (
        <>
          <p
            className={`${large ? "mt-3 text-2xl sm:text-3xl" : "mt-2 text-xl"} font-semibold tracking-tight tabular-nums`}
            title={formatValue(metric.value, metric.unit, report.currency)}
          >
            {formatValue(metric.value, metric.unit, report.currency, true)}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
            {metric.change !== null && report.previous ? (
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium ${
                  tone === "good"
                    ? "bg-brand-50 text-brand-700 dark:bg-brand-900/40 dark:text-brand-200"
                    : tone === "bad"
                      ? "bg-red-50 text-red-700 dark:bg-red-950/50 dark:text-red-200"
                      : "bg-surface-muted text-fg-muted"
                }`}
              >
                {metric.change > 0.005 ? (
                  <TrendUpIcon width={14} height={14} />
                ) : metric.change < -0.005 ? (
                  <TrendDownIcon width={14} height={14} />
                ) : null}
                {formatValue(metric.change, "change", report.currency)}
                <span className="sr-only"> compared with {report.previous.label}</span>
              </span>
            ) : null}
            {metric.note ? <span className="text-fg-muted">{metric.note}</span> : null}
          </div>
        </>
      )}
    </div>
  );
}

const TONE_BAR: Record<Section["tone"], string> = {
  good: "bg-brand-500",
  bad: "bg-red-500",
  warning: "bg-amber-500",
  neutral: "bg-line-strong",
};

function SectionCard({ section, report }: { section: Section; report: Report }) {
  const metrics = section.metrics.filter(
    (m) =>
      !(section.key === "sales" && ["revenue", "orders"].includes(m.key)) &&
      !(section.key === "profit" && ["gross_profit", "operating_profit"].includes(m.key)),
  );
  const trend = section.series[0];
  const definitions = section.metrics
    .map((m) => report.definitions[m.key])
    .filter((d): d is string => Boolean(d));
  const hasDetails = section.tables.length || section.notes.length || definitions.length;
  return (
    <section className="card overflow-hidden" aria-labelledby={`section-${section.key}`}>
      <div className="flex gap-4 px-5 pt-5 sm:px-6">
        <span
          aria-hidden="true"
          className={`mt-1 w-1 shrink-0 self-stretch rounded-full ${TONE_BAR[section.tone]}`}
        />
        <div className="min-w-0">
          <h2 id={`section-${section.key}`} className="text-sm font-medium text-fg-muted">
            {section.title}
          </h2>
          <p className="mt-1 max-w-3xl text-lg font-semibold leading-snug">{section.verdict}</p>
        </div>
      </div>
      <div className="grid gap-6 px-5 py-5 sm:px-6 lg:grid-cols-5">
        {metrics.length ? (
          <div
            className={`grid grid-cols-2 content-start gap-3 ${trend ? "lg:col-span-2" : "lg:col-span-5 lg:grid-cols-4"}`}
          >
            {metrics.map((m) => (
              <MetricTile key={m.key} metric={m} report={report} />
            ))}
          </div>
        ) : null}
        {trend ? (
          <div className={metrics.length ? "lg:col-span-3" : "lg:col-span-5"}>
            <TrendChart series={trend} currency={report.currency} />
          </div>
        ) : null}
      </div>
      {hasDetails ? (
        <details className="group border-t border-line">
          <summary className="flex cursor-pointer list-none items-center justify-between px-5 py-3 text-sm font-medium text-brand-700 hover:bg-surface-muted sm:px-6 dark:text-brand-300">
            See details
            <ChevronRightIcon
              width={18}
              height={18}
              className="transition-transform group-open:rotate-90"
            />
          </summary>
          <div className="flex flex-col gap-6 px-5 pb-6 sm:px-6">
            <DetailTables tables={section.tables} currency={report.currency} />
            {section.notes.length ? (
              <ul className="flex list-disc flex-col gap-1 pl-5 text-sm text-fg-muted">
                {section.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            ) : null}
            {definitions.length ? (
              <div>
                <h3 className="text-sm font-medium">How these are worked out</h3>
                <ul className="mt-2 flex flex-col gap-1 text-sm text-fg-muted">
                  {definitions.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        </details>
      ) : null}
    </section>
  );
}
