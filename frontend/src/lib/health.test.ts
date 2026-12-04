import { fetchReadiness } from "./health";

function fakeFetch(status: number, body: unknown): typeof fetch {
  return (async () => new Response(JSON.stringify(body), { status })) as typeof fetch;
}

describe("fetchReadiness", () => {
  it("reports ok when the API and its dependencies are up", async () => {
    const result = await fetchReadiness(
      "http://api",
      fakeFetch(200, { status: "ok", checks: { database: true } }),
    );
    expect(result).toEqual({ status: "ok", checks: { database: true } });
  });

  it("reports degraded when a dependency is down", async () => {
    const result = await fetchReadiness(
      "http://api",
      fakeFetch(503, { status: "degraded", checks: { database: true, redis: false } }),
    );
    expect(result.status).toBe("degraded");
    expect(result.checks.redis).toBe(false);
  });

  it("reports unreachable when the API cannot be contacted", async () => {
    const failing = (async () => {
      throw new TypeError("fetch failed");
    }) as typeof fetch;
    expect(await fetchReadiness("http://api", failing)).toEqual({
      status: "unreachable",
      checks: {},
    });
  });
});
