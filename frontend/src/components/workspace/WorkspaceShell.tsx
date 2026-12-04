"use client";

import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { roleLabel, workspaces, type Business } from "@/lib/api";
import { Notice } from "../auth/ui";

type Workspace = {
  business: Business;
  businesses: Business[];
  can: (permission: string) => boolean;
  reload: () => Promise<void>;
};

const WorkspaceContext = createContext<Workspace | null>(null);

export function useWorkspace(): Workspace {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace must be used inside WorkspaceShell");
  return value;
}

/**
 * Frame for /b/[businessId]/*: the business switcher and navigation. The
 * active business is the one in the URL; the API checks membership on every
 * request, so hiding links here is only a convenience.
 */
export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const params = useParams<{ businessId: string }>();
  const businessId = params.businessId;
  const router = useRouter();
  const pathname = usePathname();
  const [state, setState] = useState<
    | { kind: "loading" }
    | { kind: "error"; message: string }
    | { kind: "ready"; business: Business; businesses: Business[] }
  >({ kind: "loading" });

  const reload = useCallback(async () => {
    const [current, all] = await Promise.all([workspaces.get(businessId), workspaces.list()]);
    if (current.status === 401) {
      router.replace(`/login?next=${encodeURIComponent(`/b/${businessId}`)}`);
      return;
    }
    if (!current.ok) {
      setState({
        kind: "error",
        message:
          current.status === 404
            ? "This business doesn't exist, or you're not a member of it."
            : current.error,
      });
      return;
    }
    setState({
      kind: "ready",
      business: current.data,
      businesses: all.ok ? all.data : [current.data],
    });
  }, [businessId, router]);

  useEffect(() => {
    // Fetch on mount and when the business changes; setState follows the await.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void reload();
  }, [reload]);

  if (state.kind === "loading")
    return <p className="mx-auto max-w-4xl px-4 py-12 text-sm opacity-70">Loading…</p>;
  if (state.kind === "error")
    return (
      <main className="mx-auto flex max-w-md flex-col gap-4 px-4 py-12">
        <Notice tone="error">{state.message}</Notice>
        <Link href="/app" className="text-sm underline">
          Go to your businesses
        </Link>
      </main>
    );

  const { business, businesses } = state;
  const can = (permission: string) => business.permissions.includes(permission);
  const base = `/b/${business.id}`;
  const nav = [
    { href: base, label: "Overview", show: true },
    { href: `${base}/members`, label: "Team", show: true },
    { href: `${base}/settings`, label: "Settings", show: true },
    { href: `${base}/activity`, label: "Activity", show: can("view_audit_log") },
  ];

  return (
    <WorkspaceContext.Provider value={{ business, businesses, can, reload }}>
      <header className="border-b border-slate-200 dark:border-slate-800">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center gap-4 px-4 py-3">
          <Link href="/app" className="text-sm font-semibold tracking-tight">
            ProfitPilot
          </Link>
          <label className="flex items-center gap-2 text-sm">
            <span className="sr-only">Business</span>
            <select
              aria-label="Switch business"
              value={business.id}
              onChange={(e) => {
                const target = e.target.value;
                if (target === "__new") router.push("/app?choose=1");
                else router.push(`/b/${target}`);
              }}
              className="max-w-56 rounded-md border border-slate-300 bg-transparent px-2 py-1 dark:border-slate-700"
            >
              {businesses.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
              <option value="__new">+ Add or join a business</option>
            </select>
          </label>
          <span className="text-xs opacity-60">{roleLabel(business.role)}</span>
          <nav className="ml-auto flex gap-4 text-sm">
            {nav
              .filter((item) => item.show)
              .map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={pathname === item.href ? "page" : undefined}
                  className={
                    pathname === item.href ? "font-semibold" : "opacity-70 hover:opacity-100"
                  }
                >
                  {item.label}
                </Link>
              ))}
            <Link href="/account" className="opacity-70 hover:opacity-100">
              Account
            </Link>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-4xl px-4 py-8">{children}</main>
    </WorkspaceContext.Provider>
  );
}
