"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { auth, roleLabel, workspaces, type InvitePreview, type User } from "@/lib/api";
import { fromHash, useHashToken } from "@/lib/hash-token";
import { PasswordField } from "../auth/PasswordField";
import { Field, Notice, PASSWORD_HINT, SlowNotice, SubmitButton } from "../auth/ui";

const STORAGE_KEY = "profitpilot.invite-token";
const EMAIL_KEY = "profitpilot.invite-email";

type Preview =
  { state: "loading" } | { state: "ok"; data: InvitePreview } | { state: "error"; error: string };

/**
 * The page an invitation link opens.
 *
 * - New to ProfitPilot: they see who invited them, type their name and a
 *   password, and they're in. The link reached their inbox, so their address
 *   needs no separate confirmation.
 * - Already have an account: sign in, then accept.
 *
 * Accepting always needs a click, so email scanners that open links can't
 * use the invitation up. The token and address are kept in sessionStorage
 * (this tab only) while the person signs in, because the #fragment doesn't
 * survive those redirects.
 */
export function AcceptInvite() {
  const router = useRouter();
  const hashToken = useHashToken();
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<Preview>({ state: "loading" });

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
      const email = fromHash(window.location.hash, "email");
      if (email) sessionStorage.setItem(EMAIL_KEY, email);
      else sessionStorage.removeItem(EMAIL_KEY);
      // Drop the token from the address bar and history.
      window.history.replaceState(null, "", "/invite");
    }
  }, [hashToken]);

  const ready = hashToken !== null && user !== undefined;
  const stored = (key: string) =>
    typeof window !== "undefined" ? sessionStorage.getItem(key) : "";
  const token = hashToken || stored(STORAGE_KEY) || "";
  const email =
    (hashToken && typeof window !== "undefined" ? fromHash(window.location.hash, "email") : "") ||
    stored(EMAIL_KEY) ||
    "";
  const needsPreview = ready && user === null && Boolean(token && email);

  useEffect(() => {
    if (!needsPreview) return;
    let cancelled = false;
    void workspaces.previewInvite(token, email).then((result) => {
      if (cancelled) return;
      setPreview(
        result.ok ? { state: "ok", data: result.data } : { state: "error", error: result.error },
      );
    });
    return () => {
      cancelled = true;
    };
  }, [needsPreview, token, email]);

  function done(businessId: string) {
    sessionStorage.removeItem(STORAGE_KEY);
    sessionStorage.removeItem(EMAIL_KEY);
    router.push(`/b/${businessId}`);
  }

  if (!ready) return <p className="text-sm text-fg-muted">Loading…</p>;

  if (!token)
    return (
      <div className="flex flex-col gap-4">
        <Notice tone="error">
          This link is incomplete. Open the link from your email again, or sign in to see your
          invitations.
        </Notice>
        <Link href="/app" className="link text-sm">
          Go to ProfitPilot
        </Link>
      </div>
    );

  if (user === null) {
    // Links sent before invitations carried the address: the old way.
    if (!email) return <SignInOrSignUp />;
    if (preview.state === "loading") return <p className="text-sm text-fg-muted">Loading…</p>;
    if (preview.state === "error")
      return (
        <div className="flex flex-col gap-4">
          <Notice tone="error">{preview.error}</Notice>
          <Link href="/login" className="link text-sm">
            Sign in
          </Link>
        </div>
      );
    const invite = preview.data;
    return (
      <div className="flex flex-col gap-5">
        <p className="text-sm">
          {invite.inviter_name ? <strong>{invite.inviter_name}</strong> : "You've been"}{" "}
          {invite.inviter_name ? "invited you" : "invited"} to join{" "}
          <strong>{invite.business_name}</strong> as {roleLabel(invite.role).toLowerCase()}.
        </p>
        {invite.has_account ? (
          <>
            <p className="text-sm">
              You already have an account with <strong>{invite.email}</strong>. Sign in to accept.
            </p>
            <Link href="/login?next=/invite" className="btn btn-primary w-full py-2.5">
              Sign in
            </Link>
          </>
        ) : (
          <JoinForm token={token} invite={invite} onJoined={done} />
        )}
      </div>
    );
  }

  async function accept() {
    setBusy(true);
    setError("");
    const result = await workspaces.acceptToken(token);
    setBusy(false);
    if (result.ok) done(result.data.id);
    else setError(result.error);
  }

  const wrongAccount = email && user.email.toLowerCase() !== email.toLowerCase();

  return (
    <div className="flex flex-col gap-4">
      {error ? <Notice tone="error">{error}</Notice> : null}
      <p className="text-sm">
        Signed in as <strong>{user.email}</strong>.
      </p>
      {wrongAccount ? (
        <Notice tone="info">
          This invitation is for <strong>{email}</strong>. Sign out, then open the link again.
        </Notice>
      ) : null}
      <button
        type="button"
        onClick={accept}
        disabled={busy || Boolean(wrongAccount)}
        className="btn btn-primary w-full py-2.5"
      >
        {busy ? "Please wait…" : "Accept invitation"}
      </button>
    </div>
  );
}

function SignInOrSignUp() {
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm">
        Sign in with the email address the invitation was sent to. New to ProfitPilot? Create an
        account with that address first.
      </p>
      <div className="flex gap-3">
        <Link href="/login?next=/invite" className="btn btn-primary">
          Sign in
        </Link>
        <Link href="/signup" className="btn btn-secondary">
          Create account
        </Link>
      </div>
    </div>
  );
}

function JoinForm({
  token,
  invite,
  onJoined,
}: {
  token: string;
  invite: InvitePreview;
  onJoined: (businessId: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    const result = await workspaces.joinWithInvite({
      token,
      email: invite.email,
      full_name: String(form.get("full_name") ?? ""),
      password: String(form.get("password") ?? ""),
    });
    setBusy(false);
    if (result.ok) onJoined(result.data.id);
    else setError(result.error);
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-5">
      <p className="text-sm text-fg-muted">Set up your account to get started.</p>
      {error ? <Notice tone="error">{error}</Notice> : null}
      <Field label="Email" name="email" type="email" value={invite.email} readOnly disabled />
      <Field
        label="Your name"
        name="full_name"
        autoComplete="name"
        required
        maxLength={150}
        hint="Shown to your team."
      />
      <PasswordField
        label="Choose a password"
        name="password"
        autoComplete="new-password"
        required
        minLength={8}
        maxLength={256}
        hint={PASSWORD_HINT}
      />
      <SubmitButton busy={busy}>Join {invite.business_name}</SubmitButton>
      <SlowNotice busy={busy} />
    </form>
  );
}
