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
  size: "File size",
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

// The CSRF token is fetched once and reused: every extra request costs a full
// round trip to the API, which is slow when the server has just woken up.
// Django rotates the token at sign-in and sign-out, so those reset it, and a
// request the API rejects for a stale token is retried once with a fresh one
// (CSRF failures are refused before any view code runs, so nothing happened).
let csrfCache: Promise<string> | null = null;

// The list of the person's businesses, kept between pages so moving from the
// business picker to a workspace (or between workspaces) can draw at once.
// The API still checks membership on every request; this only saves a wait.
let businessesCache: Business[] | null = null;
// The signed-in person, for the header. Same rules as above.
let userCache: User | null = null;

async function fetchCsrfToken(fetchImpl: typeof fetch): Promise<string> {
  const response = await fetchImpl("/api/auth/csrf", {
    credentials: "same-origin",
    cache: "no-store",
  });
  const body = (await response.json()) as { csrf_token?: string };
  return body.csrf_token ?? "";
}

function csrfToken(fetchImpl: typeof fetch): Promise<string> {
  if (!csrfCache) {
    const pending = fetchCsrfToken(fetchImpl);
    csrfCache = pending;
    // A failed fetch must not stay cached.
    pending.catch(() => {
      if (csrfCache === pending) csrfCache = null;
    });
  }
  return csrfCache;
}

/** Forget cached tokens and data, e.g. after signing in or out. */
export function resetApiCache(): void {
  csrfCache = null;
  businessesCache = null;
  userCache = null;
}

export function cachedUser(): User | null {
  return userCache;
}

async function fetchMe(): Promise<ApiResult<User>> {
  const result = await apiRequest<User>("/api/auth/me");
  userCache = result.ok ? result.data : null;
  return result;
}

/**
 * Start the API early (and cache a CSRF token) while the person is still
 * typing. A sleeping server then has a head start before they press Submit.
 */
export function warmUpApi(fetchImpl: typeof fetch = fetch): void {
  void csrfToken(fetchImpl).catch(() => undefined);
}

// The two ways the API reports a missing or stale CSRF token:
// core.accounts.security.enforce_csrf and django-ninja's session auth.
const CSRF_FAILURE = /csrf check failed|your session expired/i;

function isCsrfFailure(status: number, payload: unknown): boolean {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  return status === 403 && typeof detail === "string" && CSRF_FAILURE.test(detail);
}

async function readJson(response: Response): Promise<unknown> {
  if (response.status === 204) return null;
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export async function apiRequest<T>(
  path: string,
  options: { method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; body?: unknown } = {},
  fetchImpl: typeof fetch = fetch,
): Promise<ApiResult<T>> {
  const method = options.method ?? "GET";

  async function send(): Promise<Response> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (method !== "GET") {
      headers["X-CSRFToken"] = await csrfToken(fetchImpl);
      headers["Content-Type"] = "application/json";
    }
    return fetchImpl(path, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      credentials: "same-origin",
      cache: "no-store",
    });
  }

  let response: Response;
  let payload: unknown;
  try {
    response = await send();
    payload = await readJson(response);
    if (method !== "GET" && isCsrfFailure(response.status, payload)) {
      csrfCache = null;
      response = await send();
      payload = await readJson(response);
    }
  } catch {
    csrfCache = null;
    return { ok: false, status: 0, error: NETWORK_ERROR };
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
  me: fetchMe,
  register: (body: { email: string; password: string; full_name: string }) =>
    apiRequest<Message>("/api/auth/register", { method: "POST", body }),
  login: async (body: { email: string; password: string }) => {
    const result = await apiRequest<User>("/api/auth/login", { method: "POST", body });
    if (result.ok) resetApiCache();
    return result;
  },
  logout: async () => {
    const result = await apiRequest<null>("/api/auth/logout", { method: "POST" });
    resetApiCache();
    return result;
  },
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
  /** What kind of business it is ("" until set at onboarding). */
  industry: string;
  /** The owner finished (or skipped) the setup questions. */
  onboarded: boolean;
};

// --- Business profile (onboarding) -------------------------------------------------

export type QuestionOption = { value: string; label: string };

export type ProfileQuestion = {
  key: string;
  label: string;
  help: string;
  type: "choice" | "multi" | "number" | "boolean" | "text";
  options: QuestionOption[];
  ask_at: "onboarding" | "later";
  required: boolean;
};

/** The words the app uses for a business: item(s), location(s). */
export type Terms = Record<"item" | "items" | "location" | "locations", string>;

export type IndustryChoice = {
  key: string;
  label: string;
  description: string;
  /** A generic picture: food, shop, truck, tools, bed, factory or other. */
  icon: string;
  terms: Terms;
  questions: ProfileQuestion[];
};

export type AnswerValue = string | string[] | number | boolean | null;

export type BusinessProfile = {
  industry: string;
  industry_label: string;
  module_key: string;
  answers: Record<string, AnswerValue>;
  terms: Terms;
  onboarded: boolean;
  questions: ProfileQuestion[];
};

export type ProfileFields = {
  industry: string;
  answers?: Record<string, AnswerValue>;
  complete?: boolean;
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

export type CreatedInvitation = Invitation & { invite_link: string; email_sent: boolean };

/** What an invitation link is for, shown before the person signs in. */
export type InvitePreview = {
  email: string;
  business_name: string;
  inviter_name: string;
  role: Role;
  has_account: boolean;
};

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

export function cachedBusinesses(): Business[] | null {
  return businessesCache;
}

async function listBusinesses(): Promise<ApiResult<Business[]>> {
  const result = await apiRequest<Business[]>("/api/businesses");
  if (result.ok) businessesCache = result.data;
  else if (result.status === 401 || result.status === 403) businessesCache = null;
  return result;
}

const b = (id: string, rest = "") => `/api/b/${encodeURIComponent(id)}${rest}`;

export const workspaces = {
  list: listBusinesses,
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
  onboarding: () => apiRequest<{ industries: IndustryChoice[] }>("/api/onboarding"),
  profile: (id: string) => apiRequest<BusinessProfile>(b(id, "/profile")),
  saveProfile: (id: string, body: ProfileFields) =>
    apiRequest<BusinessProfile>(b(id, "/profile"), { method: "PUT", body }),
  myInvitations: () => apiRequest<MyInvitation[]>("/api/invitations"),
  previewInvite: (token: string, email: string) =>
    apiRequest<InvitePreview>("/api/invitations/preview", {
      method: "POST",
      body: { token, email },
    }),
  joinWithInvite: (body: { token: string; email: string; full_name: string; password: string }) =>
    apiRequest<Business>("/api/invitations/join", { method: "POST", body }),
  acceptToken: (token: string) =>
    apiRequest<Business>("/api/invitations/accept", { method: "POST", body: { token } }),
  accept: (invitationId: number) =>
    apiRequest<Business>(`/api/invitations/${invitationId}/accept`, { method: "POST" }),
  decline: (invitationId: number) =>
    apiRequest<Message>(`/api/invitations/${invitationId}/decline`, { method: "POST" }),
};

// --- Data uploads (M3) -----------------------------------------------------------

export type UploadStage =
  | "uploaded"
  | "inspected"
  | "mapped"
  | "validated"
  | "confirmed"
  | "processed"
  | "ready"
  | "failed";

export type FileStatus =
  "awaiting_upload" | "uploaded" | "inspecting" | "inspected" | "rejected" | "failed";

export type Job = {
  id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  progress: number;
  step: string;
  error: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type SheetSummary = {
  name: string;
  hidden: boolean;
  row_count: number;
  column_count: number;
  detected_table: string | null;
  detected_label: string | null;
  detected_level: "high" | "medium" | null;
};

export type SourceFile = {
  id: string;
  name: string;
  kind: "xlsx" | "csv";
  size_bytes: number;
  status: FileStatus;
  error: string;
  created_at: string;
  uploaded_at: string | null;
  inspected_at: string | null;
  replaces: string | null;
  can_retry: boolean;
  job: Job | null;
  sheets: SheetSummary[];
};

export type DataUpload = {
  id: string;
  module_key: string;
  stage: UploadStage;
  editable: boolean;
  created_at: string;
  updated_at: string;
  created_by_name: string;
  file_count: number;
  total_bytes: number;
  files: SourceFile[];
};

export type StorageUse = {
  used_bytes: number;
  limit_bytes: number;
  max_file_bytes: number;
  max_files_per_upload: number;
};

export type UploadDetail = DataUpload & { storage: StorageUse };

export type SignedUpload = {
  method: "PUT";
  url: string;
  headers: Record<string, string>;
  expires_in: number;
};

export type CellValue = string | number | boolean | null;

export type InspectedColumn = {
  name: string;
  type: "number" | "date" | "text" | "bool" | "mixed" | "empty";
  filled: number;
  blank: number;
};

export type DetectedTable = {
  table: string;
  label: string;
  confidence: number;
  level: "high" | "medium";
  matched_columns: Record<string, string>;
  missing_required: string[];
  unmatched_columns: string[];
};

export type InspectedSheet = {
  name: string;
  hidden: boolean;
  header_row: number | null;
  columns: InspectedColumn[];
  row_count: number;
  blank_rows: number;
  preview: CellValue[][];
  notes: string[];
  detected: DetectedTable | null;
};

export type Inspection = {
  format: "xlsx" | "csv";
  encoding?: string;
  delimiter?: string;
  sheets: InspectedSheet[];
};

const up = (id: string, rest = "") => b(id, `/uploads${rest}`);

export const uploads = {
  list: (id: string) => apiRequest<{ uploads: DataUpload[]; storage: StorageUse }>(up(id)),
  create: (id: string) => apiRequest<UploadDetail>(up(id), { method: "POST" }),
  get: (id: string, uploadId: string) => apiRequest<UploadDetail>(up(id, `/${uploadId}`)),
  discard: (id: string, uploadId: string) =>
    apiRequest<null>(up(id, `/${uploadId}`), { method: "DELETE" }),
  startFile: (
    id: string,
    uploadId: string,
    body: { name: string; size: number; replaces?: string },
  ) =>
    apiRequest<{ file: SourceFile; upload: SignedUpload }>(up(id, `/${uploadId}/files`), {
      method: "POST",
      body,
    }),
  completeFile: (id: string, uploadId: string, fileId: string) =>
    apiRequest<SourceFile>(up(id, `/${uploadId}/files/${fileId}/complete`), { method: "POST" }),
  retry: (id: string, uploadId: string, fileId: string) =>
    apiRequest<SourceFile>(up(id, `/${uploadId}/files/${fileId}/inspect`), { method: "POST" }),
  inspection: (id: string, uploadId: string, fileId: string) =>
    apiRequest<{ file: SourceFile; inspection: Inspection | null }>(
      up(id, `/${uploadId}/files/${fileId}/inspection`),
    ),
  removeFile: (id: string, uploadId: string, fileId: string) =>
    apiRequest<null>(up(id, `/${uploadId}/files/${fileId}`), { method: "DELETE" }),
};

// --- Mapping and validation (M4) ------------------------------------------------

export type FieldType = "id" | "text" | "category" | "number" | "date" | "datetime";

export type SchemaField = {
  key: string;
  label: string;
  required: boolean;
  type: FieldType;
  synonyms: string[];
};

export type SchemaTable = {
  key: string;
  label: string;
  description: string;
  required: boolean;
  fields: SchemaField[];
};

export type MappingSheet = {
  file_id: string;
  file_name: string;
  sheet: string;
  row_count: number;
  columns: {
    name: string;
    type: string;
    filled?: number | null;
    blank?: number | null;
    samples: CellValue[];
  }[];
};

/** What the latest data check found in one sheet. */
export type SheetCheck = {
  file_id: string;
  sheet: string;
  table: string;
  errors: number;
  warnings: number;
};

export type MappingEntry = {
  file_id: string;
  sheet: string;
  table: string | null;
  columns: Record<string, string | null>;
  source?: "current" | "saved" | "detected" | "none";
  level?: "high" | "medium" | "none";
};

export type MappingProblem = {
  file_id: string | null;
  sheet: string | null;
  table: string;
  field: string | null;
  message: string;
};

export type MappingView = {
  can_edit: boolean;
  /** Everything was matched with confidence: offer a one-click "looks right". */
  recognised: boolean;
  tables: SchemaTable[];
  sheets: MappingSheet[];
  entries: MappingEntry[];
  problems: MappingProblem[];
  checks?: SheetCheck[];
};

export type IssueGroup = {
  table: string;
  table_label: string;
  field: string;
  field_label: string;
  code: string;
  severity: "error" | "warning";
  count: number;
  stored: number;
  action: string;
  message: string;
  samples: { sheet: string; row: number }[];
};

export type QualityTable = {
  table: string;
  label: string;
  sheets: {
    file_id: string;
    file_name: string;
    sheet: string;
    errors?: number;
    warnings?: number;
  }[];
  received: number;
  valid: number;
  warnings: number;
  errors: number;
  unmatched_columns: string[];
  unmapped_fields: { key: string; label: string }[];
};

export type QualitySummary = {
  module: string;
  module_version: string;
  totals: { received: number; valid: number; warnings: number; errors: number };
  tables: QualityTable[];
  missing_tables: { table: string; label: string; description: string }[];
  groups: IssueGroup[];
  notes: string[];
  unchecked: string[];
  category_groups: CategoryGroup[];
  impact?: Impact | null;
  /** Rows replaced by corrected rows from a "rows to fix" file. */
  corrected?: number;
};

/** What the rows needing correction are worth, in the module's money field. */
export type Impact = {
  table: string;
  table_label: string;
  field: string;
  field_label: string;
  total: number;
  left_out: number;
  share: number;
  unknown_rows: number;
  worst_slice: {
    field: string;
    field_label: string;
    value: string;
    total: number;
    left_out: number;
    share: number;
  } | null;
};

export type CategoryGroup = {
  id: string;
  table: string;
  table_label: string;
  field: string;
  field_label: string;
  preferred: string;
  variants: { text: string; count: number }[];
};

export type Validation = {
  stage: UploadStage;
  run_id: string | null;
  job: Job | null;
  can_retry: boolean;
  summary: QualitySummary | null;
  created_at: string | null;
  finished_at: string | null;
  confirmed_at: string | null;
  confirmed_by_name: string;
  exclude_error_rows: boolean;
  decisions: { merge_categories?: { id: string; into: string; from: string[] }[]; auto?: boolean };
};

export type ValidationIssue = {
  id: number;
  table: string;
  sheet: string;
  row: number | null;
  column: string;
  field: string;
  severity: "error" | "warning";
  code: string;
  message: string;
  suggestion: string;
  value: string;
};

export type IssueFilters = { table?: string; severity?: string; code?: string; field?: string };

export const validation = {
  mapping: (id: string, uploadId: string) =>
    apiRequest<MappingView>(up(id, `/${uploadId}/mapping`)),
  confirmMapping: (id: string, uploadId: string, entries: MappingEntry[]) =>
    apiRequest<Validation>(up(id, `/${uploadId}/mapping`), {
      method: "POST",
      body: {
        sheets: entries.map(({ file_id, sheet, table, columns }) => ({
          file_id,
          sheet,
          table,
          columns,
        })),
      },
    }),
  get: (id: string, uploadId: string) => apiRequest<Validation>(up(id, `/${uploadId}/validation`)),
  retry: (id: string, uploadId: string) =>
    apiRequest<Validation>(up(id, `/${uploadId}/validation`), { method: "POST" }),
  issues: (id: string, uploadId: string, filters: IssueFilters, page = 1) => {
    const query = new URLSearchParams({ page: String(page) });
    for (const [key, value] of Object.entries(filters))
      if (value !== undefined && value !== "") query.set(key, value);
    return apiRequest<{ issues: ValidationIssue[]; total: number; page: number; pages: number }>(
      up(id, `/${uploadId}/validation/issues?${query.toString()}`),
    );
  },
  confirm: (id: string, uploadId: string, excludeErrorRows: boolean, mergeCategories: string[]) =>
    apiRequest<Validation>(up(id, `/${uploadId}/confirm`), {
      method: "POST",
      body: { exclude_error_rows: excludeErrorRows, merge_categories: mergeCategories },
    }),
  /** A spreadsheet of the rows to fix (same filters as `issues`). */
  issuesCsvUrl: (id: string, uploadId: string, filters: IssueFilters) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters))
      if (value !== undefined && value !== "") query.set(key, value);
    const qs = query.toString();
    return up(id, `/${uploadId}/validation/issues.csv${qs ? `?${qs}` : ""}`);
  },
  /** An Excel file of the rows needing correction, problem cells marked. */
  rowsToFixUrl: (id: string, uploadId: string) =>
    up(id, `/${uploadId}/validation/rows-to-fix.xlsx`),
};

// --- In-app data editor ---------------------------------------------------------

export type EditorField = { key: string; label: string; type: FieldType; required: boolean };

export type EditorSheet = {
  file_id: string;
  file_name: string;
  sheet: string;
  table: string;
  table_label: string;
  row_count: number;
  rows_to_fix: number;
  changed_rows: number;
  /** A "rows to fix" file sent back with corrections. */
  corrections: boolean;
  fields: EditorField[];
};

export type EditorOverview = {
  stage: UploadStage;
  can_edit: boolean;
  blocked_reason: string;
  /** The data check is running again (after a save). */
  checking: boolean;
  rows_to_fix: number;
  rows_to_fix_listed: number;
  rows: number;
  edited_rows: number;
  removed_rows: number;
  sheets: EditorSheet[];
};

export type EditorCell = string | number | boolean | null;

export type EditorRow = {
  file_id: string;
  sheet: string;
  row: number;
  where: string;
  table: string;
  values: Record<string, EditorCell>;
  problems: { field: string; message: string; suggestion: string }[];
  /** Fields changed in the app. */
  edited: string[];
  removed: boolean;
};

export type EditorView = "fix" | "all" | "changed";

export type EditorPage = {
  view: EditorView;
  rows: EditorRow[];
  total: number;
  page: number;
  pages: number;
  listed_all: boolean;
};

export type RowChange = {
  file_id: string;
  sheet: string;
  row: number;
  values?: Record<string, string | null>;
  removed?: boolean;
  undo?: boolean;
};

export const editor = {
  overview: (id: string, uploadId: string) =>
    apiRequest<EditorOverview>(up(id, `/${uploadId}/editor`)),
  rows: (
    id: string,
    uploadId: string,
    query: { view: EditorView; page: number; file_id?: string; sheet?: string; q?: string },
  ) => {
    const params = new URLSearchParams({ view: query.view, page: String(query.page) });
    if (query.file_id) params.set("file_id", query.file_id);
    if (query.sheet) params.set("sheet", query.sheet);
    if (query.q) params.set("q", query.q);
    return apiRequest<EditorPage>(up(id, `/${uploadId}/editor/rows?${params.toString()}`));
  },
  save: (id: string, uploadId: string, changes: RowChange[]) =>
    apiRequest<{ edited: number; removed: number; undone: number }>(
      up(id, `/${uploadId}/editor/changes`),
      { method: "POST", body: { changes } },
    ),
  undoAll: (id: string, uploadId: string) =>
    apiRequest<{ undone: number }>(up(id, `/${uploadId}/editor/undo-all`), { method: "POST" }),
  downloadUrl: (id: string, uploadId: string) => up(id, `/${uploadId}/editor/download.xlsx`),
};

/**
 * Send a file straight to storage with the short-lived signed URL the API
 * gave us. XMLHttpRequest rather than fetch, because only it reports upload
 * progress. No cookies go with it: the signature is the only credential.
 */
export function sendToStorage(
  signed: SignedUpload,
  file: Blob,
  onProgress: (fraction: number) => void,
): Promise<{ ok: boolean; error?: string }> {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open(signed.method, signed.url);
    xhr.withCredentials = false;
    for (const [name, value] of Object.entries(signed.headers)) xhr.setRequestHeader(name, value);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
    };
    xhr.onload = () =>
      resolve(
        xhr.status >= 200 && xhr.status < 300
          ? { ok: true }
          : { ok: false, error: "The file couldn't be stored. Please try again." },
      );
    xhr.onerror = () =>
      resolve({
        ok: false,
        error: "The upload was interrupted. Check your connection and try again.",
      });
    xhr.send(file);
  });
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`;
}
