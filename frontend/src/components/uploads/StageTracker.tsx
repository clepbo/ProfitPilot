import type { UploadStage } from "@/lib/api";
import { CheckIcon } from "../ui/icons";
import { STAGES } from "./labels";

/** The upload's progress through every stage, current one highlighted. */
export function StageTracker({ stage }: { stage: UploadStage }) {
  const failed = stage === "failed";
  const current = failed ? -1 : STAGES.findIndex((s) => s.key === stage);
  return (
    <ol
      aria-label="Upload progress"
      className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7"
    >
      {STAGES.map((s, index) => {
        // `stage` is the last stage reached; the next one is where work happens.
        const done = index <= current;
        const active = index === current + 1;
        return (
          <li
            key={s.key}
            aria-current={active ? "step" : undefined}
            className={`flex items-start gap-2.5 rounded-lg border px-3 py-2.5 text-sm ${
              active
                ? "border-brand-300 bg-brand-50/60 dark:border-brand-800 dark:bg-brand-900/20"
                : "border-line"
            }`}
          >
            <span
              className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ${
                done
                  ? "bg-brand-600 text-white"
                  : active
                    ? "border-2 border-brand-500 text-brand-700 dark:text-brand-300"
                    : "border border-line-strong text-fg-muted"
              }`}
            >
              {done ? <CheckIcon width={12} height={12} strokeWidth={3} /> : index + 1}
            </span>
            <span className="min-w-0">
              <span className={`block font-medium ${done || active ? "" : "text-fg-muted"}`}>
                {s.label}
              </span>
              <span className="block text-xs text-fg-muted">{s.hint}</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
