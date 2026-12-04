import Link from "next/link";
import { ArrowRightIcon, ChartIcon, ShieldIcon, UsersIcon } from "@/components/ui/icons";
import { Logo } from "@/components/ui/Logo";

const FEATURES = [
  {
    icon: ChartIcon,
    title: "Profit, not just revenue",
    text: "Upload your sales and cost data and see what really makes money.",
  },
  {
    icon: ShieldIcon,
    title: "Private by design",
    text: "Each business is an isolated workspace. Nobody else sees your numbers.",
  },
  {
    icon: UsersIcon,
    title: "For the whole team",
    text: "Invite managers and analysts with exactly the access they need.",
  },
];

export default function Home() {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="mx-auto flex h-16 w-full max-w-6xl items-center justify-between px-4 sm:px-6">
        <Logo />
        <nav className="flex items-center gap-2">
          <Link href="/login" className="btn btn-ghost">
            Sign in
          </Link>
          <Link href="/signup" className="btn btn-primary">
            Get started
          </Link>
        </nav>
      </header>

      <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col justify-center gap-16 px-4 py-16 sm:px-6">
        <section className="flex max-w-3xl flex-col gap-6">
          <span className="badge self-start bg-brand-50 text-brand-700 dark:bg-brand-900/40 dark:text-brand-200">
            Profit insight for growing businesses
          </span>
          <h1 className="text-4xl leading-tight font-semibold tracking-tight sm:text-5xl">
            Turn your business data into clear, trustworthy profit insight.
          </h1>
          <p className="max-w-2xl text-lg text-fg-muted">
            Upload the spreadsheets you already keep. ProfitPilot checks them, works out your real
            profit, and shows you where it comes from.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link href="/signup" className="btn btn-primary px-5 py-2.5">
              Create your account
              <ArrowRightIcon width={18} height={18} />
            </Link>
            <Link href="/login" className="btn btn-secondary px-5 py-2.5">
              Sign in
            </Link>
          </div>
        </section>

        <section className="grid gap-4 sm:grid-cols-3">
          {FEATURES.map(({ icon: Icon, title, text }) => (
            <div key={title} className="card p-6">
              <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
                <Icon />
              </span>
              <h2 className="mt-4 font-semibold">{title}</h2>
              <p className="mt-1 text-sm text-fg-muted">{text}</p>
            </div>
          ))}
        </section>
      </main>

      <footer className="mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-6 text-sm text-fg-muted sm:px-6">
        <span>© {new Date().getFullYear()} ProfitPilot</span>
        <Link className="hover:text-fg" href="/status">
          System status
        </Link>
      </footer>
    </div>
  );
}
