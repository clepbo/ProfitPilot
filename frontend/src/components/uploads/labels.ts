import type { FileStatus, UploadStage } from "@/lib/api";

/** The stages a data upload moves through, in order (docs/ARCHITECTURE.md §4). */
export const STAGES: { key: UploadStage; label: string; hint: string }[] = [
  { key: "uploaded", label: "Uploaded", hint: "Files received" },
  { key: "inspected", label: "Inspected", hint: "Sheets and columns read" },
  { key: "mapped", label: "Mapped", hint: "Columns matched to fields" },
  { key: "validated", label: "Validated", hint: "Data quality checked" },
  { key: "confirmed", label: "Confirmed", hint: "Warnings accepted" },
  { key: "processed", label: "Processed", hint: "Metrics calculated" },
  { key: "ready", label: "Ready", hint: "Dashboard available" },
];

export function stageLabel(stage: UploadStage): string {
  if (stage === "failed") return "Failed";
  return STAGES.find((s) => s.key === stage)?.label ?? stage;
}

export const FILE_STATUS: Record<FileStatus, { label: string; tone: Tone }> = {
  awaiting_upload: { label: "Uploading", tone: "busy" },
  uploaded: { label: "Queued", tone: "busy" },
  inspecting: { label: "Inspecting", tone: "busy" },
  inspected: { label: "Ready to map", tone: "ok" },
  rejected: { label: "Rejected", tone: "error" },
  failed: { label: "Failed", tone: "error" },
};

export type Tone = "ok" | "busy" | "error" | "neutral";

export const TONE_CLASSES: Record<Tone, string> = {
  ok: "bg-brand-50 text-brand-700 dark:bg-brand-900/40 dark:text-brand-200",
  busy: "bg-sky-50 text-sky-700 dark:bg-sky-950/50 dark:text-sky-200",
  error: "bg-red-50 text-red-700 dark:bg-red-950/50 dark:text-red-200",
  neutral: "bg-surface-muted text-fg-muted",
};

export function isBusy(status: FileStatus): boolean {
  return status === "uploaded" || status === "inspecting";
}

export const ACCEPT = ".xlsx,.csv";

/** Quick checks before sending, so obvious mistakes fail fast. The server
 * checks everything again on the stored bytes. */
export function precheck(file: File, maxBytes: number): string | null {
  const lower = file.name.toLowerCase();
  if (!lower.endsWith(".xlsx") && !lower.endsWith(".csv")) {
    if (/\.(xls|xlsm|xlsb)$/.test(lower))
      return `${file.name}: save it as an Excel Workbook (.xlsx) without macros, or as CSV.`;
    return `${file.name}: only Excel workbooks (.xlsx) and CSV files (.csv) can be uploaded.`;
  }
  if (file.size === 0) return `${file.name} is empty.`;
  if (file.size > maxBytes)
    return `${file.name} is larger than the ${Math.round(maxBytes / 1024 / 1024)} MB limit.`;
  return null;
}
