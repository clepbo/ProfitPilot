"use client";

import Link from "next/link";
import { useWorkspace } from "./WorkspaceShell";

export function Overview() {
  const { business, can } = useWorkspace();
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold tracking-tight">{business.name}</h1>
      <p className="text-sm opacity-70">
        Currency {business.currency} · Time zone {business.timezone}
      </p>
      <div className="rounded-md border border-dashed border-slate-300 p-6 text-sm dark:border-slate-700">
        <p className="font-medium">No data yet</p>
        <p className="mt-1 opacity-70">
          {can("manage_datasets")
            ? "Uploading your Excel or CSV data is coming next. Your dashboards will appear here."
            : "Dashboards will appear here once someone on your team uploads data."}
        </p>
      </div>
      {can("manage_members") ? (
        <Link href={`/b/${business.id}/members`} className="text-sm underline">
          Invite your team
        </Link>
      ) : null}
    </div>
  );
}
