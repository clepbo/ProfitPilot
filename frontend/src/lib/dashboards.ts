/**
 * Dashboards (M6): interactive pages laid out by the business's industry
 * module. Every figure comes from the report payload (sections), so the
 * dashboards and the report always agree; this file only finds, slices and
 * labels them.
 */

import type {
  DetailTable,
  Metric,
  PeriodKind,
  Report,
  ReportQuery,
  Section,
  Series,
} from "./reports";

export type WidgetKind = "kpi" | "trend" | "columns" | "ranking" | "donut" | "table" | "split";

export type Widget = {
  kind: WidgetKind;
  ref: string;
  refs: string[];
  toggles: string[];
  title: string;
  value: string;
  span: 3 | 4 | 5 | 6 | 7 | 8 | 12;
  filter: string;
  highlight: string;
  /** The complete table to rank from while the page is narrowed. */
  full: string;
};

export type DashboardPage = {
  key: string;
  title: string;
  icon: string;
  section: string;
  verdict: string;
  tone: Section["tone"];
  missing: string;
  widgets: Widget[];
};

export type Found =
  | { kind: "metric"; metric: Metric; section: Section }
  | { kind: "series"; series: Series; section: Section }
  | { kind: "table"; table: DetailTable; section: Section };

/** What a widget ref ("sales.revenue_trend") points at in the report. */
export function find(report: Report, ref: string): Found | null {
  const dot = ref.indexOf(".");
  if (dot < 0) return null;
  const section = report.sections.find((s) => s.key === ref.slice(0, dot));
  if (!section) return null;
  const key = ref.slice(dot + 1);
  const metric = section.metrics.find((m) => m.key === key);
  if (metric) return { kind: "metric", metric, section };
  const series = section.series.find((s) => s.key === key);
  if (series) return { kind: "series", series, section };
  const table = section.tables.find((t) => t.key === key);
  if (table) return { kind: "table", table, section };
  return null;
}

export type Slice = { label: string; value: number; colour: number | null };

/** Categorical slots (1-6) in fixed order; "Other" takes the neutral colour. */
export const SERIES_SLOTS = 6;

/**
 * A table's split as donut slices: the biggest few, the rest folded into
 * "Other". Colour follows the entity (its place in the alphabet of every
 * label in the table), never its rank, so a slice keeps its colour when the
 * period changes the order.
 */
export function slices(
  rows: DetailTable["rows"],
  value: string,
  max = 5,
): { slices: Slice[]; total: number } {
  const items = rows
    .map((r) => ({ label: String(r.label ?? "—"), value: Number(r[value] ?? 0) }))
    .filter((r) => Number.isFinite(r.value) && r.value > 0);
  const total = items.reduce((sum, r) => sum + r.value, 0);
  const sorted = [...items].sort((a, b) => b.value - a.value);
  const kept = sorted.length > max ? sorted.slice(0, max - 1) : sorted;
  const rest = sorted.slice(kept.length);
  const order = [...kept.map((k) => k.label)].sort((a, b) => a.localeCompare(b));
  const out: Slice[] = kept.map((k) => ({
    ...k,
    colour: order.indexOf(k.label) % SERIES_SLOTS,
  }));
  if (rest.length) {
    out.push({
      label: `Other (${rest.length})`,
      value: rest.reduce((sum, r) => sum + r.value, 0),
      colour: null,
    });
  }
  return { slices: out, total };
}

/** Zoom into one point of a trend: a month opens that month, and so on. */
export function drillQuery(
  x: string,
  granularity: Series["granularity"],
  query: ReportQuery,
): ReportQuery | null {
  const kinds: Record<Series["granularity"], PeriodKind> = {
    month: "month",
    week: "week",
    day: "day",
  };
  const anchor = granularity === "month" ? `${x}-01` : x;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(anchor)) return null;
  return { ...query, period: kinds[granularity], anchor, start: undefined, end: undefined };
}

/** Rows narrowed to the reader's pick on this page (e.g. one category). */
export function narrow(
  rows: DetailTable["rows"],
  column: string,
  focus: { column: string; value: string } | null,
): DetailTable["rows"] {
  if (!focus || !column || focus.column !== column) return rows;
  if (!rows.some((r) => column in r)) return rows;
  return rows.filter((r) => String(r[column] ?? "") === focus.value);
}

/** Rows sorted by a column; text sorts A-Z, numbers biggest first. */
export function sortRows(
  rows: DetailTable["rows"],
  column: string,
  descending: boolean,
): DetailTable["rows"] {
  const sign = descending ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = a[column];
    const y = b[column];
    if (x === y) return 0;
    if (x === null || x === undefined) return 1;
    if (y === null || y === undefined) return -1;
    if (typeof x === "number" && typeof y === "number") return sign * (x - y);
    return sign * String(x).localeCompare(String(y));
  });
}

/** Nice round axis top and ticks for a maximum value. */
export function niceTicks(max: number, count = 4): number[] {
  if (!(max > 0)) return [0];
  const raw = max / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
  const ticks: number[] = [];
  for (let v = 0; v <= max + step * 0.999; v += step) ticks.push(Number(v.toFixed(10)));
  return ticks.length > 1 ? ticks : [0, step];
}
