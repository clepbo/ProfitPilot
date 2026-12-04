"use client";

import { useState } from "react";
import { auth } from "@/lib/api";
import { PasswordField } from "./PasswordField";
import { Field, Notice, PASSWORD_HINT, SubmitButton } from "./ui";

export function SignupForm() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sentTo, setSentTo] = useState("");

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "");
    setBusy(true);
    setError("");
    const result = await auth.register({
      email,
      password: String(form.get("password") ?? ""),
      full_name: String(form.get("full_name") ?? ""),
    });
    setBusy(false);
    if (result.ok) setSentTo(email);
    else setError(result.error);
  }

  if (sentTo) {
    return (
      <Notice tone="success">
        Check {sentTo} for a link to confirm your address. It expires in 24 hours. If it
        doesn&apos;t arrive in a few minutes, look in your spam folder.
      </Notice>
    );
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4">
      {error ? <Notice tone="error">{error}</Notice> : null}
      <Field label="Your name" name="full_name" autoComplete="name" maxLength={150} />
      <Field
        label="Work email"
        name="email"
        type="email"
        autoComplete="email"
        required
        maxLength={254}
      />
      <PasswordField
        label="Password"
        name="password"
        autoComplete="new-password"
        required
        minLength={8}
        maxLength={256}
        hint={PASSWORD_HINT}
      />
      <SubmitButton busy={busy}>Create account</SubmitButton>
    </form>
  );
}
