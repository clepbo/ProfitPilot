export default function Home() {
  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col justify-center gap-6 px-6">
      <h1 className="text-4xl font-semibold tracking-tight">ProfitPilot</h1>
      <p className="text-lg opacity-80">
        Upload your operational data and get clear, trustworthy profit insight.
      </p>
      <p className="text-sm opacity-60">
        This is the project foundation. Sign-in and workspaces arrive in the next milestone.
      </p>
      <a className="text-sm underline" href="/status">
        System status
      </a>
    </main>
  );
}
