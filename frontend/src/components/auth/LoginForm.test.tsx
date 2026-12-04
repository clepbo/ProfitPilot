import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { LoginForm } from "./LoginForm";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, refresh: vi.fn() }) }));

function mockFetch(loginStatus: number, loginBody: unknown) {
  return vi.fn(async (url: string) =>
    url === "/api/auth/csrf"
      ? new Response(JSON.stringify({ csrf_token: "t" }), { status: 200 })
      : new Response(JSON.stringify(loginBody), { status: loginStatus }),
  );
}

function fillAndSubmit() {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret passphrase" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  push.mockReset();
});

describe("LoginForm", () => {
  it("shows the API's error message", async () => {
    vi.stubGlobal("fetch", mockFetch(401, { detail: "Email or password is incorrect." }));
    render(<LoginForm />);
    fillAndSubmit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
    expect(push).not.toHaveBeenCalled();
  });

  it("goes to a safe next page after signing in", async () => {
    vi.stubGlobal("fetch", mockFetch(200, { id: "1", email: "a@example.com" }));
    render(<LoginForm next="https://evil.example" />);
    fillAndSubmit();
    await waitFor(() => expect(push).toHaveBeenCalledWith("/account"));
  });
});
