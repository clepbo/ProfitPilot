"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  drillQuery,
  find,
  narrow,
  sortRows,
  type DashboardPage,
  type Slice,
  type Widget,
} from "@/lib/dashboards";
import {
  pointLabel,
  reports,
  type ColumnUnit,
  type DetailTable,
  type Report,
  type ReportQuery,
  type Series,
} from "@/lib/reports";
import { Notice, Spinner } from "../auth/ui";
import { CoverageBar, MetricTile, PeriodBar } from "../reports/ReportsPage";
import { PageHeader } from "../ui/PageHeader";
import {
  ActivityIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  ChartIcon,
  ChevronRightIcon,
  CloseIcon,
  FoodIcon,
  InfoIcon,
  ShopIcon,
  TrendUpIcon,
  TruckIcon,
  UploadIcon,
  UsersIcon,
} from "../ui/icons";
import { useWorkspace } from "../workspace/WorkspaceShell";
import { Donut, RankBars, RankTable, SliceDonut, ValuesTable, XYChart, type Point } from "./charts";

type State =
  | { kind: "loading" }
  | { kind: "none" }
  | { kind: "error"; message: string }
  | { kind: "ready"; report: Report; refreshing: boolean };

type Focus = { column: string; value: string };

const SPAN: Record<Widget["span"], string> = {
  3: "lg:col-span-3",
  4: "lg:col-span-4",
  5: "lg:col-span-5",
  6: "lg:col-span-6",
  7: "lg:col-span-7",
  8: "lg:col-span-8",
  12: "lg:col-span-12",
};

const TONE_BAR: Record<DashboardPage["tone"], string> = {
  good: "bg-brand-500",
  bad: "bg-red-500",
  warning: "bg-amber-500",
  neutral: "bg-line-strong",
};

function pageFromUrl(): string {
  if (typeof window === "undefined") return "";
  return new URLSearchParams(window.location.search).get("page") ?? "";
}

/**
 * Dashboards (M6): a few clickable pages chosen by the business's industry
 * (sales, performance, customers, what they sell, profit, ...). Period and
 * outlet filters scope every chart; clicking a month zooms into it, clicking
 * an outlet shows only that outlet, clicking a category narrows the page.
 */
export function Dashboards() {
  const { business, can } = useWorkspace();
  const [query, setQuery] = useState<ReportQuery>({});
  const [history, setHistory] = useState<{ query: ReportQuery; label: string }[]>([]);
  const [state, setState] = useState<State>({ kind: "loading" });
  const [pageKey, setPageKey] = useState("");
  const [focus, setFocus] = useState<Focus | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPageKey(pageFromUrl());
  }, []);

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

  const choosePage = (key: string) => {
    setPageKey(key);
    setFocus(null);
    const url = new URL(window.location.href);
    url.searchParams.set("page", key);
    window.history.replaceState(null, "", url);
  };

  if (state.kind === "loading") {
    return (
      <div>
        <PageHeader title="Dashboards" description={`How ${business.name} is doing`} />
        <div className="flex items-center gap-2 text-fg-muted" role="status">
          <Spinner /> Building your dashboards…
        </div>
      </div>
    );
  }
  if (state.kind === "none") {
    return (
      <div>
        <PageHeader title="Dashboards" description={`How ${business.name} is doing`} />
        <div className="card flex flex-col items-center gap-4 px-6 py-14 text-center">
          <span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
            <UploadIcon width={24} height={24} />
          </span>
          <div>
            <p className="text-lg font-semibold">No dashboards yet</p>
            <p className="mt-1 max-w-md text-sm text-fg-muted">
              {can("manage_datasets")
                ? "Drop in your sales file and your dashboards build themselves."
                : "Dashboards appear here once an Owner or Analyst uploads your data."}
            </p>
          </div>
          {can("manage_datasets") ? (
            <Link href={`/b/${business.id}/data`} className="btn btn-primary">
              Upload your data
              <ArrowRightIcon width={18} height={18} />
            </Link>
          ) : null}
        </div>
      </div>
    );
  }
  if (state.kind === "error") {
    return (
      <div>
        <PageHeader title="Dashboards" />
        <Notice tone="error">{state.message}</Notice>
      </div>
    );
  }

  const { report, refreshing } = state;
  const pages = report.dashboards ?? [];
  const page = pages.find((p) => p.key === pageKey) ?? pages[0];
  const outletFilter = report.filter_options.find((f) => f.key === "outlet");
  const outletLabel = outletFilter?.options.find((o) => o.value === query.outlet)?.label;

  const go = (next: ReportQuery) => {
    setHistory((h) => [...h, { query, label: report.period.label }]);
    setQuery(next);
  };
  const back = () => {
    const last = history[history.length - 1];
    if (!last) return;
    setHistory((h) => h.slice(0, -1));
    setQuery(last.query);
  };
  const previous = history[history.length - 1];

  return (
    <div aria-busy={refreshing}>
      <PageHeader
        title="Dashboards"
        description={
          <>
            {report.period.label}
            {report.previous ? `, compared with ${report.previous.label}` : ""}
          </>
        }
      />
      <nav aria-label="Dashboard pages" className="-mx-1 mb-5 overflow-x-auto px-1 pb-1">
        <ul className="flex gap-2">
          {pages.map((p) => {
            const Icon = pageIcon(p.icon, business.industry);
            const active = p.key === page?.key;
            return (
              <li key={p.key}>
                <button
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => choosePage(p.key)}
                  className={`inline-flex min-h-10 items-center gap-2 rounded-lg border px-3.5 text-sm font-medium whitespace-nowrap transition ${
                    active
                      ? "border-brand-600 bg-brand-600 text-white shadow-xs"
                      : "border-line bg-surface text-fg-muted hover:border-line-strong hover:text-fg"
                  }`}
                >
                  <Icon width={17} height={17} />
                  {p.title}
                </button>
              </li>
            );
          })}
        </ul>
      </nav>

      <PeriodBar report={report} query={query} onChange={go} busy={refreshing} />
      {previous || query.outlet || focus ? (
        <div className="-mt-1 mb-4 flex flex-wrap items-center gap-2 text-sm">
          {previous ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={back}>
              <ArrowLeftIcon width={16} height={16} />
              Back to {previous.label}
            </button>
          ) : null}
          {query.outlet ? (
            <Chip
              label={`${outletFilter?.label ?? "Showing"}: ${outletLabel ?? query.outlet}`}
              onClear={() => go({ ...query, outlet: undefined })}
            />
          ) : null}
          {focus ? (
            <Chip
              label={`${focus.column.charAt(0).toUpperCase()}${focus.column.slice(1)}: ${focus.value}`}
              onClear={() => setFocus(null)}
            />
          ) : null}
        </div>
      ) : null}
      <CoverageBar report={report} base={`/b/${business.id}`} canFix={can("manage_datasets")} />

      {page ? (
        <PageView
          key={page.key}
          page={page}
          report={report}
          query={query}
          focus={focus}
          onFocus={setFocus}
          onQuery={go}
          base={`/b/${business.id}`}
          canUpload={can("manage_datasets")}
        />
      ) : (
        <Notice tone="info">There&apos;s nothing to chart for this period yet.</Notice>
      )}
    </div>
  );
}

function Chip({ label, onClear }: { label: string; onClear: () => void }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-brand-200 bg-brand-50 py-0.5 pr-1 pl-3 text-xs font-medium text-brand-800 dark:border-brand-800 dark:bg-brand-900/40 dark:text-brand-100">
      {label}
      <button
        type="button"
        onClick={onClear}
        aria-label={`Clear ${label}`}
        className="rounded-full p-1 hover:bg-brand-100 dark:hover:bg-brand-800"
      >
        <CloseIcon width={12} height={12} />
      </button>
    </span>
  );
}

function pageIcon(icon: string, industry: string) {
  switch (icon) {
    case "performance":
      return ActivityIcon;
    case "customers":
      return UsersIcon;
    case "items":
      return industry === "restaurant" ? FoodIcon : ShopIcon;
    case "profit":
      return TrendUpIcon;
    case "stock":
      return TruckIcon;
    default:
      return ChartIcon;
  }
}

function PageView({
  page,
  report,
  query,
  focus,
  onFocus,
  onQuery,
  base,
  canUpload,
}: {
  page: DashboardPage;
  report: Report;
  query: ReportQuery;
  focus: Focus | null;
  onFocus: (f: Focus | null) => void;
  onQuery: (q: ReportQuery) => void;
  base: string;
  canUpload: boolean;
}) {
  const section = report.sections.find((s) => s.key === page.section);
  const metricKeys = page.widgets
    .flatMap((w) => [w.ref, ...w.refs])
    .map((ref) => find(report, ref))
    .flatMap((f) => (f?.kind === "metric" ? [f.metric.key] : []));
  const definitions = [...new Set(metricKeys)]
    .map((k) => report.definitions[k])
    .filter((d): d is string => Boolean(d));
  const notes = section?.notes ?? [];

  return (
    <div className="flex flex-col gap-4">
      {page.verdict ? (
        <div className="card flex gap-4 px-5 py-4 sm:px-6">
          <span
            aria-hidden="true"
            className={`w-1 shrink-0 self-stretch rounded-full ${TONE_BAR[page.tone]}`}
          />
          <div className="min-w-0">
            <h2 className="text-sm font-medium text-fg-muted">{page.title}</h2>
            <p className="mt-1 text-lg leading-snug font-semibold">{page.verdict}</p>
          </div>
        </div>
      ) : null}
      {page.missing ? (
        <div className="card flex items-start gap-3 p-5 text-sm">
          <InfoIcon className="mt-0.5 shrink-0 text-fg-muted" />
          <div>
            <p>{page.missing}</p>
            {canUpload ? (
              <Link href={`${base}/data`} className="link mt-2 inline-block">
                Add data
              </Link>
            ) : null}
          </div>
        </div>
      ) : null}
      <div className="grid grid-cols-12 gap-4">
        {page.widgets.map((w, i) => (
          <div
            key={`${w.kind}-${w.ref}-${i}`}
            className={`${w.kind === "kpi" ? "col-span-6" : "col-span-12"} ${SPAN[w.span]} min-w-0`}
          >
            <WidgetView
              widget={w}
              report={report}
              query={query}
              focus={focus}
              onFocus={onFocus}
              onQuery={onQuery}
            />
          </div>
        ))}
      </div>
      {notes.length || definitions.length ? (
        <details className="group card">
          <summary className="flex cursor-pointer list-none items-center justify-between px-5 py-3 text-sm font-medium text-brand-700 hover:bg-surface-muted sm:px-6 dark:text-brand-300">
            See details
            <ChevronRightIcon
              width={18}
              height={18}
              className="transition-transform group-open:rotate-90"
            />
          </summary>
          <div className="flex flex-col gap-4 px-5 pb-5 text-sm text-fg-muted sm:px-6">
            {notes.length ? (
              <ul className="flex list-disc flex-col gap-1 pl-5">
                {notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            ) : null}
            {definitions.length ? (
              <div>
                <h3 className="font-medium text-fg">How these are worked out</h3>
                <ul className="mt-2 flex flex-col gap-1">
                  {definitions.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        </details>
      ) : null}
    </div>
  );
}

function unitOf(table: DetailTable, column: string): ColumnUnit {
  return table.columns.find((c) => c.key === column)?.unit ?? "number";
}

function seriesPoints(series: Series): Point[] {
  return series.points.map((p) => ({
    key: p.x,
    label: pointLabel(p.x, series.granularity).replace("Week of ", ""),
    value: p.y,
  }));
}

const ZOOM: Partial<Record<Series["granularity"], string>> = {
  month: "Click to see this month",
  week: "Click to see this week",
};

function WidgetView({
  widget,
  report,
  query,
  focus,
  onFocus,
  onQuery,
}: {
  widget: Widget;
  report: Report;
  query: ReportQuery;
  focus: Focus | null;
  onFocus: (f: Focus | null) => void;
  onQuery: (q: ReportQuery) => void;
}) {
  const [toggle, setToggle] = useState(0);
  const [asTable, setAsTable] = useState(false);
  const currency = report.currency;

  if (widget.kind === "kpi") {
    const found = find(report, widget.ref);
    if (found?.kind !== "metric") return null;
    return <MetricTile metric={found.metric} report={report} />;
  }

  const ref = widget.refs.length && widget.kind !== "split" ? widget.refs[toggle] : widget.ref;
  const found = ref ? find(report, ref) : null;
  let body: React.ReactNode = null;
  let values: { label: string; value: number }[] = [];
  let unit: ColumnUnit = "number";
  let title = widget.title;
  let note = "";

  if ((widget.kind === "trend" || widget.kind === "columns") && found?.kind === "series") {
    const s = found.series;
    const points = seriesPoints(s);
    unit = s.unit;
    values = points.map((p) => ({ label: pointLabel(p.key, s.granularity), value: p.value }));
    const hint = ZOOM[s.granularity];
    body = (
      <XYChart
        points={points}
        unit={s.unit}
        currency={currency}
        mode={widget.kind === "trend" ? "area" : "columns"}
        label={title || s.title}
        pickHint={hint}
        onPick={
          hint
            ? (p) => {
                const next = drillQuery(p.key, s.granularity, query);
                if (next) onQuery(next);
              }
            : undefined
        }
      />
    );
  } else if (widget.kind === "split") {
    const metrics = widget.refs
      .map((r) => find(report, r))
      .flatMap((f) => (f?.kind === "metric" && f.metric.value !== null ? [f.metric] : []));
    const total = metrics.reduce((sum, m) => sum + (m.value ?? 0), 0);
    unit = metrics[0]?.unit ?? "count";
    const slices: Slice[] = metrics.map((m, i) => ({
      label: m.label,
      value: m.value ?? 0,
      colour: i,
    }));
    values = slices.map((s) => ({ label: s.label, value: s.value }));
    body = (
      <SliceDonut slices={slices} total={total} unit={unit} currency={currency} label={title} />
    );
  } else if (found?.kind === "table") {
    const table = found.table;
    const value = widget.value || table.columns.find((c) => c.unit !== "text")?.key || "";
    let rows = narrow(table.rows, widget.highlight, focus);
    const full =
      widget.full && focus?.column === widget.highlight ? find(report, widget.full) : null;
    if (full?.kind === "table") {
      // Rank the picked category's rows in the same order as this table.
      const first = Number(table.rows[0]?.[value] ?? 0);
      const last = Number(table.rows[table.rows.length - 1]?.[value] ?? 0);
      rows = sortRows(narrow(full.table.rows, widget.highlight, focus), value, first >= last);
    }
    unit = unitOf(table, value);
    title = title || table.title;
    note = table.note;
    values = rows.map((r) => ({ label: String(r.label ?? "—"), value: Number(r[value] ?? 0) }));
    const pickOutlet =
      widget.filter === "outlet"
        ? (row: DetailTable["rows"][number]) => {
            const id = row.outlet;
            if (typeof id === "string" && id) onQuery({ ...query, outlet: id });
          }
        : undefined;
    if (!rows.length) {
      body = <p className="py-6 text-center text-sm text-fg-muted">Nothing here for this pick.</p>;
    } else if (widget.kind === "columns") {
      body = (
        <XYChart
          points={rows.map((r, i) => ({
            key: `${String(r.label)}-${i}`,
            label: String(r.label ?? "—"),
            value: Number(r[value] ?? 0),
          }))}
          unit={unit === "text" || unit === "date" || unit === "change" ? "number" : unit}
          currency={currency}
          mode="columns"
          label={title}
        />
      );
    } else if (widget.kind === "ranking") {
      body = (
        <RankBars
          rows={rows}
          value={value}
          unit={unit}
          currency={currency}
          onPick={pickOutlet}
          pickLabel={pickOutlet ? (l) => `Show only ${l}` : undefined}
        />
      );
    } else if (widget.kind === "donut") {
      body = (
        <Donut
          rows={rows}
          value={value}
          unit={unit}
          currency={currency}
          label={title}
          selected={focus?.column === widget.highlight ? focus.value : undefined}
          onPick={
            widget.highlight
              ? (s) =>
                  onFocus(
                    focus?.column === widget.highlight && focus.value === s.label
                      ? null
                      : { column: widget.highlight, value: s.label },
                  )
              : undefined
          }
        />
      );
    } else {
      body = (
        <RankTable
          key={ref}
          table={table}
          rows={rows}
          currency={currency}
          sortBy={widget.value}
          onPick={pickOutlet}
          pickColumn={widget.filter}
        />
      );
    }
  }
  if (body === null) return null;

  const canTable = widget.kind !== "table";
  const hint =
    widget.kind === "donut" && widget.highlight
      ? "Click a slice to focus this page on it."
      : widget.filter
        ? "Click a name to see only its numbers."
        : "";

  return (
    <section className="card flex h-full flex-col p-5" aria-label={title}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold">{title}</h3>
        <div className="flex items-center gap-2">
          {widget.refs.length > 1 && widget.kind !== "split" ? (
            <div
              role="group"
              aria-label={`${title}: show`}
              className="inline-flex rounded-lg border border-line bg-surface-muted p-0.5"
            >
              {widget.toggles.map((t, i) => (
                <button
                  key={t}
                  type="button"
                  aria-pressed={toggle === i}
                  onClick={() => setToggle(i)}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    toggle === i ? "bg-surface text-fg shadow-xs" : "text-fg-muted hover:text-fg"
                  }`}
                >
                  {t}
                </button>
              ))}
            </div>
          ) : null}
          {canTable ? (
            <button
              type="button"
              aria-pressed={asTable}
              onClick={() => setAsTable(!asTable)}
              className="btn btn-ghost btn-sm"
            >
              {asTable ? "Chart" : "Table"}
            </button>
          ) : null}
        </div>
      </div>
      <div className="min-h-0 flex-1">
        {asTable && canTable ? (
          <ValuesTable rows={values} unit={unit} currency={currency} heading={title} />
        ) : (
          body
        )}
      </div>
      {note || hint ? (
        <p className="mt-3 text-xs text-fg-muted">{[hint, note].filter(Boolean).join(" ")}</p>
      ) : null}
    </section>
  );
}
