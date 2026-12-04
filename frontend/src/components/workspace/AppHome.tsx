"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { auth, roleLabel, workspaces, type Business, type MyInvitation } from "@/lib/api";
import { Notice } from "../auth/ui";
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
    const me = await auth.me();
    if (!me.ok) {
      if (me.status === 401 || me.status === 403) router.replace("/login?next=/app");
      else setState({ kind: "error", message: me.error });
      return;
    }
    if (!me.data.email_verified) {
      router.replace("/account");
      return;
    }
    const [list, invites] = await Promise.all([workspaces.list(), workspaces.myInvitations()]);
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

  if (state.kind === "loading") return <p className="text-sm opacity-70">Loading…</p>;
  if (state.kind === "error") return <Notice tone="error">{state.message}</Notice>;

  return (
    <div className="flex flex-col gap-8">
      {actionError ? <Notice tone="error">{actionError}</Notice> : null}
      {state.invitations.length > 0 ? (
        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold">Invitations</h2>
          {state.invitations.map((inv) => (
            <div
              key={inv.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-slate-200 p-3 dark:border-slate-800"
            >
              <span className="text-sm">
                Join <strong>{inv.business_name}</strong> as {roleLabel(inv.role)}
              </span>
              <span className="flex gap-2">
                <button
                  type="button"
                  onClick={() => respond(inv, true)}
                  className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white dark:bg-slate-100 dark:text-slate-900"
                >
                  Accept
                </button>
                <button
                  type="button"
                  onClick={() => respond(inv, false)}
                  className="rounded-md border border-slate-300 px-3 py-1.5 text-sm dark:border-slate-700"
                >
                  Decline
                </button>
              </span>
            </div>
          ))}
        </section>
      ) : null}

      {state.businesses.length > 0 ? (
        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold">Your businesses</h2>
          <ul className="flex flex-col gap-2">
            {state.businesses.map((biz) => (
              <li key={biz.id}>
                <Link
                  href={`/b/${biz.id}`}
                  className="flex justify-between rounded-md border border-slate-200 p-3 text-sm hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800"
                >
                  <span className="font-medium">{biz.name}</span>
                  <span className="opacity-70">{roleLabel(biz.role)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold">
          {state.businesses.length > 0 ? "Add another business" : "Create your business"}
        </h2>
        <p className="text-sm opacity-70">
          Each business is a separate, private workspace. You become its owner and can invite your
          team.
        </p>
        <BusinessForm
          submitLabel="Create business"
          onSubmit={workspaces.create}
          onSaved={(biz) => router.push(`/b/${biz.id}`)}
        />
      </section>
      <Link href="/account" className="text-sm underline">
        Your account
      </Link>
    </div>
  );
}
