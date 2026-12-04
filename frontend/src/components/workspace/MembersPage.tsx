"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  ROLES,
  roleLabel,
  workspaces,
  type CreatedInvitation,
  type Invitation,
  type Member,
  type Role,
} from "@/lib/api";
import { Field, Notice, SubmitButton } from "../auth/ui";
import { useWorkspace } from "./WorkspaceShell";

const smallButton =
  "rounded-md border border-slate-300 px-2 py-1 text-xs hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800";

export function MembersPage() {
  const { business, can, reload: reloadWorkspace } = useWorkspace();
  const router = useRouter();
  const manage = can("manage_members");
  const [members, setMembers] = useState<Member[] | null>(null);
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [error, setError] = useState("");
  const [shared, setShared] = useState<CreatedInvitation | null>(null);

  const load = useCallback(async () => {
    const result = await workspaces.members(business.id);
    if (result.ok) {
      setMembers(result.data.members);
      setInvitations(result.data.invitations);
    } else setError(result.error);
  }, [business.id]);

  useEffect(() => {
    // Fetch on mount; setState follows the await.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function run(action: () => Promise<{ ok: boolean; error?: string }>) {
    setError("");
    const result = await action();
    if (!result.ok) setError(result.error ?? "Something went wrong.");
    await load();
  }

  async function leave(member: Member) {
    if (
      !window.confirm(`Leave ${business.name}? You'll lose access until someone invites you again.`)
    )
      return;
    const result = await workspaces.removeMember(business.id, member.id);
    if (result.ok) router.push("/app");
    else setError(result.error);
  }

  return (
    <div className="flex flex-col gap-8">
      <h1 className="text-2xl font-semibold tracking-tight">Team</h1>
      {error ? <Notice tone="error">{error}</Notice> : null}

      <section className="flex flex-col gap-2">
        <h2 className="text-lg font-semibold">Members</h2>
        {members === null ? <p className="text-sm opacity-70">Loading…</p> : null}
        <ul className="divide-y divide-slate-200 dark:divide-slate-800">
          {(members ?? []).map((m) => (
            <li
              key={m.id}
              className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
            >
              <span>
                <span className="font-medium">{m.full_name || m.email}</span>
                {m.is_you ? <span className="opacity-60"> (you)</span> : null}
                {m.full_name ? <span className="block opacity-60">{m.email}</span> : null}
              </span>
              <span className="flex items-center gap-2">
                {manage ? (
                  <select
                    aria-label={`Role for ${m.email}`}
                    value={m.role}
                    onChange={(e) =>
                      run(async () => {
                        const r = await workspaces.changeRole(
                          business.id,
                          m.id,
                          e.target.value as Role,
                        );
                        if (r.ok && m.is_you) await reloadWorkspace();
                        return r;
                      })
                    }
                    className="rounded-md border border-slate-300 bg-transparent px-2 py-1 dark:border-slate-700"
                  >
                    {ROLES.map((r) => (
                      <option key={r.value} value={r.value}>
                        {r.label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className="opacity-70">{roleLabel(m.role)}</span>
                )}
                {m.is_you ? (
                  <button type="button" className={smallButton} onClick={() => leave(m)}>
                    Leave
                  </button>
                ) : manage ? (
                  <button
                    type="button"
                    className={smallButton}
                    onClick={() => {
                      if (window.confirm(`Remove ${m.email} from ${business.name}?`))
                        void run(() => workspaces.removeMember(business.id, m.id));
                    }}
                  >
                    Remove
                  </button>
                ) : null}
              </span>
            </li>
          ))}
        </ul>
      </section>

      {manage ? (
        <>
          <InviteForm
            businessId={business.id}
            onInvited={(inv) => {
              setShared(inv);
              void load();
            }}
          />
          {shared ? <ShareLink invitation={shared} /> : null}
          {invitations.length > 0 ? (
            <section className="flex flex-col gap-2">
              <h2 className="text-lg font-semibold">Pending invitations</h2>
              <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                {invitations.map((inv) => (
                  <li
                    key={inv.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
                  >
                    <span>
                      {inv.email} · {roleLabel(inv.role)}
                      <span className="block text-xs opacity-60">
                        {inv.expired
                          ? "Expired"
                          : `Expires ${new Date(inv.expires_at).toLocaleDateString()}`}
                      </span>
                    </span>
                    <span className="flex gap-2">
                      <button
                        type="button"
                        className={smallButton}
                        onClick={() =>
                          run(async () => {
                            const r = await workspaces.resendInvite(business.id, inv.id);
                            if (r.ok) setShared(r.data);
                            return r;
                          })
                        }
                      >
                        Resend
                      </button>
                      <button
                        type="button"
                        className={smallButton}
                        onClick={() => run(() => workspaces.revokeInvite(business.id, inv.id))}
                      >
                        Cancel
                      </button>
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function InviteForm({
  businessId,
  onInvited,
}: {
  businessId: string;
  onInvited: (invitation: CreatedInvitation) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setBusy(true);
    setError("");
    const result = await workspaces.invite(
      businessId,
      String(form.get("email") ?? ""),
      String(form.get("role") ?? "viewer") as Role,
    );
    setBusy(false);
    if (result.ok) {
      formElement.reset();
      onInvited(result.data);
    } else setError(result.error);
  }

  return (
    <section className="flex max-w-md flex-col gap-3">
      <h2 className="text-lg font-semibold">Invite someone</h2>
      <form onSubmit={submit} className="flex flex-col gap-4">
        {error ? <Notice tone="error">{error}</Notice> : null}
        <Field label="Email" name="email" type="email" required maxLength={254} />
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium">Role</span>
          <select
            name="role"
            defaultValue="viewer"
            className="rounded-md border border-slate-300 bg-transparent px-3 py-2 text-base dark:border-slate-700"
          >
            {ROLES.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}: {r.description}
              </option>
            ))}
          </select>
        </label>
        <SubmitButton busy={busy}>Send invitation</SubmitButton>
      </form>
    </section>
  );
}

function ShareLink({ invitation }: { invitation: CreatedInvitation }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex max-w-xl flex-col gap-2 rounded-md border border-slate-300 bg-slate-50 p-3 text-sm dark:border-slate-700 dark:bg-slate-800">
      <p>
        We emailed an invitation to <strong>{invitation.email}</strong>. If it doesn&apos;t arrive,
        send them this link yourself. It only works for that email address, and they will also see
        the invitation when they sign in.
      </p>
      <div className="flex gap-2">
        <input
          readOnly
          aria-label="Invitation link"
          value={invitation.invite_link}
          className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
          onFocus={(e) => e.currentTarget.select()}
        />
        <button
          type="button"
          className={smallButton}
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(invitation.invite_link);
              setCopied(true);
            } catch {
              setCopied(false);
            }
          }}
        >
          {copied ? "Copied" : "Copy link"}
        </button>
      </div>
    </div>
  );
}
