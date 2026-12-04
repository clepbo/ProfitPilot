"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { auth, workspaces, type User } from "@/lib/api";
import { useHashToken } from "@/lib/hash-token";
import { Notice } from "../auth/ui";

const STORAGE_KEY = "profitpilot.invite-token";

/**
 * Accepting needs a click, so email scanners that open links can't use the
 * invitation up. If the person isn't signed in yet, the token is kept in
 * sessionStorage (this tab only) while they sign in or sign up, because
 * the #fragment doesn't survive those redirects.
 */
export function AcceptInvite() {
  const router = useRouter();
  const hashToken = useHashToken();
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void auth.me().then((result) => {
      if (!cancelled) setUser(result.ok ? result.data : null);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (hashToken) {
      sessionStorage.setItem(STORAGE_KEY, hashToken);
      // Drop the token from the address bar and history.
      window.history.replaceState(null, "", "/invite");
    }
  }, [hashToken]);

  if (hashToken === null || user === undefined)
    return <p className="text-sm opacity-70">Loading…</p>;

  const token =
    hashToken || (typeof window !== "undefined" ? sessionStorage.getItem(STORAGE_KEY) : "") || "";

  if (!token)
    return (
      <div className="flex flex-col gap-4">
        <Notice tone="error">
          This link is incomplete. Open the link from your email again, or sign in to see your
          invitations.
        </Notice>
        <Link href="/app" className="text-sm underline">
          Go to ProfitPilot
        </Link>
      </div>
    );

  if (user === null)
    return (
      <div className="flex flex-col gap-4">
        <p className="text-sm">
          Sign in with the email address the invitation was sent to. New to ProfitPilot? Create an
          account with that address first.
        </p>
        <div className="flex gap-3">
          <Link
            href="/login?next=/invite"
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
          >
            Sign in
          </Link>
          <Link
            href="/signup"
            className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium dark:border-slate-700"
          >
            Create account
          </Link>
        </div>
      </div>
    );

  async function accept() {
    setBusy(true);
    setError("");
    const result = await workspaces.acceptToken(token);
    setBusy(false);
    if (result.ok) {
      sessionStorage.removeItem(STORAGE_KEY);
      router.push(`/b/${result.data.id}`);
    } else setError(result.error);
  }

  return (
    <div className="flex flex-col gap-4">
      {error ? <Notice tone="error">{error}</Notice> : null}
      <p className="text-sm">
        Signed in as <strong>{user.email}</strong>.
      </p>
      {user.email_verified ? null : (
        <Notice tone="info">
          Confirm your email address first, using the link we sent you, then come back to this page.
        </Notice>
      )}
      <button
        type="button"
        onClick={accept}
        disabled={busy || !user.email_verified}
        className="w-full rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-60 dark:bg-slate-100 dark:text-slate-900"
      >
        {busy ? "Please wait…" : "Accept invitation"}
      </button>
    </div>
  );
}
