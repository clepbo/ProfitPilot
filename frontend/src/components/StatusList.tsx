import type { ReadyStatus } from "@/lib/health";

const LABELS: Record<ReadyStatus["status"], string> = {
  ok: "All systems running",
  degraded: "Some services are unavailable",
  unreachable: "The API cannot be reached",
};

export function StatusList({ readiness }: { readiness: ReadyStatus }) {
  return (
    <section aria-label="Service status">
      <p className="mb-4 font-medium">{LABELS[readiness.status]}</p>
      <ul className="space-y-2">
        {Object.entries(readiness.checks).map(([name, ok]) => (
          <li key={name} className="flex justify-between border-b py-1">
            <span className="capitalize">{name}</span>
            <span>{ok ? "Up" : "Down"}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
