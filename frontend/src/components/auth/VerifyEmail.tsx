"use client";

import Link from "next/link";
import { useState } from "react";
import { auth } from "@/lib/api";
import { useHashToken } from "@/lib/hash-token";
import { Notice } from "./ui";

/**
 * Confirmation needs a click rather than happening on page load, so email
 * security scanners that open links can't use up the one-time token.
 */
export function VerifyEmail() {
  const token = useHashToken();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);

  if (token === null) return null;
  if (!token)
    return (
      <Notice tone="error">This link is incomplete. Open the link from your email again.</Notice>
    );

  async function confirm() {
    setBusy(true);
    const response = await auth.verifyEmail(token ?? "");
    setBusy(false);
    setResult(
      response.ok
        ? { ok: true, message: response.data.detail }
        : { ok: false, message: response.error },
    );
  }

  if (result) {
    return (
      <div className="flex flex-col gap-4">
        <Notice tone={result.ok ? "success" : "error"}>{result.message}</Notice>
        <Link href={result.ok ? "/login" : "/account"} className="text-sm underline">
          {result.ok ? "Go to sign in" : "Go to your account to request a new link"}
        </Link>
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={confirm}
      disabled={busy}
      className="w-full rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-60 dark:bg-slate-100 dark:text-slate-900"
    >
      {busy ? "Please wait…" : "Confirm my email"}
    </button>
  );
}
