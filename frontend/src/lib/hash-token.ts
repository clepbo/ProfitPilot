"use client";

import { useSyncExternalStore } from "react";

/**
 * Email links carry their one-time token in the URL fragment (#token=...).
 * Browsers never send the fragment to a server, so the token stays out of
 * hosting access logs and Referer headers.
 */
export function tokenFromHash(hash: string): string {
  return new URLSearchParams(hash.replace(/^#/, "")).get("token") ?? "";
}

/** Another value from the fragment, such as the invited address on invite links. */
export function fromHash(hash: string, key: string): string {
  return new URLSearchParams(hash.replace(/^#/, "")).get(key) ?? "";
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

/** The token from the current URL's fragment; null until known (server render). */
export function useHashToken(): string | null {
  return useSyncExternalStore(
    subscribe,
    () => tokenFromHash(window.location.hash),
    () => null,
  );
}
