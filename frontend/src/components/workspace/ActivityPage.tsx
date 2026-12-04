"use client";

import { useEffect, useState } from "react";
import { workspaces, type AuditEvent } from "@/lib/api";
import { Notice } from "../auth/ui";
import { useWorkspace } from "./WorkspaceShell";

const LABELS: Record<string, string> = {
  "business.created": "Created the business",
  "business.updated": "Changed business settings",
  "invitation.created": "Sent an invitation",
  "invitation.resent": "Resent an invitation",
  "invitation.revoked": "Cancelled an invitation",
  "invitation.accepted": "Joined the business",
  "invitation.declined": "Declined an invitation",
  "membership.role_changed": "Changed a member's role",
  "membership.removed": "Removed a member",
  "membership.left": "Left the business",
};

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
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold tracking-tight">Activity</h1>
      {error ? <Notice tone="error">{error}</Notice> : null}
      {events === null && !error ? <p className="text-sm opacity-70">Loading…</p> : null}
      {events ? (
        <ul className="divide-y divide-slate-200 text-sm dark:divide-slate-800">
          {events.map((e) => (
            <li key={e.id} className="flex flex-wrap justify-between gap-2 py-2">
              <span>
                <strong>{e.actor_name || "Someone"}</strong> · {LABELS[e.action] ?? e.action}
                {e.action === "membership.role_changed"
                  ? ` (${String(e.data.from)} → ${String(e.data.to)})`
                  : ""}
              </span>
              <time dateTime={e.at} className="opacity-60">
                {new Date(e.at).toLocaleString()}
              </time>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
