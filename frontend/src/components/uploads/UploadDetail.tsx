"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  formatBytes,
  sendToStorage,
  uploads,
  type Inspection,
  type SourceFile,
  type UploadDetail as Upload,
} from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { ReportIcon, UploadIcon } from "../ui/icons";
import { PageHeader, Panel } from "../ui/PageHeader";
import { useWorkspace } from "../workspace/WorkspaceShell";
import { ACCEPT, FILE_STATUS, isBusy, precheck, TONE_CLASSES } from "./labels";
import { SheetPreview } from "./SheetPreview";
import { QualityReport } from "./QualityReport";
import { StageTracker } from "./StageTracker";
import { StorageMeter } from "./UploadsPage";

const POLL_MS = 2000;
const CHECKED_STAGES = new Set(["mapped", "validated", "confirmed", "processed", "ready"]);

/** A file the browser is still sending, before the server lists it. */
type Sending = { key: string; name: string; size: number; progress: number; error: string };

export function UploadDetail() {
  const { business, can } = useWorkspace();
  const router = useRouter();
  const { uploadId } = useParams<{ uploadId: string }>();
  const [upload, setUpload] = useState<Upload | null>(null);
  const [error, setError] = useState("");
  const [notFound, setNotFound] = useState(false);
  const [sending, setSending] = useState<Sending[]>([]);
  const [dragging, setDragging] = useState(false);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const replaceInput = useRef<HTMLInputElement>(null);
  const replaceTarget = useRef<string | null>(null);

  const load = useCallback(async () => {
    const result = await uploads.get(business.id, uploadId);
    if (result.ok) {
      setUpload(result.data);
      setPreviewId((current) => {
        if (current && result.data.files.some((f) => f.id === current)) return current;
        return result.data.files.find((f) => f.status === "inspected")?.id ?? null;
      });
    } else if (result.status === 404) setNotFound(true);
    else setError(result.error);
  }, [business.id, uploadId]);

  useEffect(() => {
    // Fetch on mount; setState follows the await.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  // Follow background inspection until every file has settled.
  const busy = upload?.files.some((f) => isBusy(f.status)) ?? false;
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [busy, load]);

  async function sendOne(file: File, replaces?: string) {
    const key = `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`;
    const update = (patch: Partial<Sending>) =>
      setSending((list) => list.map((s) => (s.key === key ? { ...s, ...patch } : s)));
    setSending((list) => [
      ...list,
      { key, name: file.name, size: file.size, progress: 0, error: "" },
    ]);

    const problem = upload ? precheck(file, upload.storage.max_file_bytes) : null;
    if (problem) return update({ error: problem });
    const started = await uploads.startFile(business.id, uploadId, {
      name: file.name,
      size: file.size,
      ...(replaces ? { replaces } : {}),
    });
    if (!started.ok) return update({ error: started.error });
    const sent = await sendToStorage(started.data.upload, file, (progress) => update({ progress }));
    if (!sent.ok) {
      await uploads.removeFile(business.id, uploadId, started.data.file.id);
      return update({ error: sent.error ?? "The upload failed." });
    }
    update({ progress: 1 });
    const done = await uploads.completeFile(business.id, uploadId, started.data.file.id);
    if (!done.ok) return update({ error: done.error });
    setSending((list) => list.filter((s) => s.key !== key));
    await load();
  }

  async function sendAll(files: FileList | File[], replaces?: string) {
    setError("");
    for (const file of Array.from(files)) await sendOne(file, replaces);
    await load();
  }

  async function act(action: () => Promise<{ ok: boolean; error?: string }>) {
    setError("");
    const result = await action();
    if (!result.ok) setError(result.error ?? "Something went wrong.");
    await load();
  }

  if (!can("manage_datasets"))
    return <Notice tone="info">Only Owners and Analysts can see and change data uploads.</Notice>;
  if (notFound)
    return (
      <div className="flex max-w-md flex-col gap-4">
        <Notice tone="error">This upload doesn&apos;t exist or was discarded.</Notice>
        <Link href={`/b/${business.id}/data`} className="link text-sm">
          Back to data uploads
        </Link>
      </div>
    );
  if (!upload)
    return error ? (
      <Notice tone="error">{error}</Notice>
    ) : (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        <Spinner /> Loading upload…
      </p>
    );

  const files = upload.files.filter((f) => !(f.status === "awaiting_upload" && f.replaces));
  const preview = files.find((f) => f.id === previewId) ?? null;
  const editable = upload.editable;
  const full = files.length >= upload.storage.max_files_per_upload;

  return (
    <div className="max-w-6xl">
      <PageHeader
        title="Upload"
        description={`Started ${new Date(upload.created_at).toLocaleString()}${upload.created_by_name ? ` by ${upload.created_by_name}` : ""}. Add every file for the period, check what we found, then match columns and review the data quality.`}
        actions={
          editable ? (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                if (!window.confirm("Discard this upload and delete its files?")) return;
                void uploads.discard(business.id, upload.id).then((r) => {
                  if (r.ok) router.push(`/b/${business.id}/data`);
                  else setError(r.error);
                });
              }}
            >
              Discard upload
            </button>
          ) : undefined
        }
      />

      <div className="flex flex-col gap-6">
        <StageTracker stage={upload.stage} />

        {error ? <Notice tone="error">{error}</Notice> : null}

        {CHECKED_STAGES.has(upload.stage) ? (
          <QualityReport businessId={business.id} uploadId={upload.id} onStageChange={load} />
        ) : null}

        <Panel
          title="Files"
          description={`${files.length} of ${upload.storage.max_files_per_upload} · up to ${formatBytes(upload.storage.max_file_bytes)} each · .xlsx or .csv`}
        >
          <div className="flex flex-col gap-5">
            {editable && !full ? (
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  if (e.dataTransfer.files.length) void sendAll(e.dataTransfer.files);
                }}
                className={`flex flex-col items-center gap-3 rounded-xl border-2 border-dashed px-6 py-8 text-center transition ${
                  dragging
                    ? "border-brand-500 bg-brand-50/60 dark:bg-brand-900/20"
                    : "border-line-strong"
                }`}
              >
                <UploadIcon width={28} height={28} className="text-fg-muted" />
                <p className="text-sm">
                  Drag files here, or{" "}
                  <button
                    type="button"
                    className="link font-medium"
                    onClick={() => fileInput.current?.click()}
                  >
                    choose files
                  </button>
                </p>
                <p className="text-xs text-fg-muted">
                  Excel workbooks (.xlsx) and CSV files. Remove passwords and macros first.
                </p>
                <input
                  ref={fileInput}
                  type="file"
                  accept={ACCEPT}
                  multiple
                  className="sr-only"
                  aria-label="Choose files to upload"
                  onChange={(e) => {
                    if (e.target.files?.length) void sendAll(e.target.files);
                    e.target.value = "";
                  }}
                />
              </div>
            ) : null}
            <input
              ref={replaceInput}
              type="file"
              accept={ACCEPT}
              className="sr-only"
              aria-hidden="true"
              tabIndex={-1}
              onChange={(e) => {
                const target = replaceTarget.current;
                if (e.target.files?.[0] && target) void sendAll([e.target.files[0]], target);
                e.target.value = "";
              }}
            />

            {files.length === 0 && sending.length === 0 ? (
              <p className="text-sm text-fg-muted">No files yet.</p>
            ) : (
              <ul className="-my-3 divide-y divide-line">
                {sending.map((s) => (
                  <li key={s.key} className="flex flex-col gap-2 py-3 text-sm">
                    <div className="flex items-center justify-between gap-3">
                      <span className="truncate font-medium">{s.name}</span>
                      {s.error ? (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setSending((list) => list.filter((x) => x.key !== s.key))}
                        >
                          Dismiss
                        </button>
                      ) : (
                        <span className="text-fg-muted">
                          {formatBytes(s.size)} ·{" "}
                          {s.progress >= 1 ? "Checking…" : `${Math.round(s.progress * 100)}%`}
                        </span>
                      )}
                    </div>
                    {s.error ? (
                      <Notice tone="error">{s.error}</Notice>
                    ) : (
                      <ProgressBar value={s.progress} label={`Uploading ${s.name}`} />
                    )}
                  </li>
                ))}
                {files.map((f) => (
                  <FileRow
                    key={f.id}
                    file={f}
                    editable={editable}
                    selected={f.id === previewId}
                    onPreview={() => setPreviewId(f.id)}
                    onRemove={() => {
                      if (window.confirm(`Remove ${f.name} from this upload?`))
                        void act(() => uploads.removeFile(business.id, upload.id, f.id));
                    }}
                    onReplace={() => {
                      replaceTarget.current = f.id;
                      replaceInput.current?.click();
                    }}
                    onRetry={() => void act(() => uploads.retry(business.id, upload.id, f.id))}
                  />
                ))}
              </ul>
            )}
            <StorageMeter storage={upload.storage} />
          </div>
        </Panel>

        {upload.stage === "inspected" ? (
          <Panel>
            <div className="flex flex-wrap items-center justify-between gap-4 text-sm">
              <p className="flex items-center gap-3">
                <ReportIcon className="shrink-0 text-brand-600" />
                <span>
                  Every file has been read. Next, match your columns to our fields, then we check
                  the data quality.
                </span>
              </p>
              <Link
                href={`/b/${business.id}/data/${upload.id}/mapping`}
                className="btn btn-primary"
              >
                Continue to mapping
              </Link>
            </div>
          </Panel>
        ) : null}

        {preview ? (
          <PreviewPanel businessId={business.id} uploadId={upload.id} file={preview} />
        ) : null}
      </div>
    </div>
  );
}

function ProgressBar({ value, label }: { value: number; label: string }) {
  const percent = Math.round(Math.min(1, Math.max(0, value)) * 100);
  return (
    <div
      className="h-1.5 overflow-hidden rounded-full bg-surface-muted"
      role="progressbar"
      aria-label={label}
      aria-valuenow={percent}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <div
        className="h-full rounded-full bg-brand-500 transition-all"
        style={{ width: `${percent}%` }}
      />
    </div>
  );
}

function FileRow({
  file,
  editable,
  selected,
  onPreview,
  onRemove,
  onReplace,
  onRetry,
}: {
  file: SourceFile;
  editable: boolean;
  selected: boolean;
  onPreview: () => void;
  onRemove: () => void;
  onReplace: () => void;
  onRetry: () => void;
}) {
  const status = FILE_STATUS[file.status];
  const job = file.job;
  const rows = file.sheets.reduce((sum, s) => sum + s.row_count, 0);
  const detected = file.sheets.filter((s) => s.detected_table);
  return (
    <li className="flex flex-col gap-2 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{file.name}</span>
          <span className="block text-fg-muted">
            {file.kind === "xlsx" ? "Excel workbook" : "CSV file"} · {formatBytes(file.size_bytes)}
            {file.status === "inspected"
              ? ` · ${file.sheets.length} ${file.sheets.length === 1 ? "sheet" : "sheets"} · ${rows.toLocaleString()} rows`
              : ""}
          </span>
        </span>
        <span className={`badge ${TONE_CLASSES[status.tone]}`}>
          {isBusy(file.status) ? <Spinner className="h-3 w-3" /> : null}
          {status.label}
        </span>
        <span className="flex gap-2">
          {file.status === "inspected" ? (
            <button
              type="button"
              className={`btn btn-sm ${selected ? "btn-primary" : "btn-secondary"}`}
              aria-pressed={selected}
              onClick={onPreview}
            >
              Preview
            </button>
          ) : null}
          {file.can_retry && editable ? (
            <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
              Try again
            </button>
          ) : null}
          {editable ? (
            <>
              <button type="button" className="btn btn-secondary btn-sm" onClick={onReplace}>
                Replace
              </button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={onRemove}>
                Remove
              </button>
            </>
          ) : null}
        </span>
      </div>
      {isBusy(file.status) && job ? (
        <div className="flex flex-col gap-1">
          <ProgressBar value={job.progress / 100} label={`Inspecting ${file.name}`} />
          <span className="text-xs text-fg-muted">
            {job.status === "queued" ? "Waiting to start…" : job.step || "Working…"}
          </span>
        </div>
      ) : null}
      {file.error ? <Notice tone="error">{file.error}</Notice> : null}
      {detected.length > 0 ? (
        <p className="flex flex-wrap gap-1.5 text-xs text-fg-muted">
          Found:
          {detected.map((s) => (
            <span key={s.name} className="badge bg-surface-muted text-fg">
              {s.detected_label}
              {s.detected_label?.toLowerCase().replace(/\s/g, "_") !== s.name.toLowerCase() ? (
                <span className="text-fg-muted"> · {s.name}</span>
              ) : null}
            </span>
          ))}
        </p>
      ) : null}
    </li>
  );
}

function PreviewPanel({
  businessId,
  uploadId,
  file,
}: {
  businessId: string;
  uploadId: string;
  file: SourceFile;
}) {
  const [inspection, setInspection] = useState<Inspection | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setInspection(null);
    void uploads.inspection(businessId, uploadId, file.id).then((result) => {
      if (cancelled) return;
      if (result.ok) setInspection(result.data.inspection);
      else setError(result.error);
    });
    return () => {
      cancelled = true;
    };
  }, [businessId, uploadId, file.id, file.inspected_at]);

  return (
    <Panel title={`What we found in ${file.name}`}>
      {error ? <Notice tone="error">{error}</Notice> : null}
      {!inspection && !error ? (
        <p className="flex items-center gap-2 text-sm text-fg-muted">
          <Spinner /> Loading preview…
        </p>
      ) : null}
      {inspection ? <SheetPreview key={file.id} inspection={inspection} /> : null}
    </Panel>
  );
}
