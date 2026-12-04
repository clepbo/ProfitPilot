/**
 * Where to send the user after signing in. Only same-site paths are allowed,
 * so a crafted ?next= link can't bounce someone to another website.
 */
export function safeNext(next: string | null | undefined, fallback = "/account"): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.includes("\\")) {
    return fallback;
  }
  // Reject control characters and anything that parses to another origin.
  if (/[\u0000-\u001f]/.test(next)) return fallback;
  try {
    const url = new URL(next, "https://profitpilot.invalid");
    if (url.origin !== "https://profitpilot.invalid") return fallback;
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return fallback;
  }
}
