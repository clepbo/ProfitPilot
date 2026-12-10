import type { AnswerValue, IndustryChoice, ProfileQuestion } from "@/lib/api";

export type Answers = Record<string, AnswerValue>;

/** The questions asked while setting up, in order. Others keep defaults. */
export function setupQuestions(industry: IndustryChoice | undefined): ProfileQuestion[] {
  return (industry?.questions ?? []).filter((q) => q.ask_at === "onboarding");
}

/** The free-text note for "Something else". */
export const NOTE = "industry_note";
export const NOTE_MAX = 80;

export function needsNote(industry: IndustryChoice | undefined): boolean {
  return industry?.key === "other";
}

export function isAnswered(q: ProfileQuestion, value: AnswerValue | undefined): boolean {
  if (q.type === "multi") return Array.isArray(value);
  if (q.type === "text") return typeof value === "string" && value.trim() !== "";
  return value !== undefined && value !== null && value !== "";
}

/** A multi answer with one option switched on or off, in option order. */
export function toggle(
  q: ProfileQuestion,
  value: AnswerValue | undefined,
  option: string,
): string[] {
  const chosen = new Set(Array.isArray(value) ? value : []);
  if (chosen.has(option)) chosen.delete(option);
  else chosen.add(option);
  return q.options.map((o) => o.value).filter((v) => chosen.has(v));
}

/** An answer in the business's own words, for the summary. */
export function answerText(q: ProfileQuestion, value: AnswerValue | undefined): string {
  const label = (v: string) => q.options.find((o) => o.value === v)?.label ?? v;
  if (Array.isArray(value)) return value.length ? value.map(label).join(", ") : "None picked";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (value === undefined || value === null || value === "") return "";
  return q.options.length ? label(String(value)) : String(value);
}

/** Short headings for the summary rows; falls back to the question. */
const SUMMARY_LABELS: Record<string, (items: string, locations: string) => string> = {
  locations: (_, locations) => capitalise(locations),
  channels: () => "Customers buy",
  cost_types: () => "Biggest costs",
};

export function summaryLabel(q: ProfileQuestion, industry: IndustryChoice): string {
  const short = SUMMARY_LABELS[q.key];
  return short ? short(industry.terms.items, industry.terms.locations) : q.label;
}

export function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
