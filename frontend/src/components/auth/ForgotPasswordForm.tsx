"use client";

import { useState } from "react";
import { auth } from "@/lib/api";
import { Field, Notice, SubmitButton } from "./ui";

export function ForgotPasswordForm() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    const result = await auth.requestReset(String(form.get("email") ?? ""));
    setBusy(false);
    if (result.ok) setDone(result.data.detail);
    else setError(result.error);
  }

  if (done) return <Notice tone="success">{done} The link expires in 30 minutes.</Notice>;

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4">
      {error ? <Notice tone="error">{error}</Notice> : null}
      <Field
        label="Email"
        name="email"
        type="email"
        autoComplete="email"
        required
        maxLength={254}
      />
      <SubmitButton busy={busy}>Send reset link</SubmitButton>
    </form>
  );
}
