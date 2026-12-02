import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { createOperationalClient } from "./client.ts";

afterEach(() => { mock.restoreAll(); });

await test("generated path client preserves loopback and safe request options", async () => {
  mock.method(globalThis, "fetch", (input: Request) => {
    assert.equal(input.url, "http://127.0.0.1:18100/health/live");
    assert.equal(input.method, "GET");
    assert.equal(input.redirect, "error");
    assert.equal(input.cache, "no-store");
    assert.equal(input.credentials, "omit");
    return Promise.resolve(Response.json({ status: "alive" }));
  });
  const result = await createOperationalClient(18100).GET("/health/live");
  assert.equal(result.data?.status, "alive");
});

await test("typed 503 remains an error response and is never retried", async () => {
  let calls = 0;
  mock.method(globalThis, "fetch", () => {
    calls++;
    return Promise.resolve(Response.json({
      status: "not_ready", code: "DEPENDENCY_UNAVAILABLE", checks: { redis: "down" },
    }, { status: 503 }));
  });
  const result = await createOperationalClient(18100).GET("/health/ready");
  assert.equal(result.error?.code, "DEPENDENCY_UNAVAILABLE");
  assert.equal(result.response.status, 503);
  assert.equal(calls, 1);
});

await test("caller abort is propagated without retry", async () => {
  const controller = new AbortController();
  controller.abort();
  mock.method(globalThis, "fetch", (request: Request) => {
    assert.equal(request.signal.aborted, true);
    return Promise.reject(new DOMException("synthetic abort", "AbortError"));
  });
  await assert.rejects(createOperationalClient(18100).GET("/health/live", { signal: controller.signal }));
});

await test("invalid port fails before any network request", () => {
  for (const port of [0, 65536, NaN, 18000.5]) {
    assert.throws(() => createOperationalClient(port), /CLIENT_CONFIG_INVALID/);
  }
});
