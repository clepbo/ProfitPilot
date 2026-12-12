/**
 * Reports (M5): processing progress for an upload and the report for a
 * period. Every figure comes from the API; nothing here computes a number
 * beyond formatting it.
 */

import { apiRequest, type Job } from "./api";
import type { DashboardPage } from "./dashboards";

export type Unit = "money" | "count" | "percent" | "number" | "days";

export type Metric = {
  key: string;
  label: string;
  value: number | null;
  unit: Unit;
  previous: number | null;
  change: number | null;
  direction: "up_good" | "down_good" | "neutral";
  unavailable: string;
  note: string;
};

export type ColumnUnit = Unit | "text" | "date" | "change";

export type DetailTable = {
  key: string;
  title: string;
  columns: { key: string; label: string; unit: ColumnUnit }[];
  rows: Record<string, string | number | null>[];
  note: string;
};

export type Series = {
  key: string;
  title: string;
  unit: Unit;
  granularity: "day" | "week" | "month";
  points: { x: string; y: number }[];
};

export type Section = {
  key: string;
  title: string;
  verdict: string;
  tone: "good" | "bad" | "neutral" | "warning";
  missing: string;
  metrics: Metric[];
  tables: DetailTable[];
  series: Series[];
  notes: string[];
};

export type Period = { kind: PeriodKind; start: string; end: string; label: string };
export type PeriodKind = "day" | "week" | "month" | "quarter" | "year" | "custom" | "all";

export type Coverage = {
  label: string;
  rows_used: number;
  rows_left_out: number;
  value_used: number;
  value_left_out: number;
  share_used: number;
  undated_rows_left_out: number;
  undated_value_left_out: number;
  automatic: boolean;
  rows_left_out_total: number;
  duplicates: number;
  merged_categories: number;
  missing_tables: { table: string; label: string; description: string }[];
};

export type Report = {
  run: {
    id: string;
    upload_id: string;
    module: string;
    module_name: string;
    module_version: string;
    finished_at: string | null;
    data_start: string | null;
    data_end: string | null;
    dataset_id: string;
  };
  currency: string;
  period: Period;
  previous: Period | null;
  filters: Record<string, string>;
  filter_options: { key: string; label: string; options: { value: string; label: string }[] }[];
  coverage: Coverage;
  notes: string[];
  sections: Section[];
  definitions: Record<string, string>;
  faq: Faq[];
  /** Interactive pages for the business's industry (M6). */
  dashboards?: DashboardPage[];
};

/** A question an owner might ask, answered from the report's own numbers. */
export type Faq = { key: string; question: string; answer: string; topic: string };

export type ExportFormat = "pdf" | "xlsx";

export type Processing = {
  stage: string;
  job: Job | null;
  can_retry: boolean;
  run_id: string | null;
};

export type ReportQuery = {
  period?: PeriodKind;
  anchor?: string;
  start?: string;
  end?: string;
  outlet?: string;
};

const b = (id: string, rest = "") => `/api/b/${encodeURIComponent(id)}${rest}`;

export function queryString(query: ReportQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value) params.set(key, value);
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

/** Where to download the report on screen as a PDF or Excel file: the same
 * run, period and filters, so the file matches what the owner sees. */
export function exportUrl(businessId: string, report: Report, format: ExportFormat): string {
  const { period } = report;
  const query: ReportQuery =
    period.kind === "custom"
      ? { period: "custom", start: period.start, end: period.end }
      : period.kind === "all"
        ? { period: "all" }
        : { period: period.kind, anchor: period.start };
  if (report.filters.outlet) query.outlet = report.filters.outlet;
  const params = new URLSearchParams(queryString(query).slice(1));
  params.set("format", format);
  const run = encodeURIComponent(report.run.id);
  return b(businessId, `/reports/${run}/export?${params.toString()}`);
}

export const reports = {
  latest: (id: string, query: ReportQuery = {}) =>
    apiRequest<Report>(b(id, `/reports/latest${queryString(query)}`)),
  processing: (id: string, uploadId: string) =>
    apiRequest<Processing>(b(id, `/uploads/${encodeURIComponent(uploadId)}/processing`)),
  retry: (id: string, uploadId: string) =>
    apiRequest<Processing>(b(id, `/uploads/${encodeURIComponent(uploadId)}/processing`), {
      method: "POST",
    }),
};

const SYMBOLS: Record<string, string> = {
  NGN: "₦",
  USD: "$",
  GBP: "£",
  EUR: "€",
  GHS: "GH₵",
  KES: "KSh ",
  ZAR: "R",
  INR: "₹",
  JPY: "¥",
};

/** ₦48.2M, ₦950k, ₦1,250. Exact amounts sit in tables and tooltips. */
export function shortMoney(value: number, currency: string): string {
  const symbol = SYMBOLS[currency] ?? `${currency} `;
  const sign = value < 0 ? "-" : "";
  const amount = Math.abs(value);
  let text: string;
  if (amount >= 1e9) text = `${trim(amount / 1e9)}B`;
  else if (amount >= 1e6) text = `${trim(amount / 1e6)}M`;
  else if (amount >= 1e4) text = `${Math.round(amount / 1e3)}k`;
  else text = Math.round(amount).toLocaleString("en-GB");
  return `${sign}${symbol}${text}`;
}

function trim(value: number): string {
  return value.toFixed(1).replace(/\.0$/, "");
}

export function fullMoney(value: number, currency: string): string {
  const symbol = SYMBOLS[currency] ?? `${currency} `;
  const sign = value < 0 ? "-" : "";
  return `${sign}${symbol}${Math.abs(value).toLocaleString("en-GB", { maximumFractionDigits: 0 })}`;
}

export function percent(share: number, digits = 0): string {
  const value = share * 100;
  if (value > 0 && value < 1 && digits === 0) return "<1%";
  return `${value.toFixed(digits)}%`;
}

export function formatValue(
  value: string | number | null | undefined,
  unit: ColumnUnit,
  currency: string,
  short = false,
): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "string") {
    if (unit === "date") return formatDate(value);
    return value;
  }
  switch (unit) {
    case "money":
      return short ? shortMoney(value, currency) : fullMoney(value, currency);
    case "percent":
      return percent(value, value < 0.1 && value > 0 ? 1 : 0);
    case "change": {
      const rounded = Math.round(value * 100);
      if (rounded === 0) return "No change";
      return `${rounded > 0 ? "+" : ""}${rounded}%`;
    }
    case "count":
      return Math.round(value).toLocaleString("en-GB");
    case "number":
      return value.toLocaleString("en-GB", { maximumFractionDigits: 2 });
    default:
      return String(value);
  }
}

export function formatDate(iso: string): string {
  const date = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** Whether a change is good news, bad news or neither, for colour and words. */
export function changeTone(metric: Pick<Metric, "change" | "direction">): "good" | "bad" | "flat" {
  const change = metric.change;
  if (change === null || Math.abs(change) < 0.005 || metric.direction === "neutral") return "flat";
  const up = change > 0;
  return up === (metric.direction === "up_good") ? "good" : "bad";
}

/** The plain coverage line every report carries. */
export function coverageLine(coverage: Coverage, currency: string): string {
  const what = coverage.label ? coverage.label.toLowerCase() : "data";
  const left = coverage.rows_left_out;
  if (!left && !coverage.undated_rows_left_out) {
    return `Based on all of your ${what} for this period.`;
  }
  let text = `Based on ${percent(coverage.share_used, coverage.share_used < 1 ? 1 : 0)} of your ${what} by value.`;
  if (left) {
    text += ` ${left.toLocaleString("en-GB")} ${left === 1 ? "row" : "rows"} worth ${shortMoney(
      coverage.value_left_out,
      currency,
    )} ${left === 1 ? "was" : "were"} left out because ${left === 1 ? "it needs" : "they need"} fixing.`;
  }
  if (coverage.undated_rows_left_out) {
    const n = coverage.undated_rows_left_out;
    text += ` ${n.toLocaleString("en-GB")} more ${n === 1 ? "row has" : "rows have"} a date we couldn't read, so ${n === 1 ? "it isn't" : "they aren't"} in any period.`;
  }
  return text;
}

/** Labels for a trend's x values (ISO day, week start or YYYY-MM). */
export function pointLabel(x: string, granularity: Series["granularity"]): string {
  if (granularity === "month") {
    const [year = 1970, month = 1] = x.split("-").map(Number);
    return new Date(Date.UTC(year, month - 1, 1)).toLocaleDateString("en-GB", {
      month: "short",
      year: "2-digit",
      timeZone: "UTC",
    });
  }
  const date = new Date(`${x}T00:00:00Z`);
  const text = date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
  return granularity === "week" ? `Week of ${text}` : text;
}

/** Move a period back or forward by one of its own length. */
export function shiftAnchor(period: Period, steps: number): string {
  const start = new Date(`${period.start}T00:00:00Z`);
  const date = new Date(start);
  switch (period.kind) {
    case "day":
      date.setUTCDate(date.getUTCDate() + steps);
      break;
    case "week":
      date.setUTCDate(date.getUTCDate() + 7 * steps);
      break;
    case "month":
      date.setUTCMonth(date.getUTCMonth() + steps);
      break;
    case "quarter":
      date.setUTCMonth(date.getUTCMonth() + 3 * steps);
      break;
    case "year":
      date.setUTCFullYear(date.getUTCFullYear() + steps);
      break;
    default:
      break;
  }
  return date.toISOString().slice(0, 10);
}
