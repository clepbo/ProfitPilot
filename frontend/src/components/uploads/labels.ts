import type { FileStatus, UploadStage } from "@/lib/api";

/** The stages a data upload moves through, in order (docs/ARCHITECTURE.md §4),
 * with the plain words an owner sees. */
export const STAGES: { key: UploadStage; label: string }[] = [
  { key: "uploaded", label: "Reading files" },
  { key: "inspected", label: "Files added" },
  { key: "mapped", label: "Checking data" },
  { key: "validated", label: "Data checked" },
  { key: "confirmed", label: "Confirmed" },
  { key: "processed", label: "Preparing reports" },
  { key: "ready", label: "Ready" },
];

/** The three steps a person sees, and the last stage of each. */
export const STEPS: { label: string; until: UploadStage }[] = [
  { label: "Add your files", until: "inspected" },
  { label: "Check your data", until: "confirmed" },
  { label: "See your reports", until: "ready" },
];

export function stageLabel(stage: UploadStage): string {
  if (stage === "failed") return "Failed";
  return STAGES.find((s) => s.key === stage)?.label ?? stage;
}

export const FILE_STATUS: Record<FileStatus, { label: string; tone: Tone }> = {
  awaiting_upload: { label: "Uploading", tone: "busy" },
  uploaded: { label: "Reading", tone: "busy" },
  inspecting: { label: "Reading", tone: "busy" },
  inspected: { label: "Uploaded", tone: "ok" },
  rejected: { label: "Can't be used", tone: "error" },
  failed: { label: "Couldn't read", tone: "error" },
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
