import type { CategoryGroup, Impact, IssueGroup, IssueFilters, QualitySummary } from "@/lib/api";

/**
 * Turns the full data-quality summary into what an owner needs: a verdict,
 * a few plain-language cards, and a line on what we handled for them. The
 * full numbers stay available behind "See details".
 */

export type Card =
  | {
      kind: "errors";
      key: string;
      title: string;
      reasons: string[];
      download: IssueFilters;
    }
  | { kind: "warning"; key: string; title: string; body: string; download: IssueFilters }
  | { kind: "categories"; key: string; group: CategoryGroup };

const MAX_CARDS = 5;

export function noun(label: string, count: number): string {
  const lower = label.toLowerCase();
  if (count !== 1) return lower;
  return lower.endsWith("s") ? lower.slice(0, -1) : lower;
}

function fieldName(group: IssueGroup): string {
  // "Outlet ID" -> "outlet ID": keep acronyms, lower the rest.
  return group.field_label
    .split(" ")
    .map((w) => (w === w.toUpperCase() ? w : w.toLowerCase()))
    .join(" ");
}

function n(value: number): string {
  return value.toLocaleString();
}

/** A few words on why rows can't be used, e.g. "12 with no outlet ID". */
export function reason(group: IssueGroup): string {
  const field = fieldName(group);
  const count = n(group.count);
  switch (group.code) {
    case "missing_value":
      return `${count} with no ${field}`;
    case "invalid_date":
      return `${count} with a date we can't read`;
    case "invalid_number":
      return `${count} where the ${field} isn't a number`;
    case "not_positive":
      return `${count} where the ${field} is zero or less`;
    case "below_minimum":
      return `${count} where the ${field} is negative`;
    case "missing_reference":
      return `${count} with an unknown ${field}`;
    case "duplicate_key":
      return `${count} reusing another row's ${field}`;
    default:
      return `${count}: ${group.action}`;
  }
}

/** Things we dealt with ourselves, so the owner doesn't have to. */
export function handled(summary: QualitySummary): string[] {
  const lines: string[] = [];
  for (const g of summary.groups) {
    if (g.code === "duplicate_row")
      lines.push(`${n(g.count)} repeated ${noun(g.table_label, g.count)} counted once`);
    if (g.code === "number_reformatted")
      lines.push(`${n(g.count)} amounts typed as text (like “₦350,000”) read as numbers`);
  }
  if (summary.corrected)
    lines.push(
      `${n(summary.corrected)} ${summary.corrected === 1 ? "row" : "rows"} replaced by your corrections`,
    );
  const ignored = summary.tables.flatMap((t) => t.unmatched_columns);
  if (ignored.length)
    lines.push(
      `${ignored.length === 1 ? "1 column" : `${ignored.length} columns`} we don't need ignored (${ignored.join(", ")})`,
    );
  return lines;
}

export function buildCards(summary: QualitySummary): { cards: Card[]; more: number } {
  const cards: Card[] = [];
  for (const table of summary.tables) {
    if (!table.errors) continue;
    const reasons = summary.groups
      .filter((g) => g.table === table.table && g.severity === "error")
      .map(reason);
    cards.push({
      kind: "errors",
      key: `errors-${table.table}`,
      title: `${n(table.errors)} ${noun(table.label, table.errors)} can't be used as they are`,
      reasons: reasons.slice(0, 3),
      download: { table: table.table, severity: "error" },
    });
  }
  for (const group of summary.category_groups ?? []) {
    cards.push({ kind: "categories", key: `cat-${group.id}`, group });
  }
  for (const g of summary.groups) {
    if (g.severity !== "warning") continue;
    if (
      [
        "duplicate_row",
        "number_reformatted",
        "unexpected_column",
        "inconsistent_category",
      ].includes(g.code)
    )
      continue;
    const title =
      g.code === "missing_optional"
        ? `${n(g.count)} ${noun(g.table_label, g.count)} ${g.count === 1 ? "has" : "have"} no ${fieldName(g)}`
        : g.code === "missing_reference"
          ? `${n(g.count)} ${noun(g.table_label, g.count)} with an unknown ${fieldName(g)}`
          : g.action;
    cards.push({
      kind: "warning",
      key: `warn-${g.table}-${g.field}-${g.code}`,
      title,
      body: g.message,
      download: { table: g.table, code: g.code, field: g.field },
    });
  }
  return { cards: cards.slice(0, MAX_CARDS), more: Math.max(0, cards.length - MAX_CARDS) };
}

export function percent(part: number, whole: number): string {
  if (!whole) return "0%";
  const value = (part / whole) * 100;
  if (value > 0 && value < 0.1) return "less than 0.1%";
  return `${value < 10 ? value.toFixed(1) : Math.round(value)}%`;
}

/** "₦1.2M": short money for sentences. */
export function money(value: number, currency: string): string {
  try {
    return new Intl.NumberFormat("en", {
      style: "currency",
      currency,
      currencyDisplay: "narrowSymbol",
      notation: Math.abs(value) >= 100_000 ? "compact" : "standard",
      maximumFractionDigits: Math.abs(value) >= 100_000 ? 1 : 0,
    }).format(value);
  } catch {
    return `${currency} ${Math.round(value).toLocaleString()}`;
  }
}

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/** "June 2026" for a month slice, "outlet ID OUT-1" for others. */
export function sliceName(slice: NonNullable<Impact["worst_slice"]>): string {
  const month = /^(\d{4})-(\d{2})$/.exec(slice.value);
  if (month) return `${MONTHS[Number(month[2]) - 1] ?? month[2]} ${month[1]}`;
  const label = slice.field_label.replace(/ ID$/, "").toLowerCase();
  return `${label} ${slice.value}`;
}

// A slice losing more than this is called out: its figures would mislead.
export const SLICE_WARNING = 0.05;

/**
 * What leaving the rows out does to the numbers, in plain words: their
 * value and share of sales, and the slice (outlet, month) hit hardest.
 */
export function impactText(
  impact: Impact | null | undefined,
  currency: string,
): { worth: string; warning: string } | null {
  if (!impact || !impact.total || (!impact.left_out && !impact.unknown_rows)) return null;
  const what =
    impact.table_label.toLowerCase() === "orders" ? "sales" : impact.field_label.toLowerCase();
  const worth = impact.left_out
    ? `worth ${money(impact.left_out, currency)}, ${percent(impact.left_out, impact.total)} of your ${what}`
    : "";
  const slice = impact.worst_slice;
  const warning =
    slice && slice.share > SLICE_WARNING
      ? `Most of it is in ${sliceName(slice)}: ${percent(slice.left_out, slice.total)} of its ${what}, so its figures would look lower than they were.`
      : "";
  return { worth, warning };
}
