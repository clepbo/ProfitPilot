"use client";

import { workspaces } from "@/lib/api";
import { Notice } from "../auth/ui";
import { BusinessForm } from "./BusinessForm";
import { useWorkspace } from "./WorkspaceShell";

export function SettingsPage() {
  const { business, can, reload } = useWorkspace();
  const editable = can("manage_business");
  return (
    <div className="flex max-w-md flex-col gap-4">
      <h1 className="text-2xl font-semibold tracking-tight">Business settings</h1>
      {editable ? null : <Notice tone="info">Only owners can change these settings.</Notice>}
      <BusinessForm
        key={`${business.id}-${business.name}-${business.currency}-${business.timezone}`}
        initial={business}
        submitLabel="Save changes"
        disabled={!editable}
        onSubmit={(fields) => workspaces.update(business.id, fields)}
        onSaved={() => void reload()}
      />
    </div>
  );
}
