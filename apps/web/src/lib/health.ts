// UI states extend the generated wire contract; remote JSON remains untrusted.
import { createOperationalClient } from "@seo-optimus/contracts/client";
import type { components } from "@seo-optimus/contracts/schema";
import { getWebConfig } from "./config.ts";
type CheckState = "up" | "down" | "unknown";
const dependencies = ["postgres", "redis", "storage"] as const;
type Dependency = (typeof dependencies)[number];

type ApiReadiness = components["schemas"]["Readiness"];
export interface Health {
  status: ApiReadiness["status"];
  code: ApiReadiness["code"] | "API_UNAVAILABLE" | "INVALID_HEALTH_RESPONSE";
  checks: Record<Dependency | "api", CheckState> & {gsc?: CheckState};
}

function unavailable(code: "API_UNAVAILABLE" | "INVALID_HEALTH_RESPONSE"): Health {
  return {
    status: "not_ready",
    code,
    checks: {
      api: code === "API_UNAVAILABLE" ? "down" : "up",
      postgres: "unknown", redis: "unknown", storage: "unknown",
    },
  };
}

export async function fetchReadiness(): Promise<Health> {
  const { apiPort } = getWebConfig();
  try {
    const result = await createOperationalClient(apiPort).GET("/health/ready", {
      signal: AbortSignal.timeout(3500),
    });
    const response = result.response;
    const data: unknown = result.data ?? result.error;
    if (typeof data !== "object" || data === null || !("checks" in data)) {
      return unavailable("INVALID_HEALTH_RESPONSE");
    }
    const checks = data.checks;
    if (typeof checks !== "object" || checks === null) {
      return unavailable("INVALID_HEALTH_RESPONSE");
    }
    const states: Record<Dependency, CheckState> = {
      postgres: "unknown", redis: "unknown", storage: "unknown",
    };
    for (const name of dependencies) {
      const value: unknown = Reflect.get(checks, name);
      if (value !== "up" && value !== "down") {
        return unavailable("INVALID_HEALTH_RESPONSE");
      }
      states[name] = value;
    }
    const gsc: unknown = Reflect.get(checks, "gsc");
    if (gsc !== undefined && gsc !== "up" && gsc !== "down") return unavailable("INVALID_HEALTH_RESPONSE");
    const ready = dependencies.every((name) => states[name] === "up") && gsc !== "down";
    const expectedStatus = ready ? "ready" : "not_ready";
    const expectedCode = ready ? "READY" : "DEPENDENCY_UNAVAILABLE";
    if (!("status" in data) || data.status !== expectedStatus ||
        !("code" in data) || data.code !== expectedCode ||
        response.status !== (ready ? 200 : 503)) {
      return unavailable("INVALID_HEALTH_RESPONSE");
    }
    return { status: expectedStatus, code: expectedCode, checks: { api: "up", ...states, ...(gsc ? { gsc } : {}) } };
  } catch {
    return unavailable("API_UNAVAILABLE");
  }
}
