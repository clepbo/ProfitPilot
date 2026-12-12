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
import { CheckIcon, FileIcon, PlusIcon } from "../ui/icons";
import { PageHeader, Panel } from "../ui/PageHeader";
import { useWorkspace } from "../workspace/WorkspaceShell";
import { DropZone } from "./DropZone";
import { takeHandOff } from "./handoff";
import { ACCEPT, FILE_STATUS, isBusy, precheck, TONE_CLASSES } from "./labels";
import { SheetPreview } from "./SheetPreview";
import { MatchPanel } from "./MatchPanel";
import { ProcessingPanel } from "../reports/ProcessingPanel";
import { QualityReport } from "./QualityReport";
import { StageTracker } from "./StageTracker";
import { StorageMeter } from "./UploadsPage";

const POLL_MS = 2000;
const CHECKED_STAGES = new Set([
  "mapped",
  "validated",
  "confirmed",
  "processed",
  "ready",
  "failed",
]);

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
  const [previewId, setPreviewId] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const replaceInput = useRef<HTMLInputElement>(null);
  const replaceTarget = useRef<string | null>(null);
  const handedOver = useRef(false);

  const load = useCallback(async () => {
    const result = await uploads.get(business.id, uploadId);
    if (result.ok) {
      setUpload(result.data);
      // The preview opens only when asked for; most people never need it.
      setPreviewId((current) =>
        current && result.data.files.some((f) => f.id === current) ? current : null,
      );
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

  // Files chosen on the Data uploads screen start sending as soon as the
  // upload is open, so choosing files is the only step.
  useEffect(() => {
    if (!upload || handedOver.current) return;
    handedOver.current = true;
    const files = takeHandOff(uploadId);
    // Sending updates progress state as the files go up; it runs once.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (files.length) void sendAll(files);
    // sendAll only needs the first loaded upload (for the size limit).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [upload, uploadId]);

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

  const checked = CHECKED_STAGES.has(upload.stage);
  const reading = sending.some((x) => !x.error) || files.some((f) => isBusy(f.status));
  // After the check, files can still be added: corrected rows or a missing file.
  const canAdd =
    editable && !full && (!checked || ["validated", "confirmed"].includes(upload.stage));

  return (
    <div className="max-w-5xl">
      <PageHeader
        title="Your upload"
        description={`Started ${new Date(upload.created_at).toLocaleString()}${upload.created_by_name ? ` by ${upload.created_by_name}` : ""}`}
        actions={
          editable ? (
            <button
              type="button"
              className="btn btn-ghost"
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

        {["confirmed", "processed", "ready", "failed"].includes(upload.stage) ? (
          <ProcessingPanel
            businessId={business.id}
            uploadId={upload.id}
            stage={upload.stage}
            onStageChange={load}
          />
        ) : null}

        {checked ? (
          <QualityReport businessId={business.id} uploadId={upload.id} onStageChange={load} />
        ) : null}

        <Panel
          title={checked ? "Files in this upload" : "Your files"}
          actions={
            checked && upload.stage !== "processed" ? (
              <Link
                href={`/b/${business.id}/data/${upload.id}/edit`}
                className="btn btn-ghost btn-sm"
              >
                Edit the data
              </Link>
            ) : undefined
          }
        >
          <div className="flex flex-col gap-4">
            {files.length === 0 && sending.length === 0 ? (
              editable ? (
                <DropZone onFiles={(list) => void sendAll(list)} />
              ) : (
                <p className="text-sm text-fg-muted">No files.</p>
              )
            ) : (
              <ul className="-my-4 divide-y divide-line">
                {sending.map((x) => (
                  <li key={x.key} className="flex flex-col gap-2 py-4 text-sm">
                    <div className="flex items-center gap-4">
                      <FileBadge />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{x.name}</span>
                        <span className="block text-fg-muted">
                          {formatBytes(x.size)}
                          {x.error
                            ? ""
                            : x.progress >= 1
                              ? " · Reading…"
                              : ` · Uploading ${Math.round(x.progress * 100)}%`}
                        </span>
                      </span>
                      {x.error ? (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setSending((list) => list.filter((y) => y.key !== x.key))}
                        >
                          Dismiss
                        </button>
                      ) : null}
                    </div>
                    {x.error ? (
                      <Notice tone="error">{x.error}</Notice>
                    ) : (
                      <ProgressBar value={x.progress} label={`Uploading ${x.name}`} />
                    )}
                  </li>
                ))}
                {files.map((f) => (
                  <FileRow
                    key={f.id}
                    file={f}
                    editable={editable}
                    canPreview={upload.stage === "inspected"}
                    selected={f.id === previewId}
                    onPreview={() => setPreviewId((current) => (current === f.id ? null : f.id))}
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
            {canAdd && (files.length > 0 || sending.length > 0) ? (
              <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4 text-sm">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => fileInput.current?.click()}
                >
                  <PlusIcon width={16} height={16} /> Add more files
                </button>
                <span className="text-fg-muted">
                  {checked
                    ? "Your corrected rows to fix, or another file for the same period. We'll check again."
                    : "Only if you have another file for the same period."}
                </span>
              </div>
            ) : null}
            <input
              ref={fileInput}
              type="file"
              accept={ACCEPT}
              multiple
              className="sr-only"
              aria-label="Add more files"
              tabIndex={-1}
              onChange={(e) => {
                if (e.target.files?.length) void sendAll(e.target.files);
                e.target.value = "";
              }}
            />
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
          </div>
        </Panel>

        {!checked && reading ? (
          <Panel>
            <p className="flex items-center gap-3 text-sm">
              <Spinner />
              <span>
                <span className="block font-medium">Next: we&apos;re reading your files</span>
                <span className="block text-fg-muted">
                  This usually takes a few seconds. Your next step will appear here.
                </span>
              </span>
            </p>
          </Panel>
        ) : null}

        {upload.stage === "inspected" && !reading ? (
          <MatchPanel businessId={business.id} uploadId={upload.id} onConfirmed={load} />
        ) : null}

        {preview && upload.stage === "inspected" ? (
          <PreviewPanel businessId={business.id} uploadId={upload.id} file={preview} />
        ) : null}

        {checked ? (
          <div className="max-w-sm">
            <StorageMeter storage={upload.storage} />
          </div>
        ) : null}
      </div>
    </div>
  );
}

function FileBadge() {
  return (
    <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
      <FileIcon />
    </span>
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
  canPreview,
  selected,
  onPreview,
  onRemove,
  onReplace,
  onRetry,
}: {
  file: SourceFile;
  editable: boolean;
  canPreview: boolean;
  selected: boolean;
  onPreview: () => void;
  onRemove: () => void;
  onReplace: () => void;
  onRetry: () => void;
}) {
  const status = FILE_STATUS[file.status];
  const job = file.job;
  const rows = file.sheets.reduce((sum, x) => sum + x.row_count, 0);
  return (
    <li className="flex flex-col gap-2 py-4 text-sm">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <FileBadge />
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{file.name}</span>
          <span className="block text-fg-muted">
            {file.kind === "xlsx" ? "Excel workbook" : "CSV file"} · {formatBytes(file.size_bytes)}
            {file.status === "inspected"
              ? ` · ${file.sheets.length} ${file.sheets.length === 1 ? "sheet" : "sheets"}, ${rows.toLocaleString()} rows`
              : ""}
          </span>
        </span>
        <span className={`badge ${TONE_CLASSES[status.tone]}`}>
          {isBusy(file.status) ? <Spinner className="h-3 w-3" /> : null}
          {file.status === "inspected" ? (
            <CheckIcon width={12} height={12} strokeWidth={3} />
          ) : null}
          {status.label}
        </span>
        <span className="flex gap-1">
          {file.status === "inspected" && canPreview ? (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-pressed={selected}
              onClick={onPreview}
            >
              {selected ? "Hide preview" : "Preview"}
            </button>
          ) : null}
          {file.can_retry && editable ? (
            <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
              Try again
            </button>
          ) : null}
          {editable ? (
            <>
              <button type="button" className="btn btn-ghost btn-sm" onClick={onReplace}>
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
        <ProgressBar value={job.progress / 100} label={`Reading ${file.name}`} />
      ) : null}
      {file.error ? <Notice tone="error">{file.error}</Notice> : null}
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
