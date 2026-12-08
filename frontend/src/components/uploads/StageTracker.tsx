import type { UploadStage } from "@/lib/api";
import { CheckIcon } from "../ui/icons";
import { STAGES, STEPS } from "./labels";

/** Three plain steps: add files, check data, see reports. */
export function StageTracker({ stage }: { stage: UploadStage }) {
  const reached = STAGES.findIndex((s) => s.key === stage);
  const done = (until: UploadStage) =>
    stage !== "failed" && reached >= STAGES.findIndex((s) => s.key === until);
  const active = STEPS.findIndex((s) => !done(s.until));
  return (
    <ol
      aria-label="Upload progress"
      className="flex flex-wrap items-center gap-x-2 gap-y-2 text-sm"
    >
      {STEPS.map((step, index) => {
        const complete = done(step.until);
        const current = index === active;
        return (
          <li
            key={step.label}
            aria-current={current ? "step" : undefined}
            className="flex items-center gap-2"
          >
            {index > 0 ? <span className="h-px w-6 bg-line-strong sm:w-10" aria-hidden /> : null}
            <span
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                complete
                  ? "bg-brand-600 text-white"
                  : current
                    ? "border-2 border-brand-500 text-brand-700 dark:text-brand-300"
                    : "border border-line-strong text-fg-muted"
              }`}
            >
              {complete ? <CheckIcon width={13} height={13} strokeWidth={3} /> : index + 1}
            </span>
            <span className={current ? "font-semibold" : complete ? "" : "text-fg-muted"}>
              {step.label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
