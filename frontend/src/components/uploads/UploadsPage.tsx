"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { formatBytes, uploads, type DataUpload, type StorageUse } from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { ArrowRightIcon } from "../ui/icons";
import { DropZone } from "./DropZone";
import { handOff } from "./handoff";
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

/** Choosing files starts an upload: create it, hand the files over and open
 * it, where they are sent with progress shown. */
export function useStartUpload() {
  const { business } = useWorkspace();
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  async function start(files: File[]) {
    setCreating(true);
    setError("");
    const result = await uploads.create(business.id);
    if (result.ok) {
      handOff(result.data.id, files);
      router.push(`/b/${business.id}/data/${result.data.id}`);
    } else {
      setError(result.error);
      setCreating(false);
    }
  }
  return { start, creating, error };
}

export function UploadsPage() {
  const { business, can } = useWorkspace();
  const [list, setList] = useState<DataUpload[] | null>(null);
  const [storage, setStorage] = useState<StorageUse | null>(null);
  const [error, setError] = useState("");
  const { start: startUpload, creating, error: startError } = useStartUpload();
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

  if (!allowed)
    return (
      <div className="max-w-3xl">
        <PageHeader title="Data uploads" />
        <Notice tone="info">
          Only Owners and Analysts can upload data. Ask an Owner of {business.name} if you need to.
        </Notice>
      </div>
    );

  return (
    <div className="max-w-5xl">
      <PageHeader
        title="Data uploads"
        description="Add the Excel or CSV files you export from your systems. We check them and tell you if anything needs fixing."
      />
      <section className="card mb-8 p-5 sm:p-6">
        <DropZone
          onFiles={(files) => void startUpload(files)}
          busy={creating}
          title={creating ? "Starting your upload…" : "Drag your files here, or choose files"}
        />
      </section>
      {error || startError ? (
        <div className="mb-6">
          <Notice tone="error">{error || startError}</Notice>
        </div>
      ) : null}

      {list === null && !error ? (
        <p className="flex items-center gap-2 text-sm text-fg-muted">
          <Spinner /> Loading uploads…
        </p>
      ) : null}

      {list && list.length > 0 ? (
        <div className="flex flex-col gap-6">
          <Panel title="Earlier uploads">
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
