import { safeNext } from "./safe-next";

describe("safeNext", () => {
  it.each([
    ["/account", "/account"],
    ["/reports?period=2026-11", "/reports?period=2026-11"],
  ])("keeps same-site path %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });

  it.each([
    null,
    "",
    "https://evil.example",
    "//evil.example",
    "/\\evil.example",
    "javascript:alert(1)",
    "/\u0000x",
  ])("falls back for %s", (input) => {
    expect(safeNext(input)).toBe("/account");
  });
});
