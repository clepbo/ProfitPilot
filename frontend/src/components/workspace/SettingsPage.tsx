"use client";

import { workspaces } from "@/lib/api";
import { Notice } from "../auth/ui";
import { PageHeader, Panel } from "../ui/PageHeader";
import { BusinessForm } from "./BusinessForm";
import { useWorkspace } from "./WorkspaceShell";

export function SettingsPage() {
  const { business, can, reload } = useWorkspace();
  const editable = can("manage_business");
  return (
    <div className="max-w-2xl">
      <PageHeader title="Settings" description="Your business's name, currency and time zone." />
      <Panel title="Business profile">
        <div className="flex flex-col gap-5">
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
      </Panel>
    </div>
  );
}
