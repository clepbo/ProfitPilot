"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { formatBytes, uploads, type DataUpload, type StorageUse } from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { ArrowRightIcon, PlusIcon, UploadIcon } from "../ui/icons";
import { PageHeader, Panel } from "../ui/PageHeader";
import { useWorkspace } from "../workspace/WorkspaceShell";
import { stageLabel, TONE_CLASSES } from "./labels";

export function StorageMeter({ storage }: { storage: StorageUse }) {
  const percent = Math.min(100, Math.round((storage.used_bytes / storage.limit_bytes) * 100));
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex justify-between text-xs text-fg-muted">
        <span>Storage used</span>
        <span>
          {formatBytes(storage.used_bytes)} of {formatBytes(storage.limit_bytes)}
        </span>
      </div>
      <div
        className="h-1.5 overflow-hidden rounded-full bg-surface-muted"
        role="progressbar"
        aria-label="Storage used"
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div
          className={`h-full rounded-full ${percent >= 90 ? "bg-red-500" : percent >= 75 ? "bg-amber-500" : "bg-brand-500"}`}
          style={{ width: `${Math.max(percent, storage.used_bytes > 0 ? 2 : 0)}%` }}
        />
      </div>
    </div>
  );
}

export function UploadsPage() {
  const { business, can } = useWorkspace();
  const router = useRouter();
  const [list, setList] = useState<DataUpload[] | null>(null);
  const [storage, setStorage] = useState<StorageUse | null>(null);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const allowed = can("manage_datasets");

  useEffect(() => {
    if (!allowed) return;
    let cancelled = false;
    void uploads.list(business.id).then((result) => {
      if (cancelled) return;
      if (result.ok) {
        setList(result.data.uploads);
        setStorage(result.data.storage);
      } else setError(result.error);
    });
    return () => {
      cancelled = true;
    };
  }, [business.id, allowed]);

  async function startUpload() {
    setCreating(true);
    setError("");
    const result = await uploads.create(business.id);
    if (result.ok) router.push(`/b/${business.id}/data/${result.data.id}`);
    else {
      setError(result.error);
      setCreating(false);
    }
  }

  if (!allowed)
    return (
      <div className="max-w-3xl">
        <PageHeader title="Data uploads" />
        <Notice tone="info">
          Only Owners and Analysts can upload data. Ask an Owner of {business.name} if you need to.
        </Notice>
      </div>
    );

  const newButton = (
    <button
      type="button"
      className="btn btn-primary"
      onClick={startUpload}
      disabled={creating}
      aria-busy={creating}
    >
      {creating ? <Spinner /> : <PlusIcon width={18} height={18} />}
      New upload
    </button>
  );

  return (
    <div className="max-w-5xl">
      <PageHeader
        title="Data uploads"
        description="Upload Excel or CSV exports of your business data. We check each file and show you what we found before anything is processed."
        actions={list && list.length > 0 ? newButton : undefined}
      />
      {error ? (
        <div className="mb-6">
          <Notice tone="error">{error}</Notice>
        </div>
      ) : null}

      {list === null && !error ? (
        <p className="flex items-center gap-2 text-sm text-fg-muted">
          <Spinner /> Loading uploads…
        </p>
      ) : null}

      {list && list.length === 0 ? (
        <section className="card flex flex-col items-center gap-4 px-6 py-14 text-center">
          <span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
            <UploadIcon width={24} height={24} />
          </span>
          <div>
            <h2 className="text-lg font-semibold">No data yet</h2>
            <p className="mt-1 max-w-md text-sm text-fg-muted">
              Start an upload and add one or more .xlsx or .csv files. Workbooks can hold several
              sheets, one per table.
            </p>
          </div>
          {newButton}
        </section>
      ) : null}

      {list && list.length > 0 ? (
        <div className="flex flex-col gap-6">
          <Panel>
            <ul className="-my-3 divide-y divide-line">
              {list.map((u) => (
                <li key={u.id}>
                  <Link
                    href={`/b/${business.id}/data/${u.id}`}
                    className="group flex flex-wrap items-center gap-x-6 gap-y-2 py-3.5 text-sm"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block font-medium">
                        {u.files.length > 0
                          ? u.files
                              .slice(0, 3)
                              .map((f) => f.name)
                              .join(", ") + (u.files.length > 3 ? ` +${u.files.length - 3}` : "")
                          : "No files yet"}
                      </span>
                      <span className="block text-fg-muted">
                        Started {new Date(u.created_at).toLocaleString()}
                        {u.created_by_name ? ` by ${u.created_by_name}` : ""}
                      </span>
                    </span>
                    <span className="text-fg-muted">
                      {u.file_count} {u.file_count === 1 ? "file" : "files"} ·{" "}
                      {formatBytes(u.total_bytes)}
                    </span>
                    <span
                      className={`badge ${TONE_CLASSES[u.stage === "failed" ? "error" : u.stage === "uploaded" ? "busy" : "ok"]}`}
                    >
                      {stageLabel(u.stage)}
                    </span>
                    <ArrowRightIcon
                      width={18}
                      height={18}
                      className="text-fg-muted transition group-hover:translate-x-0.5"
                    />
                  </Link>
                </li>
              ))}
            </ul>
          </Panel>
          {storage ? (
            <div className="max-w-sm">
              <StorageMeter storage={storage} />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
