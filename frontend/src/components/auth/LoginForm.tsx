"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { auth, warmUpApi } from "@/lib/api";
import { safeNext } from "@/lib/safe-next";
import { PasswordField } from "./PasswordField";
import { Field, Notice, SlowNotice, SubmitButton } from "./ui";

export function LoginForm({ next }: { next?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Wake the API while the person types, so Sign in doesn't wait for it.
  useEffect(() => warmUpApi(), []);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    const result = await auth.login({
      email: String(form.get("email") ?? ""),
      password: String(form.get("password") ?? ""),
    });
    if (result.ok) {
      router.push(safeNext(next));
      router.refresh();
      return;
    }
    setError(result.error);
    setBusy(false);
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-5">
      {error ? <Notice tone="error">{error}</Notice> : null}
      <Field
        label="Email"
        name="email"
        type="email"
        autoComplete="email"
        required
        maxLength={254}
      />
      <div className="flex flex-col gap-2">
        <PasswordField
          label="Password"
          name="password"
          autoComplete="current-password"
          required
          maxLength={256}
        />
        <Link href="/forgot-password" className="link self-end text-sm">
          Forgot your password?
        </Link>
      </div>
      <SubmitButton busy={busy}>Sign in</SubmitButton>
      <SlowNotice busy={busy} />
    </form>
  );
}
