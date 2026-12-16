import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { fetchReadiness } from "./health.ts";

afterEach(() => { mock.restoreAll(); });

const ready = {
  status: "ready", code: "READY",
  checks: { postgres: "up", redis: "up", storage: "up" },
};

await test("ready only for validated HTTP 200 and all dependencies up", async () => {
  mock.method(globalThis, "fetch", () => Promise.resolve(Response.json(ready)));
  assert.equal((await fetchReadiness()).status, "ready");
});

await test("API 503 preserves the failed dependency", async () => {
  mock.method(globalThis, "fetch", () => Promise.resolve(Response.json({
    status: "not_ready", code: "DEPENDENCY_UNAVAILABLE",
    checks: { ...ready.checks, redis: "down" },
  }, { status: 503 })));
  const health = await fetchReadiness();
  assert.equal(health.status, "not_ready");
  assert.equal(health.checks.redis, "down");
  assert.equal(health.checks.api, "up");
});

await test("unreachable API leaves unobserved dependencies unknown", async () => {
  mock.method(globalThis, "fetch", () => Promise.reject(new Error("synthetic failure")));
  const health = await fetchReadiness();
  assert.equal(health.code, "API_UNAVAILABLE");
  assert.equal(health.checks.postgres, "unknown");
});

for (const invalid of [null, {}, { ...ready, checks: { ...ready.checks, redis: 0 } }]) {
  await test(`malformed synthetic payload is rejected: ${JSON.stringify(invalid)}`, async () => {
    mock.method(globalThis, "fetch", () => Promise.resolve(Response.json(invalid)));
    assert.equal((await fetchReadiness()).code, "INVALID_HEALTH_RESPONSE");
  });
}

await test("contradictory HTTP status never becomes a ready response", async () => {
  mock.method(globalThis, "fetch", () => Promise.resolve(Response.json(ready, { status: 503 })));
  assert.equal((await fetchReadiness()).code, "INVALID_HEALTH_RESPONSE");
});

await test("optional Google adapter failure is not an API outage", async () => {
  mock.method(globalThis, "fetch", () => Promise.resolve(Response.json({
    status: "not_ready", code: "DEPENDENCY_UNAVAILABLE",
    checks: { ...ready.checks, gsc: "down" },
  }, { status: 503 })));
  const health = await fetchReadiness();
  assert.equal(health.checks.gsc, "down");
  assert.equal(health.checks.api, "up");
  assert.equal(health.code, "DEPENDENCY_UNAVAILABLE");
});
