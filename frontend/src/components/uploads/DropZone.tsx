"use client";

import { useRef, useState } from "react";
import { Spinner } from "../auth/ui";
import { UploadIcon } from "../ui/icons";
import { ACCEPT } from "./labels";

/** Drag files here or choose them: the one way files get into an upload. */
export function DropZone({
  onFiles,
  busy = false,
  title = "Drag your files here, or choose files",
  hint = "Excel (.xlsx) or CSV files. Add all your files for the period; a workbook can hold several sheets.",
}: {
  onFiles: (files: File[]) => void;
  busy?: boolean;
  title?: string;
  hint?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        if (!busy && e.dataTransfer.files.length) onFiles(Array.from(e.dataTransfer.files));
      }}
      className={`flex flex-col items-center gap-3 rounded-xl border-2 border-dashed px-6 py-10 text-center transition ${
        dragging ? "border-brand-500 bg-brand-50/60 dark:bg-brand-900/20" : "border-line-strong"
      }`}
    >
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
        {busy ? <Spinner /> : <UploadIcon width={24} height={24} />}
      </span>
      <p className="text-base font-medium">{title}</p>
      <button
        type="button"
        className="btn btn-primary"
        disabled={busy}
        onClick={() => input.current?.click()}
      >
        Choose files
      </button>
      <p className="max-w-md text-xs text-fg-muted">{hint}</p>
      <input
        ref={input}
        type="file"
        accept={ACCEPT}
        multiple
        className="sr-only"
        aria-label="Choose files to upload"
        onChange={(e) => {
          if (e.target.files?.length) onFiles(Array.from(e.target.files));
          e.target.value = "";
        }}
      />
    </div>
  );
}
