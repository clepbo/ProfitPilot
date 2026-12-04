/**
 * Browser-side client for the Django API. Requests go to this site's own
 * /api/* (proxied to Django), so session cookies are first-party and HttpOnly;
 * JavaScript never sees them. State-changing requests carry a CSRF token
 * fetched from /api/auth/csrf.
 */

export type ApiResult<T> =
  { ok: true; status: number; data: T } | { ok: false; status: number; error: string };

const NETWORK_ERROR = "We couldn't reach ProfitPilot. Check your connection and try again.";
const GENERIC_ERROR = "Something went wrong. Please try again.";

const FIELD_LABELS: Record<string, string> = {
  email: "Email",
  new_email: "New email",
  password: "Password",
  new_password: "New password",
  current_password: "Current password",
  full_name: "Name",
  token: "Link",
  name: "Name",
  currency: "Currency",
  timezone: "Time zone",
  role: "Role",
};

type ValidationItem = { loc?: unknown[]; msg?: string };

/** Turn an API error body into one sentence a person can act on. */
export function errorMessage(payload: unknown, status: number): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as ValidationItem;
    const field = String(first.loc?.[first.loc.length - 1] ?? "");
    const message = String(first.msg ?? "").replace(/^Value error, /, "");
    const label = FIELD_LABELS[field];
    return label ? `${label}: ${message}` : message || GENERIC_ERROR;
  }
  if (status === 429) return "Too many attempts. Please wait a few minutes and try again.";
  return GENERIC_ERROR;
}

async function csrfToken(fetchImpl: typeof fetch): Promise<string> {
  const response = await fetchImpl("/api/auth/csrf", {
    credentials: "same-origin",
    cache: "no-store",
  });
  const body = (await response.json()) as { csrf_token?: string };
  return body.csrf_token ?? "";
}

export async function apiRequest<T>(
  path: string,
  options: { method?: "GET" | "POST" | "PATCH" | "DELETE"; body?: unknown } = {},
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<T>> {
  const method = options.method ?? "GET";
  let response: Response;
  try {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (method !== "GET") {
      headers["X-CSRFToken"] = await csrfToken(fetchImpl);
      headers["Content-Type"] = "application/json";
    }
    response = await fetchImpl(path, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    return { ok: false, status: 0, error: NETWORK_ERROR };
  }

  let payload: unknown = null;
  if (response.status !== 204) {
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
  }
  if (response.ok) return { ok: true, status: response.status, data: payload as T };
  return { ok: false, status: response.status, error: errorMessage(payload, response.status) };
}

export type User = {
  id: string;
  email: string;
  full_name: string;
  email_verified: boolean;
  deletion_requested_at: string | null;
};

export type Message = { detail: string };

export const auth = {
  me: () => apiRequest<User>("/api/auth/me"),
  register: (body: { email: string; password: string; full_name: string }) =>
    apiRequest<Message>("/api/auth/register", { method: "POST", body }),
  login: (body: { email: string; password: string }) =>
    apiRequest<User>("/api/auth/login", { method: "POST", body }),
  logout: () => apiRequest<null>("/api/auth/logout", { method: "POST" }),
  verifyEmail: (token: string) =>
    apiRequest<Message>("/api/auth/verify-email", { method: "POST", body: { token } }),
  resendVerification: () =>
    apiRequest<Message>("/api/auth/verify-email/resend", { method: "POST" }),
  requestReset: (email: string) =>
    apiRequest<Message>("/api/auth/password-reset", { method: "POST", body: { email } }),
  confirmReset: (token: string, password: string) =>
    apiRequest<Message>("/api/auth/password-reset/confirm", {
      method: "POST",
      body: { token, password },
    }),
  changePassword: (current_password: string, new_password: string) =>
    apiRequest<Message>("/api/auth/account/password", {
      method: "POST",
      body: { current_password, new_password },
    }),
  changeEmail: (current_password: string, new_email: string) =>
    apiRequest<Message>("/api/auth/account/email", {
      method: "POST",
      body: { current_password, new_email },
    }),
  requestDeletion: (current_password: string) =>
    apiRequest<Message>("/api/auth/account/deletion", {
      method: "POST",
      body: { current_password },
    }),
};

// --- Business workspaces ---------------------------------------------------------

export type Role = "owner" | "manager" | "analyst" | "viewer";

export const ROLES: { value: Role; label: string; description: string }[] = [
  { value: "owner", label: "Owner", description: "Manages the business, data, reports and team" },
  { value: "manager", label: "Manager", description: "Views and runs reports" },
  {
    value: "analyst",
    label: "Analyst",
    description: "Uploads data, manages datasets, runs reports",
  },
  { value: "viewer", label: "Viewer", description: "Views dashboards and reports" },
];

export function roleLabel(role: string): string {
  return ROLES.find((r) => r.value === role)?.label ?? role;
}

export type Business = {
  id: string;
  name: string;
  currency: string;
  timezone: string;
  role: Role;
  permissions: string[];
};

export type Member = {
  id: number;
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  joined_at: string;
  is_you: boolean;
};

export type Invitation = {
  id: number;
  email: string;
  role: Role;
  created_at: string;
  expires_at: string;
  expired: boolean;
};

export type CreatedInvitation = Invitation & { invite_link: string };

export type MyInvitation = {
  id: number;
  business_id: string;
  business_name: string;
  role: Role;
  expires_at: string;
};

export type AuditEvent = {
  id: number;
  action: string;
  actor_id: string | null;
  actor_name: string;
  target: string;
  data: Record<string, unknown>;
  at: string;
};

export type BusinessFields = { name: string; currency: string; timezone: string };

const b = (id: string, rest = "") => `/api/b/${encodeURIComponent(id)}${rest}`;

export const workspaces = {
  list: () => apiRequest<Business[]>("/api/businesses"),
  create: (body: BusinessFields) =>
    apiRequest<Business>("/api/businesses", { method: "POST", body }),
  get: (id: string) => apiRequest<Business>(b(id)),
  update: (id: string, body: Partial<BusinessFields>) =>
    apiRequest<Business>(b(id), { method: "PATCH", body }),
  members: (id: string) =>
    apiRequest<{ members: Member[]; invitations: Invitation[] }>(b(id, "/members")),
  changeRole: (id: string, memberId: number, role: Role) =>
    apiRequest<Member>(b(id, `/members/${memberId}`), { method: "PATCH", body: { role } }),
  removeMember: (id: string, memberId: number) =>
    apiRequest<null>(b(id, `/members/${memberId}`), { method: "DELETE" }),
  invite: (id: string, email: string, role: Role) =>
    apiRequest<CreatedInvitation>(b(id, "/invitations"), {
      method: "POST",
      body: { email, role },
    }),
  resendInvite: (id: string, invitationId: number) =>
    apiRequest<CreatedInvitation>(b(id, `/invitations/${invitationId}/resend`), {
      method: "POST",
    }),
  revokeInvite: (id: string, invitationId: number) =>
    apiRequest<null>(b(id, `/invitations/${invitationId}`), { method: "DELETE" }),
  audit: (id: string) => apiRequest<AuditEvent[]>(b(id, "/audit")),
  myInvitations: () => apiRequest<MyInvitation[]>("/api/invitations"),
  acceptToken: (token: string) =>
    apiRequest<Business>("/api/invitations/accept", { method: "POST", body: { token } }),
  accept: (invitationId: number) =>
    apiRequest<Business>(`/api/invitations/${invitationId}/accept`, { method: "POST" }),
  decline: (invitationId: number) =>
    apiRequest<Message>(`/api/invitations/${invitationId}/decline`, { method: "POST" }),
};
