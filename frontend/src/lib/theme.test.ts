import { act, fireEvent, render, screen } from "@testing-library/react";
import { createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ThemeSwitch } from "@/components/ui/ThemeSwitch";
import { readTheme, resolveTheme, setTheme, THEME_SCRIPT, THEME_STORAGE_KEY } from "./theme";

function mockSystemDark(dark: boolean) {
  const listeners: ((e: { matches: boolean }) => void)[] = [];
  const mql = {
    matches: dark,
    addEventListener: (_: string, fn: (e: { matches: boolean }) => void) => listeners.push(fn),
    removeEventListener: () => {},
  };
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => mql),
  );
  return {
    change(next: boolean) {
      mql.matches = next;
      listeners.forEach((fn) => fn({ matches: next }));
    },
  };
}

const html = () => document.documentElement;

beforeEach(() => {
  localStorage.clear();
  html().removeAttribute("data-theme");
  html().style.colorScheme = "";
});
afterEach(() => vi.unstubAllGlobals());

describe("theme", () => {
  it("resolves system to the device setting", () => {
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
    expect(resolveTheme("light", true)).toBe("light");
  });

  it("ignores junk in storage", () => {
    localStorage.setItem(THEME_STORAGE_KEY, "purple");
    expect(readTheme()).toBe("system");
  });

  it("head script applies the saved choice before paint", () => {
    mockSystemDark(false);
    localStorage.setItem(THEME_STORAGE_KEY, "dark");
    new Function(THEME_SCRIPT)();
    expect(html().dataset.theme).toBe("dark");
    expect(html().style.colorScheme).toBe("dark");
  });

  it("head script follows the device when nothing is saved, and keeps following it", () => {
    const system = mockSystemDark(true);
    new Function(THEME_SCRIPT)();
    expect(html().dataset.theme).toBe("dark");
    system.change(false);
    expect(html().dataset.theme).toBe("light");
  });

  it("setTheme saves, applies, and clears storage for system", () => {
    mockSystemDark(true);
    setTheme("light");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    expect(html().dataset.theme).toBe("light");
    setTheme("system");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
    expect(html().dataset.theme).toBe("dark");
  });

  it("the switch shows and changes the choice", () => {
    mockSystemDark(false);
    render(createElement(ThemeSwitch, { compact: true }));
    expect(screen.getByRole("radio", { name: "Same as device" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    act(() => {
      fireEvent.click(screen.getByRole("radio", { name: "Dark" }));
    });
    expect(screen.getByRole("radio", { name: "Dark" })).toHaveAttribute("aria-checked", "true");
    expect(html().dataset.theme).toBe("dark");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
  });
});
