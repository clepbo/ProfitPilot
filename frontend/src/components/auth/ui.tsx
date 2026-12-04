"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ChartIcon, CheckIcon, ShieldIcon, UsersIcon } from "../ui/icons";
import { Logo, LogoMark } from "../ui/Logo";

const HIGHLIGHTS = [
  {
    icon: ChartIcon,
    title: "Profit, not just revenue",
    text: "See what each product, location and period really earns after costs.",
  },
  {
    icon: ShieldIcon,
    title: "Your data stays yours",
    text: "Every business is a private workspace, isolated at the database level.",
  },
  {
    icon: UsersIcon,
    title: "Built for your whole team",
    text: "Invite owners, managers and analysts with the right level of access.",
  },
];

/**
 * Sign-in, sign-up and other account pages: a brand panel on wide screens and
 * the form on a clean card.
 */
export function AuthShell({
  title,
  subtitle,
  children,
  footer,
  wide = false,
}: {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  wide?: boolean;
}) {
  return (
    <div className="flex min-h-screen">
      <aside className="relative hidden w-[44%] max-w-xl flex-col justify-between overflow-hidden bg-sidebar p-10 text-white lg:flex">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-40 -right-40 h-[28rem] w-[28rem] rounded-full bg-brand-500/20 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-48 -left-32 h-[26rem] w-[26rem] rounded-full bg-sky-500/10 blur-3xl"
        />
        <Link href="/" className="relative">
          <Logo tone="light" />
        </Link>
        <div className="relative flex flex-col gap-8">
          <h2 className="text-3xl leading-tight font-semibold tracking-tight">
            Turn everyday business data into clear profit insight.
          </h2>
          <ul className="flex flex-col gap-5">
            {HIGHLIGHTS.map(({ icon: Icon, title: heading, text }) => (
              <li key={heading} className="flex gap-4">
                <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white/10 text-brand-300">
                  <Icon />
                </span>
                <span>
                  <span className="block font-medium">{heading}</span>
                  <span className="block text-sm text-sidebar-fg-muted">{text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-sidebar-fg-muted">
          © {new Date().getFullYear()} ProfitPilot
        </p>
      </aside>

      <main className="flex flex-1 flex-col items-center justify-center px-4 py-10 sm:px-8">
        <div className={`flex w-full flex-col gap-6 ${wide ? "max-w-xl" : "max-w-md"}`}>
          <Link href="/" className="self-start lg:hidden" aria-label="ProfitPilot home">
            <LogoMark className="h-9 w-9" />
          </Link>
          <div>
            <h1 className="text-2xl font-semibold tracking-tight sm:text-[28px]">{title}</h1>
            {subtitle ? <p className="mt-1.5 text-fg-muted">{subtitle}</p> : null}
          </div>
          <div className="card p-6 sm:p-8">{children}</div>
          {footer ? <div className="text-center text-sm text-fg-muted">{footer}</div> : null}
        </div>
      </main>
    </div>
  );
}

export function Field({
  label,
  hint,
  ...input
}: { label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="label">{label}</span>
      <input className="input" {...input} />
      {hint ? <span className="hint">{hint}</span> : null}
    </label>
  );
}

export function Notice({
  tone,
  children,
}: {
  tone: "error" | "success" | "info";
  children: React.ReactNode;
}) {
  const styles = {
    error:
      "border-red-200 bg-red-50 text-red-800 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-200",
    success:
      "border-brand-200 bg-brand-50 text-brand-800 dark:border-brand-900/60 dark:bg-brand-900/30 dark:text-brand-100",
    info: "border-sky-200 bg-sky-50 text-sky-900 dark:border-sky-900/60 dark:bg-sky-950/40 dark:text-sky-100",
  }[tone];
  return (
    <p
      role={tone === "error" ? "alert" : "status"}
      className={`rounded-lg border px-3.5 py-2.5 text-sm ${styles}`}
    >
      {children}
    </p>
  );
}

export function Spinner({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={`animate-spin ${className}`}
      aria-hidden="true"
      focusable="false"
    >
      <circle
        cx="12"
        cy="12"
        r="9"
        fill="none"
        stroke="currentColor"
        strokeOpacity="0.25"
        strokeWidth="3"
      />
      <path
        d="M21 12a9 9 0 0 0-9-9"
        fill="none"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </svg>
  );
}

/**
 * True once `active` has stayed true for `afterMs`. Used to explain a slow
 * request instead of leaving people staring at a spinner.
 */
export function useSlow(active: boolean, afterMs = 4000): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!active) {
      // Reset when the request finishes.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSlow(false);
      return;
    }
    const timer = window.setTimeout(() => setSlow(true), afterMs);
    return () => window.clearTimeout(timer);
  }, [active, afterMs]);
  return slow;
}

/** Shown under a form while a request is unusually slow. */
export function SlowNotice({ busy }: { busy: boolean }) {
  const slow = useSlow(busy);
  if (!slow) return null;
  return (
    <p role="status" className="flex items-start gap-2 text-xs text-fg-muted">
      <Spinner className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span>
        Waking up the server. After a quiet spell the first request can take up to a minute;
        it&apos;s quick after that.
      </span>
    </p>
  );
}

export function SubmitButton({
  busy,
  children,
  variant = "primary",
  full = true,
}: {
  busy: boolean;
  children: React.ReactNode;
  variant?: "primary" | "danger";
  full?: boolean;
}) {
  return (
    <button
      type="submit"
      disabled={busy}
      aria-busy={busy}
      className={`btn py-2.5 ${full ? "w-full" : "self-start"} ${variant === "danger" ? "btn-danger" : "btn-primary"}`}
    >
      {busy ? <Spinner /> : null}
      {busy ? "Please wait…" : children}
    </button>
  );
}

/** A tick-list line, e.g. for password rules or onboarding steps. */
export function CheckItem({ done, children }: { done: boolean; children: React.ReactNode }) {
  return (
    <span className="flex items-center gap-2">
      <span
        className={`flex h-5 w-5 items-center justify-center rounded-full ${done ? "bg-brand-600 text-white" : "border border-line-strong text-transparent"}`}
      >
        <CheckIcon width={14} height={14} strokeWidth={2.5} />
      </span>
      {children}
    </span>
  );
}

export const PASSWORD_HINT = "At least 8 characters. Avoid common or previously leaked passwords.";
