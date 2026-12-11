"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { reports, type Processing } from "@/lib/reports";
import { Notice, Spinner } from "../auth/ui";
import { ArrowRightIcon, CheckIcon } from "../ui/icons";

const POLL_MS = 1500;
const WATCH = new Set(["confirmed", "processed"]);

/**
 * After the data check is confirmed, reports are worked out on their own.
 * This follows that and leads straight to them, or says plainly what went
 * wrong with one button to try again.
 */
export function ProcessingPanel({
  businessId,
  uploadId,
  stage,
  onStageChange,
}: {
  businessId: string;
  uploadId: string;
  stage: string;
  onStageChange: () => void;
}) {
  const [state, setState] = useState<Processing | null>(null);
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState(false);

  const load = useCallback(async () => {
    const result = await reports.processing(businessId, uploadId);
    if (result.ok) {
      setState(result.data);
      if (result.data.stage !== stage) onStageChange();
    } else setError(result.error);
  }, [businessId, uploadId, stage, onStageChange]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const current = state?.stage ?? stage;
  useEffect(() => {
    if (!WATCH.has(current)) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [current, load]);

  const retry = useCallback(async () => {
    setRetrying(true);
    const result = await reports.retry(businessId, uploadId);
    setRetrying(false);
    if (result.ok) {
      setState(result.data);
      onStageChange();
    } else setError(result.error);
  }, [businessId, uploadId, onStageChange]);

  // Confirmed but never started (e.g. confirmed before reports existed):
  // start it now instead of waiting for nothing.
  const [autoStarted, setAutoStarted] = useState(false);
  const neverStarted = state?.stage === "confirmed" && !state.job && state.can_retry;
  useEffect(() => {
    if (!neverStarted || autoStarted) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setAutoStarted(true);
    void retry();
  }, [neverStarted, autoStarted, retry]);

  const reportsHref = `/b/${businessId}/reports`;
  if (current === "ready") {
    return (
      <section
        className="card flex flex-wrap items-center gap-4 px-5 py-5 sm:px-6"
        aria-live="polite"
      >
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-brand-600 text-white">
          <CheckIcon width={20} height={20} strokeWidth={3} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-lg font-semibold">Your reports are ready</h2>
          <p className="text-sm text-fg-muted">
            Sales, best sellers, customers and profit, worked out from this data.
          </p>
        </div>
        <Link href={reportsHref} className="btn btn-primary">
          See your reports
          <ArrowRightIcon width={18} height={18} />
        </Link>
      </section>
    );
  }
  if (current === "failed") {
    return (
      <section className="card flex flex-col gap-3 px-5 py-5 sm:px-6" aria-live="polite">
        <h2 className="text-lg font-semibold">We couldn&apos;t finish your reports</h2>
        <Notice tone="error">{state?.job?.error || error || "Something went wrong."}</Notice>
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void retry()}
            disabled={retrying || !state?.can_retry}
          >
            {retrying ? <Spinner /> : null}
            Try again
          </button>
          <span className="text-sm text-fg-muted">
            Or correct your files below; we&apos;ll check them again.
          </span>
        </div>
      </section>
    );
  }
  if (!WATCH.has(current)) return null;
  // The job stopped answering (e.g. the server restarted): offer a fresh start.
  const stalled = current === "processed" && state?.can_retry;
  if (stalled) {
    return (
      <section className="card flex flex-col gap-3 px-5 py-5 sm:px-6" aria-live="polite">
        <h2 className="text-lg font-semibold">This is taking longer than it should</h2>
        <p className="text-sm text-fg-muted">
          Working out your numbers stopped part way. Starting again usually fixes it.
        </p>
        <div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void retry()}
            disabled={retrying}
          >
            {retrying ? <Spinner /> : null}
            Start again
          </button>
        </div>
        {error ? <Notice tone="error">{error}</Notice> : null}
      </section>
    );
  }
  const progress = state?.job?.progress ?? 0;
  return (
    <section className="card px-5 py-5 sm:px-6" aria-live="polite">
      <div className="flex items-center gap-3">
        <Spinner className="h-5 w-5 text-brand-600" />
        <h2 className="text-lg font-semibold">Working out your numbers</h2>
      </div>
      <div
        className="mt-4 h-2 overflow-hidden rounded-full bg-surface-muted"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={progress}
        aria-label="Progress"
      >
        <div
          className="h-full rounded-full bg-brand-500 transition-[width] duration-500"
          style={{ width: `${Math.max(progress, 4)}%` }}
        />
      </div>
      <p className="mt-2 text-sm text-fg-muted">
        {state?.job?.step || "Starting"}. This usually takes under a minute; you can leave this
        page.
      </p>
      {error ? <Notice tone="error">{error}</Notice> : null}
    </section>
  );
}
