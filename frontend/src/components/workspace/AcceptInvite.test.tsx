import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AcceptInvite } from "./AcceptInvite";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const user = { id: "u", email: "a@example.com", full_name: "", email_verified: true };

afterEach(() => {
  vi.unstubAllGlobals();
  push.mockReset();
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("AcceptInvite", () => {
  it("asks a signed-out visitor to sign in and keeps the token for later", async () => {
    window.history.replaceState(null, "", "/invite#token=abc");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => json(401, { detail: "Unauthorized" })),
    );
    render(<AcceptInvite />);
    expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/login?next=/invite",
    );
    expect(sessionStorage.getItem("profitpilot.invite-token")).toBe("abc");
    expect(window.location.hash).toBe("");
  });

  it("accepts with the stored token and opens the business", async () => {
    sessionStorage.setItem("profitpilot.invite-token", "stored");
    window.history.replaceState(null, "", "/invite");
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/auth/me") return json(200, user);
      if (url === "/api/auth/csrf") return json(200, { csrf_token: "t" });
      expect(url).toBe("/api/invitations/accept");
      expect(JSON.parse(String(init?.body))).toEqual({ token: "stored" });
      return json(200, { id: "biz-1", name: "Acme" });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<AcceptInvite />);
    fireEvent.click(await screen.findByRole("button", { name: "Accept invitation" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/b/biz-1"));
    expect(sessionStorage.getItem("profitpilot.invite-token")).toBeNull();
  });

  it("shows why an invitation can't be accepted", async () => {
    window.history.replaceState(null, "", "/invite#token=bad");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/api/auth/me") return json(200, user);
        if (url === "/api/auth/csrf") return json(200, { csrf_token: "t" });
        return json(400, { detail: "This invitation is invalid or has expired." });
      }),
    );
    render(<AcceptInvite />);
    fireEvent.click(await screen.findByRole("button", { name: "Accept invitation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("invalid or has expired");
    expect(push).not.toHaveBeenCalled();
  });

  const preview = {
    email: "new@example.com",
    business_name: "Acme",
    inviter_name: "Ada Owner",
    role: "analyst",
    has_account: false,
  };

  it("lets a new person set their name and password and join", async () => {
    window.history.replaceState(null, "", "/invite#token=abc&email=new%40example.com");
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/auth/me") return json(401, { detail: "Unauthorized" });
      if (url === "/api/auth/csrf") return json(200, { csrf_token: "t" });
      if (url === "/api/invitations/preview") {
        expect(JSON.parse(String(init?.body))).toEqual({ token: "abc", email: "new@example.com" });
        return json(200, preview);
      }
      expect(url).toBe("/api/invitations/join");
      expect(JSON.parse(String(init?.body))).toEqual({
        token: "abc",
        email: "new@example.com",
        full_name: "Ngozi Eze",
        password: "a long enough passphrase",
      });
      return json(200, { id: "biz-1", name: "Acme" });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<AcceptInvite />);
    expect(await screen.findByText(/invited you to join/)).toHaveTextContent(
      "Ada Owner invited you to join Acme as analyst.",
    );
    expect(window.location.hash).toBe("");
    fireEvent.change(screen.getByLabelText(/Your name/), { target: { value: "Ngozi Eze" } });
    fireEvent.change(screen.getByLabelText("Choose a password"), {
      target: { value: "a long enough passphrase" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Join Acme" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/b/biz-1"));
    expect(sessionStorage.getItem("profitpilot.invite-token")).toBeNull();
    expect(sessionStorage.getItem("profitpilot.invite-email")).toBeNull();
  });

  it("asks someone who already has an account to sign in", async () => {
    window.history.replaceState(null, "", "/invite#token=abc&email=new%40example.com");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/api/auth/me") return json(401, { detail: "Unauthorized" });
        return json(200, { ...preview, has_account: true });
      }),
    );
    render(<AcceptInvite />);
    expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/login?next=/invite",
    );
    expect(screen.queryByLabelText("Choose a password")).toBeNull();
  });

  it("explains a dead link before asking for anything", async () => {
    window.history.replaceState(null, "", "/invite#token=old&email=new%40example.com");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/api/auth/me") return json(401, { detail: "Unauthorized" });
        return json(400, { detail: "This invitation is invalid or has expired." });
      }),
    );
    render(<AcceptInvite />);
    expect(await screen.findByRole("alert")).toHaveTextContent("invalid or has expired");
  });
});
