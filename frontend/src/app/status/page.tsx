import { StatusList } from "@/components/StatusList";
import { fetchReadiness } from "@/lib/health";

export const dynamic = "force-dynamic";

export default async function StatusPage() {
  const readiness = await fetchReadiness(process.env.BACKEND_URL ?? "http://localhost:8000");
  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col justify-center gap-6 px-6">
      <h1 className="text-2xl font-semibold">System status</h1>
      <StatusList readiness={readiness} />
    </main>
  );
}
