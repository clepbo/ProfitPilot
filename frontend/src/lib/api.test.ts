import { apiRequest, errorMessage, resetApiCache } from "./api";

beforeEach(() => resetApiCache());

type Call = { url: string; init?: RequestInit };

function recordingFetch(responses: Response[]): { fetchImpl: typeof fetch; calls: Call[] } {
  const calls: Call[] = [];
  const fetchImpl = (async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const next = responses.shift();
    if (!next) throw new Error("unexpected request");
    return next;
  }) as typeof fetch;
  return { fetchImpl, calls };
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("apiRequest", () => {
  it("sends a CSRF token with state-changing requests", async () => {
    const { fetchImpl, calls } = recordingFetch([
      json(200, { csrf_token: "tok123" }),
      json(200, { id: "1", email: "a@example.com" }),
    ]);
    const result = await apiRequest(
      "/api/auth/login",
      { method: "POST", body: { email: "a@example.com", password: "pw" } },
      fetchImpl,
    );
    expect(result.ok).toBe(true);
    expect(calls[0]!.url).toBe("/api/auth/csrf");
    const headers = calls[1]!.init?.headers as Record<string, string>;
    expect(headers["X-CSRFToken"]).toBe("tok123");
    expect(calls[1]!.init?.credentials).toBe("same-origin");
  });

  it("reuses the CSRF token across requests", async () => {
    const { fetchImpl, calls } = recordingFetch([
      json(200, { csrf_token: "tok1" }),
      json(200, { detail: "ok" }),
      json(200, { detail: "ok" }),
    ]);
    await apiRequest("/api/a", { method: "POST" }, fetchImpl);
    await apiRequest("/api/b", { method: "POST" }, fetchImpl);
    expect(calls.map((c) => c.url)).toEqual(["/api/auth/csrf", "/api/a", "/api/b"]);
  });

  it("retries once with a fresh token when the cached one is rejected", async () => {
    const { fetchImpl, calls } = recordingFetch([
      json(200, { csrf_token: "old" }),
      json(200, { detail: "ok" }),
      json(403, { detail: "CSRF check Failed" }),
      json(200, { csrf_token: "new" }),
      json(200, { detail: "ok" }),
    ]);
    await apiRequest("/api/a", { method: "POST" }, fetchImpl);
    const result = await apiRequest("/api/b", { method: "POST" }, fetchImpl);
    expect(result.ok).toBe(true);
    const last = calls[4]!.init?.headers as Record<string, string>;
    expect(last["X-CSRFToken"]).toBe("new");
  });

  it("does not retry other refusals", async () => {
    const { fetchImpl, calls } = recordingFetch([
      json(200, { csrf_token: "t" }),
      json(403, { detail: "You don't have permission to do that." }),
    ]);
    const result = await apiRequest("/api/a", { method: "POST" }, fetchImpl);
    expect(result).toEqual({
      ok: false,
      status: 403,
      error: "You don't have permission to do that.",
    });
    expect(calls).toHaveLength(2);
  });

  it("does not fetch a CSRF token for reads", async () => {
    const { fetchImpl, calls } = recordingFetch([json(401, { detail: "Unauthorized" })]);
    const result = await apiRequest("/api/auth/me", {}, fetchImpl);
    expect(result).toEqual({ ok: false, status: 401, error: "Unauthorized" });
    expect(calls).toHaveLength(1);
  });

  it("handles 204 responses", async () => {
    const { fetchImpl } = recordingFetch([
      json(200, { csrf_token: "t" }),
      new Response(null, { status: 204 }),
    ]);
    expect(await apiRequest("/api/auth/logout", { method: "POST" }, fetchImpl)).toEqual({
      ok: true,
      status: 204,
      data: null,
    });
  });

  it("reports network failures in plain language", async () => {
    const failing = (async () => {
      throw new TypeError("fetch failed");
    }) as typeof fetch;
    const result = await apiRequest("/api/auth/me", {}, failing);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error).toMatch(/couldn't reach/);
  });
});

describe("errorMessage", () => {
  it("uses the API's detail message", () => {
    expect(errorMessage({ detail: "Email or password is incorrect." }, 401)).toBe(
      "Email or password is incorrect.",
    );
  });

  it("turns validation errors into a labelled sentence", () => {
    const payload = {
      detail: [
        { loc: ["body", "payload", "email"], msg: "Value error, Enter a valid email address." },
      ],
    };
    expect(errorMessage(payload, 422)).toBe("Email: Enter a valid email address.");
  });

  it("falls back to a generic message without leaking internals", () => {
    expect(errorMessage("<html>Traceback...</html>", 500)).toBe(
      "Something went wrong. Please try again.",
    );
  });
});
