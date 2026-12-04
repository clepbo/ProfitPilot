import Link from "next/link";

export default function Home() {
  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col justify-center gap-6 px-6">
      <h1 className="text-4xl font-semibold tracking-tight">ProfitPilot</h1>
      <p className="text-lg opacity-80">
        Upload your operational data and get clear, trustworthy profit insight.
      </p>
      <div className="flex gap-3">
        <Link
          href="/signup"
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
        >
          Create account
        </Link>
        <Link
          href="/login"
          className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium dark:border-slate-700"
        >
          Sign in
        </Link>
      </div>
      <Link className="text-sm underline opacity-70" href="/status">
        System status
      </Link>
    </main>
  );
}
