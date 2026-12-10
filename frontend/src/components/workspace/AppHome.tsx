"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { auth, roleLabel, workspaces, type Business, type MyInvitation } from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { ArrowRightIcon, MailIcon } from "../ui/icons";
import { Panel } from "../ui/PageHeader";
import { initials } from "./WorkspaceShell";
import { BusinessForm } from "./BusinessForm";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; businesses: Business[]; invitations: MyInvitation[] };

/**
 * Where people land after signing in: open invitations, their businesses,
 * and a form to create one. Someone with exactly one business and nothing
 * pending goes straight to it.
 */
export function AppHome() {
  const router = useRouter();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [actionError, setActionError] = useState("");

  const load = useCallback(async () => {
    // All three at once: each request is a round trip to the API.
    const [me, list, invites] = await Promise.all([
      auth.me(),
      workspaces.list(),
      workspaces.myInvitations(),
    ]);
    if (!me.ok) {
      if (me.status === 401 || me.status === 403) router.replace("/login?next=/app");
      else setState({ kind: "error", message: me.error });
      return;
    }
    if (!me.data.email_verified) {
      router.replace("/account");
      return;
    }
    if (!list.ok) return setState({ kind: "error", message: list.error });
    if (!invites.ok) return setState({ kind: "error", message: invites.error });
    // ?choose=1 (from the switcher) shows this page even with one business.
    const choosing = new URLSearchParams(window.location.search).has("choose");
    const only = list.data.length === 1 ? list.data[0] : undefined;
    if (only && invites.data.length === 0 && !choosing) {
      router.replace(`/b/${only.id}`);
      return;
    }
    setState({ kind: "ready", businesses: list.data, invitations: invites.data });
  }, [router]);

  useEffect(() => {
    // Fetch on mount; setState happens after the awaits.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function respond(invitation: MyInvitation, accept: boolean) {
    setActionError("");
    if (accept) {
      const result = await workspaces.accept(invitation.id);
      if (result.ok) return router.push(`/b/${result.data.id}`);
      setActionError(result.error);
    } else {
      const result = await workspaces.decline(invitation.id);
      if (!result.ok) setActionError(result.error);
    }
    void load();
  }

  if (state.kind === "loading")
    return (
      <p className="flex items-center gap-3 text-sm text-fg-muted">
        <Spinner className="h-5 w-5 text-brand-600" /> Loading…
      </p>
    );
  if (state.kind === "error") return <Notice tone="error">{state.message}</Notice>;

  return (
    <div className="flex flex-col gap-8">
      {actionError ? <Notice tone="error">{actionError}</Notice> : null}
      {state.invitations.length > 0 ? (
        <section className="flex flex-col gap-3">
          <h2 className="font-semibold">Invitations</h2>
          {state.invitations.map((inv) => (
            <div
              key={inv.id}
              className="card flex flex-wrap items-center justify-between gap-4 border-brand-200 p-4 dark:border-brand-900/60"
            >
              <span className="flex items-center gap-3 text-sm">
                <span className="flex h-10 w-10 items-center justify-center rounded-full bg-brand-50 text-brand-600 dark:bg-brand-900/40 dark:text-brand-300">
                  <MailIcon />
                </span>
                <span>
                  You&apos;re invited to join <strong>{inv.business_name}</strong>
                  <span className="block text-fg-muted">as {roleLabel(inv.role)}</span>
                </span>
              </span>
              <span className="flex gap-2">
                <button
                  type="button"
                  onClick={() => respond(inv, true)}
                  className="btn btn-primary"
                >
                  Accept
                </button>
                <button
                  type="button"
                  onClick={() => respond(inv, false)}
                  className="btn btn-secondary"
                >
                  Decline
                </button>
              </span>
            </div>
          ))}
        </section>
      ) : null}

      {state.businesses.length > 0 ? (
        <section className="grid gap-4 sm:grid-cols-2">
          {state.businesses.map((biz) => (
            <Link
              key={biz.id}
              href={`/b/${biz.id}`}
              className="card group flex items-center gap-4 p-5 transition hover:-translate-y-0.5 hover:border-brand-300 hover:shadow-md"
            >
              <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand-400 to-brand-700 font-semibold text-white">
                {initials(biz.name)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold">{biz.name}</span>
                <span className="block text-sm text-fg-muted">
                  {roleLabel(biz.role)} · {biz.currency}
                </span>
              </span>
              <ArrowRightIcon className="text-fg-muted transition group-hover:translate-x-0.5 group-hover:text-brand-600" />
            </Link>
          ))}
        </section>
      ) : null}

      <Panel
        title={state.businesses.length > 0 ? "Add another business" : "Create your business"}
        description="Start with its name. Next, a few taps about how it runs."
      >
        <div className="max-w-md">
          <BusinessForm
            submitLabel="Create business"
            onSubmit={workspaces.create}
            compact
            onSaved={(biz) => router.push(`/welcome/${biz.id}`)}
          />
        </div>
      </Panel>
    </div>
  );
}
