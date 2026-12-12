/**
 * Light / dark / system theme, chosen per browser and kept in localStorage.
 *
 * The chosen look is written to <html data-theme="light|dark">; globals.css
 * reads that attribute for its colour tokens and Tailwind's dark: variant.
 * THEME_SCRIPT runs in <head> before the page paints, so a saved choice
 * never flashes the other theme, and it keeps following the system setting
 * (and choices made in other tabs) for the life of the page. No React here:
 * the root layout (a server component) imports THEME_SCRIPT.
 */
export type Theme = "light" | "dark" | "system";

export const THEMES: readonly Theme[] = ["light", "dark", "system"];
export const THEME_STORAGE_KEY = "pp-theme";
const CHANGE_EVENT = "pp-theme-change";

export function isTheme(value: unknown): value is Theme {
  return value === "light" || value === "dark" || value === "system";
}

/** The saved choice, or "system" when none is saved or storage is blocked. */
export function readTheme(): Theme {
  try {
    const value = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isTheme(value) ? value : "system";
  } catch {
    return "system";
  }
}

export function resolveTheme(theme: Theme, systemDark: boolean): "light" | "dark" {
  if (theme === "system") return systemDark ? "dark" : "light";
  return theme;
}

/** Point <html> at the look for this choice. */
export function applyTheme(theme: Theme): void {
  const systemDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
  const resolved = resolveTheme(theme, systemDark);
  document.documentElement.dataset.theme = resolved;
  document.documentElement.style.colorScheme = resolved;
}

/** Save and apply a choice, and tell every useTheme() on the page. */
export function setTheme(theme: Theme): void {
  try {
    if (theme === "system") window.localStorage.removeItem(THEME_STORAGE_KEY);
    else window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Storage blocked (private mode): the choice lasts for this page only.
  }
  applyTheme(theme);
  window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: theme }));
}

/** Call onChange whenever the choice changes, here or in another tab. */
export function subscribeTheme(onChange: () => void): () => void {
  window.addEventListener(CHANGE_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGE_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/**
 * Inline <head> script, kept as plain ES5 text (it runs before any bundle).
 * It must match readTheme/applyTheme above; theme.test.ts runs it to check.
 */
export const THEME_SCRIPT = `(function(){
var k=${JSON.stringify(THEME_STORAGE_KEY)},d=document.documentElement,m=window.matchMedia?window.matchMedia("(prefers-color-scheme: dark)"):null;
function saved(){try{var v=localStorage.getItem(k);return v==="light"||v==="dark"?v:"system"}catch(e){return "system"}}
function apply(){var t=saved(),r=t==="system"?(m&&m.matches?"dark":"light"):t;d.setAttribute("data-theme",r);d.style.colorScheme=r}
apply();
if(m){if(m.addEventListener)m.addEventListener("change",apply);else if(m.addListener)m.addListener(apply)}
window.addEventListener("storage",function(e){if(e.key===k||e.key===null)apply()});
})();`;
