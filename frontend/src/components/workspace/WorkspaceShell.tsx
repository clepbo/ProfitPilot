"use client";

import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import {
  auth,
  cachedBusinesses,
  cachedUser,
  roleLabel,
  workspaces,
  type Business,
  type User,
} from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import {
  ActivityIcon,
  ChartIcon,
  CheckIcon,
  ChevronDownIcon,
  CloseIcon,
  HomeIcon,
  LogOutIcon,
  MenuIcon,
  PlusIcon,
  ReportIcon,
  SettingsIcon,
  UploadIcon,
  UserIcon,
  UsersIcon,
} from "../ui/icons";
import { Logo } from "../ui/Logo";
import { ThemeSwitch } from "../ui/ThemeSwitch";

type Workspace = {
  business: Business;
  businesses: Business[];
  user: User | null;
  can: (permission: string) => boolean;
  reload: () => Promise<void>;
};

const WorkspaceContext = createContext<Workspace | null>(null);

export function useWorkspace(): Workspace {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace must be used inside WorkspaceShell");
  return value;
}

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; business: Business; businesses: Business[] };

/** Draw at once from the business list fetched on an earlier page, if any. */
function initialState(businessId: string): State {
  const list = cachedBusinesses();
  const business = list?.find((b) => b.id === businessId);
  return list && business ? { kind: "ready", business, businesses: list } : { kind: "loading" };
}

/**
 * Frame for /b/[businessId]/*: sidebar with the business switcher and
 * navigation, and a header with the signed-in person's menu. The active
 * business is the one in the URL; the API checks membership on every
 * request, so hiding links here is only a convenience.
 */
export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const params = useParams<{ businessId: string }>();
  const businessId = params.businessId;
  const router = useRouter();
  const pathname = usePathname();
  const [state, setState] = useState<State>(() => initialState(businessId));
  const [user, setUser] = useState<User | null>(() => cachedUser());
  const [navOpen, setNavOpen] = useState(false);

  const reload = useCallback(async () => {
    const [current, all, me] = await Promise.all([
      workspaces.get(businessId),
      workspaces.list(),
      auth.me(),
    ]);
    if (current.status === 401) {
      router.replace(`/login?next=${encodeURIComponent(`/b/${businessId}`)}`);
      return;
    }
    if (me.ok) setUser(me.data);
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
    setState(initialState(businessId));
    void reload();
  }, [businessId, reload]);

  // Close the mobile menu after navigating.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setNavOpen(false);
  }, [pathname]);

  if (state.kind === "loading")
    return (
      <div className="flex min-h-screen items-center justify-center gap-3 text-sm text-fg-muted">
        <Spinner className="h-5 w-5 text-brand-600" />
        Loading your workspace…
      </div>
    );
  if (state.kind === "error")
    return (
      <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-4 px-4">
        <Notice tone="error">{state.message}</Notice>
        <Link href="/app?choose=1" className="link text-sm">
          Go to your businesses
        </Link>
      </main>
    );

  const { business, businesses } = state;
  const can = (permission: string) => business.permissions.includes(permission);
  const base = `/b/${business.id}`;
  const sections: NavSection[] = [
    {
      label: "Workspace",
      items: [
        { href: base, label: "Overview", icon: HomeIcon },
        ...(can("manage_datasets")
          ? [{ href: `${base}/data`, label: "Data uploads", icon: UploadIcon }]
          : []),
        { href: `${base}/dashboards`, label: "Dashboards", icon: ChartIcon },
        { href: `${base}/reports`, label: "Reports", icon: ReportIcon },
      ],
    },
    {
      label: "Manage",
      items: [
        { href: `${base}/members`, label: "Team", icon: UsersIcon },
        ...(can("view_audit_log")
          ? [{ href: `${base}/activity`, label: "Activity", icon: ActivityIcon }]
          : []),
        { href: `${base}/settings`, label: "Settings", icon: SettingsIcon },
      ],
    },
  ];
  const current = sections
    .flatMap((s) => s.items)
    .find((item) => isActive(item.href, pathname, base));

  const sidebar = (
    <Sidebar
      business={business}
      businesses={businesses}
      sections={sections}
      pathname={pathname}
      onClose={() => setNavOpen(false)}
    />
  );

  return (
    <WorkspaceContext.Provider value={{ business, businesses, user, can, reload }}>
      <div className="min-h-screen">
        {/* Desktop sidebar */}
        <div className="fixed inset-y-0 left-0 z-30 hidden w-64 lg:block">{sidebar}</div>

        {/* Mobile drawer */}
        {navOpen ? (
          <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true">
            <button
              type="button"
              aria-label="Close menu"
              className="absolute inset-0 bg-slate-950/50 backdrop-blur-sm"
              onClick={() => setNavOpen(false)}
            />
            <div className="absolute inset-y-0 left-0 w-72 max-w-[85%] shadow-2xl">{sidebar}</div>
          </div>
        ) : null}

        <div className="flex min-h-screen flex-col lg:pl-64">
          <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-line bg-surface/85 px-4 backdrop-blur sm:px-6 lg:px-8">
            <button
              type="button"
              className="btn btn-ghost -ml-2 px-2 lg:hidden"
              aria-label="Open menu"
              onClick={() => setNavOpen(true)}
            >
              <MenuIcon />
            </button>
            <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-2 text-sm">
              <Link href={base} className="truncate text-fg-muted hover:text-fg">
                {business.name}
              </Link>
              {current && current.href !== base ? (
                <>
                  <span className="text-line-strong">/</span>
                  <span className="truncate font-medium">{current.label}</span>
                </>
              ) : null}
            </nav>
            <div className="ml-auto flex items-center gap-3">
              <span className="badge hidden bg-brand-50 text-brand-700 sm:inline-flex dark:bg-brand-900/40 dark:text-brand-200">
                {roleLabel(business.role)}
              </span>
              <div className="hidden sm:block">
                <ThemeSwitch compact />
              </div>
              <UserMenu user={user} />
            </div>
          </header>
          <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6 lg:px-8">
            {children}
          </main>
        </div>
      </div>
    </WorkspaceContext.Provider>
  );
}

type NavItem = {
  href: string;
  label: string;
  icon: (p: React.SVGProps<SVGSVGElement>) => React.ReactElement;
  soon?: boolean;
};
type NavSection = { label: string; items: NavItem[] };

function Sidebar({
  business,
  businesses,
  sections,
  pathname,
  onClose,
}: {
  business: Business;
  businesses: Business[];
  sections: NavSection[];
  pathname: string;
  onClose: () => void;
}) {
  return (
    <aside className="flex h-full flex-col border-r border-sidebar-line bg-sidebar text-sidebar-fg">
      <div className="flex h-16 items-center justify-between px-5">
        <Link href="/app?choose=1" aria-label="ProfitPilot: your businesses">
          <Logo tone="light" />
        </Link>
        <button
          type="button"
          className="rounded-md p-1.5 text-sidebar-fg-muted hover:bg-sidebar-hover hover:text-white lg:hidden"
          aria-label="Close menu"
          onClick={onClose}
        >
          <CloseIcon />
        </button>
      </div>

      <div className="px-3 pb-2">
        <BusinessSwitcher business={business} businesses={businesses} />
      </div>

      <nav aria-label="Main" className="flex flex-1 flex-col gap-6 overflow-y-auto px-3 py-4">
        {sections.map((section) => (
          <div key={section.label} className="flex flex-col gap-1">
            <p className="px-3 pb-1 text-[11px] font-semibold tracking-wider text-sidebar-fg-muted uppercase">
              {section.label}
            </p>
            {section.items.map(({ href, label, icon: Icon, soon }) => {
              const active = isActive(href, pathname, `/b/${business.id}`);
              if (soon)
                return (
                  <span
                    key={href}
                    className="flex cursor-default items-center gap-3 rounded-lg px-3 py-2 text-sm text-sidebar-fg-muted/70"
                    title="Coming soon"
                  >
                    <Icon className="opacity-70" />
                    {label}
                    <span className="ml-auto rounded-full bg-white/5 px-2 py-0.5 text-[10px] font-semibold tracking-wide uppercase">
                      Soon
                    </span>
                  </span>
                );
              return (
                <Link
                  key={href}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={`group relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${
                    active
                      ? "bg-sidebar-active text-white"
                      : "text-sidebar-fg hover:bg-sidebar-hover hover:text-white"
                  }`}
                >
                  {active ? (
                    <span className="absolute top-2 bottom-2 left-0 w-0.5 rounded-full bg-brand-400" />
                  ) : null}
                  <Icon
                    className={
                      active ? "text-brand-400" : "text-sidebar-fg-muted group-hover:text-white"
                    }
                  />
                  {label}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>

      <div className="border-t border-sidebar-line p-3">
        <Link
          href="/account"
          className="flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-sidebar-fg hover:bg-sidebar-hover hover:text-white"
        >
          <UserIcon className="text-sidebar-fg-muted" />
          Your account
        </Link>
      </div>
    </aside>
  );
}

/** A nav item is active on its own page and on pages below it (an upload's
 * page keeps "Data uploads" highlighted). Overview matches only itself. */
function isActive(href: string, pathname: string, base: string): boolean {
  return pathname === href || (href !== base && pathname.startsWith(`${href}/`));
}

/** Close a popover on outside click or Escape. */
function useDismiss(
  ref: React.RefObject<HTMLElement | null>,
  open: boolean,
  close: () => void,
): void {
  useEffect(() => {
    if (!open) return;
    function onPointer(event: PointerEvent) {
      if (ref.current && !ref.current.contains(event.target as Node)) close();
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") close();
    }
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [ref, open, close]);
}

export function initials(text: string): string {
  const words = text.trim().split(/\s+/).filter(Boolean);
  const letters = words.length > 1 ? words[0]![0]! + words[1]![0]! : (words[0] ?? "?").slice(0, 2);
  return letters.toUpperCase();
}

function BusinessSwitcher({
  business,
  businesses,
}: {
  business: Business;
  businesses: Business[];
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useDismiss(ref, open, close);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Switch business. Current: ${business.name}`}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-3 rounded-xl border border-sidebar-line bg-white/[0.03] p-2.5 text-left transition hover:bg-sidebar-hover"
      >
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-brand-400 to-brand-700 text-sm font-semibold text-white">
          {initials(business.name)}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-semibold text-white">{business.name}</span>
          <span className="block truncate text-xs text-sidebar-fg-muted">
            {roleLabel(business.role)} · {business.currency}
          </span>
        </span>
        <ChevronDownIcon
          className={`shrink-0 text-sidebar-fg-muted transition ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open ? (
        <div
          role="menu"
          aria-label="Your businesses"
          className="absolute inset-x-0 top-full z-50 mt-2 overflow-hidden rounded-xl border border-line bg-surface p-1.5 text-fg shadow-xl"
        >
          <p className="px-2.5 pt-1.5 pb-1 text-[11px] font-semibold tracking-wider text-fg-muted uppercase">
            Your businesses
          </p>
          <div className="max-h-64 overflow-y-auto">
            {businesses.map((b) => (
              <Link
                key={b.id}
                role="menuitem"
                href={`/b/${b.id}`}
                onClick={close}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm hover:bg-surface-muted"
              >
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-surface-muted text-xs font-semibold text-fg-muted">
                  {initials(b.name)}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{b.name}</span>
                  <span className="block text-xs text-fg-muted">{roleLabel(b.role)}</span>
                </span>
                {b.id === business.id ? (
                  <CheckIcon className="shrink-0 text-brand-600" width={18} height={18} />
                ) : null}
              </Link>
            ))}
          </div>
          <div className="mt-1 border-t border-line pt-1">
            <Link
              role="menuitem"
              href="/app?choose=1"
              onClick={close}
              className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm font-medium text-brand-700 hover:bg-surface-muted dark:text-brand-400"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-md border border-dashed border-line-strong">
                <PlusIcon width={16} height={16} />
              </span>
              Add or join a business
            </Link>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function UserMenu({ user }: { user: User | null }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useDismiss(ref, open, close);
  const name = user?.full_name || user?.email || "";

  async function signOut() {
    close();
    await auth.logout();
    router.replace("/login");
    router.refresh();
  }

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Your account menu"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-2 rounded-full p-0.5 pr-2 transition hover:bg-surface-muted"
      >
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-slate-800 text-xs font-semibold text-white dark:bg-slate-700">
          {name ? initials(name) : <UserIcon width={16} height={16} />}
        </span>
        <ChevronDownIcon width={16} height={16} className="text-fg-muted" />
      </button>
      {open ? (
        <div
          role="menu"
          aria-label="Account"
          className="absolute right-0 z-50 mt-2 w-64 overflow-hidden rounded-xl border border-line bg-surface p-1.5 shadow-xl"
        >
          {user ? (
            <div className="border-b border-line px-2.5 pt-1.5 pb-2.5">
              {user.full_name ? (
                <p className="truncate text-sm font-semibold">{user.full_name}</p>
              ) : null}
              <p className="truncate text-xs text-fg-muted">{user.email}</p>
            </div>
          ) : null}
          <div className="flex items-center justify-between gap-2 border-b border-line px-2.5 py-2 sm:hidden">
            <span className="text-xs text-fg-muted">Theme</span>
            <ThemeSwitch compact />
          </div>
          <div className="pt-1">
            <Link
              role="menuitem"
              href="/account"
              onClick={close}
              className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm hover:bg-surface-muted"
            >
              <UserIcon width={18} height={18} className="text-fg-muted" />
              Account settings
            </Link>
            <button
              role="menuitem"
              type="button"
              onClick={signOut}
              className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-surface-muted"
            >
              <LogOutIcon width={18} height={18} className="text-fg-muted" />
              Sign out
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
