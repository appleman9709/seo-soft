// Server-only local bootstrap configuration. This module reads no credentials.
import { existsSync, lstatSync, readFileSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
const portDefaults = {
  SEO_API_PORT: 18000, SEO_WEB_PORT: 13000, SEO_POSTGRES_PORT: 15432,
  SEO_REDIS_PORT: 16379, SEO_STORAGE_PORT: 13900,
};
const fixedDefaults = {
  SEO_ENVIRONMENT: "local", SEO_PAID_INTEGRATIONS_ENABLED: "false",
  SEO_CMS_WRITES_ENABLED: "false", SEO_PAID_BUDGET_USD: "0", LIVE_PROVIDER_TESTS: "0",
};
const names = new Set([...Object.keys(portDefaults), ...Object.keys(fixedDefaults), "SEO_DEV_AUTH_ENABLED", "SEO_MOCK_PROVIDER_ENABLED"]);

export class ConfigurationError extends Error {
  constructor() { super("CONFIG_INVALID (values withheld)"); }
}

export type WebConfig = Readonly<{
  apiPort: number; webPort: number; postgresPort: number; redisPort: number; storagePort: number;
  environment: "local"; paidIntegrationsEnabled: false; cmsWritesEnabled: false;
  devAuthEnabled: boolean;
  mockProviderEnabled: boolean;
  paidBudgetUsd: "0"; liveProviderTests: false;
}>;

function repositoryRoot(): string {
  let directory = process.cwd();
  for (;;) {
    if (existsSync(resolve(directory, "pyproject.toml")) && existsSync(resolve(directory, "pnpm-workspace.yaml"))) return directory;
    const parent = resolve(directory, "..");
    if (parent === directory) throw new ConfigurationError();
    directory = parent;
  }
}

export function parseEnv(text: string): Record<string, string> {
  if (Buffer.byteLength(text, "utf8") > 16384) throw new ConfigurationError();
  const values: Record<string, string> = {};
  for (const source of text.split(/\r\n|\n|\r/)) {
    const line = source.trim();
    if (!line || line.startsWith("#")) continue;
    const match = /^([A-Z][A-Z0-9_]*)=(?:"([^"\r\n]*)"|'([^'\r\n]*)'|([^'"\s#]+))$/.exec(line);
    if (!match || line.includes("$") || line.includes("`")) throw new ConfigurationError();
    const key = match[1];
    const value = match[2] ?? match[3] ?? match[4];
    if (key === undefined || value === undefined || Object.hasOwn(values, key)) {
      throw new ConfigurationError();
    }
    values[key] = value;
  }
  return values;
}

export function loadWebConfig(root?: string, environment: Readonly<Record<string, string | undefined>> = process.env): WebConfig {
  try {
    const selectedRoot = environment.SEO_LOCAL_ROOT;
    if (selectedRoot !== undefined && (!selectedRoot || !isAbsolute(selectedRoot))) {
      throw new ConfigurationError();
    }
    const path = resolve(root ?? selectedRoot ?? repositoryRoot(), ".env");
    let file: Record<string, string> = {};
    try {
      const info = lstatSync(path);
      if (!info.isFile() || info.isSymbolicLink() || info.size > 16384) throw new ConfigurationError();
      file = parseEnv(new TextDecoder("utf-8", { fatal: true }).decode(readFileSync(path)));
    } catch (error) {
      if (!(error instanceof Error && "code" in error && error.code === "ENOENT")) throw error;
    }
    if (Object.hasOwn(file, "SEO_LOCAL_ROOT")) throw new ConfigurationError();
    const raw = { ...file };
    for (const [key, value] of Object.entries(environment)) {
      if (key === "SEO_LOCAL_ROOT") continue;
      if (value !== undefined && (names.has(key) || /^(SEO_|NEXT_PUBLIC_)/i.test(key))) raw[key] = value;
    }
    if (Object.keys(raw).some((key) => !names.has(key))) throw new ConfigurationError();
    const devAuth = raw.SEO_DEV_AUTH_ENABLED ?? "false";
    if (devAuth !== "true" && devAuth !== "false") throw new ConfigurationError();
    const mockProvider = raw.SEO_MOCK_PROVIDER_ENABLED ?? "false";
    if (mockProvider !== "true" && mockProvider !== "false") throw new ConfigurationError();
    for (const [key, expected] of Object.entries(fixedDefaults)) {
      const value = raw[key] ?? expected;
      if (key === "SEO_PAID_BUDGET_USD" ? !/^0(?:\.0+)?$/.test(value) : value !== expected) {
        throw new ConfigurationError();
      }
    }
    function port(key: keyof typeof portDefaults): number {
      const value = raw[key] ?? String(portDefaults[key]);
      if (!/^[0-9]{1,5}$/.test(value)) throw new ConfigurationError();
      const parsed = Number(value);
      if (parsed < 1024 || parsed > 65535) throw new ConfigurationError();
      return parsed;
    }
    const config: WebConfig = {
      apiPort: port("SEO_API_PORT"), webPort: port("SEO_WEB_PORT"),
      postgresPort: port("SEO_POSTGRES_PORT"), redisPort: port("SEO_REDIS_PORT"),
      storagePort: port("SEO_STORAGE_PORT"), environment: "local",
      paidIntegrationsEnabled: false, cmsWritesEnabled: false, paidBudgetUsd: "0", liveProviderTests: false,
      devAuthEnabled: devAuth === "true",
      mockProviderEnabled: mockProvider === "true",
    };
    if (new Set([config.apiPort, config.webPort, config.postgresPort, config.redisPort, config.storagePort]).size !== 5) {
      throw new ConfigurationError();
    }
    return Object.freeze(config);
  } catch {
    throw new ConfigurationError();
  }
}

let current: WebConfig | undefined;
export function getWebConfig(): WebConfig {
  current ??= loadWebConfig();
  return current;
}
