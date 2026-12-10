"use client";

import { useEffect, useState } from "react";
import { workspaces, type AuditEvent } from "@/lib/api";
import { Notice } from "../auth/ui";
import { ActivityIcon } from "../ui/icons";
import { PageHeader, Panel } from "../ui/PageHeader";
import { useWorkspace } from "./WorkspaceShell";

const LABELS: Record<string, string> = {
  "business.created": "Created the business",
  "business.updated": "Changed business settings",
  "business.profile_updated": "Updated what kind of business this is",
  "invitation.created": "Sent an invitation",
  "invitation.resent": "Resent an invitation",
  "invitation.revoked": "Cancelled an invitation",
  "invitation.accepted": "Joined the business",
  "invitation.declined": "Declined an invitation",
  "membership.role_changed": "Changed a member's role",
  "membership.removed": "Removed a member",
  "membership.left": "Left the business",
  "upload.created": "Started a data upload",
  "upload.discarded": "Discarded a data upload",
  "upload.file_added": "Uploaded a file",
  "upload.file_replaced": "Replaced a file",
  "upload.file_removed": "Removed a file",
  "upload.file_rejected": "Rejected a file",
  "upload.file_inspected": "Inspected a file",
};

/** The file name, for upload events. Shown as text only. */
function detail(e: AuditEvent): string {
  if (e.action === "membership.role_changed")
    return ` (${String(e.data.from)} → ${String(e.data.to)})`;
  if (e.action.startsWith("upload.file_") && typeof e.data.name === "string")
    return `: ${e.data.name}`;
  return "";
}

export function ActivityPage() {
  const { business } = useWorkspace();
  const [events, setEvents] = useState<AuditEvent[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void workspaces.audit(business.id).then((result) => {
      if (cancelled) return;
      if (result.ok) setEvents(result.data);
      else setError(result.error);
    });
    return () => {
      cancelled = true;
    };
  }, [business.id]);

  return (
    <div className="max-w-4xl">
      <PageHeader
        title="Activity"
        description="A record of important changes in this business, newest first."
      />
      {error ? <Notice tone="error">{error}</Notice> : null}
      <Panel>
        {events === null && !error ? <p className="text-sm text-fg-muted">Loading…</p> : null}
        {events && events.length === 0 ? (
          <p className="text-sm text-fg-muted">Nothing has happened here yet.</p>
        ) : null}
        {events && events.length > 0 ? (
          <ol className="flex flex-col">
            {events.map((e, index) => (
              <li key={e.id} className="relative flex gap-4 pb-5 last:pb-0">
                {index < events.length - 1 ? (
                  <span
                    aria-hidden="true"
                    className="absolute top-9 bottom-0 left-4 w-px bg-line"
                  />
                ) : null}
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-surface-muted text-fg-muted">
                  <ActivityIcon width={16} height={16} />
                </span>
                <div className="flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-4 gap-y-1 pt-1.5 text-sm">
                  <p>
                    <span className="font-medium">
                      {e.actor_name || (e.actor_id ? "Someone" : "ProfitPilot")}
                    </span>{" "}
                    <span className="text-fg-muted">
                      {(LABELS[e.action] ?? e.action).toLowerCase()}
                      {detail(e)}
                    </span>
                  </p>
                  <time dateTime={e.at} className="text-xs text-fg-muted">
                    {new Date(e.at).toLocaleString()}
                  </time>
                </div>
              </li>
            ))}
          </ol>
        ) : null}
      </Panel>
    </div>
  );
}
