export type ReadyStatus = {
  status: "ok" | "degraded" | "unreachable";
  checks: Record<string, boolean>;
};

/**
 * Ask the API whether its dependencies are up. Runs on the server, so it
 * calls the backend directly rather than through the /api rewrite.
 */
export async function fetchReadiness(
  backendUrl: string,
  fetchImpl: typeof fetch = fetch,
): Promise<ReadyStatus> {
  try {
    const response = await fetchImpl(`${backendUrl}/api/health/ready`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    const body = (await response.json()) as Partial<ReadyStatus>;
    return {
      status: response.ok && body.status === "ok" ? "ok" : "degraded",
      checks: body.checks ?? {},
    };
  } catch {
    return { status: "unreachable", checks: {} };
  }
}
