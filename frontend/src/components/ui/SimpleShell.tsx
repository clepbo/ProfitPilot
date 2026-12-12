import Link from "next/link";
import { Logo } from "./Logo";
import { ThemeSwitch } from "./ThemeSwitch";

/** Frame for signed-in pages outside a business: the picker and the account page. */
export function SimpleShell({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex h-16 max-w-4xl items-center justify-between px-4 sm:px-6">
          <Link href="/app?choose=1" aria-label="ProfitPilot: your businesses">
            <Logo />
          </Link>
          <nav className="flex items-center gap-1 text-sm">
            <Link href="/app?choose=1" className="btn btn-ghost px-3">
              Businesses
            </Link>
            <Link href="/account" className="btn btn-ghost px-3">
              Account
            </Link>
            <span className="ml-2">
              <ThemeSwitch compact />
            </span>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-4xl px-4 py-10 sm:px-6">
        <div className="mb-8">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-[28px]">{title}</h1>
          {description ? <p className="mt-1.5 text-fg-muted">{description}</p> : null}
        </div>
        {children}
      </main>
    </div>
  );
}
