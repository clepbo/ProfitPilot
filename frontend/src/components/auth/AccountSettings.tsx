"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { auth, type ApiResult, type Message, type User } from "@/lib/api";
import { Panel } from "../ui/PageHeader";
import { ThemeSwitch } from "../ui/ThemeSwitch";
import { initials } from "../workspace/WorkspaceShell";
import { PasswordField } from "./PasswordField";
import { Field, Notice, PASSWORD_HINT, SubmitButton } from "./ui";

/**
 * Account page. Redirecting signed-out visitors here is only for convenience:
 * every action is checked again by the API (session, CSRF, verified email,
 * current password).
 */
export function AccountSettings() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [loadError, setLoadError] = useState("");

  const load = useCallback(async () => {
    const result = await auth.me();
    if (result.ok) setUser(result.data);
    else if (result.status === 401 || result.status === 403) router.replace("/login?next=/account");
    else setLoadError(result.error);
  }, [router]);

  useEffect(() => {
    // Fetching the signed-in user on mount; setState happens after the await.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function signOut() {
    await auth.logout();
    router.replace("/login");
    router.refresh();
  }

  if (loadError) return <Notice tone="error">{loadError}</Notice>;
  if (!user) return <p className="text-sm text-fg-muted">Loading…</p>;

  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <section className="card flex flex-wrap items-center gap-4 p-5 sm:p-6">
        <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-slate-800 font-semibold text-white dark:bg-slate-700">
          {initials(user.full_name || user.email)}
        </span>
        <div className="min-w-0 flex-1">
          {user.full_name ? <p className="truncate font-semibold">{user.full_name}</p> : null}
          <p className="truncate text-sm text-fg-muted">{user.email}</p>
        </div>
        <div className="flex gap-2">
          {user.email_verified ? (
            <Link href="/app?choose=1" className="btn btn-secondary">
              Your businesses
            </Link>
          ) : null}
          <button type="button" onClick={signOut} className="btn btn-ghost">
            Sign out
          </button>
        </div>
        {user.email_verified ? null : (
          <div className="w-full">
            <VerifyBanner />
          </div>
        )}
        {user.deletion_requested_at ? (
          <div className="w-full">
            <Notice tone="info">
              You asked us to delete this account. We&apos;ll process it within 30 days.
            </Notice>
          </div>
        ) : null}
      </section>

      <section className="card flex flex-wrap items-center justify-between gap-4 p-5 sm:p-6">
        <div>
          <h2 className="font-semibold">Appearance</h2>
          <p className="mt-0.5 text-sm text-fg-muted">
            Choose light or dark, or follow your device. Saved on this browser.
          </p>
        </div>
        <ThemeSwitch />
      </section>

      {user.email_verified ? (
        <>
          <ActionForm
            title="Change password"
            submit="Change password"
            action={(form) =>
              auth.changePassword(
                String(form.get("current_password")),
                String(form.get("new_password")),
              )
            }
          >
            <PasswordField
              label="Current password"
              name="current_password"
              autoComplete="current-password"
              required
              maxLength={256}
            />
            <PasswordField
              label="New password"
              name="new_password"
              autoComplete="new-password"
              required
              minLength={8}
              maxLength={256}
              hint={PASSWORD_HINT}
            />
          </ActionForm>

          <ActionForm
            title="Change email"
            submit="Send confirmation link"
            action={(form) =>
              auth.changeEmail(String(form.get("current_password")), String(form.get("new_email")))
            }
          >
            <Field
              label="New email"
              name="new_email"
              type="email"
              autoComplete="email"
              required
              maxLength={254}
            />
            <PasswordField
              label="Current password"
              name="current_password"
              autoComplete="current-password"
              required
              maxLength={256}
            />
          </ActionForm>

          {user.deletion_requested_at ? null : (
            <ActionForm
              title="Delete account"
              description="We'll remove your account and personal data within 30 days. Businesses you own need a new owner or will be closed."
              submit="Request deletion"
              danger
              action={async (form) => {
                const result = await auth.requestDeletion(String(form.get("current_password")));
                if (result.ok) await load();
                return result;
              }}
            >
              <PasswordField
                label="Current password"
                name="current_password"
                autoComplete="current-password"
                required
                maxLength={256}
              />
            </ActionForm>
          )}
        </>
      ) : null}
    </div>
  );
}

function VerifyBanner() {
  const [state, setState] = useState<{ tone: "info" | "success" | "error"; text: string }>({
    tone: "info",
    text: "Please confirm your email address to start using ProfitPilot.",
  });
  const [busy, setBusy] = useState(false);

  async function resend() {
    setBusy(true);
    const result = await auth.resendVerification();
    setBusy(false);
    setState(
      result.ok
        ? { tone: "success", text: result.data.detail }
        : { tone: "error", text: result.error },
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <Notice tone={state.tone}>{state.text}</Notice>
      <button
        type="button"
        onClick={resend}
        disabled={busy}
        className="link self-start text-sm disabled:opacity-60"
      >
        Send a new confirmation link
      </button>
    </div>
  );
}

function ActionForm({
  title,
  description,
  submit,
  danger = false,
  action,
  children,
}: {
  title: string;
  description?: string;
  submit: string;
  danger?: boolean;
  action: (form: FormData) => Promise<ApiResult<Message>>;
  children: React.ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    setBusy(true);
    setResult(null);
    const response = await action(new FormData(formElement));
    setBusy(false);
    if (response.ok) {
      formElement.reset();
      setResult({ ok: true, text: response.data.detail });
    } else {
      setResult({ ok: false, text: response.error });
    }
  }

  return (
    <Panel title={title} description={description}>
      <form onSubmit={onSubmit} className="flex max-w-md flex-col gap-4">
        {result ? <Notice tone={result.ok ? "success" : "error"}>{result.text}</Notice> : null}
        {children}
        <SubmitButton busy={busy} variant={danger ? "danger" : "primary"} full={false}>
          {submit}
        </SubmitButton>
      </form>
    </Panel>
  );
}
