import { tokenFromHash } from "./hash-token";

describe("tokenFromHash", () => {
  it("reads the token from the fragment", () => {
    expect(tokenFromHash("#token=abc_DEF-123")).toBe("abc_DEF-123");
  });

  it("returns an empty string when missing", () => {
    expect(tokenFromHash("")).toBe("");
    expect(tokenFromHash("#other=1")).toBe("");
  });
});
