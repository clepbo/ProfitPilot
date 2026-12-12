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
import { PageHeader, Panel } from "../ui/PageHeader";
import { initials, useWorkspace } from "./WorkspaceShell";

const smallButton = "btn btn-secondary btn-sm";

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
    <div className="max-w-4xl">
      <PageHeader
        title="Team"
        description={`People who can see ${business.name}, and what each of them can do.`}
      />
      {error ? (
        <div className="mb-6">
          <Notice tone="error">{error}</Notice>
        </div>
      ) : null}

      <div className="flex flex-col gap-6">
        <Panel
          title="Members"
          description={
            members ? `${members.length} ${members.length === 1 ? "person" : "people"}` : undefined
          }
        >
          {members === null ? <p className="text-sm text-fg-muted">Loading…</p> : null}
          <ul className="-my-3 divide-y divide-line">
            {(members ?? []).map((m) => (
              <li
                key={m.id}
                className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
              >
                <span className="flex min-w-0 items-center gap-3">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-surface-muted text-xs font-semibold text-fg-muted">
                    {initials(m.full_name || m.email)}
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate font-medium">
                      {m.full_name || m.email}
                      {m.is_you ? <span className="font-normal text-fg-muted"> (you)</span> : null}
                    </span>
                    {m.full_name ? (
                      <span className="block truncate text-fg-muted">{m.email}</span>
                    ) : null}
                  </span>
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
                      className="input w-auto py-1.5 text-sm"
                    >
                      {ROLES.map((r) => (
                        <option key={r.value} value={r.value}>
                          {r.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <span className="badge bg-surface-muted text-fg-muted">
                      {roleLabel(m.role)}
                    </span>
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
        </Panel>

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
              <Panel title="Pending invitations">
                <ul className="-my-3 divide-y divide-line">
                  {invitations.map((inv) => (
                    <li
                      key={inv.id}
                      className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
                    >
                      <span>
                        {inv.email} · {roleLabel(inv.role)}
                        <span className="hint block">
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
              </Panel>
            ) : null}
          </>
        ) : null}
      </div>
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
    <Panel title="Invite someone" description="They'll get an email with a link to join.">
      <form onSubmit={submit} className="flex max-w-md flex-col gap-4">
        {error ? <Notice tone="error">{error}</Notice> : null}
        <Field label="Email" name="email" type="email" required maxLength={254} />
        <label className="flex flex-col gap-1.5">
          <span className="label">Role</span>
          <select name="role" defaultValue="viewer" className="input">
            {ROLES.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}: {r.description}
              </option>
            ))}
          </select>
        </label>
        <SubmitButton busy={busy} full={false}>
          Send invitation
        </SubmitButton>
      </form>
    </Panel>
  );
}

function ShareLink({ invitation }: { invitation: CreatedInvitation }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-brand-200 bg-brand-50 p-4 text-sm dark:border-brand-900/60 dark:bg-brand-900/20">
      {invitation.email_sent ? (
        <p>
          We emailed an invitation to <strong>{invitation.email}</strong>. If it doesn&apos;t
          arrive, send them this link yourself.
        </p>
      ) : (
        <p>
          <strong>We couldn&apos;t email {invitation.email} right now.</strong> Copy this link and
          send it to them yourself, by WhatsApp or text for example.
        </p>
      )}
      <p className="text-fg-muted">
        Opening it lets them set their name and password and join. It only works for{" "}
        {invitation.email}.
      </p>
      <div className="flex gap-2">
        <input
          readOnly
          aria-label="Invitation link"
          value={invitation.invite_link}
          className="input min-w-0 flex-1 py-1.5 text-xs"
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
