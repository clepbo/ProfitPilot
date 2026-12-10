"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { workspaces, type BusinessProfile } from "@/lib/api";
import { Notice } from "../auth/ui";
import { answerText } from "../onboarding/profile";
import { PageHeader, Panel } from "../ui/PageHeader";
import { BusinessForm } from "./BusinessForm";
import { useWorkspace } from "./WorkspaceShell";

export function SettingsPage() {
  const { business, can, reload } = useWorkspace();
  const editable = can("manage_business");
  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <PageHeader
        title="Settings"
        description="What kind of business this is, its name, currency and time zone."
      />
      <AboutBusiness businessId={business.id} editable={editable} />
      <Panel title="Name, currency and time zone">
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

/** What kind of business this is and how it runs (set at onboarding). */
function AboutBusiness({ businessId, editable }: { businessId: string; editable: boolean }) {
  const [profile, setProfile] = useState<BusinessProfile | null>(null);
  useEffect(() => {
    let cancelled = false;
    void workspaces.profile(businessId).then((result) => {
      if (!cancelled && result.ok) setProfile(result.data);
    });
    return () => {
      cancelled = true;
    };
  }, [businessId]);
  if (!profile) return null;
  const asked = profile.questions.filter((q) => q.ask_at === "onboarding");
  const note = String(profile.answers.industry_note ?? "");
  return (
    <Panel
      title="About your business"
      description="How we read your files. Changing it affects new uploads only."
      actions={
        editable ? (
          <Link href={`/welcome/${businessId}`} className="link text-sm">
            Change
          </Link>
        ) : null
      }
    >
      <dl className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] gap-x-4 gap-y-3 text-sm">
        <dt className="text-fg-muted">Type of business</dt>
        <dd className="font-medium">
          {profile.industry_label || "Not set yet"}
          {note ? <span className="block font-normal text-fg-muted">{note}</span> : null}
        </dd>
        {profile.industry
          ? asked.map((q) => (
              <div key={q.key} className="contents">
                <dt className="text-fg-muted">{q.label}</dt>
                <dd className="font-medium">{answerText(q, profile.answers[q.key])}</dd>
              </div>
            ))
          : null}
      </dl>
    </Panel>
  );
}
