"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { roleLabel, uploads, type DataUpload } from "@/lib/api";
import { reports, type Report } from "@/lib/reports";
import { Headline } from "../reports/ReportsPage";
import { TrendChart } from "../reports/TrendChart";
import { CheckItem, Notice } from "../auth/ui";
import {
  ArrowRightIcon,
  BuildingIcon,
  ChartIcon,
  FileIcon,
  ReportIcon,
  UsersIcon,
} from "../ui/icons";
import { DropZone } from "../uploads/DropZone";
import { useStartUpload } from "../uploads/UploadsPage";
import { PageHeader, Panel } from "../ui/PageHeader";
import { useWorkspace } from "./WorkspaceShell";

// The headline figures every business gets once data is uploaded. Until then
// they show a dash: the dashboard never invents numbers.
const METRICS = [
  { label: "Revenue", hint: "Money in, before costs" },
  { label: "Total costs", hint: "Cost of sales and operating costs" },
  { label: "Net profit", hint: "Revenue minus all costs" },
  { label: "Profit margin", hint: "Net profit as a share of revenue" },
];

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

export function Overview() {
  const { business, user, can } = useWorkspace();
  const firstName = user?.full_name?.trim().split(/\s+/)[0];
  const base = `/b/${business.id}`;
  const canUpload = can("manage_datasets");
  const [list, setList] = useState<DataUpload[] | null>(null);
  const [report, setReport] = useState<Report | null>(null);

  useEffect(() => {
    let cancelled = false;
    void reports.latest(business.id).then((result) => {
      if (!cancelled && result.ok) setReport(result.data);
    });
    return () => {
      cancelled = true;
    };
  }, [business.id]);

  useEffect(() => {
    if (!canUpload) return;
    let cancelled = false;
    void uploads.list(business.id).then((result) => {
      if (!cancelled && result.ok) setList(result.data.uploads);
    });
    return () => {
      cancelled = true;
    };
  }, [business.id, canUpload]);

  // Until reports exist, an upload counts as done once it's confirmed.
  const done = list?.some((u) => ["confirmed", "processed", "ready"].includes(u.stage)) ?? false;
  const unfinished = list?.find((u) => !["confirmed", "processed", "ready"].includes(u.stage));
  // Owners say what kind of business this is before the first upload, so
  // files are read the right way. Skipping counts as done.
  const needsSetup = !business.onboarded && can("manage_business") && !done;

  return (
    <div>
      <PageHeader
        title={firstName ? `${greeting()}, ${firstName}` : business.name}
        description={
          <>
            Here&apos;s how <span className="font-medium text-fg">{business.name}</span> is doing.
          </>
        }
        actions={
          can("manage_members") ? (
            <Link href={`${base}/members`} className="btn btn-secondary">
              <UsersIcon width={18} height={18} />
              Invite team
            </Link>
          ) : null
        }
      />

      {needsSetup ? (
        <SetupPrompt businessId={business.id} businessName={business.name} />
      ) : canUpload && list && !done ? (
        <FirstUpload businessName={business.name} unfinished={unfinished} base={base} />
      ) : null}
      {!canUpload && !report ? (
        <div className="mb-6">
          <Notice tone="info">
            Your figures appear here once an Owner or Analyst of {business.name} uploads data.
          </Notice>
        </div>
      ) : null}

      {report ? (
        <>
          <p className="mb-3 text-sm text-fg-muted">
            {report.period.label}
            {report.previous ? `, compared with ${report.previous.label}` : ""}
          </p>
          <Headline
            report={report}
            sections={Object.fromEntries(report.sections.map((s) => [s.key, s]))}
          />
        </>
      ) : (
        <section aria-label="Key figures" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {METRICS.map((metric) => (
            <div key={metric.label} className="card p-5">
              <p className="text-sm font-medium text-fg-muted">{metric.label}</p>
              <p className="mt-3 text-3xl font-semibold tracking-tight text-fg-muted/60">—</p>
              <p className="mt-2 text-xs text-fg-muted">{metric.hint}</p>
            </div>
          ))}
        </section>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        {report ? (
          <ReportSummary report={report} base={base} />
        ) : (
          <Panel
            title="Profit over time"
            description={`In ${business.currency}, once your first dataset is processed`}
            className="lg:col-span-2"
          >
            <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-line-strong bg-surface-muted/50 px-6 py-10 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
                <ChartIcon width={24} height={24} />
              </span>
              <p className="max-w-sm text-sm text-fg-muted">
                {done
                  ? "Your data is in. Charts appear here once reports are ready."
                  : "Your profit chart appears here after your first upload."}
              </p>
            </div>
          </Panel>
        )}

        <div className="flex flex-col gap-6">
          <Panel title="Get started">
            <ol className="flex flex-col gap-4 text-sm">
              <li>
                <CheckItem done>Create your business workspace</CheckItem>
              </li>
              <li>
                {can("manage_members") ? (
                  <Link
                    href={`${base}/members`}
                    className="group flex items-center justify-between"
                  >
                    <CheckItem done={false}>Invite your team</CheckItem>
                    <ArrowRightIcon
                      width={16}
                      height={16}
                      className="text-fg-muted transition group-hover:translate-x-0.5 group-hover:text-fg"
                    />
                  </Link>
                ) : (
                  <CheckItem done={false}>Invite your team</CheckItem>
                )}
              </li>
              <li>
                {canUpload ? (
                  <Link
                    href={unfinished ? `${base}/data/${unfinished.id}` : `${base}/data`}
                    className="group flex items-center justify-between"
                  >
                    <CheckItem done={done}>Upload your sales file</CheckItem>
                    <ArrowRightIcon
                      width={16}
                      height={16}
                      className="text-fg-muted transition group-hover:translate-x-0.5 group-hover:text-fg"
                    />
                  </Link>
                ) : (
                  <CheckItem done={done}>Upload your sales file</CheckItem>
                )}
              </li>
              <li className={report ? "" : "text-fg-muted"}>
                {report ? (
                  <Link
                    href={`${base}/reports`}
                    className="group flex items-center justify-between"
                  >
                    <CheckItem done>See your profit report</CheckItem>
                    <ArrowRightIcon
                      width={16}
                      height={16}
                      className="text-fg-muted transition group-hover:translate-x-0.5 group-hover:text-fg"
                    />
                  </Link>
                ) : (
                  <CheckItem done={false}>See your profit report</CheckItem>
                )}
              </li>
            </ol>
          </Panel>

          <Panel
            title="Business details"
            actions={
              <Link href={`${base}/settings`} className="link text-sm">
                {can("manage_business") ? "Edit" : "View"}
              </Link>
            }
          >
            <dl className="grid grid-cols-2 gap-y-3 text-sm">
              <dt className="text-fg-muted">Currency</dt>
              <dd className="text-right font-medium">{business.currency}</dd>
              <dt className="text-fg-muted">Time zone</dt>
              <dd className="truncate text-right font-medium">{business.timezone}</dd>
              <dt className="text-fg-muted">Your role</dt>
              <dd className="text-right font-medium">{roleLabel(business.role)}</dd>
            </dl>
          </Panel>
        </div>
      </div>

      <p className="mt-6 flex items-center gap-2 text-xs text-fg-muted">
        <ReportIcon width={14} height={14} />
        Figures are calculated only from data you upload. Revenue is never shown as profit.
      </p>
    </div>
  );
}

/** Before anything else: what kind of business this is (a few taps). */
function SetupPrompt({ businessId, businessName }: { businessId: string; businessName: string }) {
  return (
    <section className="card mb-6 flex flex-wrap items-center gap-5 p-6 sm:p-8">
      <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
        <BuildingIcon width={24} height={24} />
      </span>
      <div className="min-w-0 flex-1">
        <h2 className="text-xl font-semibold tracking-tight">Tell us about {businessName}</h2>
        <p className="mt-1 max-w-xl text-fg-muted">
          Four quick taps about what you sell and how. Then we know how to read your files.
        </p>
      </div>
      <div className="flex flex-col items-end gap-2">
        <Link href={`/welcome/${businessId}`} className="btn btn-primary min-h-11 px-5">
          Start <ArrowRightIcon width={16} height={16} />
        </Link>
        <Link href={`/b/${businessId}/data`} className="link text-sm">
          Upload a file instead
        </Link>
      </div>
    </section>
  );
}

/** The plain verdicts of the latest report, with the sales trend. */
function ReportSummary({ report, base }: { report: Report; base: string }) {
  const trend = report.sections.find((s) => s.key === "sales")?.series[0];
  const verdicts = report.sections.filter((s) => !s.missing && s.verdict).slice(0, 4);
  return (
    <Panel
      title="What happened"
      description={report.period.label}
      className="lg:col-span-2"
      actions={
        <Link href={`${base}/reports`} className="link text-sm">
          See all reports
        </Link>
      }
    >
      <ul className="flex flex-col gap-3">
        {verdicts.map((s) => (
          <li key={s.key} className="text-sm">
            <span className="font-medium">{s.title}: </span>
            <span className="text-fg-muted">{s.verdict}</span>
          </li>
        ))}
      </ul>
      {trend ? (
        <div className="mt-5">
          <TrendChart series={trend} currency={report.currency} />
        </div>
      ) : null}
    </Panel>
  );
}

/** The one thing to do when there's no data yet: drop in a file. */
function FirstUpload({
  businessName,
  unfinished,
  base,
}: {
  businessName: string;
  unfinished: DataUpload | undefined;
  base: string;
}) {
  const { start, creating, error } = useStartUpload();
  if (unfinished && unfinished.files.length > 0)
    return (
      <section className="card mb-6 flex flex-wrap items-center gap-4 p-6">
        <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
          <FileIcon width={24} height={24} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-lg font-semibold">Pick up where you left off</h2>
          <p className="truncate text-sm text-fg-muted">
            {unfinished.files.map((f) => f.name).join(", ")}
          </p>
        </div>
        <Link href={`${base}/data/${unfinished.id}`} className="btn btn-primary">
          Continue <ArrowRightIcon width={16} height={16} />
        </Link>
      </section>
    );
  return (
    <section className="card mb-6 p-6 sm:p-8">
      <div className="mb-5 max-w-2xl">
        <h2 className="text-xl font-semibold tracking-tight">
          See how much {businessName} really makes
        </h2>
        <p className="mt-1 text-fg-muted">
          Drop in your sales file (Excel or CSV) and we&apos;ll work out your revenue, costs and
          profit. No setup, and your file isn&apos;t changed.
        </p>
      </div>
      {error ? (
        <div className="mb-4">
          <Notice tone="error">{error}</Notice>
        </div>
      ) : null}
      <DropZone
        onFiles={(files) => void start(files)}
        busy={creating}
        title={creating ? "Starting…" : "Drop your sales file here"}
        hint="The export from your till, POS or accounting tool works. Several sheets in one workbook are fine."
      />
    </section>
  );
}
