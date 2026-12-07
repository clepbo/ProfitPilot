"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { validation, type MappingView } from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { ReportIcon } from "../ui/icons";
import { Panel } from "../ui/PageHeader";

/**
 * After inspection: when every sheet was recognised with confidence, one
 * click confirms the matches and starts the data check. Otherwise, a link to
 * the mapping page, which shows only what needs an answer.
 */
export function MatchPanel({
  businessId,
  uploadId,
  onConfirmed,
}: {
  businessId: string;
  uploadId: string;
  onConfirmed: () => void;
}) {
  const [view, setView] = useState<MappingView | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const mappingLink = `/b/${businessId}/data/${uploadId}/mapping`;

  useEffect(() => {
    void validation.mapping(businessId, uploadId).then((result) => {
      if (result.ok) setView(result.data);
      else setError(result.error);
    });
  }, [businessId, uploadId]);

  async function confirm() {
    if (!view) return;
    setSaving(true);
    setError("");
    const result = await validation.confirmMapping(businessId, uploadId, view.entries);
    setSaving(false);
    if (result.ok) onConfirmed();
    else setError(result.error);
  }

  if (!view)
    return error ? (
      <Notice tone="error">{error}</Notice>
    ) : (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        <Spinner /> Matching your sheets…
      </p>
    );

  // Lead with the tables that matter most (required ones, e.g. orders).
  const used = new Set(view.entries.map((e) => e.table));
  const found = [...view.tables]
    .filter((t) => used.has(t.key))
    .sort((a, b) => Number(b.required) - Number(a.required))
    .map((t) => t.label);
  const saved = view.entries.some((e) => e.source === "saved" || e.source === "current");

  return (
    <Panel>
      <div className="flex flex-col gap-4 text-sm">
        <div className="flex items-start gap-3">
          <ReportIcon className="mt-0.5 shrink-0 text-brand-600" />
          <div className="min-w-0">
            {view.recognised ? (
              <>
                <p className="font-medium">
                  We recognised your {found.slice(0, 3).join(", ").toLowerCase()}
                  {found.length > 3 ? ` and ${found.length - 3} more` : ""}.
                </p>
                <p className="text-fg-muted">
                  {saved
                    ? "Matched the same way as last time. "
                    : "Every column we need was found. "}
                  Next we check the data for problems.
                </p>
              </>
            ) : (
              <>
                <p className="font-medium">We need your help matching a few columns.</p>
                <p className="text-fg-muted">
                  {view.problems.length
                    ? `${view.problems.length} ${view.problems.length === 1 ? "thing needs" : "things need"} an answer before we can check your data.`
                    : "We aren't sure about some sheets. Have a quick look."}
                </p>
              </>
            )}
          </div>
        </div>
        {error ? <Notice tone="error">{error}</Notice> : null}
        <div className="flex flex-wrap items-center gap-3">
          {view.recognised ? (
            <>
              <button
                type="button"
                className="btn btn-primary"
                disabled={saving}
                onClick={() => void confirm()}
              >
                {saving ? <Spinner className="h-4 w-4" /> : null}
                Looks right, check my data
              </button>
              <Link href={mappingLink} className="link">
                Review the matches
              </Link>
            </>
          ) : (
            <Link href={mappingLink} className="btn btn-primary">
              Match columns
            </Link>
          )}
        </div>
      </div>
    </Panel>
  );
}
