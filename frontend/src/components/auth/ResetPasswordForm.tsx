"use client";

import Link from "next/link";
import { useState } from "react";
import { auth } from "@/lib/api";
import { useHashToken } from "@/lib/hash-token";
import { PasswordField } from "./PasswordField";
import { Notice, PASSWORD_HINT, SubmitButton } from "./ui";

export function ResetPasswordForm() {
  const token = useHashToken();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  if (token === null) return null;
  if (!token) {
    return (
      <Notice tone="error">
        This link is incomplete.{" "}
        <Link href="/forgot-password" className="underline">
          Request a new one
        </Link>
        .
      </Notice>
    );
  }

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    if (password !== String(form.get("confirm") ?? "")) {
      setError("The two passwords don't match.");
      return;
    }
    setBusy(true);
    setError("");
    const result = await auth.confirmReset(token ?? "", password);
    setBusy(false);
    if (result.ok) setDone(result.data.detail);
    else setError(result.error);
  }

  if (done) {
    return (
      <Notice tone="success">
        {done}{" "}
        <Link href="/login" className="underline">
          Sign in
        </Link>
      </Notice>
    );
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4">
      {error ? <Notice tone="error">{error}</Notice> : null}
      <PasswordField
        label="New password"
        name="password"
        autoComplete="new-password"
        required
        minLength={8}
        maxLength={256}
        hint={PASSWORD_HINT}
      />
      <PasswordField
        label="Repeat new password"
        name="confirm"
        autoComplete="new-password"
        required
        maxLength={256}
      />
      <SubmitButton busy={busy}>Set new password</SubmitButton>
    </form>
  );
}
