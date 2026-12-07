import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { ConfigurationError, loadWebConfig, parseEnv } from "./config.ts";

function fixture(run: (root: string) => void): void {
  const root = mkdtempSync(join(tmpdir(), "seo-config-fixture-"));
  try { run(root); } finally { rmSync(root, { recursive: true }); }
}

await test("example is a valid safe configuration", () => {
  fixture((root) => {
    writeFileSync(join(root, ".env"), readFileSync(new URL("../../../../.env.example", import.meta.url)));
    const config = loadWebConfig(root, {});
    assert.equal(config.apiPort, 18000);
    assert.equal(config.environment, "local");
    assert.equal(config.paidIntegrationsEnabled, false);
    assert.equal(config.cmsWritesEnabled, false);
    assert.equal(config.liveProviderTests, false);
    assert.equal(config.paidBudgetUsd, "0");
    assert.equal(Object.isFrozen(config), true);
  });
});

await test("process environment overrides .env but empty values fail", () => {
  fixture((root) => {
    writeFileSync(join(root, ".env"), "SEO_API_PORT=18100\n");
    assert.equal(loadWebConfig(root, { SEO_API_PORT: "18101" }).apiPort, 18101);
    assert.throws(() => loadWebConfig(root, { SEO_API_PORT: "" }), ConfigurationError);
  });
});

for (const [key, value] of [
  ["SEO_DEV_AUTH_ENABLED", "yes"], ["SEO_DEV_AUTH_ENABLED", "1"],
  ["SEO_API_PORT", "abc"], ["SEO_API_PORT", "0"], ["SEO_API_PORT", "65536"],
  ["SEO_API_PORT", "18000.0"], ["SEO_API_PORT", "13000"],
  ["SEO_POSTGRES_PORT", "-1"], ["SEO_ENVIRONMENT", "production"],
  ["SEO_PAID_INTEGRATIONS_ENABLED", "true"], ["SEO_CMS_WRITES_ENABLED", "true"],
  ["SEO_CMS_WRITES_ENABLED", "1"], ["SEO_CMS_WRITES_ENABLED", "False"],
  ["LIVE_PROVIDER_TESTS", "1"], ["SEO_PAID_BUDGET_USD", "0.01"],
  ["SEO_PAID_BUDGET_USD", "NaN"], ["SEO_PAID_BUDGET_USD", "Infinity"],
  ["SEO_AP_PORT", "18000"], ["seo_api_port", "18000"],
  ["SEO_STORAGE_ENDPOINT", "https://example.invalid"],
  ["SEO_POSTGRES_USER", "postgres"], ["SEO_POSTGRES_PASSWORD", "synthetic-secret"],
  ["NEXT_PUBLIC_SECRET", "synthetic-secret"], ["SEO_LOCAL_ROOT", "relative/path"],
] as const) {
  await test(`reject invalid synthetic configuration for ${key}: ${value}`, () => {
    fixture((root) => {
      assert.throws(() => loadWebConfig(root, { [key]: value }), {
        name: "Error", message: "CONFIG_INVALID (values withheld)",
      });
    });
  });
}

for (const text of [
  "not an assignment", 'SEO_API_PORT="18000', "export SEO_API_PORT=18000",
  "SEO_API_PORT=18000\nSEO_API_PORT=18100", "SEO_API_PORT=$(ignored)",
  "SEO_API_PORT=`ignored`", "SEO_API_PORT=18000 # inline comment", "SEO_LOCAL_ROOT=/tmp",
  "#" + "x".repeat(16384),
]) {
  await test(`reject malformed synthetic env file (${String(text.length)} chars)`, () => {
    fixture((root) => {
      writeFileSync(join(root, ".env"), text);
      assert.throws(() => loadWebConfig(root, {}), ConfigurationError);
    });
  });
}

await test("matching quotes are data", () => {
  assert.deepEqual(parseEnv("# comment\nSEO_API_PORT='18100'\r\n"), { SEO_API_PORT: "18100" });
});

await test("mock auth requires an explicit local flag", () => {
  fixture((root) => {
    assert.equal(loadWebConfig(root, {}).devAuthEnabled, false);
    assert.equal(loadWebConfig(root, { SEO_DEV_AUTH_ENABLED: "true" }).devAuthEnabled, true);
  });
});

await test("synthetic provider flag is explicit and independent from paid integrations", () => {
  fixture((root) => {
    assert.equal(loadWebConfig(root, {}).mockProviderEnabled, false);
    const config = loadWebConfig(root, { SEO_MOCK_PROVIDER_ENABLED: "true" });
    assert.equal(config.mockProviderEnabled, true);
    assert.equal(config.paidIntegrationsEnabled, false);
    for (const value of ["1", "True", "", "synthetic-secret"]) {
      assert.throws(() => loadWebConfig(root, { SEO_MOCK_PROVIDER_ENABLED: value }), ConfigurationError);
    }
  });
});

await test("symlinked env file fails closed", () => {
  fixture((root) => {
    writeFileSync(join(root, "source"), "SEO_API_PORT=18100");
    symlinkSync(join(root, "source"), join(root, ".env"));
    assert.throws(() => loadWebConfig(root, {}), ConfigurationError);
  });
});
